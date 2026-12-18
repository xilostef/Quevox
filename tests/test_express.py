"""Express engine: front-end exactness, geometry parity with the classic streamer,
the self-correcting jitter buffer and auto-tuning. GPU-free except the last test."""
import numpy as np
import pytest

from voxshift.ai import express, features as F, seedvc
from voxshift.ai.seedvc import StreamConfig
from voxshift.presets import LATENCY, latency_overrides

SR = 48000


def _filters():
    # any non-negative [201, 80] matrix exercises the same arithmetic as Whisper's
    return np.abs(np.random.default_rng(1).standard_normal((201, 80))) * 0.01


@pytest.mark.parametrize("seconds", [0.3, 1.0, 3.1, 29.0])
def test_windowed_whisper_mel_matches_padded(seconds):
    w = np.random.default_rng(0).standard_normal(int(16000 * seconds)).astype(np.float32) * 0.1
    filt = _filters()
    assert np.array_equal(express.whisper_log_mel_window(w, filt), F.whisper_log_mel(w, filt))


def test_windowed_whisper_mel_cut():
    w = np.random.default_rng(0).standard_normal(16000).astype(np.float32) * 0.1
    filt = _filters()
    full = F.whisper_log_mel(w, filt)
    assert np.array_equal(express.whisper_log_mel_window(w, filt, 400), full[:, :, :400])


@pytest.mark.parametrize("block_time", [0.1, 0.15, 0.3, 0.5, 1.5])
def test_geometry_matches_classic_streamer(block_time):
    """The express streamer must cut exactly the windows the classic one does."""
    from voxshift.ai.onnx_backend import NumpyStreamer

    class M:  # just enough model for NumpyStreamer's arithmetic
        sr, hop = 22050, 256

    cfg = StreamConfig(block_time=block_time)
    ref = NumpyStreamer(M(), SR, cfg)
    g = express.make_geometry(cfg, SR, 22050, 256, prompt_mel=258, content_window=False, voc_context_s=0.25)
    assert (g.block_frame, g.block_frame_16k, g.sola_buffer_frame, g.sola_search_frame, g.extra_frame_right,
            g.skip_head, g.skip_tail, g.return_length) == (
        ref.block_frame, ref.block_frame_16k, ref.sola_buffer_frame, ref.sola_search_frame,
        ref.extra_frame_right, ref.skip_head, ref.skip_tail, ref.return_length)
    assert g.total == len(ref.input_wav) and g.total_16k == len(ref.input_wav_res)
    assert g.content_tokens == g.total_16k // 320 + 1
    # the vocoder must render at least the audio that is played (+ tail), with left context
    played = (g.return_length + g.skip_tail) * 22050 // 50
    assert g.voc_frames * 256 >= played
    assert g.voc_frames <= g.target_mel


def test_latency_modes_are_ordered():
    spec = {"engine": "seedvc", "backend": "onnx", "block_time": 0.5}
    blocks = [latency_overrides(spec, k)["block_time"] for k in LATENCY]
    assert blocks == sorted(blocks) and blocks[0] <= 0.1
    # the voice file's (classic) block size does not leak into express
    assert latency_overrides(spec, "fast")["block_time"] == LATENCY["fast"][0]
    # classic voices keep the old smoothing behaviour
    classic = {**spec, "express": False}
    assert latency_overrides(classic, "fast")["block_time"] == 0.5


class FakeStreamer:
    """Identity 'conversion' with a scriptable inference time."""

    def __init__(self, model, sr, cfg, **kw):
        self.cfg, self.sr = cfg, sr
        self.block_frame = int(round(cfg.block_time * sr))
        self.latency, self.prompt, self.last_infer_ms, self._prev_loud = 960, object(), 0.0, False
        self.ms_per_block = 30.0      # pretend GPU time at 0.1 s blocks; scales with block size
        self.closed = False

    def process_block(self, block):
        self.last_infer_ms = self.ms_per_block
        return np.asarray(block, np.float64)

    def retime(self, block_time):
        self.cfg.block_time = block_time
        self.block_frame = int(round(block_time * self.sr))

    def close(self):
        self.closed = True


def _proc(monkeypatch, mode="threaded", ms=30.0, **spec):
    made = []

    def make(model, sr, cfg, **kw):
        s = FakeStreamer(model, sr, cfg)
        s.ms_per_block = ms
        made.append(s)
        return s

    monkeypatch.setattr(express.ExpressModel, "get", classmethod(lambda cls, *a: object()))
    monkeypatch.setattr(express, "ExpressStreamer", make)
    spec = {"engine": "seedvc", "backend": "onnx", "model": "m", "block_time": 0.1, **spec}
    p = seedvc.SeedVCProcessor(spec, SR, mode=mode)
    return p, made[0]


def test_auto_tune_steps_up_when_gpu_is_slow(monkeypatch):
    p, s = _proc(monkeypatch, ms=140.0)          # 140 ms per pass: 0.1 / 0.15 s blocks can't keep up
    p.warmup()
    assert p.block_time == pytest.approx(0.2)   # first ladder rung where 140 ms <= 80 % of a block
    assert "using 200 ms" in p.tuned_note
    p.close()


def test_auto_tune_keeps_block_when_fast(monkeypatch):
    p, s = _proc(monkeypatch, ms=30.0)
    p.warmup()
    assert p.block_time == pytest.approx(0.1) and not p.tuned_note
    # prefill = one block + 1.25 x worst case + 10 ms (not a fixed 30-100 % of the block)
    assert p._prefill() == pytest.approx(4800 + (1.25 * 0.030 + 0.010) * SR, abs=2)
    p.close()


def test_jitter_buffer_trims_delay_left_by_a_stall(monkeypatch):
    p, s = _proc(monkeypatch, mode="inline")      # inline: deterministic, no worker thread
    p.mode = "threaded"                           # ... but run the threaded buffer policy
    p.headroom = 0.5
    p._out = np.zeros(p._prefill())
    n = 512
    base = len(p._out)
    # a stall: 3 blocks' worth of output arrive late -> buffer underran, then everything lands
    p._out = np.concatenate([p._out, np.zeros(3 * 4800)])
    for _ in range(int(1.2 * SR / n)):
        p._out = np.concatenate([p._out, np.zeros(n)])  # steady state: as much in as out
        p._trim_stall(n)
        p._out = p._out[n:]
    assert len(p._out) < base + 0.02 * SR, "the stall's extra delay should have been trimmed"
    assert p.trimmed_ms > 200


def test_close_releases_sessions(monkeypatch):
    p, s = _proc(monkeypatch)
    p.close()
    p._worker.join(timeout=2)
    import time
    for _ in range(50):
        if s.closed:
            break
        time.sleep(0.02)
    assert s.closed


@pytest.mark.skipif(not express.Path("models/onnx/whisper-small-bigvgan/config.json").is_file(),
                    reason="needs the AI voice pack in models/onnx")
def test_real_model_round_trip():
    m = express.ExpressModel.get("models/onnx/whisper-small-bigvgan")
    cfg = StreamConfig(reference="docs/samples/ai-target.wav", block_time=0.15, diffusion_steps=2)
    s = express.ExpressStreamer(m, SR, cfg)
    x = np.random.default_rng(0).standard_normal(s.block_frame) * 0.05
    y = s.process_block(x)
    assert y.shape == (s.block_frame,) and np.isfinite(y).all()
    s.close()
    assert not m._sets
