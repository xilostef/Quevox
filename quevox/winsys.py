"""Windows integration: single instance, global hotkeys, start with Windows.

Pure ctypes / winreg, no extra dependencies. Every function degrades to a
no-op on other platforms.
"""
from __future__ import annotations

import ctypes
import sys
import threading
from ctypes import wintypes

IS_WIN = sys.platform == "win32"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

_MODS = {"alt": 0x0001, "ctrl": 0x0002, "control": 0x0002, "shift": 0x0004, "win": 0x0008}
_NAMED_VK = {**{f"f{i}": 0x6F + i for i in range(1, 25)}, "space": 0x20, "tab": 0x09, "enter": 0x0D,
             "esc": 0x1B, "home": 0x24, "end": 0x23, "insert": 0x2D, "delete": 0x2E, "pause": 0x13,
             **{f"num{i}": 0x60 + i for i in range(10)}}
MOD_NOREPEAT = 0x4000
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012


def parse_hotkey(spec: str) -> tuple[int, int]:
    """'ctrl+alt+v' -> (modifiers, virtual-key)."""
    mods, vk = 0, None
    for part in spec.lower().replace(" ", "").split("+"):
        if part in _MODS:
            mods |= _MODS[part]
        elif part in _NAMED_VK:
            vk = _NAMED_VK[part]
        elif len(part) == 1 and part.isalnum():
            vk = ord(part.upper())
        else:
            raise ValueError(f"unknown key {part!r} in hotkey {spec!r}")
    if vk is None:
        raise ValueError(f"hotkey {spec!r} has no key")
    return mods, vk


class SingleInstance:
    """Named mutex; `already_running` is True if another Quévox holds it."""

    def __init__(self, name: str = "Local\\Quevox.SingleInstance"):
        self.handle = None
        self.already_running = False
        if IS_WIN:
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            self.handle = k32.CreateMutexW(None, False, name)
            self.already_running = ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS


class NamedEvent:
    """Auto-reset Win32 event other processes can signal by name.

    The installer sets ``Local\\Quevox.Quit`` so a running copy exits
    before files are replaced; a second launch sets ``Local\\Quevox.Show``
    to bring the running window forward instead of starting twice."""

    QUIT, SHOW = "Local\\Quevox.Quit", "Local\\Quevox.Show"

    def __init__(self, name: str):
        self.handle = ctypes.WinDLL("kernel32").CreateEventW(None, False, False, name) if IS_WIN else None

    def is_set(self) -> bool:
        return bool(self.handle) and ctypes.WinDLL("kernel32").WaitForSingleObject(self.handle, 0) == 0

    @staticmethod
    def signal(name: str) -> bool:
        if not IS_WIN:
            return False
        k32 = ctypes.WinDLL("kernel32")
        h = k32.OpenEventW(0x0002, False, name)  # EVENT_MODIFY_STATE
        if not h:
            return False
        k32.SetEvent(h)
        k32.CloseHandle(h)
        return True


class GlobalHotkeys:
    """RegisterHotKey on a dedicated thread with its own message loop.

    Callbacks run on that thread; GUI code should marshal them back (e.g.
    ``root.after``). Keys another program already owns are reported in
    ``failed`` instead of raising.
    """

    def __init__(self, bindings: dict[str, tuple[str, callable]]):
        self.bindings = bindings  # id-name -> (spec, callback)
        self.failed: dict[str, str] = {}
        self._thread_id = None
        self._ready = threading.Event()
        if IS_WIN and bindings:
            threading.Thread(target=self._loop, name="hotkeys", daemon=True).start()
            self._ready.wait(2)

    def _loop(self):
        user32, k32 = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32")
        self._thread_id = k32.GetCurrentThreadId()
        actions = {}
        for i, (name, (spec, cb)) in enumerate(self.bindings.items(), start=1):
            try:
                mods, vk = parse_hotkey(spec)
            except ValueError as e:
                self.failed[name] = str(e)
                continue
            if user32.RegisterHotKey(None, i, mods | MOD_NOREPEAT, vk):
                actions[i] = cb
            else:
                self.failed[name] = f"{spec} is already used by another program"
        self._ready.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam in actions:
                try:
                    actions[msg.wParam]()
                except Exception:  # a failing action must not kill the hotkey thread
                    import logging
                    logging.getLogger(__name__).exception("hotkey action failed")
        for i in actions:
            user32.UnregisterHotKey(None, i)

    def stop(self):
        if IS_WIN and self._thread_id:
            ctypes.WinDLL("user32").PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)


def autostart_command() -> str:
    from .paths import FROZEN, install_dir
    if FROZEN:
        return f'"{install_dir() / "Quevox.exe"}" --minimized'
    return f'"{sys.executable.replace("python.exe", "pythonw.exe")}" -m quevox gui --minimized'


def get_autostart(name: str = "Quevox") -> bool:
    from .paths import PACKAGED
    if not IS_WIN or PACKAGED:  # a packaged app starts through its manifest's startup task instead
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, name)
            return True
    except OSError:
        return False


def set_autostart(enabled: bool, name: str = "Quevox") -> None:
    from .paths import PACKAGED
    if not IS_WIN or PACKAGED:  # its Run key would be private to the package: Windows never reads it
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if enabled:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                winreg.DeleteValue(k, name)
            except FileNotFoundError:
                pass


def set_app_id(app_id: str = "Quevox.App") -> None:
    """Own taskbar identity/icon instead of python.exe's."""
    from .paths import PACKAGED
    if IS_WIN and not PACKAGED:  # a packaged app already has its identity from the package
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)


class _SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
                ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]


def run_elevated(path: str, params: str = "", hwnd: int | None = None) -> int:
    """Run ``path`` as administrator and wait; returns its exit code.

    Requesting elevation from our own (foreground) process, parented to our
    window, makes Windows show the UAC prompt on top. A hidden helper process
    only gets a flashing taskbar button, and the prompt times out unseen.
    Raises PermissionError when the user declines.
    """
    if not IS_WIN:
        raise OSError("elevation is Windows-only")
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    info = _SHELLEXECUTEINFOW(cbSize=ctypes.sizeof(_SHELLEXECUTEINFOW), fMask=0x00000040,  # NOCLOSEPROCESS
                              hwnd=hwnd, lpVerb="runas", lpFile=str(path), lpParameters=params or None,
                              lpDirectory=str(__import__("pathlib").Path(path).parent), nShow=1)
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        err = ctypes.get_last_error()
        if err == 1223:  # ERROR_CANCELLED
            raise PermissionError("administrator permission was declined")
        raise ctypes.WinError(err)
    try:
        k32.WaitForSingleObject(info.hProcess, 0xFFFFFFFF)
        code = wintypes.DWORD()
        k32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
        return code.value
    finally:
        k32.CloseHandle(info.hProcess)


def enable_dpi_awareness() -> None:
    """Crisp rendering on scaled displays (call before creating the Tk root)."""
    if IS_WIN:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()


def message_box(text: str, title: str = "Quévox") -> None:
    if IS_WIN:
        ctypes.windll.user32.MessageBoxW(None, text, title, 0x40)


# ------------------------------------------------------------------ real-time priority
def boost_realtime_priority(gpu_level: int = 5) -> dict:
    """Give this process scheduling priority over games for audio + AI inference.

    * GPU: ``D3DKMTSetProcessSchedulingPriorityClass``, so the Windows GPU scheduler runs
      the voice's DirectML work ahead of a game's frames (the same call OBS makes).
      ``gpu_level`` 5 = REALTIME (default; falls back to HIGH where Windows refuses it),
      4 = HIGH, 0 = leave it. Measured with Rainbow Six Siege holding the GPU at ~60 %:
      a 6-step block took 145-230 ms at normal or HIGH priority and 57 ms at REALTIME
      (the same as on an idle GPU). The voice uses the GPU in short bursts, so the game
      loses only that time.
    * CPU: HIGH_PRIORITY_CLASS for the process, and the calling thread is registered with
      MMCSS ("Pro Audio") so Windows treats it like a DAW's audio thread.

    Returns what was applied; every step is best effort and silently skipped off Windows."""
    done = {}
    if sys.platform != "win32":
        return done
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        proc = k32.GetCurrentProcess()
        # HIGH only when the voice is meant to beat the game; otherwise ABOVE_NORMAL, which keeps
        # audio glitch-free without taking CPU time from the game's render threads
        cls, name = (0x00000080, "high") if gpu_level > 0 else (0x00008000, "above normal")
        if k32.SetPriorityClass(proc, cls):
            done["cpu"] = name
        gdi = ctypes.WinDLL("gdi32")
        fn = gdi.D3DKMTSetProcessSchedulingPriorityClass
        fn.argtypes = [wintypes.HANDLE, ctypes.c_int]
        fn.restype = ctypes.c_long
        levels = ((gpu_level, "realtime" if gpu_level >= 5 else "high"), (4, "high")) if gpu_level > 0 else ()
        for level, name in levels:
            if fn(proc, level) == 0:  # STATUS_SUCCESS
                done["gpu"] = name
                break
    except Exception:  # noqa: BLE001
        pass
    return done


def mmcss_thread(task: str = "Pro Audio"):
    """Register the calling thread with MMCSS; returns a handle for :func:`mmcss_release`."""
    if sys.platform != "win32":
        return None
    try:
        av = ctypes.WinDLL("avrt")
        av.AvSetMmThreadCharacteristicsW.restype = wintypes.HANDLE
        idx = wintypes.DWORD(0)
        h = av.AvSetMmThreadCharacteristicsW(task, ctypes.byref(idx))
        if h:
            av.AvSetMmThreadPriority(h, 1)  # AVRT_PRIORITY_HIGH
        return h or None
    except Exception:  # noqa: BLE001
        return None


def mmcss_release(handle) -> None:
    if handle and sys.platform == "win32":
        try:
            ctypes.WinDLL("avrt").AvRevertMmThreadCharacteristics(handle)
        except Exception:  # noqa: BLE001
            pass


# ------------------------------------------------------------------ clipboard / window chrome
def set_clipboard(text: str) -> bool:
    """Put ``text`` on the Windows clipboard (CF_UNICODETEXT)."""
    if sys.platform != "win32":
        return False
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GlobalAlloc.restype = wintypes.HGLOBAL
    k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    data = text.encode("utf-16-le") + b"\0\0"
    for _ in range(10):  # another app may hold the clipboard for a moment
        if u32.OpenClipboard(None):
            break
        import time
        time.sleep(0.02)
    else:
        return False
    try:
        u32.EmptyClipboard()
        h = k32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
        p = k32.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        k32.GlobalUnlock(h)
        return bool(u32.SetClipboardData(13, h))  # CF_UNICODETEXT; the clipboard owns h now
    finally:
        u32.CloseClipboard()


def style_window(hwnd: int, caption_rgb: tuple[int, int, int] = (11, 13, 19)) -> None:
    """Dark title bar (Windows 10 20H1+) and, on Windows 11, a caption colour matching the app."""
    if sys.platform != "win32" or not hwnd:
        return
    try:
        dwm = ctypes.WinDLL("dwmapi")
        on = ctypes.c_int(1)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (and its pre-20H1 id)
            if dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), attr, ctypes.byref(on), 4) == 0:
                break
        r, g, b = caption_rgb
        color = ctypes.c_int(r | g << 8 | b << 16)
        dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), 35, ctypes.byref(color), 4)  # DWMWA_CAPTION_COLOR
    except Exception:  # noqa: BLE001 - cosmetic
        pass
