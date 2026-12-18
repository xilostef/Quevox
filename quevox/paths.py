"""Where Quévox keeps things, in a source checkout and in the frozen app.

Program files (read-only, replaced on update) are kept apart from per-user
data in %APPDATA% (settings, your own voices, logs).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "Quevox"
LEGACY_NAME = "VoxShift"   # the app Quévox is based on: its data is picked up on first run
FROZEN = bool(getattr(sys, "frozen", False))
VBCABLE_PAGE = "https://vb-audio.com/Cable/"


def package_family_name() -> str | None:
    """The MSIX package family name when running as a packaged (Microsoft Store) app, else None.

    A packaged app cannot install drivers or ask for administrator rights, its registry
    writes are private to it, and files it creates under %APPDATA% / %LOCALAPPDATA% are
    stored inside the package's own folder."""
    if sys.platform != "win32":
        return None
    import ctypes
    try:
        k32 = ctypes.WinDLL("kernel32")
        length = ctypes.c_uint32(0)
        if k32.GetCurrentPackageFamilyName(ctypes.byref(length), None) != 122:  # ERROR_INSUFFICIENT_BUFFER
            return None  # 15700 APPMODEL_ERROR_NO_PACKAGE: an ordinary desktop process
        buf = ctypes.create_unicode_buffer(length.value)
        if k32.GetCurrentPackageFamilyName(ctypes.byref(length), buf) != 0:
            return None
        return buf.value or None
    except (AttributeError, OSError):  # Windows before 8
        return None


PACKAGED = package_family_name() is not None


def shown(path) -> Path:
    """Where the user finds ``path`` in Explorer.

    Windows stores what a packaged app newly creates under AppData in
    %LOCALAPPDATA%\\Packages\\<family>\\LocalCache, while the app keeps seeing the usual path.
    Files that were already at the usual path (from an installer copy of Quévox) stay there."""
    path, family = Path(path), package_family_name()
    local = os.environ.get("LOCALAPPDATA")
    if not family or not local:
        return path
    cache = Path(local) / "Packages" / family / "LocalCache"
    for env, sub in (("APPDATA", "Roaming"), ("LOCALAPPDATA", "Local")):
        base = os.environ.get(env)
        if base:
            try:
                private = cache / sub / path.relative_to(base)
            except ValueError:
                continue
            return private if private.exists() else path
    return path


def install_dir() -> Path:
    """Folder holding the executable (frozen) or the repository root (source)."""
    if FROZEN:
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def models_dir() -> Path:
    return install_dir() / "models"


def data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    d = Path(base) / APP_NAME
    if not d.exists():
        _migrate_legacy(Path(base) / LEGACY_NAME, d)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _migrate_legacy(old: Path, new: Path) -> None:
    """First run of Quévox: copy settings, your own voices and their recordings from a
    VoxShift install (the original is left untouched), pointing the voices at the copies."""
    if not (old / "settings.json").is_file() and not (old / "voices").is_dir():
        return
    import json
    import shutil
    try:
        new.mkdir(parents=True, exist_ok=True)
        for name in ("settings.json", "voices", "references"):
            src = old / name
            if src.is_dir():
                shutil.copytree(src, new / name, dirs_exist_ok=True)
            elif src.is_file():
                shutil.copy2(src, new / name)
        for voice in (new / "voices").glob("*.json"):
            spec = json.loads(voice.read_text(encoding="utf-8"))
            ref = spec.get("reference")
            if ref and Path(ref).parent == old / "references":
                spec["reference"] = str(new / "references" / Path(ref).name)
                voice.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    except (OSError, ValueError):
        pass  # a fresh start is better than no start


def legacy_models_dir() -> Path:
    """The AI voice pack a VoxShift install downloaded (reused rather than fetched again)."""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    return Path(base) / LEGACY_NAME / "models"


def user_models_dir() -> Path:
    """Downloaded AI voice packs (%LOCALAPPDATA%/Quevox/models); survives app updates."""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    d = Path(base) / APP_NAME / "models"
    d.mkdir(parents=True, exist_ok=True)
    return d


def user_voices_dir() -> Path:
    d = data_dir() / "voices"
    d.mkdir(parents=True, exist_ok=True)
    return d


def references_dir() -> Path:
    """Reference recordings behind the user's own AI voices."""
    d = data_dir() / "references"
    d.mkdir(parents=True, exist_ok=True)
    return d


def log_dir() -> Path:
    d = data_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d
