"""Desktop app logic (the controller behind the WebView2 page; audio, tray and hotkeys stubbed out)."""
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "quevox" / "ui" / "web"


@pytest.fixture
def ctl(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    from quevox.ui import controller as c

    class UI:
        destroyed = hidden = shown = 0

        def destroy(self):
            UI.destroyed += 1

        def hide(self):
            UI.hidden += 1

        def show(self):
            UI.shown += 1

        def hwnd(self):
            return None
    ctl = c.Controller(UI())
    monkeypatch.setattr(ctl, "restart_engine", lambda: None)
    monkeypatch.setattr(ctl, "register_hotkeys", lambda: None)
    return ctl


def test_quit_is_idempotent(ctl):
    ctl.quit()
    ctl.quit()  # a second request (tray, hotkey, installer) is a harmless no-op
    assert ctl._closing and ctl.ui.destroyed == 1


def test_close_button_hides_to_tray_when_asked(ctl):
    class Tray:
        notes = []

        def notify(self, *a):
            Tray.notes.append(a)

        def stop(self):
            pass
    ctl.tray, ctl.s.close_to_tray = Tray(), True
    assert ctl.on_close() is False and ctl.ui.hidden == 1 and len(Tray.notes) == 1
    ctl.on_close()
    assert len(Tray.notes) == 1  # only told once
    ctl.s.close_to_tray = False
    assert ctl.on_close() is True and ctl._closing


CABLE_IN, CABLE_OUT = "CABLE Input (VB-Audio Virtual Cable)", "CABLE Output (VB-Audio Virtual Cable)"
SPEAKERS = "Speakers (Realtek(R) Audio)"


@pytest.fixture
def routed(ctl, monkeypatch):
    """The controller with a fake running engine; returns a function that points its output at a device."""
    import sounddevice as sd

    from quevox.audio.cable import Cable
    from quevox.ui import controller as c

    class Engine:
        output_device = 0

    names = {}
    monkeypatch.setattr(sd, "query_devices", lambda i=None: {"name": names["out"]})
    monkeypatch.setattr(c, "find_cables", lambda api=None: [Cable("VB-CABLE", CABLE_IN, CABLE_OUT)])
    monkeypatch.setattr(c, "default_device_name", lambda kind, api=None: names["default"])
    ctl.engine = Engine()

    def route(out, default=SPEAKERS):
        names.update(out=out, default=default)
        ctl._routing_banner()
        return ctl.banner
    return route


def test_banner_when_the_voice_misses_the_virtual_microphone(routed, ctl):
    b = routed(SPEAKERS)
    assert SPEAKERS in b["text"] and b["label"] == "Use virtual microphone"
    from quevox.ui.app import Api
    Api(ctl).banner_action(b["action"])  # restart_engine is stubbed: only the setting changes
    assert ctl.s.output_device == "virtual"
    assert routed(CABLE_IN) is None


def test_banner_when_windows_plays_everything_into_the_cable(routed):
    assert routed(CABLE_IN, default=CABLE_IN)["label"] == "Open sound settings"
    assert routed(CABLE_IN, default=SPEAKERS) is None


def test_copy_diagnostics_fills_the_clipboard(ctl, monkeypatch):
    from quevox import diagnostics, winsys
    clip = []
    monkeypatch.setattr(diagnostics, "report", lambda s, api: "devices...\n\nproblems found:\n  * muted\n\ninput devices:")
    monkeypatch.setattr(winsys, "set_clipboard", clip.append)
    shown = ctl.copy_diagnostics()
    assert clip[0].startswith("devices...")
    assert "* muted" in shown and "input devices" not in shown


def test_store_version_sends_the_user_to_vb_audio_instead_of_installing(ctl, monkeypatch):
    from quevox.ui import controller as c
    opened = []
    monkeypatch.setattr(c, "PACKAGED", True)
    monkeypatch.setattr(c.os, "startfile", opened.append, raising=False)
    monkeypatch.setattr(c, "install_vbcable", lambda **k: pytest.fail("must not install a driver"))
    assert ctl.install_cable() == "store"
    assert opened == [c.VBCABLE_PAGE]


def test_voice_list_hides_templates_and_orders_categories(ctl):
    voices = ctl.voices()
    assert voices and not any(v["key"] == "ai-whisper-small-onnx" for v in voices)
    cats = [v["category"] for v in voices]
    assert cats.index("Pitch") < cats.index("Utility")
    assert {"key", "name", "icon", "ai", "user", "needs_download"} <= set(voices[0])


def test_tone_is_rounded_and_saved_per_voice(ctl):
    ctl.current_key = "clean"
    ctl.set_tone(2.26, -1.1, save=True)
    assert ctl.s.ai_tone["clean"] == [2.5, -1.0]
    assert ctl.voice_detail("clean") == {"key": "clean", "pitch": 2.5, "formant": -1.0}
    ctl.set_tone(0, 0, save=True)
    assert "clean" not in ctl.s.ai_tone


def test_soundboard_plays_only_files_from_its_folder(ctl, tmp_path):
    import numpy as np
    import soundfile as sf
    d = tmp_path / "sounds"
    d.mkdir()
    sf.write(d / "boom.wav", np.zeros(480, "float32"), 48000)
    (d / "notes.txt").write_text("x")
    ctl.set_sound_dir(str(d))
    assert [s["name"] for s in ctl.sounds()] == ["boom"]
    played = []

    class Engine:
        def play_sound(self, data, sr):
            played.append(sr)
    ctl.engine = Engine()
    ctl.play(str(d / "boom.wav"))
    ctl.play(str(tmp_path / "elsewhere.wav"))
    assert played == [48000]


def test_snapshot_without_audio(ctl):
    s = ctl.snapshot()
    assert s["running"] is False and s["input_db"] == -120.0 and s["latency_ms"] is None


def test_page_calls_only_methods_the_bridge_has():
    import re

    from quevox.ui.app import Api
    used = set(re.findall(r"\bapi\.(\w+)\(", (WEB / "app.js").read_text(encoding="utf-8")))
    exposed = {n for n in dir(Api) if not n.startswith("_")}
    assert used and used <= exposed, used - exposed


def test_page_references_exist():
    import re
    html = (WEB / "index.html").read_text(encoding="utf-8")
    for ref in re.findall(r'(?:src|href)="([^"#:]+)"', html):
        assert (WEB / ref).is_file(), ref
    js = (WEB / "app.js").read_text(encoding="utf-8")
    ids = set(re.findall(r'id="([\w-]+)"', html + js))  # the page also builds a few elements
    for sel in re.findall(r"\$\('#([\w-]+)'\)", js):
        assert sel in ids, sel


def test_old_realtime_priority_is_migrated_to_normal(monkeypatch, tmp_path):
    import json
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from quevox.settings import Settings
    Settings.path().write_text(json.dumps({"gpu_priority": "realtime"}), encoding="utf-8")
    s = Settings.load()
    assert s.gpu_priority == "normal" and s.settings_rev == 1
    s.gpu_priority = "realtime"  # chosen again on purpose: kept
    s.save()
    assert Settings.load().gpu_priority == "realtime"


def test_profiles_only_touch_express_voices(ctl):
    from quevox.presets import PROFILES, load_spec, profile_overrides
    ai = load_spec("ai-whisper-small-onnx")
    assert profile_overrides(ai, "game")["inference_cfg_rate"] == 0.0
    assert profile_overrides(ai, "quality") == {}
    assert profile_overrides(load_spec("robot"), "game") == {}
    ctl.set_profile("quality")
    assert ctl.s.ai_profile == "quality" and ctl.settings()["ai_profile"] == "quality"
    assert [p["key"] for p in ctl.settings()["profiles"]] == list(PROFILES)
