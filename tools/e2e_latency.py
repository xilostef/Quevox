"""End-to-end delay of an AI voice, simulated in real time (no sound card needed).

Feeds 512-sample host blocks at real-time pace into a threaded SeedVCProcessor - exactly
what the audio callback does - with bursts of speech separated by silence, and measures
how long after each burst starts in the input the converted voice starts in the output.

    python tools/e2e_latency.py classic 0.5 6
    python tools/e2e_latency.py express fast 6
"""
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from voxshift.ai.onnx_backend import load_audio  # noqa: E402
from voxshift.ai.seedvc import SeedVCProcessor  # noqa: E402
from voxshift.presets import LATENCY, smoothing_overrides  # noqa: E402

SR, HOST = 48000, 512
engine, mode, steps = sys.argv[1], sys.argv[2], int(sys.argv[3])
spec = {"engine": "seedvc", "backend": "onnx", "onnx_dir": "models/onnx/whisper-small-bigvgan",
        "reference": str(ROOT / "docs/samples/ai-target.wav"), "diffusion_steps": steps,
        "inference_cfg_rate": 0.7, "crossfade_time": 0.04, "extra_time_ce": 2.5, "extra_time": 0.5,
        "extra_time_right": 0.02, "max_prompt_length": 3.0, "silence_threshold_db": -55, "block_time": 0.5}
if engine == "classic":
    spec["express"] = False
    # mode = upstream smoothing level, applied to the template's 0.5 s block
    spec.update(smoothing_overrides(spec, mode))
else:
    from voxshift.winsys import boost_realtime_priority
    boost_realtime_priority()
    spec["block_time"], spec["extra_time_right"] = LATENCY[mode]

proc = SeedVCProcessor(spec, SR, mode="threaded")
proc.warmup()

speech = load_audio(str(ROOT / "docs/samples/original.wav"), SR)
bursts = [speech[int(a * SR): int((a + 1.2) * SR)] for a in (0.2, 1.8, 3.5)]
sig, onsets = [np.zeros(SR)], []
pos = SR
for b in bursts * 2:
    onsets.append(pos)
    sig += [b, np.zeros(int(1.8 * SR))]
    pos += len(b) + int(1.8 * SR)
x = np.concatenate(sig)

out = []
t0 = time.perf_counter()
for i in range(0, len(x) - HOST, HOST):
    due = t0 + i / SR
    wait = due - time.perf_counter()
    if wait > 0:
        time.sleep(wait)
    out.append(proc.process(x[i:i + HOST]))
y = np.concatenate(out)


def onset(sig, start, stop):
    env = np.sqrt(np.convolve(sig[start:stop] ** 2, np.ones(240) / 240, "same"))
    thr = 0.1 * env.max()
    idx = np.argmax(env > thr)
    return start + idx if env.max() > 1e-4 else None


delays = []
for k, on in enumerate(onsets):
    nxt = onsets[k + 1] if k + 1 < len(onsets) else len(y)
    a = onset(x, on - 2400, on + 9600)
    b = onset(y, on - 2400, min(len(y), nxt))
    if a is not None and b is not None:
        delays.append((b - a) / SR * 1000)
proc.close()
print(f"{engine:7s} {mode:9s} steps {steps:2d} block {proc.block_time * 1000:4.0f} ms: "
      f"measured delay {np.median(delays):5.0f} ms (min {min(delays):.0f}, max {max(delays):.0f})  "
      f"reported {1000 * proc.latency / SR:5.0f} ms  underruns {proc.underruns}  trimmed {proc.trimmed_ms:.0f} ms"
      + (f"  [{proc.tuned_note}]" if proc.tuned_note else ""))
