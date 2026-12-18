"""Render README screenshots of the Quévox window (fake backend, no audio): docs/screenshot-*.png.

    python tools/ui_screenshots.py      # needs tools/ui_preview.py's server: it starts one itself
"""
from __future__ import annotations

import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs"
PORT = 8766
SHOTS = {"voices": "", "soundboard": "#soundboard", "settings": "#settings", "new-voice": "#new"}


def capture(window, path: Path) -> None:
    """WebView2 CapturePreview -> PNG (renders the page itself, whatever is on screen)."""
    import clr  # noqa: F401  (pythonnet, used by pywebview's WinForms backend)
    from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat
    from System.IO import File, FileMode
    done = threading.Event()

    def run():
        stream = File.Open(str(path), FileMode.Create)
        task = window.native.webview.CoreWebView2.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png, stream)

        def finish(_t):
            stream.Close()
            done.set()
        from System import Action
        from System.Threading.Tasks import Task
        task.ContinueWith(Action[Task](finish))
    from System import Action
    window.native.Invoke(Action(run))
    if not done.wait(10):
        raise TimeoutError(path)


def main():
    import webview
    server = subprocess.Popen([sys.executable, str(ROOT / "tools" / "ui_preview.py"), "--port", str(PORT)])
    time.sleep(3)
    # off-screen and unfocused: rendering screenshots never pops a window over a game
    w = webview.create_window("Quévox", f"http://127.0.0.1:{PORT}/", width=1280, height=800, resizable=False,
                              background_color="#0c0c0d", x=-4000, y=-4000, focus=False)

    def run():
        try:
            for name, frag in SHOTS.items():
                w.load_url(f"http://127.0.0.1:{PORT}/{frag if frag != '#new' else ''}")
                time.sleep(3)
                if frag == "#new":
                    w.evaluate_js("document.querySelector('#new-voice').click();"
                                  "document.querySelector('#nv-name').value='Announcer';")
                    time.sleep(1)
                capture(w, OUT / f"screenshot-{name}.png")
                print("wrote", OUT / f"screenshot-{name}.png", flush=True)
        finally:
            w.destroy()
            server.terminate()
    webview.start(run, gui="edgechromium", private_mode=True)


if __name__ == "__main__":
    main()
