"""Speed vs quality of express settings (steps, guidance, prompt length) on the sample clip."""
import sys, time
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from voxshift.ai import features as F
from voxshift.ai.express import ExpressModel, ExpressStreamer
from voxshift.ai.onnx_backend import load_audio
from voxshift.ai.express import open_session
from voxshift.ai.seedvc import StreamConfig
from voxshift.winsys import boost_realtime_priority
boost_realtime_priority()
SR = 48000
src = load_audio("docs/samples/original.wav", SR)
ref = "docs/samples/ai-target.wav"
m = ExpressModel.get("models/onnx/whisper-small-bigvgan")
camp = open_session(m.dir / "campplus.onnx", ["CPUExecutionProvider"])
def style(w):
    w16 = F.resample(w.astype(np.float32), SR, 16000); fb = F.kaldi_fbank(w16, m.kaldi_banks)
    e = camp.run(None, {"fbank": (fb - fb.mean(0, keepdims=True))[None].astype(np.float32)})[0][0]; return e / np.linalg.norm(e)
tgt = style(load_audio(ref, SR))
def logmel(y): return F.mel_spectrogram(y.astype(np.float32)[::2], m.mel_basis, 1024, 256, 1024)[0]
results = {}
configs = [(6, 0.7, 3.0), (4, 0.7, 3.0), (6, 0.0, 3.0), (6, 0.7, 2.0), (4, 0.7, 2.0), (3, 0.7, 2.0), (10, 0.7, 3.0)]
for steps, cfgr, plen in configs:
    s = ExpressStreamer(m, SR, StreamConfig(reference=ref, block_time=0.15, diffusion_steps=steps, inference_cfg_rate=cfgr, max_prompt_length=plen))
    s.rng = np.random.default_rng(1)
    n = s.block_frame; out, ts = [], []
    for i in range(0, len(src) - n, n):
        out.append(s.process_block(src[i:i + n])); ts.append(s.last_infer_ms)
    s.close()
    results[(steps, cfgr, plen)] = (np.concatenate(out), np.median(ts[3:]))
base = results[(6, 0.7, 3.0)][0]
print("steps cfg prompt | infer ms | speaker sim | log-mel L1 vs default")
for k, (y, t) in results.items():
    n = min(len(y), len(base))
    print(f"{k[0]:5d} {k[1]:3.1f} {k[2]:4.1f}s | {t:7.1f} | {style(y) @ tgt:.3f} | {np.mean(np.abs(logmel(y[:n]) - logmel(base[:n]))):.3f}")
print("source speaker sim", round(float(style(src) @ tgt), 3))
