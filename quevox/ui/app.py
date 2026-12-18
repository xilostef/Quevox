"""The Quévox window: a WebView2 page (``ui/web``) driven by :class:`Controller`.

pywebview hosts the page in Windows' built-in Edge WebView2 runtime; every public method
of :class:`Api` is callable from the page as ``pywebview.api.<name>(...)``.
"""
from __future__ import annotations

import logging
import logging.handlers
import sys
from pathlib import Path

from .. import __version__, winsys
from ..paths import FROZEN, log_dir, shown
from .controller import Controller

HERE = Path(__file__).resolve().parent
ASSETS = HERE.parent / "assets"
WEB = HERE / "web"
BG = "#0B0D13"
log = logging.getLogger("quevox")


class Window:
    """What the controller needs from the window (kept tiny so tests can fake it)."""

    def __init__(self, webview_window):
        self.w = webview_window

    def show(self):
        self.w.show()
        self.w.restore()

    def hide(self):
        self.w.hide()

    def destroy(self):
        self.w.destroy()

    def hwnd(self) -> int | None:
        try:
            return int(self.w.native.Handle.ToInt64())
        except Exception:  # noqa: BLE001
            return None

    def pick_file(self, kinds: str) -> str | None:
        import webview
        r = self.w.create_file_dialog(webview.FileDialog.OPEN, file_types=(kinds, "All files (*.*)"))
        return r[0] if r else None

    def pick_folder(self) -> str | None:
        import webview
        r = self.w.create_file_dialog(webview.FileDialog.FOLDER)
        return r[0] if r else None


class Api:
    """The page's bridge. Only public methods are exposed; state lives in the controller."""

    def __init__(self, controller: Controller):
        self._c = controller

    # -- data
    def init(self):
        c = self._c
        return {"voices": c.voices(), "settings": c.settings(), "current": c.current_key,
                "detail": c.voice_detail(c.current_key) if c.current_key else None,
                "sounds": c.sounds(), "ai_pack": c.ai_pack_installed(), "version": __version__,
                "first_run_cable": c.first_run()}

    def poll(self):
        return self._c.snapshot()

    def voices(self):
        return self._c.voices()

    def settings(self):
        return self._c.settings()

    def devices(self):
        return self._c.devices()

    def detail(self, key):
        return self._c.voice_detail(key)

    # -- voice
    def select_voice(self, key):
        self._c.select_voice(key)
        return self._c.voice_detail(key)

    def set_toggle(self, name, value):
        self._c.set_toggle(name, value)

    def set_tone(self, pitch, formant, save=False):
        self._c.set_tone(pitch, formant, save)

    def set_steps(self, steps):
        self._c.set_steps(steps)

    def set_latency(self, level):
        self._c.set_latency(level)

    def set_profile(self, profile):
        self._c.set_profile(profile)

    def set_gain(self, key, value):
        self._c.set_gain(key, value)

    def delete_voice(self, key):
        self._c.delete_voice(key)
        return self._c.voices()

    def pick_reference(self):
        return self._c.ui.pick_file("Audio (*.wav;*.flac;*.ogg;*.mp3)") if self._c.ui else None

    def record(self):
        self._c.record()

    def create_voice(self, name, reference):
        try:
            key = self._c.create_voice(name, reference)
            return {"ok": True, "key": key, "voices": self._c.voices(), "detail": self._c.voice_detail(key)}
        except Exception as e:  # shown in the dialog
            return {"ok": False, "error": str(e)}

    def download_ai_pack(self):
        self._c.download_ai_pack()

    def cancel_download(self):
        self._c.cancel_download()

    # -- soundboard
    def pick_sound_dir(self):
        d = self._c.ui.pick_folder() if self._c.ui else None
        if d:
            self._c.set_sound_dir(d)
        return self._c.sounds()

    def play(self, path):
        self._c.play(path)

    def stop_sounds(self):
        self._c.stop_sounds()

    # -- settings / system
    def save_settings(self, data):
        self._c.save_settings(data)
        return self._c.settings()

    def banner_action(self, action):
        fn = {"install_cable": self._c.install_cable, "use_virtual_output": self._c.use_virtual_output,
              "open_sound_settings": self._c.open_sound_settings}.get(action)
        return fn() if fn else None

    def install_cable(self):
        return self._c.install_cable()

    def test_cable(self):
        return self._c.test_cable()

    def copy_diagnostics(self):
        return self._c.copy_diagnostics()

    def open_logs(self):
        import os
        os.startfile(shown(log_dir()))

    def open_url(self, url):
        import webbrowser
        if str(url).startswith("https://"):
            webbrowser.open(url)

    def hide(self):
        self._c.hide()

    def quit(self):
        self._c.quit()


_crash_file = None


def _setup_logging():
    path = log_dir() / "quevox.log"
    handler = logging.handlers.RotatingFileHandler(path, maxBytes=2_000_000, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    if sys.stdout is None or FROZEN:  # pythonw / windowed build: no console to print to
        sys.stdout = sys.stderr = open(path.with_name("stdout.log"), "a", encoding="utf-8", buffering=1)
    # a native crash (GPU driver, ONNX Runtime) kills the process without a Python traceback:
    # faulthandler still writes every thread's stack to crash.log
    import faulthandler
    global _crash_file
    _crash_file = open(path.with_name("crash.log"), "a", encoding="utf-8", buffering=1)
    faulthandler.enable(_crash_file, all_threads=True)
    sys.excepthook = lambda t, e, tb: log.critical("uncaught exception", exc_info=(t, e, tb))
    import threading
    threading.excepthook = lambda a: log.critical("uncaught exception in thread %s", a.thread and a.thread.name,
                                                  exc_info=(a.exc_type, a.exc_value, a.exc_traceback))
    log.info("Quévox %s starting (Python %s)", __version__, sys.version.split()[0])


def main(argv: list[str] | None = None):
    import webview
    argv = sys.argv[1:] if argv is None else argv
    _setup_logging()
    guard = winsys.SingleInstance()
    if guard.already_running:
        if not winsys.NamedEvent.signal(winsys.NamedEvent.SHOW):
            winsys.message_box("Quévox is already running: look for its icon in the system tray.", "Quévox")
        return
    winsys.set_app_id()
    controller = Controller()
    minimized = "--minimized" in argv or controller.s.start_minimized
    w = webview.create_window(
        "Quévox", url=str(WEB / "index.html"), js_api=Api(controller), width=1240, height=800,
        min_size=(1040, 680), background_color=BG, hidden=minimized, text_select=False)
    controller.ui = Window(w)
    w.events.closing += controller.on_close

    def started():
        winsys.style_window(controller.ui.hwnd() or 0)
        controller.start()
    w.events.loaded += lambda: None
    webview.start(started, gui="edgechromium", icon=str(ASSETS / "quevox.ico"),
                  private_mode=True, debug="--devtools" in argv)
    controller.quit()


if __name__ == "__main__":
    main()
