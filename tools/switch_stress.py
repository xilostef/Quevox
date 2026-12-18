"""Voice-switch stress test (needs the AI voice pack and your own AI voices): mimics the app —
a feeder thread plays the audio callback, the next voice is built and warmed up, the old one closed.
Regression test for the DirectML access violation when sessions were built while another ran.

    python tools/switch_stress.py [switches]
"""
import faulthandler, json, os, sys, threading, time, glob
faulthandler.enable()
sys.path.insert(0, ".")
import numpy as np
from quevox.presets import build_processor, list_presets, load_spec, latency_overrides
SR = 48000
refs = sorted(glob.glob(os.path.expandvars(r"%APPDATA%\VoxShift\voices\*.json")))
specs = []
for p in refs:
    s = json.load(open(p, encoding="utf-8")); s["_path"] = p; specs.append(s)
print("voices", [s["name"] for s in specs], flush=True)
current = {"p": None}
stop = threading.Event()
def feeder():
    rng = np.random.default_rng(1)
    while not stop.is_set():
        p = current["p"]
        if p is not None:
            p.process(rng.standard_normal(512) * 0.05)
        time.sleep(512 / SR)
threading.Thread(target=feeder, daemon=True).start()
plan = []
for i in range(int(sys.argv[1]) if len(sys.argv) > 1 else 12):
    s = specs[i % len(specs)]
    steps = (6, 12, 6, 8)[i % 4]
    lat = ("fast", "ultra", "balanced", "fast")[i % 4]
    plan.append((s, steps, lat))
    if i % 5 == 4:
        plan.append(("clean", 0, ""))
for k, (spec, steps, lat) in enumerate(plan):
    t = time.perf_counter()
    if spec == "clean":
        new = build_processor(load_spec("clean"), SR)
    else:
        new = build_processor(spec, SR, diffusion_steps=steps, ai_mode="threaded", **latency_overrides(spec, lat))
        new.warmup()
    old, current["p"] = current["p"], new
    if old is not None and hasattr(old, "close"):
        old.close()
    name = spec if isinstance(spec, str) else spec["name"]
    print(f"{k:2d} -> {name} steps={steps} {lat}: {time.perf_counter() - t:.1f}s err={getattr(new, 'error', None)}", flush=True)
    time.sleep(1.0)
stop.set()
print("NO CRASH", flush=True)
