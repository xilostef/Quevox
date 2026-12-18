"""Express engine: the Seed-VC ONNX pipeline rebuilt for low latency.

Same networks and weights as :mod:`quevox.ai.onnx_backend`, and the same
streaming arithmetic (context windows, skip head / tail, SOLA), but the
networks run as *static-shape* graphs sized for one stream geometry:

* **Static shapes.** Every network is opened with its free dimensions
  (batch, sequence length) pinned to the exact sizes this stream uses. ONNX
  Runtime can then constant-fold the ~2000 shape ops in the DiT and
  vocoder graphs and DirectML compiles one fused graph instead of hundreds of
  small dispatches: about 3x faster per DiT step and 2x faster per vocoder
  call on the same GPU.
* **Windowed Whisper.** The upstream path pads every 3 s window to 30 s
  (3000 mel frames) before the Whisper encoder, so 90 % of the encoder's work
  and the numpy front-end is spent on zeros. The log-mel front-end here only
  computes the frames that hold audio (bit-identical result), and the encoder
  can optionally be re-cut to the window's length (``content_window``).
* **Trimmed vocoder.** BigVGAN only renders the mel frames whose audio is
  actually played (plus enough left context for its receptive field) instead
  of the whole DiT context.
* **Pre-uploaded conditioning.** The DiT conditioning (prompt, style, content)
  is constant across the diffusion steps; it is uploaded to the GPU once per
  block instead of once per step.

Together these let the stream run 0.10-0.20 s blocks instead of 0.3-1.5 s,
which is where the end-to-end delay comes from.
"""
from __future__ import annotations

import io
import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import features as F
from .onnx_backend import PROVIDER_PREFERENCE, load_audio

# DirectML crashes (access violation in onnxruntime) when one thread creates or frees a session
# while another runs one, and it can't run two at once either. Every ONNX Runtime call in this
# module (create, run, free) goes through this lock.
GPU_LOCK = threading.RLock()
SPARE_SETS = 2              # recently released session sets kept open: switching back is instant

WHISPER_FRAMES = 3000       # Whisper's fixed 30 s input
WHISPER_TOKENS = 1500


# ---------------------------------------------------------------------------------------- front-ends
def whisper_log_mel_window(w16: np.ndarray, mel_filters: np.ndarray, n_frames: int = WHISPER_FRAMES,
                           n_fft: int = 400, hop: int = 160) -> np.ndarray:
    """Same result as :func:`features.whisper_log_mel` (audio zero-padded to 30 s), but only
    the frames that touch audio are computed; the rest of the 30 s is constant.

    ``n_frames`` < 3000 returns only the first ``n_frames`` frames (for a re-cut encoder)."""
    w16 = np.asarray(w16, np.float64)
    L = len(w16)
    half = n_fft // 2
    # frames whose window [160 i - 200, 160 i + 200) reaches audio; later frames see only zeros
    live = min(WHISPER_FRAMES, (L + half) // hop + 1)
    xp = np.concatenate([w16[1: half + 1][::-1], w16, np.zeros(live * hop + n_fft)])
    win = np.hanning(n_fft + 1)[:-1]
    frames = F._frames(xp, n_fft, hop)[:live]
    spec = np.abs(np.fft.rfft(frames * win, axis=-1)) ** 2
    mel = np.log10(np.maximum(spec @ mel_filters, 1e-10)).T                    # [80, live]
    out = np.full((mel.shape[0], n_frames), -10.0)                             # log10(1e-10): silence
    k = min(live, n_frames)
    out[:, :k] = mel[:, :k]
    top = max(float(mel.max()), -10.0)                                         # silence never sets the max
    out = np.maximum(out, top - 8.0)
    return ((out + 4.0) / 4.0)[None].astype(np.float32)


# ---------------------------------------------------------------------------------------- sessions
def _providers(providers: list[str] | None):
    import onnxruntime as ort
    if hasattr(ort, "preload_dlls"):  # onnxruntime-gpu: find CUDA / cuDNN from the nvidia pip wheels
        try:
            ort.preload_dlls()
        except Exception:  # noqa: BLE001 - no CUDA libraries: CPU / DirectML still work
            pass
    avail = ort.get_available_providers()
    return [p for p in (providers or PROVIDER_PREFERENCE) if p in avail] or ["CPUExecutionProvider"]


def open_session(model, providers: list[str], dims: dict[str, int] | None = None):
    """An ORT session with its free dimensions pinned (static shapes)."""
    import onnxruntime as ort
    so = ort.SessionOptions()
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    so.log_severity_level = 3
    for name, value in (dims or {}).items():
        so.add_free_dimension_override_by_name(name, int(value))
    if providers[0] == "DmlExecutionProvider":
        so.enable_mem_pattern = False
        so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    src = str(model) if isinstance(model, (str, Path)) else model
    with GPU_LOCK:
        return ort.InferenceSession(src, sess_options=so, providers=providers)


def free_sessions(*objs) -> None:
    """Drop the last references to sessions (or dicts / lists of them) under the GPU lock."""
    with GPU_LOCK:
        for o in objs:
            if isinstance(o, dict):
                o.clear()
            elif isinstance(o, list):
                o.clear()
        del objs


def recut_whisper(path: Path, n_frames: int) -> bytes:
    """The exported Whisper encoder with its 3000-frame input re-cut to ``n_frames``.

    Whisper's encoder is a plain transformer over 2x-downsampled mel frames plus a learned
    position table; the export bakes 1500 positions into the position add and the attention
    reshapes. Slicing the table and patching those constants gives the same network on a
    shorter window (no padding to attend over)."""
    import onnx
    from onnx import numpy_helper
    if n_frames % 2 or not 2 <= n_frames <= WHISPER_FRAMES:
        raise ValueError(f"n_frames must be even and in [2, {WHISPER_FRAMES}]")
    tokens = n_frames // 2
    m = onnx.load(str(path))
    g = m.graph
    del g.value_info[:]          # stale 1500-token shapes; ORT re-infers them
    g.input[0].type.tensor_type.shape.dim[2].dim_value = n_frames
    out_dims = g.output[0].type.tensor_type.shape.dim
    if len(out_dims) == 3:
        out_dims[1].dim_value = tokens
    for init in g.initializer:
        if init.name.endswith("embed_positions.weight"):
            init.CopyFrom(numpy_helper.from_array(numpy_helper.to_array(init)[:tokens], init.name))
    patched = 0
    for node in g.node:
        if node.op_type != "Constant":
            continue
        for attr in node.attribute:
            if attr.name != "value":
                continue
            arr = numpy_helper.to_array(attr.t)
            if arr.dtype == np.int64 and arr.ndim == 1 and arr.size <= 4 and WHISPER_TOKENS in arr:
                arr = np.where(arr == WHISPER_TOKENS, tokens, arr)
                attr.t.CopyFrom(numpy_helper.from_array(arr, attr.t.name))
                patched += 1
    if not patched:
        raise RuntimeError("unexpected Whisper export: no sequence-length constants found")
    buf = io.BytesIO()
    onnx.save(m, buf)
    return buf.getvalue()


def fuse_dit(path: Path, steps: int, cfg_rate: float):
    """The whole N-step Euler / classifier-free-guidance solve as one ONNX graph.

    ``dit_step`` is inlined ``steps`` times with shared weights, and the Euler update, the
    guidance mix and the prompt masking become graph ops, so a block's diffusion is one GPU
    submission instead of N round trips. That matters most when a game shares the GPU: every
    round trip waits for the scheduler again.

    Inputs: x0 [1, 80, T] (noise, prompt region zeroed), prompt_x / style / mu (batch 2 with
    guidance, else 1), keep [1, 80, T] (0 over the prompt, 1 elsewhere). Output: mel [1, 80, T]."""
    import onnx
    from onnx import TensorProto, helper, numpy_helper
    src = onnx.load(str(path))
    g = src.graph
    inits = {i.name for i in g.initializer}
    in_names = [i.name for i in g.input]
    out_name = g.output[0].name
    cfg = cfg_rate > 0
    b = 2 if cfg else 1
    nodes, consts = [], []

    def const(name, arr):
        consts.append(numpy_helper.from_array(np.asarray(arr), name))
        return name

    t_span = np.linspace(0, 1, steps + 1, dtype=np.float32)
    x = "x0"
    for k in range(steps):
        p = f"s{k}/"
        xx = x
        if cfg:
            xx = p + "xx"
            nodes.append(helper.make_node("Concat", [x, x], [xx], axis=0, name=p + "cat"))
        tk = const(p + "t", np.full(b, t_span[k], np.float32))
        feed = {"x": xx, "prompt_x": "prompt_x", "t": tk, "style": "style", "mu": "mu"}
        ren = lambda n: n if (not n or n in inits) else feed.get(n, p + n)  # noqa: E731
        for nd in g.node:
            new = onnx.NodeProto()
            new.CopyFrom(nd)
            new.name = p + nd.name
            new.input[:] = [ren(n) if n not in in_names else feed[n] for n in nd.input]
            new.output[:] = [ren(n) for n in nd.output]
            nodes.append(new)
        d = p + out_name
        if cfg:
            i64 = lambda v: np.array([v], np.int64)  # noqa: E731
            s0, s1, s2, ax = (const(p + n, i64(v)) for n, v in (("s0", 0), ("s1", 1), ("s2", 2), ("ax", 0)))
            nodes += [helper.make_node("Slice", [d, s0, s1, ax], [p + "dc"], name=p + "sl_c"),
                      helper.make_node("Slice", [d, s1, s2, ax], [p + "du"], name=p + "sl_u"),
                      helper.make_node("Mul", [p + "dc", const(p + "w1", np.float32(1 + cfg_rate))], [p + "dc2"],
                                       name=p + "m1"),
                      helper.make_node("Mul", [p + "du", const(p + "w2", np.float32(cfg_rate))], [p + "du2"],
                                       name=p + "m2"),
                      helper.make_node("Sub", [p + "dc2", p + "du2"], [p + "d"], name=p + "mix")]
            d = p + "d"
        dt = const(p + "dt", np.float32(t_span[k + 1] - t_span[k]))
        nodes += [helper.make_node("Mul", [d, dt], [p + "step"], name=p + "mdt"),
                  helper.make_node("Add", [x, p + "step"], [p + "xn"], name=p + "add"),
                  helper.make_node("Mul", [p + "xn", "keep"], [p + "x"], name=p + "mask")]
        x = p + "x"
    nodes.append(helper.make_node("Identity", [x], ["mel"], name="out"))
    f = TensorProto.FLOAT
    inputs = [helper.make_tensor_value_info("x0", f, [1, 80, "T"]),
              helper.make_tensor_value_info("prompt_x", f, [b, 80, "T"]),
              helper.make_tensor_value_info("style", f, [b, 192]),
              helper.make_tensor_value_info("mu", f, [b, "T", 512]),
              helper.make_tensor_value_info("keep", f, [1, 80, "T"])]
    graph = helper.make_graph(nodes, "dit_solve", inputs, [helper.make_tensor_value_info("mel", f, [1, 80, "T"])],
                              initializer=list(g.initializer) + consts)
    m = helper.make_model(graph, opset_imports=src.opset_import, ir_version=src.ir_version)
    return m


# ---------------------------------------------------------------------------------------- geometry
@dataclass(frozen=True)
class Geometry:
    """Every fixed size one stream needs (all derived from the StreamConfig + device rate)."""
    device_sr: int
    block_frame: int          # samples per block at device_sr
    block_frame_16k: int
    sola_buffer_frame: int
    sola_search_frame: int
    extra_frame: int
    extra_frame_right: int
    total: int                # input window at device_sr
    total_16k: int
    skip_head: int            # 50 Hz content frames
    skip_tail: int
    return_length: int
    ce_dit: int               # content frames the DiT does not see (encoder-only left context)
    whisper_frames: int       # mel frames fed to Whisper (3000 = upstream padding)
    content_tokens: int       # Whisper tokens kept for the DiT
    target_mel: int           # mel frames the DiT generates for the stream (after the prompt)
    prompt_mel: int
    voc_frames: int           # mel frames given to the vocoder
    batch: int                # 2 with classifier-free guidance, else 1
    steps: int = 0            # diffusion steps baked into the fused solver graph (0 = per-step runs)
    cfg_rate: float = 0.0

    @property
    def dit_frames(self) -> int:
        return self.prompt_mel + self.target_mel


def make_geometry(cfg, device_sr: int, model_sr: int, hop: int, prompt_mel: int,
                  content_window: bool, voc_context_s: float, fused: bool = True) -> Geometry:
    zc = device_sr // 50
    q = lambda s: int(round(s * device_sr / zc)) * zc  # noqa: E731
    block = q(cfg.block_time)
    crossfade = q(cfg.crossfade_time)
    sola_buffer = min(crossfade, 4 * zc)
    sola_search = zc
    extra = q(cfg.extra_time_ce)
    extra_right = max(zc, q(cfg.extra_time_right))
    total = extra + crossfade + sola_search + block + extra_right
    total_16k = 320 * total // zc
    skip_head, skip_tail = extra // zc, extra_right // zc
    return_length = (block + sola_buffer + sola_search) // zc
    ce_dit = int(round((cfg.extra_time_ce - cfg.extra_time) * 50))
    tokens_used = total_16k // 320 + 1                       # upstream keeps len // 320 + 1 tokens
    # windowed: the audio window plus 5 s of silence for the newest tokens to attend to
    # (cut tighter, Whisper's features for the last ~0.2 s drift noticeably)
    whisper_frames = min(WHISPER_FRAMES, 2 * tokens_used + 500) if content_window else WHISPER_FRAMES
    target_mel = int((skip_head + return_length + skip_tail - ce_dit) / 50 * model_sr // hop)
    # vocoder: the played region (+ tail) plus left context for BigVGAN's receptive field
    out_mel = int(np.ceil((return_length + skip_tail) / 50 * model_sr / hop)) + 1
    voc = min(target_mel, out_mel + int(np.ceil(voc_context_s * model_sr / hop)))
    return Geometry(device_sr, block, 320 * block // zc, sola_buffer, sola_search, extra, extra_right,
                    total, total_16k, skip_head, skip_tail, return_length, ce_dit, whisper_frames,
                    tokens_used, target_mel, prompt_mel, voc, 2 if cfg.inference_cfg_rate > 0 else 1,
                    int(cfg.diffusion_steps) if fused else 0, float(cfg.inference_cfg_rate) if fused else 0.0)


# ---------------------------------------------------------------------------------------- model
class ExpressModel:
    """The five networks, opened as static-shape sessions per stream :class:`Geometry`.

    Shared by every processor built from the same model folder. A voice that is reloading
    (steps / latency changed) warms up its own geometry while the previous voice keeps
    converting with its own sessions; :meth:`acquire` / :meth:`release` reference-count
    them, so at most two sets are ever open and only during such a hand-over. Reference
    (prompt) features use dynamic-shape sessions that are released straight after."""

    _cache: dict[tuple, "ExpressModel"] = {}
    _cache_lock = threading.Lock()
    _run_lock = GPU_LOCK           # DirectML: one thread in Run at a time, across every model

    @classmethod
    def get(cls, onnx_dir: str | Path, providers: list[str] | None = None) -> "ExpressModel":
        key = (str(onnx_dir), tuple(providers or ()))
        with cls._cache_lock:
            if key not in cls._cache:
                cls._cache[key] = cls(onnx_dir, providers)
            return cls._cache[key]

    def __init__(self, onnx_dir: str | Path, providers: list[str] | None = None):
        d = Path(onnx_dir)
        if not d.is_absolute():
            from ..paths import install_dir
            from .model_pack import find_model
            d = find_model(d.name) or install_dir() / d
        if not (d / "config.json").is_file():
            raise FileNotFoundError(f"{d} has no exported model; run `python -m quevox export-onnx` first")
        self.dir = d
        self.cfg = json.loads((d / "config.json").read_text())
        self.sr, self.hop = self.cfg["sr"], self.cfg["hop_length"]
        c = np.load(d / "features.npz")
        self.whisper_filters, self.mel_basis, self.kaldi_banks = (
            c["whisper_mel_filters"], c["mel_basis"], c["kaldi_mel_banks"])
        self.providers = _providers(providers)
        self._sets: dict[Geometry, list] = {}       # geometry -> [sessions, refcount]
        self._spare: dict[Geometry, dict] = {}      # released sets kept warm (oldest first)
        self._whisper: dict[int, list] = {}         # whisper_frames -> [session, refcount]
        self._sets_lock = threading.Lock()

    @property
    def provider(self) -> str:
        return self.providers[0]

    @property
    def device(self) -> str:
        return {"DmlExecutionProvider": "dml", "CUDAExecutionProvider": "cuda"}.get(self.provider, "cpu")

    def run(self, sess, feeds: dict):
        feeds = {k: np.ascontiguousarray(v, dtype=np.int64 if v.dtype.kind in "iu" else np.float32)
                 for k, v in feeds.items()}
        with self._run_lock:
            return sess.run(None, feeds)[0]

    # -- reference ------------------------------------------------------------------------------
    def reference_features(self, path: str, max_seconds: float):
        """(prompt content cond [1, P, 512], prompt mel [1, 80, P], style [1, 192]) for a recording."""
        wav = load_audio(path, self.sr)[: int(self.sr * max_seconds)]
        if len(wav) < self.sr // 4:
            raise ValueError("the reference recording is too short (need at least 0.25 s of audio)")
        w16 = F.resample(wav, self.sr, 16000)
        mel = F.mel_spectrogram(wav, self.mel_basis, self.cfg["n_fft"], self.hop, self.cfg["win_length"])
        with self._sets_lock:
            entry = self._whisper.get(WHISPER_FRAMES)
        whisper = entry[0] if entry else open_session(self.dir / "whisper_encoder.onnx", self.providers)
        tmp = [] if entry else [whisper]
        hidden = self.run(whisper, {"input_features": whisper_log_mel_window(w16, self.whisper_filters)})
        del whisper
        content = hidden[:, : len(w16) // 320 + 1]
        tmp.append(open_session(self.dir / "length_regulator.onnx", self.providers))
        cond = self.run(tmp[-1], {"content": content, "ylens": np.array([mel.shape[2]])})
        fb = F.kaldi_fbank(w16, self.kaldi_banks)
        tmp.append(open_session(self.dir / "campplus.onnx", ["CPUExecutionProvider"]))  # tiny; one call
        style = self.run(tmp[-1], {"fbank": (fb - fb.mean(axis=0, keepdims=True))[None]})
        free_sessions(tmp)
        return cond, mel, style

    # -- static sessions ------------------------------------------------------------------------
    def acquire(self, geo: Geometry) -> dict:
        """Static-shape sessions for ``geo`` (opened on first use); pair with :meth:`release`."""
        with self._sets_lock:
            if geo in self._sets:
                self._sets[geo][1] += 1
                return self._sets[geo][0]
            if geo in self._spare:  # released a moment ago: reopen without compiling anything
                sess = self._spare.pop(geo)
                self._sets[geo] = [sess, 1]  # (a spare set still holds its Whisper reference)
                return sess
            wf = geo.whisper_frames
            if wf in self._whisper:
                self._whisper[wf][1] += 1
                whisper = self._whisper[wf][0]
            else:
                src = (recut_whisper(self.dir / "whisper_encoder.onnx", wf) if wf != WHISPER_FRAMES
                       else self.dir / "whisper_encoder.onnx")
                whisper = open_session(src, self.providers)
                self._whisper[wf] = [whisper, 1]
            d, prov = self.dir, self.providers
            sess = {
                "whisper": whisper,
                "lr": open_session(d / "length_regulator.onnx", prov, {"S": geo.content_tokens - geo.ce_dit}),
                "dit": self._open_dit(geo),
                "voc": open_session(d / "vocoder.onnx", prov, {"T": geo.voc_frames}),
            }
            self._sets[geo] = [sess, 1]
            return sess

    def _open_dit(self, geo: Geometry):
        if geo.steps:
            try:
                buf = io.BytesIO()
                import onnx
                onnx.save(fuse_dit(self.dir / "dit_step.onnx", geo.steps, geo.cfg_rate), buf)
                return open_session(buf.getvalue(), self.providers, {"T": geo.dit_frames})
            except Exception:  # noqa: BLE001 - e.g. no `onnx` package: step-by-step still works
                import logging
                logging.getLogger(__name__).warning("fused diffusion graph unavailable", exc_info=True)
        return open_session(self.dir / "dit_step.onnx", self.providers, {"B": geo.batch, "T": geo.dit_frames})

    def release(self, geo: Geometry) -> None:
        with self._sets_lock:
            entry = self._sets.get(geo)
            if entry is None:
                return
            entry[1] -= 1
            if entry[1] > 0:
                return
            del self._sets[geo]
            self._spare[geo] = entry[0]   # keep it warm; drop the oldest beyond SPARE_SETS
            dropped = []
            while len(self._spare) > SPARE_SETS:
                old_geo = next(iter(self._spare))
                dropped.append(self._spare.pop(old_geo))
                w = self._whisper.get(old_geo.whisper_frames)
                if w is not None:
                    w[1] -= 1
                    if w[1] <= 0:
                        dropped.append(self._whisper.pop(old_geo.whisper_frames))
        free_sessions(*dropped)

    # -- one block ------------------------------------------------------------------------------
    def convert(self, sess: dict, geo: Geometry, w16_window: np.ndarray, prompt, steps: int,
                cfg_rate: float, rng: np.random.Generator, timings: dict | None = None) -> np.ndarray:
        """16 kHz input window -> model-rate audio for the stream's output region (+ tail)."""
        cond_p, mel_p, style = prompt
        t = time.perf_counter
        t0 = t()
        feats = whisper_log_mel_window(w16_window, self.whisper_filters, geo.whisper_frames)
        hidden = self.run(sess["whisper"], {"input_features": feats})
        t1 = t()
        content = hidden[:, geo.ce_dit: geo.content_tokens]
        cond = self.run(sess["lr"], {"content": content, "ylens": np.array([geo.target_mel])})
        mu = np.concatenate([cond_p, cond], axis=1)
        t2 = t()
        dit = sess["dit"]
        if dit.get_inputs()[0].name == "x0":  # fused solver: one submission for every step
            mel = self._solve_fused(dit, mu, mel_p, style, cfg_rate, rng)
        else:
            mel = self._cfm(dit, mu, mel_p, style, steps, cfg_rate, rng)
        mel = mel[:, :, geo.prompt_mel:]
        t3 = t()
        wave = self.run(sess["voc"], {"mel": mel[:, :, -geo.voc_frames:]}).reshape(-1)
        t4 = t()
        if timings is not None:
            timings.update(content=(t1 - t0) * 1e3, length_regulator=(t2 - t1) * 1e3,
                           diffusion=(t3 - t2) * 1e3, vocoder=(t4 - t3) * 1e3)
        return wave

    def _solve_fused(self, sess, mu, prompt, style, cfg_rate: float, rng: np.random.Generator) -> np.ndarray:
        T, P = mu.shape[1], prompt.shape[-1]
        x0 = rng.standard_normal((1, 80, T)).astype(np.float32)
        x0[..., :P] = 0
        prompt_x = np.zeros_like(x0)
        prompt_x[..., :P] = prompt[..., :P]
        keep = np.ones_like(x0)
        keep[..., :P] = 0
        if cfg_rate > 0:
            prompt_x, style, mu = (np.concatenate([a, np.zeros_like(a)]) for a in (prompt_x, style, mu))
        return self.run(sess, {"x0": x0, "prompt_x": prompt_x, "style": style, "mu": mu, "keep": keep})

    def _cfm(self, sess, mu, prompt, style, n_timesteps: int, cfg_rate: float,
             rng: np.random.Generator) -> np.ndarray:
        """Seed-VC ``BASECFM.solve_euler`` (Euler + classifier-free guidance), conditioning
        uploaded once per block."""
        import onnxruntime as ort
        B, T = 1, mu.shape[1]
        P = prompt.shape[-1]
        x = rng.standard_normal((B, 80, T)).astype(np.float32)
        prompt_x = np.zeros_like(x)
        prompt_x[..., :P] = prompt[..., :P]
        x[..., :P] = 0
        if cfg_rate > 0:
            prompt_x, style, mu = (np.concatenate([a, np.zeros_like(a)]) for a in (prompt_x, style, mu))
        io = sess.io_binding()
        dev = self.device
        try:  # constant per block: upload once
            consts = {k: ort.OrtValue.ortvalue_from_numpy(np.ascontiguousarray(v, np.float32), dev, 0)
                      for k, v in (("prompt_x", prompt_x), ("style", style), ("mu", mu))}
        except Exception:  # noqa: BLE001 - provider without device OrtValues: host binding
            dev = "cpu"
            consts = {k: ort.OrtValue.ortvalue_from_numpy(np.ascontiguousarray(v, np.float32))
                      for k, v in (("prompt_x", prompt_x), ("style", style), ("mu", mu))}
        for k, v in consts.items():
            io.bind_ortvalue_input(k, v)
        t_span = np.linspace(0, 1, n_timesteps + 1, dtype=np.float32)
        for step in range(1, len(t_span)):
            t, dt = t_span[step - 1], t_span[step] - t_span[step - 1]
            xx = np.concatenate([x, x]) if cfg_rate > 0 else x
            io.bind_cpu_input("x", np.ascontiguousarray(xx, np.float32))
            io.bind_cpu_input("t", np.full(len(xx), t, np.float32))
            io.bind_output("dphi", "cpu")
            with self._run_lock:
                sess.run_with_iobinding(io)
            d = io.copy_outputs_to_cpu()[0]
            if cfg_rate > 0:
                d = (1 + cfg_rate) * d[:B] - cfg_rate * d[B:]
            x = x + dt * d
            x[..., :P] = 0
        return x


# ---------------------------------------------------------------------------------------- streamer
class ExpressStreamer:
    """Drop-in for :class:`onnx_backend.NumpyStreamer` running on :class:`ExpressModel`."""

    def __init__(self, model: ExpressModel, device_sr: int, cfg, content_window: bool = False,
                 voc_context_s: float = 0.25, fused: bool = True):
        if cfg.extra_time_ce < cfg.extra_time:
            raise ValueError("extra_time_ce must be >= extra_time")
        self.m, self.cfg, self.sr = model, cfg, device_sr
        self.zc = device_sr // 50
        self.content_window = content_window
        self.voc_context_s = voc_context_s
        self.fused = fused
        self.prompt = None
        self.sess = None
        self.rng = np.random.default_rng()
        self.timings: dict[str, float] = {}
        self._prev_loud = False
        self.last_infer_ms = 0.0
        self.avg_infer_ms = 0.0
        self.geo = self._geometry(prompt_mel=1)
        self._reset_buffers()
        if cfg.reference:
            self.set_reference(cfg.reference)

    def _geometry(self, prompt_mel: int) -> Geometry:
        return make_geometry(self.cfg, self.sr, self.m.sr, self.m.hop, prompt_mel, self.content_window,
                             self.voc_context_s, self.fused)

    def _reset_buffers(self):
        g = self.geo
        self.block_frame = g.block_frame
        self.block_frame_16k = g.block_frame_16k
        self.sola_buffer_frame, self.sola_search_frame = g.sola_buffer_frame, g.sola_search_frame
        self.extra_frame_right = g.extra_frame_right
        self.return_length = g.return_length
        self.input_wav = np.zeros(g.total, np.float32)
        self.input_wav_res = np.zeros(g.total_16k, np.float32)
        self.sola_buffer = np.zeros(g.sola_buffer_frame, np.float32)
        self.fade_in = (np.sin(0.5 * np.pi * np.linspace(0, 1, g.sola_buffer_frame)) ** 2).astype(np.float32)
        self.fade_out = 1 - self.fade_in

    @property
    def latency(self) -> int:
        return self.extra_frame_right + self.sola_buffer_frame + self.sola_search_frame // 2

    def set_reference(self, path: str) -> None:
        prompt = self.m.reference_features(path, self.cfg.max_prompt_length)
        geo = self._geometry(prompt_mel=prompt[1].shape[-1])
        sess = self.m.acquire(geo)
        if self.sess is not None:
            self.m.release(self.geo)
        self.geo, self.sess, self.prompt = geo, sess, prompt
        self.cfg.reference = path

    def retime(self, block_time: float) -> None:
        """Switch to another block size, keeping the reference (used by auto-tuning)."""
        self.cfg.block_time = block_time
        geo = self._geometry(prompt_mel=self.geo.prompt_mel)
        if self.prompt is not None:
            sess = self.m.acquire(geo)
            self.m.release(self.geo)
            self.sess = sess
        self.geo = geo
        self._reset_buffers()
        self._prev_loud = False

    def close(self) -> None:
        """Hand the GPU sessions back to the shared model."""
        if self.sess is not None:
            self.sess = None
            self.m.release(self.geo)

    def _infer(self) -> np.ndarray:
        m, g = self.m, self.geo
        if self.sess is None:
            raise RuntimeError("this voice was closed")
        with GPU_LOCK:  # one block is one uninterrupted GPU job (device OrtValues included)
            wave = m.convert(self.sess, g, self.input_wav_res, self.prompt, self.cfg.diffusion_steps,
                             self.cfg.inference_cfg_rate, self.rng, self.timings)
        out_len, tail = g.return_length * m.sr // 50, g.skip_tail * m.sr // 50
        wave = F.resample(wave[-out_len - tail: -tail], m.sr, self.sr)
        need = g.return_length * self.zc
        return np.pad(wave, (0, max(0, need - len(wave))))[:need]

    def process_block(self, block: np.ndarray) -> np.ndarray:
        if self.prompt is None:
            raise RuntimeError("no reference voice set; call set_reference(path)")
        n, zc = self.block_frame, self.zc
        assert len(block) == n, (len(block), n)
        self.input_wav[:-n] = self.input_wav[n:]
        self.input_wav[-n:] = block
        self.input_wav_res[:-self.block_frame_16k] = self.input_wav_res[self.block_frame_16k:]
        self.input_wav_res[-320 * (n // zc + 1):] = F.resample(self.input_wav[-n - 2 * zc:], self.sr, 16000)[320:]
        loud = 20 * np.log10(float(np.sqrt(np.mean(np.square(block, dtype=np.float64)))) + 1e-9) \
            > self.cfg.silence_threshold_db
        t0 = time.perf_counter()
        ran = loud or self._prev_loud
        infer = self._infer() if ran else np.zeros(self.return_length * zc, np.float32)
        self._prev_loud = loud
        self.last_infer_ms = (time.perf_counter() - t0) * 1000
        if ran:  # GPU time per converted block, smoothed (shown in the app)
            self.avg_infer_ms += 0.2 * (self.last_infer_ms - self.avg_infer_ms) if self.avg_infer_ms else self.last_infer_ms
        sb, ss = self.sola_buffer_frame, self.sola_search_frame
        conv_in = infer[: sb + ss]
        num = np.correlate(conv_in, self.sola_buffer, "valid")
        den = np.sqrt(np.convolve(conv_in**2, np.ones(sb), "valid") + 1e-8)
        off = int(np.argmax(num / den))
        infer = infer[off:].copy()
        infer[:sb] = infer[:sb] * self.fade_in + self.sola_buffer * self.fade_out
        self.sola_buffer[:] = infer[n: n + sb]
        return infer[:n].astype(np.float64)
