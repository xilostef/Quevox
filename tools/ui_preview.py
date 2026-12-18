"""Serve the Quévox page in a browser with a fake backend: no audio devices are opened.

    python tools/ui_preview.py [--port 8765]

Real voice list and settings, simulated meters and latency. Handy for working on
``quevox/ui/web`` and for README screenshots.
"""
from __future__ import annotations

import argparse
import http.server
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
WEB = ROOT / "quevox" / "ui" / "web"

MOCK = r"""
<script>
(() => {
  const D = __DATA__;
  let t = 0, snap = { running: true, voice_enabled: true, hear_myself: false, mic_muted: false, current: D.current,
    status: 'In Discord, OBS and games pick the microphone “CABLE Output (VB-Audio Virtual Cable)”', banner: null,
    loading: null, download: null, recording: null, engine: 'Express · DirectML', gpu_pct: 17, block_ms: 200, latency_ms: 478,
    tuned_note: '', output: { device: 'CABLE Input', app_mic: 'CABLE Output (VB-Audio Virtual Cable)' }, toasts: [] };
  const speak = () => { t += 0.08; const env = Math.max(0, Math.sin(t * 1.3)) * (0.6 + 0.4 * Math.sin(t * 7.1));
    return -60 + 52 * env + 4 * Math.random(); };
  const ok = v => Promise.resolve(v);
  window.pywebview = { api: {
    init: () => ok(D), poll: () => { const i = speak(); snap.input_db = i; snap.output_db = i - 3 - 2 * Math.random();
      const s = { ...snap }; snap.toasts = []; return ok(s); },
    voices: () => ok(D.voices), settings: () => ok(D.settings), devices: () => ok(D.devices),
    detail: k => ok({ key: k, pitch: 0, formant: 0 }),
    select_voice: k => { snap.current = k; return ok({ key: k, pitch: 0, formant: 0 }); },
    set_toggle: (n, v) => { snap[n] = v; return ok(); },
    set_tone: () => ok(), set_steps: () => ok(), set_profile: () => ok(), set_latency: () => ok(), set_gain: () => ok(),
    delete_voice: () => ok(D.voices), pick_reference: () => ok('C:\\voices\\announcer.wav'), record: () => ok(),
    create_voice: () => ok({ ok: false, error: 'preview only' }), download_ai_pack: () => ok(), cancel_download: () => ok(),
    pick_sound_dir: () => ok(D.sounds), play: () => ok(), stop_sounds: () => ok(),
    save_settings: s => ok(D.settings), banner_action: () => ok(), install_cable: () => ok('installing'),
    test_cable: () => ok('CABLE: working (61 dB tone-to-noise)'), copy_diagnostics: () => ok(''),
    open_logs: () => ok(), open_url: () => ok(), hide: () => ok(), quit: () => ok(),
  }};
})();
</script>
"""


def data() -> dict:
    from quevox.ui.controller import Controller
    c = Controller.__new__(Controller)  # no engine, tray or hotkeys
    from quevox.presets import list_presets
    from quevox.settings import Settings
    c.s, c.presets, c.hotkey_errors = Settings.load(), list_presets(), {}
    from quevox.audio.engine import default_hostapi
    c.hostapi = default_hostapi()
    voices = [v for v in c.voices() if not v["user"]]  # screenshots show sample voices, not the user's own
    for name in ("Announcer", "Narrator", "Streamer"):
        voices.insert(0, {"key": "my-" + name.lower(), "name": name, "description": f"Your AI voice from {name.lower()}.wav.",
                          "category": "My voices", "icon": "sparkle", "ai": True, "user": True,
                          "needs_download": False, "express": True})
    c.current_key = "my-announcer"
    sounds = [{"name": n, "path": f"C:\\sounds\\{n}.wav"} for n in
              ("Airhorn", "Applause", "Bruh", "Drum roll", "Laugh track", "Rimshot", "Sad trombone", "Vine boom",
               "Wow", "Crickets", "Ding", "Gong")]
    s = c.settings()
    s["soundboard_dir"] = "C:\\sounds"
    s.update(ai_profile="game", ai_latency="fast", diffusion_steps=6)  # the defaults, not this PC's settings
    return {"voices": voices, "settings": s, "current": c.current_key, "detail": {"key": c.current_key, "pitch": 0, "formant": 0},
            "sounds": sounds, "ai_pack": True, "version": s["version"], "first_run_cable": False,
            "devices": c.devices()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    port = ap.parse_args().port
    page = (WEB / "index.html").read_text(encoding="utf-8").replace(
        '<script src="icons.js">', MOCK.replace("__DATA__", json.dumps(data())) + '<script src="icons.js">')

    class H(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(WEB), **k)

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                body = page.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                super().do_GET()

        def log_message(self, *a):
            pass

    print(f"Quévox UI preview: http://127.0.0.1:{port}/")
    http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()


if __name__ == "__main__":
    main()
