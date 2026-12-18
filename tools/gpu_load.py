"""How much GPU each AI voice setting takes (what a game loses while you talk), and its quality.

    python tools/gpu_load.py

GPU share = inference time per block / block duration, measured on the sample clip at normal
priority. Speaker similarity: CAMPPlus cosine to the target (higher is closer to the voice).
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from quevox.ai import features as F  # noqa: E402
from quevox.ai.express import ExpressModel, ExpressStreamer, open_session  # noqa: E402
from quevox.ai.onnx_backend import load_audio  # noqa: E402
from quevox.ai.seedvc import StreamConfig  # noqa: E402

SR = 48000
src = load_audio("docs/samples/original.wav", SR)
ref = "docs/samples/ai-target.wav"
m = ExpressModel.get("models/onnx/whisper-small-bigvgan")
camp = open_session(m.dir / "campplus.onnx", ["CPUExecutionProvider"])


def style(w):
    w16 = F.resample(w.astype(np.float32), SR, 16000)
    fb = F.kaldi_fbank(w16, m.kaldi_banks)
    e = camp.run(None, {"fbank": (fb - fb.mean(0, keepdims=True))[None].astype(np.float32)})[0][0]
    return e / np.linalg.norm(e)


tgt = style(load_audio(ref, SR))
# name: (block, steps, cfg, prompt s, content-encoder context s, windowed whisper[, DiT context s, vocoder context s])
CONFIGS = {
    "default fast":      (0.15, 6, 0.7, 3.0, 2.5, False),
    "+ windowed whisper": (0.15, 6, 0.7, 3.0, 2.5, True),
    "+ ce 1.5 s":        (0.15, 6, 0.7, 3.0, 1.5, True),
    "+ no cfg":          (0.15, 6, 0.0, 3.0, 1.5, True),
    "+ 4 steps":         (0.15, 4, 0.0, 3.0, 1.5, True),
    "+ prompt 2 s":      (0.15, 4, 0.0, 2.0, 1.5, True),
    "game 0.20":         (0.20, 4, 0.0, 2.0, 1.5, True),
    "game 0.25":         (0.25, 4, 0.0, 2.0, 1.5, True),
    "balanced 0.20 cfg": (0.20, 6, 0.7, 3.0, 1.5, True),
    "game voc 0.12":     (0.20, 6, 0.0, 2.0, 1.5, True, 0.5, 0.12),
    "game dit ctx 0.3":  (0.20, 6, 0.0, 2.0, 1.5, True, 0.3, 0.12),
    "game 4 steps":      (0.20, 4, 0.0, 2.0, 1.5, True, 0.3, 0.12),
}
only = set(sys.argv[1:])
print(f"{'setting':20s} | block | infer ms (whisper/lr/dit/voc) | GPU share | speaker sim")
for name, (block, steps, cfgr, plen, ce, win, *more) in CONFIGS.items():
    if only and name not in only:
        continue
    dit_ctx, voc_ctx = (more + [0.5, 0.25][len(more):])[:2]
    cfg = StreamConfig(reference=ref, block_time=block, diffusion_steps=steps, inference_cfg_rate=cfgr,
                       max_prompt_length=plen, extra_time_ce=ce, extra_time=min(dit_ctx, ce))
    s = ExpressStreamer(m, SR, cfg, content_window=win, voc_context_s=voc_ctx)
    s.rng = np.random.default_rng(1)
    n = s.block_frame
    out, ts, parts = [], [], []
    for i in range(0, len(src) - n, n):
        out.append(s.process_block(src[i:i + n]))
        if s.timings:
            ts.append(s.last_infer_ms)
            parts.append([s.timings.get(k, 0) for k in ("content", "length_regulator", "diffusion", "vocoder")])
    s.close()
    t = float(np.median(ts[3:]))
    p = np.median(np.array(parts[3:]), axis=0)
    sim = float(style(np.concatenate(out)) @ tgt)
    print(f"{name:20s} | {block * 1000:4.0f}  | {t:6.1f} ({'/'.join(f'{x:.0f}' for x in p):>13s}) | "
          f"{100 * t / 1000 / block:5.0f} %  | {sim:.3f}", flush=True)
