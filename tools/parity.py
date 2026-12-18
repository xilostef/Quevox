"""Express vs upstream: stream a clip through both and compare output, speed and speaker similarity.

    python tools/parity.py [block_time] [steps] [content_window 0/1] [voc_context_s]
"""
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from voxshift.ai import features as F  # noqa: E402
from voxshift.ai.express import ExpressModel, ExpressStreamer, whisper_log_mel_window  # noqa: E402
from voxshift.ai.onnx_backend import NumpyStreamer, OnnxSeedVCModel, load_audio  # noqa: E402
from voxshift.ai.seedvc import StreamConfig  # noqa: E402

block_time = float(sys.argv[1]) if len(sys.argv) > 1 else 0.3
steps = int(sys.argv[2]) if len(sys.argv) > 2 else 6
cw = bool(int(sys.argv[3])) if len(sys.argv) > 3 else False
voc_ctx = float(sys.argv[4]) if len(sys.argv) > 4 else 0.25
SR = 48000
src = load_audio(str(ROOT / "docs/samples/original.wav"), SR)
ref = str(ROOT / "docs/samples/ai-target.wav")
MODEL = "models/onnx/whisper-small-bigvgan"

# front-end exactness
up = OnnxSeedVCModel.get(MODEL)
w16 = F.resample(src[: 3 * SR], SR, 16000)
a, b = F.whisper_log_mel(w16, up.whisper_filters), whisper_log_mel_window(w16, up.whisper_filters)
print(f"whisper log-mel window vs upstream: max abs diff {np.abs(a - b).max():.2e}")


def run(streamer, seed):
    if hasattr(streamer, 'rng'):
        streamer.rng = np.random.default_rng(seed)
    else:
        streamer.m.rng = np.random.default_rng(seed)
    n = streamer.block_frame
    out, ts = [], []
    for i in range(0, len(src) - n, n):
        out.append(streamer.process_block(src[i:i + n]))
        ts.append(streamer.last_infer_ms)
    return np.concatenate(out), np.array(ts[3:])


def style(model, wav):
    w16 = F.resample(wav.astype(np.float32), SR, 16000)
    fb = F.kaldi_fbank(w16, model.kaldi_banks)
    e = model._run("campplus", fbank=(fb - fb.mean(axis=0, keepdims=True))[None])[0]
    return e / np.linalg.norm(e)


cfg = lambda: StreamConfig(reference=ref, block_time=block_time, diffusion_steps=steps)  # noqa: E731
y_up, t_up = run(NumpyStreamer(up, SR, cfg()), 1)
ex = ExpressModel(MODEL)
t0 = time.perf_counter()
es = ExpressStreamer(ex, SR, cfg(), content_window=cw, voc_context_s=voc_ctx)
print(f"express load {time.perf_counter() - t0:.1f}s, provider {ex.provider}, geometry {es.geo}")
y_ex, t_ex = run(es, 1)
y_up2, _ = run(NumpyStreamer(up, SR, cfg()), 2)


def logmel(y):
    m = F.mel_spectrogram(y.astype(np.float32)[::2], up.mel_basis, 1024, 256, 1024)[0]  # 24 kHz, close enough
    return m


def mel_dist(a, b):
    k = min(len(a), len(b))
    A, B = logmel(a[:k]), logmel(b[:k])
    return float(np.mean(np.abs(A - B)))

n = min(len(y_up), len(y_ex))
err = y_up[:n] - y_ex[:n]
snr = 10 * np.log10(np.sum(y_up[:n] ** 2) / (np.sum(err ** 2) + 1e-12))
tgt = style(up, load_audio(ref, SR))
print(f"block {block_time}s steps {steps} content_window {cw} voc_ctx {voc_ctx}")
print(f"  infer ms   upstream median {np.median(t_up):6.1f} p95 {np.percentile(t_up, 95):6.1f}"
      f" | express median {np.median(t_ex):6.1f} p95 {np.percentile(t_ex, 95):6.1f}"
      f"  -> {np.median(t_up) / np.median(t_ex):.2f}x")
print(f"  express stages", {k: round(v, 1) for k, v in es.timings.items()})
print(f"  waveform SNR express vs upstream (same noise seed): {snr:5.1f} dB")
print(f"  log-mel L1: express vs upstream {mel_dist(y_up, y_ex):.3f} | upstream vs upstream(other seed) {mel_dist(y_up, y_up2):.3f}")
print(f"  speaker similarity to target: upstream {style(up, y_up) @ tgt:.3f}  express {style(up, y_ex) @ tgt:.3f}"
      f"  source {style(up, src) @ tgt:.3f}")
import soundfile as sf  # noqa: E402
out = ROOT / "bench_out"
out.mkdir(exist_ok=True)
tag = f"b{block_time}_s{steps}_cw{int(cw)}"
sf.write(out / f"upstream_{tag}.wav", y_up, SR)
sf.write(out / f"express_{tag}.wav", y_ex, SR)
