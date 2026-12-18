"""Everything the Quévox window does, without any UI toolkit.

The web front-end (``ui/web``) talks to this through :class:`quevox.ui.app.Api`. All state
the window shows comes from :meth:`Controller.snapshot`, which the page polls ~12 times a
second; actions are plain method calls. Long work (loading an AI voice, downloading the AI
voice pack, installing VB-CABLE, recording) runs on worker threads and reports back through
the same snapshot, so nothing here ever blocks the window.
"""
from __future__ import annotations

import logging
import os
import tempfile
import threading
import time
from pathlib import Path

from .. import __version__, winsys
from ..audio.cable import find_cables, install_vbcable, is_cable_capture, is_cable_playback
from ..audio.engine import AudioEngine, NoVirtualCable, default_device_name, default_hostapi, list_devices
from ..paths import PACKAGED, VBCABLE_PAGE
from ..presets import (DEFAULT_LATENCY, DEFAULT_PROFILE, LATENCY, NEEDS_DOWNLOAD, PROFILE_LABELS, PROFILES,
                       build_processor, create_ai_voice, delete_user_voice, is_ai, is_express,
                       ai_overrides, list_presets, unavailable_reason)
from ..settings import Settings

SR = 48000
SOUND_EXT = (".wav", ".flac", ".ogg", ".mp3")
log = logging.getLogger("quevox")

# Category -> (label, icon name in the front-end's icon set)
CATEGORIES = {
    "my voices": ("My voices", "sparkle"), "ai": ("AI", "sparkle"), "pitch": ("Pitch", "pitch"),
    "gender": ("Gender", "gender"), "monster": ("Monster", "monster"), "robot": ("Robot", "robot"),
    "space": ("Space", "space"), "device": ("Device", "radio"), "fun": ("Fun", "fun"),
    "music": ("Music", "music"), "fx": ("FX", "fx"), "utility": ("Utility", "clean"),
}
LATENCY_LABELS = {"ultra": "Ultra", "fast": "Fast", "balanced": "Balanced", "smooth": "Smooth", "studio": "Studio"}


class Controller:
    def __init__(self, ui=None):
        self.ui = ui                       # the window: hide / show / pick_file / pick_folder / hwnd
        self.s = Settings.load()
        self.hostapi = default_hostapi()
        self.engine: AudioEngine | None = None
        self.presets: dict[str, dict] = {}
        self.current_key: str | None = None
        self.hotkeys = None
        self.hotkey_errors: dict[str, str] = {}
        self.tray = None
        self._lock = threading.RLock()
        self._load_token = 0
        self._closing = False
        self._missing: list[str] = []
        self._dl_cancel: threading.Event | None = None
        self._told_tray = False
        # snapshot state
        self.status = "Starting…"
        self.banner: dict | None = None    # {"text", "action", "label"}
        self.loading: str | None = None    # name of the AI voice being loaded
        self.download: dict | None = None  # {"done", "total"}
        self.recording: dict | None = None  # {"left", "path", "error"}
        self.toasts: list[dict] = []
        self._toast_id = 0
        self.presets = list_presets()
        if self.s.voice in self.presets:
            self.current_key = self.s.voice

    # ================================================================== lifecycle
    def start(self) -> None:
        self.restart_engine()
        self.register_hotkeys()
        self._start_tray()
        self._quit_evt = winsys.NamedEvent(winsys.NamedEvent.QUIT)
        self._show_evt = winsys.NamedEvent(winsys.NamedEvent.SHOW)
        threading.Thread(target=self._watch, name="quevox-watch", daemon=True).start()

    def first_run(self) -> bool:
        """True once, on the very first start: the page then offers to set up the virtual mic."""
        if self.s.first_run_done:
            return False
        self.s.first_run_done = True
        self.s.save()
        return not find_cables(self.hostapi)

    def _watch(self):
        """Installer / second-launch events and voices the engine had to drop."""
        while not self._closing:
            if self._quit_evt.is_set():
                self.quit()
                return
            if self._show_evt.is_set():
                self.show()
            eng = self.engine
            if eng and eng.processor_error:
                err, eng.processor_error = eng.processor_error, None
                log.error("voice stopped: %s", err)
                self.current_key = None
                self.select_voice("clean")
                self.toast(f"The voice stopped after an error, switched to Clean ({err[:120]})", "error")
            time.sleep(0.1)

    def quit(self):
        if self._closing:
            return
        self._closing = True
        self.s.save()
        if self.hotkeys:
            self.hotkeys.stop()
        if self.engine:
            self.engine.stop()
        if self.tray:
            self.tray.stop()
        if self.ui:
            self.ui.destroy()

    def on_close(self) -> bool:
        """Window close button. Returns True if the window may really close."""
        if self._closing:
            return True
        if self.s.close_to_tray and self.tray:
            self.hide()
            if not self._told_tray:
                self._told_tray = True
                self.tray.notify("Quévox keeps running in the tray. Right-click the icon to quit.", "Quévox")
            return False
        self.quit()
        return True

    def show(self):
        if self.ui:
            self.ui.show()

    def hide(self):
        if self.ui:
            self.ui.hide()

    def toast(self, text: str, kind: str = "info"):
        with self._lock:
            self._toast_id += 1
            self.toasts.append({"id": self._toast_id, "text": text, "kind": kind})
            self.toasts = self.toasts[-6:]

    # ================================================================== snapshot
    def snapshot(self) -> dict:
        eng = self.engine
        proc = eng.processor if eng else None
        latency = None
        if eng is not None and proc is not None:
            latency = round(1000 * getattr(proc, "latency", 0) / SR + eng.stream_latency_ms)
        elif eng is not None:
            latency = round(eng.stream_latency_ms)
        with self._lock:
            toasts, self.toasts = self.toasts, []
        return {
            "running": eng is not None,
            "voice_enabled": self.s.voice_enabled, "hear_myself": self.s.hear_myself, "mic_muted": self.s.mic_muted,
            "input_db": eng.meters.input_db if eng else -120.0,
            "output_db": eng.meters.output_db if eng else -120.0,
            "current": self.current_key,
            "status": self.status,
            "banner": self.banner,
            "loading": self.loading,
            "download": self.download,
            "recording": self.recording,
            "latency_ms": latency,
            "engine": self._engine_label(proc),
            **self._gpu_figures(proc),
            "tuned_note": getattr(proc, "tuned_note", "") if proc else "",
            "output": self._output_label(),
            "toasts": toasts,
        }

    def _engine_label(self, proc) -> str:
        if proc is None:
            return ""
        if getattr(proc, "express", False):
            gpu = proc.model.provider.replace("ExecutionProvider", "")
            gpu = {"Dml": "DirectML", "Cuda": "CUDA", "CPU": "CPU"}.get(gpu, gpu)
            return f"Express · {gpu} · {1000 * proc.block_time:.0f} ms blocks"
        if is_ai(getattr(proc, "spec", {}) or {}):
            return "Classic AI engine"
        return "Effect chain"

    def _gpu_figures(self, proc) -> dict:
        """Share of GPU time the voice takes while you talk, and its block size."""
        if proc is None or not getattr(proc, "express", False):
            return {"gpu_pct": None, "block_ms": None}
        ms = getattr(proc.streamer, "avg_infer_ms", 0.0) or proc.streamer.last_infer_ms
        block = proc.block_time
        return {"gpu_pct": round(100 * ms / 1000 / block) if ms else None, "block_ms": round(1000 * block)}

    def _output_label(self) -> dict:
        if not self.engine:
            return {"device": "", "app_mic": ""}
        import sounddevice as sd
        out = sd.query_devices(self.engine.output_device)["name"]
        cable = next((c for c in find_cables(self.hostapi) if c.playback == out), None)
        return {"device": out, "app_mic": cable.capture if cable else ""}

    # ================================================================== static data for the page
    def voices(self) -> list[dict]:
        out = []
        for key, spec in self.presets.items():
            if spec.get("template"):
                continue  # templates are reached through "New AI voice"
            cat = spec.get("category", "other")
            label, icon = CATEGORIES.get(cat, (cat.title(), "fx"))
            out.append({"key": key, "name": spec.get("name", key), "description": spec.get("description", ""),
                        "category": label, "icon": icon, "ai": is_ai(spec), "user": bool(spec.get("_user")),
                        "needs_download": unavailable_reason(spec) == NEEDS_DOWNLOAD,
                        "express": is_express(spec)})
        order = {label: i for i, (label, _) in enumerate(CATEGORIES.values())}
        out.sort(key=lambda v: (order.get(v["category"], 99), v["category"], v["name"].lower()))
        return out

    def settings(self) -> dict:
        s = self.s
        return {
            "diffusion_steps": s.diffusion_steps,
            "ai_latency": s.ai_latency if s.ai_latency in LATENCY else DEFAULT_LATENCY,
            "latency_modes": [{"key": k, "label": LATENCY_LABELS[k], "block_ms": round(v[0] * 1000)}
                              for k, v in LATENCY.items()],
            "ai_profile": s.ai_profile if s.ai_profile in PROFILES else DEFAULT_PROFILE,
            "profiles": [{"key": k, "label": PROFILE_LABELS[k][0], "hint": PROFILE_LABELS[k][1],
                          "min_block_ms": round(1000 * p.get("min_block", 0)), "max_steps": p.get("max_steps")}
                         for k, p in PROFILES.items()],
            "ai_tone": s.ai_tone, "soundboard_dir": s.soundboard_dir,
            "input_device": s.input_device, "output_device": s.output_device, "monitor_device": s.monitor_device,
            "input_gain_db": s.input_gain_db, "output_gain_db": s.output_gain_db, "monitor_gain_db": s.monitor_gain_db,
            "gpu_priority": s.gpu_priority, "start_minimized": s.start_minimized, "close_to_tray": s.close_to_tray,
            "autostart": winsys.get_autostart(), "packaged": PACKAGED, "hotkeys": s.hotkeys,
            "hotkey_errors": self.hotkey_errors, "version": __version__,
        }

    def devices(self) -> dict:
        api = self.hostapi
        return {"inputs": [d["name"] for d in list_devices("input", api)],
                "outputs": [d["name"] for d in list_devices("output", api)],
                "cables": [{"label": c.label, "capture": c.capture, "playback": c.playback}
                           for c in find_cables(api)]}

    def voice_detail(self, key: str) -> dict:
        spec = self.presets.get(key, {})
        pitch, formant = (self.s.ai_tone.get(key)
                          or (spec.get("pitch_semitones", 0.0), spec.get("formant_semitones", 0.0)))
        return {"key": key, "pitch": float(pitch), "formant": float(formant)}

    # ================================================================== voices
    def refresh_voices(self):
        self.presets = list_presets()

    def select_voice(self, key: str, force: bool = False):
        if key not in self.presets:
            return
        if key == self.current_key and not force and self.engine and self.engine.processor is not None:
            return
        self.current_key = key
        self.s.voice = key
        self.s.save()
        self._load_processor(self.presets[key])

    def reload_voice(self):
        if self.current_key:
            self.select_voice(self.current_key, force=True)

    def _load_processor(self, spec):
        if not self.engine:
            return
        if unavailable_reason(spec) == NEEDS_DOWNLOAD:
            self.download_ai_pack(then=lambda: self._load_processor(spec))
            return
        self._load_token += 1
        token = self._load_token
        if not is_ai(spec):
            self._apply_processor(build_processor(spec, SR))
            return
        self.loading = spec.get("name")
        self.status = f"Loading {spec.get('name')}…"
        steps, level, profile = int(self.s.diffusion_steps), self.s.ai_latency, self.s.ai_profile
        pitch, formant = self._tone_for(self.current_key, spec)

        def run():
            try:
                proc = build_processor(spec, SR, ai_mode="threaded", pitch_semitones=pitch,
                                       formant_semitones=formant, **ai_overrides(spec, level, profile, steps))
                proc.warmup()
                if token == self._load_token:
                    self._apply_processor(proc)
                    if getattr(proc, "tuned_note", ""):
                        self.toast(proc.tuned_note, "warn")
                else:
                    proc.close()
            except Exception as e:  # shown to the user
                log.exception("AI voice failed to load")
                self.status = f"Could not load the AI voice: {e}"
                self.toast(f"Could not load the AI voice: {e}", "error")
            finally:
                if token == self._load_token:
                    self.loading = None
        threading.Thread(target=run, name="voice-load", daemon=True).start()

    def _apply_processor(self, proc):
        if self.engine:
            if hasattr(proc, "set_tone") and self.current_key:
                proc.set_tone(*self._tone_for(self.current_key, self.presets.get(self.current_key, {})))
            self.engine.set_processor(proc)
            self._status_line()

    def _tone_for(self, key, spec) -> tuple[float, float]:
        t = self.s.ai_tone.get(key) if key else None
        if t:
            return float(t[0]), float(t[1])
        return float(spec.get("pitch_semitones", 0.0)), float(spec.get("formant_semitones", 0.0))

    def set_tone(self, pitch: float, formant: float, save: bool = False):
        pitch, formant = round(float(pitch) * 2) / 2, round(float(formant) * 2) / 2
        proc = self.engine.processor if self.engine else None
        if hasattr(proc, "set_tone"):
            proc.set_tone(pitch, formant)
        if save and self.current_key:
            if pitch or formant:
                self.s.ai_tone[self.current_key] = [pitch, formant]
            else:
                self.s.ai_tone.pop(self.current_key, None)
            self.s.save()
            self._status_line()

    def set_steps(self, steps: int):
        steps = int(max(2, min(30, int(steps))))
        if steps != self.s.diffusion_steps:
            self.s.diffusion_steps = steps
            self.s.save()
            self._reload_if_ai()

    def set_latency(self, level: str):
        if level in LATENCY and level != self.s.ai_latency:
            self.s.ai_latency = level
            self.s.save()
            self._reload_if_ai()

    def set_profile(self, profile: str):
        if profile in PROFILES and profile != self.s.ai_profile:
            self.s.ai_profile = profile
            self.s.save()
            self._reload_if_ai()

    def _reload_if_ai(self):
        if self.current_key and is_ai(self.presets.get(self.current_key, {})):
            self._load_processor(self.presets[self.current_key])

    def create_voice(self, name: str, reference: str) -> str:
        name = (name or "").strip()
        if not name or not reference:
            raise ValueError("Give the voice a name and a recording.")
        key = create_ai_voice(name, reference)
        self.refresh_voices()
        self.select_voice(key, force=True)
        return key

    def delete_voice(self, key: str):
        spec = self.presets.get(key)
        if not spec or not spec.get("_user"):
            raise ValueError("Built-in voices can't be deleted.")
        delete_user_voice(key)
        self.s.ai_tone.pop(key, None)
        self.s.save()
        self.refresh_voices()
        if self.current_key == key:
            self.current_key = None
            self.select_voice("clean")

    # ================================================================== recording (new AI voice)
    def record(self, seconds: int = 10):
        import sounddevice as sd
        import soundfile as sf
        if self.recording and self.recording.get("left", 0) > 0:
            return
        dev = self.engine.input_device if self.engine else None
        out = Path(tempfile.mkdtemp()) / "recording.wav"
        self.recording = {"left": seconds, "path": None, "error": None}

        def run():
            try:
                stream = sd.rec(int(seconds * SR), samplerate=SR, channels=1, device=dev, dtype="float32")
                for left in range(seconds, 0, -1):
                    self.recording = {"left": left, "path": None, "error": None}
                    time.sleep(1)
                sd.wait()
                sf.write(out, stream[:, 0], SR)
                self.recording = {"left": 0, "path": str(out), "error": None}
            except Exception as e:  # shown to the user
                self.recording = {"left": 0, "path": None, "error": str(e)}
        threading.Thread(target=run, name="record", daemon=True).start()

    # ================================================================== engine
    def _present(self, name: str, kind: str) -> str | None:
        if not name or name == "virtual":
            return name or None
        names = [d["name"] for d in list_devices(kind, self.hostapi)]
        if any(name == n or name.lower() in n.lower() for n in names):
            return name
        self._missing.append(name)
        return None

    def restart_engine(self):
        if self.engine:
            self.engine.stop()
            self.engine = None
        s = self.s
        self._missing = []
        try:
            mic = self._present(s.input_device, "input")
            monitor = self._present(s.monitor_device, "output") or self._default_monitor()
            output = self._present(s.output_device, "output") or "virtual"
            self.engine = AudioEngine(mic, output, monitor, samplerate=SR, blocksize=512, hostapi=self.hostapi,
                                      gpu_priority=s.gpu_priority)
            self.apply_toggles(save=False)
            self.engine.start()
            self._routing_banner()
        except NoVirtualCable:
            self.engine = None
            self.banner = {"text": "No virtual microphone installed: Discord, OBS and games can't hear Quévox yet.",
                           "action": "install_cable", "label": "Set up virtual microphone"}
            self.status = "Audio stopped: no virtual microphone"
            return
        except Exception as e:
            log.exception("audio engine failed to start")
            self.engine = None
            self.banner = {"text": f"Audio device problem: {e}", "action": "open_settings", "label": "Open settings"}
            self.status = "Audio stopped, check Settings"
            return
        if self.current_key:
            self._load_processor(self.presets[self.current_key])
        self._status_line()

    def _default_monitor(self) -> str | None:
        import sounddevice as sd
        h = next(h for h in sd.query_hostapis() if h["name"] == self.hostapi)
        if h["default_output_device"] < 0:
            return None
        name = sd.query_devices(h["default_output_device"])["name"]
        return None if is_cable_playback(name) else name

    def _routing_banner(self):
        import sounddevice as sd

        from ..diagnostics import find_issues
        out = sd.query_devices(self.engine.output_device)["name"]
        issues = find_issues(out, None, default_device_name("output", self.hostapi), find_cables(self.hostapi))
        actions = {"output-not-virtual": ("use_virtual_output", "Use virtual microphone"),
                   "default-output-is-cable": ("open_sound_settings", "Open sound settings")}
        issue = next((i for i in issues if i.code in actions), None)
        if issue:
            action, label = actions[issue.code]
            self.banner = {"text": issue.text, "action": action, "label": label}
        else:
            self.banner = None

    def use_virtual_output(self):
        self.s.output_device = "virtual"
        self.s.save()
        self.restart_engine()

    def open_sound_settings(self):
        os.startfile("ms-settings:sound")

    def set_toggle(self, name: str, value: bool):
        if name in ("voice_enabled", "hear_myself", "mic_muted"):
            setattr(self.s, name, bool(value))
            self.apply_toggles()

    def flip(self, name: str):
        self.set_toggle(name, not getattr(self.s, name))

    def apply_toggles(self, save=True):
        s = self.s
        if self.engine:
            e = self.engine
            e.voice_enabled, e.hear_myself, e.mic_muted = s.voice_enabled, s.hear_myself, s.mic_muted
            e.input_gain_db, e.output_gain_db, e.monitor_gain_db = s.input_gain_db, s.output_gain_db, s.monitor_gain_db
        if save:
            s.save()
        if self.tray:
            self.tray.update_menu()

    def set_gain(self, key: str, value: float):
        """Live gain sliders (saved with the rest of the settings)."""
        if key in ("input_gain_db", "output_gain_db", "monitor_gain_db"):
            setattr(self.s, key, round(float(value), 1))
            self.apply_toggles(save=False)

    def _status_line(self):
        if not self.engine:
            return
        out = self._output_label()
        msg = (f"In Discord, OBS and games pick the microphone “{out['app_mic']}”" if out["app_mic"]
               else f"Output: {out['device']}")
        if self._missing:
            msg += f" · “{self._missing[0]}” isn't connected, using the system default"
        if not self.s.input_device and is_cable_capture(default_device_name("input", self.hostapi) or ""):
            import sounddevice as sd
            used = sd.query_devices(self.engine.input_device)["name"]
            msg += f" · Windows' default mic is the virtual microphone, using “{used}”"
        self.status = msg

    def save_settings(self, data: dict):
        s = self.s
        for key in ("input_device", "output_device", "monitor_device", "gpu_priority"):
            if key in data:
                setattr(s, key, str(data[key] or ""))
        if not s.output_device:
            s.output_device = "virtual"
        for key in ("input_gain_db", "output_gain_db", "monitor_gain_db"):
            if key in data:
                setattr(s, key, round(float(data[key]), 1))
        for key in ("start_minimized", "close_to_tray"):
            if key in data:
                setattr(s, key, bool(data[key]))
        if "hotkeys" in data:
            s.hotkeys = {k: str(v).strip().lower() for k, v in data["hotkeys"].items() if k in s.hotkeys}
        s.save()
        if "autostart" in data and not PACKAGED:
            winsys.set_autostart(bool(data["autostart"]))
        self.restart_engine()
        self.register_hotkeys()

    # ================================================================== virtual mic
    def install_cable(self) -> str:
        """'store' when the user must get VB-CABLE themselves; else starts the install."""
        if PACKAGED:
            os.startfile(VBCABLE_PAGE)
            return "store"
        self.status = "Installing VB-CABLE…"
        hwnd = self.ui.hwnd() if self.ui else None

        def run():
            try:
                install_vbcable(silent=True, hwnd=hwnd)
                ok = bool(find_cables(self.hostapi))
                msg = "Virtual microphone ready." if ok else "VB-CABLE installed: restart Windows to finish."
            except Exception as e:
                log.exception("VB-CABLE install failed")
                msg = f"VB-CABLE install failed: {e}"
            self.status = msg
            self.toast(msg, "info" if "failed" not in msg else "error")
            import sounddevice as sd
            sd._terminate()  # re-enumerate devices so the new endpoints appear
            sd._initialize()
            self.restart_engine()
        threading.Thread(target=run, name="vbcable", daemon=True).start()
        return "installing"

    def copy_diagnostics(self) -> str:
        from ..diagnostics import report
        try:
            text = report(self.s, self.hostapi)
        except Exception as e:
            log.exception("diagnostics failed")
            text = f"diagnostics failed: {type(e).__name__}: {e}"
        winsys.set_clipboard(text)
        return text[text.find("problems found"):].split("\n\n")[0] if "problems found" in text else ""

    def test_cable(self) -> str:
        from ..audio.cable import self_test
        cables = find_cables(self.hostapi)
        if not cables:
            return "No virtual microphone installed."
        ok, ratio = self_test(cables[0], self.hostapi)
        return f"{cables[0].label}: {'working' if ok else 'NOT passing audio'} ({ratio:.0f} dB tone-to-noise)"

    # ================================================================== AI voice pack
    def ai_pack_installed(self) -> bool:
        from ..ai.model_pack import find_model
        return find_model() is not None

    def download_ai_pack(self, then=None):
        from ..ai import model_pack
        if self._dl_cancel is not None:
            return
        cancel = self._dl_cancel = threading.Event()
        self.download = {"done": 0, "total": 1}

        def progress(done, total):
            self.download = {"done": done, "total": total}

        def run():
            try:
                model_pack.download(progress, cancel)
                msg, ok = "AI voices installed.", True
            except InterruptedError:
                msg, ok = "AI voice download paused: it resumes next time.", False
            except Exception as e:
                log.exception("AI voice pack download failed")
                msg, ok = f"AI voice download failed: {e} (it resumes next time)", False
            self._dl_cancel = None
            self.download = None
            self.toast(msg, "info" if ok else "warn")
            if ok:
                self.refresh_voices()
                if then:
                    then()
        threading.Thread(target=run, name="ai-pack-download", daemon=True).start()

    def cancel_download(self):
        if self._dl_cancel:
            self._dl_cancel.set()

    # ================================================================== soundboard
    def set_sound_dir(self, d: str):
        self.s.soundboard_dir = d
        self.s.save()

    def sounds(self) -> list[dict]:
        d = Path(self.s.soundboard_dir) if self.s.soundboard_dir else None
        if not d or not d.is_dir():
            return []
        files = [p for p in sorted(d.iterdir()) if p.suffix.lower() in SOUND_EXT]
        return [{"name": p.stem, "path": str(p)} for p in files[:60]]

    def play(self, path: str):
        import soundfile as sf
        p = Path(path)
        d = Path(self.s.soundboard_dir) if self.s.soundboard_dir else None
        if not (self.engine and d and p.parent == d and p.suffix.lower() in SOUND_EXT):
            return
        data, sr = sf.read(str(p), dtype="float32")
        self.engine.play_sound(data, sr)

    def stop_sounds(self):
        if self.engine:
            self.engine.stop_sounds()

    # ================================================================== hotkeys / tray
    def register_hotkeys(self):
        if self.hotkeys:
            self.hotkeys.stop()
        actions = {"toggle_voice": lambda: self.flip("voice_enabled"),
                   "toggle_hear_myself": lambda: self.flip("hear_myself"),
                   "toggle_mute": lambda: self.flip("mic_muted"),
                   "stop_sounds": self.stop_sounds}
        bindings = {k: (spec, actions[k]) for k, spec in self.s.hotkeys.items() if spec and k in actions}
        self.hotkeys = winsys.GlobalHotkeys(bindings)
        self.hotkey_errors = dict(self.hotkeys.failed)
        for k, err in self.hotkey_errors.items():
            log.warning("hotkey %s: %s", k, err)

    def _start_tray(self):
        try:
            import pystray
            from PIL import Image
        except ImportError:
            return
        from .app import ASSETS
        item = pystray.MenuItem
        menu = pystray.Menu(
            item("Open Quévox", lambda icon, it: self.show(), default=True),
            item("Voice changer", lambda icon, it: self.flip("voice_enabled"),
                 checked=lambda it: self.s.voice_enabled),
            item("Hear myself", lambda icon, it: self.flip("hear_myself"), checked=lambda it: self.s.hear_myself),
            item("Mute mic", lambda icon, it: self.flip("mic_muted"), checked=lambda it: self.s.mic_muted),
            pystray.Menu.SEPARATOR,
            item("Quit", lambda icon, it: self.quit()))
        self.tray = pystray.Icon("Quevox", Image.open(ASSETS / "quevox.png"), "Quévox", menu)
        self.tray.run_detached()
