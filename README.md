<p align="center"><img src="quevox/assets/quevox.png" width="112" alt="Quévox logo"></p>

<h1 align="center">Quévox</h1>

<p align="center"><b>A real-time AI voice changer for Windows that keeps up with you.</b><br>
Clone a voice from 10 seconds of audio and talk through it with about <b>0.3 s</b> of delay,<br>
even while a game is using the GPU. Free, open source and entirely on your PC.</p>

<p align="center">
<a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0-6ef2c4?style=flat-square" alt="GPL-3.0"></a>
<img src="https://img.shields.io/badge/platform-Windows%2010%2F11-8b7cff?style=flat-square" alt="Windows 10/11">
<img src="https://img.shields.io/badge/AI%20delay-%E2%89%880.33%20s-6ef2c4?style=flat-square" alt="AI delay about 0.33 s">
<img src="https://img.shields.io/badge/GPU-any%20DirectX%2012-8b7cff?style=flat-square" alt="any DirectX 12 GPU">
</p>

<p align="center"><img src="docs/screenshot-voices.png" width="880" alt="Quévox: voice grid, live meters, 327 ms delay readout and AI voice controls"></p>

> **Built on [VoxShift](https://github.com/Metrix187/voxshift) by [Metrix187](https://github.com/Metrix187).**
> Quévox began as an optimisation project on top of VoxShift. Its voices, effects, soundboard,
> virtual-mic setup and AI voice pack all come from VoxShift, and its full commit history is kept
> here. Quévox adds the [Express engine](#the-express-engine), which cuts AI voice delay
> 3–9×, plus a new interface and branding. Both projects are GPL-3.0.

## Why Quévox

The voice changer upstream lagged **1.1 s** behind you with an AI voice, and **2.9 s** at
the highest quality setting. Every GPU hiccup added more delay that never went away. Quévox
runs the same AI model with the same quality:

| | upstream VoxShift | **Quévox, Game profile** | **Quévox, Quality profile** |
|---|:---:|:---:|:---:|
| AI voice delay, end to end, with Rainbow Six Siege running | 1.35 s (28 dropouts) | **0.48 s** (0 dropouts) | **0.33 s** (0 dropouts) |
| GPU time taken from the game while you talk | 45–79 % | **about 17 %**, game goes first | about 40 % |
| Delay after a GPU stall | grows and stays | trimmed back automatically | trimmed back automatically |
| Speaker similarity to the target | 0.916 | 0.907 | 0.916 |

*RTX 4090, speech in → converted speech out. **Game** (the default) runs at normal GPU priority,
so your game's frames always come first. **Quality** with REALTIME priority is fastest, but it
makes games stutter. Details are under [The Express engine](#the-express-engine).*

## Features

- **AI voices from your own clip.** Choose a recording or record 10 s in the app. It runs Seed-VC (Whisper → diffusion transformer → BigVGAN) locally on ONNX Runtime + DirectML, on any DirectX 12 GPU.
- **Performance profiles.** `Game` (default) uses about 17 % of the GPU while you talk and lets your game go first. `Balanced` and `Quality` add detail for streaming or recording. The voice panel shows the live delay and GPU share.
- **Latency modes** from `Ultra` (100 ms blocks) to `Studio` (600 ms). If your GPU can't keep up, Quévox steps up a mode and tells you.
- **Live tone controls.** Pitch and formant ("voice size") move in half-semitone steps while you talk, and each voice remembers its own settings.
- **20 classic effects**: robot, demon, deep, chipmunk, male↔female, radio, telephone, megaphone, cave, alien, ghost, auto-tune and more, all under 100 ms.
- **Soundboard.** Point it at a folder and the sounds play straight into your mic.
- **Virtual microphone.** Quévox sets up the free VB-CABLE, and "hear myself" lets you monitor on your headphones.
- **Global hotkeys** that work inside games: <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>F9</kbd> voice changer · <kbd>F10</kbd> hear myself · <kbd>F11</kbd> mute mic · <kbd>F12</kbd> stop sounds.
- **Tray icon** and start with Windows. It remembers your devices and your last voice.
- **Your own effects**: every effect is a small JSON graph of DSP nodes (see [Custom voices](#custom-voices)).
- **Private**: no account, no telemetry, no cloud. Audio never leaves your PC.

<table>
<tr>
<td width="50%"><img src="docs/screenshot-new-voice.png" alt="New AI voice dialog: pick a file or record 10 seconds"></td>
<td width="50%"><img src="docs/screenshot-soundboard.png" alt="Soundboard pads"></td>
</tr>
<tr>
<td align="center"><sub>New AI voice: a name and 3–10 s of clear speech</sub></td>
<td align="center"><sub>Soundboard: any folder of wav / flac / ogg / mp3</sub></td>
</tr>
</table>

**Hear it** (6-second clips of a synthetic test voice): [original](docs/samples/original.wav) → [robot](docs/samples/robot.wav) · [demon](docs/samples/demon.wav) · [deep](docs/samples/deep.wav) · [male to female](docs/samples/male-to-female.wav). AI voice: [target voice](docs/samples/ai-target.wav) → [the original converted to it](docs/samples/ai-clone.wav).

## Get started

Quévox runs from source for now (there's no installer yet). You need **Python 3.10+**
and Windows 10/11.

```powershell
git clone https://github.com/xilostef/Quevox.git
cd Quevox
powershell -ExecutionPolicy Bypass -File launcher\install.ps1
```

`install.ps1` creates `.venv` and installs the app's packages, which takes a few minutes the
first time. PyTorch isn't needed. It then adds **Quévox** shortcuts to your Desktop and Start
menu. They start the app without a console window, with its own icon. You can also
double-click `launcher\Quevox.cmd`, which runs the setup itself the first time.

On first launch:

1. **Set up the virtual microphone** when Quévox asks. It downloads [VB-CABLE](https://vb-audio.com/Cable/) from vb-audio.com and runs it only if VB-Audio's signature checks out. Approve the Windows prompts once.
2. **Get the AI voices.** Click any AI voice (or *Settings → AI engine*) to download the 820 MB voice pack. It comes from VoxShift's releases in checksummed 25 MB pieces and resumes if interrupted. If you used VoxShift before, Quévox finds your existing voice pack, voices and settings automatically.
3. In Discord, OBS or your game, pick **CABLE Output (VB-Audio Virtual Cable)** as the microphone.

Re-run `install.ps1 -Upgrade` to update the packages after a `git pull`.

## Other apps can't hear you?

Quévox plays your voice into **CABLE Input**, and other apps hear it from **CABLE Output**.
Check these in order:

1. **The other app's microphone is `CABLE Output (VB-Audio Virtual Cable)`**, not "Default" or your real mic. In Discord: *User Settings → Voice & Video → Input Device*.
2. **In Quévox, *Settings → Audio → Voice output* is `virtual`.** If it's your headset, you hear the voice but no one else does. Use **Hear myself** to listen instead.
3. **The sidebar card "Apps hear you as"** names the cable, the power button is **On** and **Mute mic** is off. Quévox keeps running in the tray when you close the window.
4. ***Settings → Virtual microphone → Test*** sends a tone through the cable and reports whether it arrived.
5. **In Windows sound settings**, your real speakers and mic are the defaults, not the CABLE devices. Installing a driver can change them, and Quévox shows a banner when it does.
6. **In Discord**, if the meter moves in Quévox but not in Discord, turn off *Noise Suppression* and *Automatically determine input sensitivity*.

Still stuck? Use *Settings → Virtual microphone → Copy diagnostics* (or `python -m quevox doctor`)
and paste the result into an [issue](../../issues). It lists audio devices and routing, with no
personal data.

## The Express engine

Express runs the same Seed-VC networks and weights as upstream VoxShift. The delay came from
how they were driven, not from Python: Python takes well under 1 ms per block, and the GPU work
is the real cost. Everything is in [`quevox/ai/express.py`](quevox/ai/express.py):

| change | effect |
|---|---|
| **Static-shape GPU graphs.** Every network is opened with batch and sequence length pinned to the stream's sizes. ONNX Runtime folds about 2000 shape ops, and DirectML compiles one fused graph. | DiT step 15 → 5.6 ms, vocoder 31 → 18 ms |
| **Fused diffusion solver.** All N Euler / guidance steps run as one ONNX graph with shared weights, so one GPU submission per block replaces N round trips. The output is bit-identical. | about 10 % faster, much steadier under game load |
| **Windowed Whisper front-end.** Upstream builds a 30 s log-mel every block. Express computes only the frames that hold audio, with bit-identical results. | 16 ms → 1 ms per block |
| **Trimmed vocoder.** BigVGAN renders only the frames that get played, plus 0.25 s of context. | about 10 % less vocoder work, same output |
| **Game profile.** No second guidance pass, windowed Whisper, a 2 s voice prompt, 200 ms blocks and at most 4 diffusion steps, at normal GPU priority. | GPU share while talking 40 % → **17 %**; similarity 0.916 → 0.907 |
| **Optional REALTIME GPU priority** (*Settings → GPU priority*). `D3DKMTSetProcessSchedulingPriorityClass(REALTIME)`, the same call OBS makes. | 145–230 ms → 57 ms per block under game load, but the game's frames wait: it stutters |
| **One GPU lock.** DirectML crashes if one thread builds or frees a session while another runs one, which is what switching voices did. Every ONNX Runtime call now goes through one lock, and the last two session sets stay open, so switching back is instant. | crashed on about 1 in 15 voice switches → 0 crashes in a 24-switch stress test |
| **Small blocks + auto-tune.** 150 ms blocks by default (upstream: 500 ms, or 1500 ms on "high" smoothing). Slower GPUs step up a mode automatically. | the biggest single cut |
| **Self-correcting jitter buffer.** Headroom comes from the measured worst-case inference time, and delay left by a GPU stall is trimmed back out with a 5 ms crossfade. | upstream: every stall adds delay permanently |

Measured end to end with speech in and converted speech out, in a real-time simulation. RTX 4090,
6 diffusion steps, while Rainbow Six Siege used 55–86 % of the GPU:

| engine / setting | delay | underruns |
|---|---|---|
| upstream, default (0.5 s blocks) | 1348 ms | 28 |
| upstream, "high" smoothing, 12 steps | ≈2860 ms | – |
| **Quévox, `Game` profile, normal GPU priority** | **478 ms** | **0** |
| Quévox, `Quality`, `Fast`, REALTIME priority | 327 ms | 0 |
| Quévox, `Ultra` | 282 ms | 12 (recovered) |
| Quévox, `Fast`, 12 steps | 359 ms | 2 |

Quality is unchanged. Speaker similarity to the target is 0.916 for both engines. Express output
differs from upstream's by 0.04 log-mel L1, while two upstream runs with different noise seeds
differ by 0.49.

**Reproduce:** run `python tools/e2e_latency.py express fast 6 game`, `python tools/gpu_load.py`,
`python tools/parity.py 0.15 6`, `python tools/quality_sweep.py` and `python tools/switch_stress.py`.

**Options:**
- Use the classic engine with `--classic` on the CLI, or `"express": false` in a voice file.
- `"turbo_content": true` in a voice file runs Whisper on the window plus 5 s. It's about 8 ms faster, with slightly different features.
- `"auto_tune": false` in a voice file turns off the automatic mode step-up.
- *Settings → GPU priority*: `normal` (default), `high` or `realtime`. On the CLI, use `--profile game|balanced|quality`.

> **Gaming tip:** cap your game's frame rate, for example at your monitor's refresh rate. An
> uncapped game takes every GPU cycle and leaves less time for your voice.

### Classic effects (RTX 5070 Laptop, 48 kHz)

| voice | CPU/GPU load (real-time factor) | algorithmic latency |
|---|---|---|
| radio, telephone | 0.002 | 0 ms |
| deep, male↔female, auto-tune | ≈0.02 | 43 ms |
| cave, demon, ghost (convolution reverb) | 0.08–0.12 | 0–43 ms |

## Custom voices

Drop a `.json` file into `%APPDATA%\Quevox\voices\` and it shows up in the voice grid:

```json
{
  "name": "Haunted Radio",
  "category": "my voices",
  "chain": [
    {"type": "FormantPitchShifter", "params": {"semitones": -3, "formant_semitones": -2}},
    {"type": "Biquad", "params": {"kind": "bandpass", "freq": 1500, "q": 0.8}},
    {"type": "RingModulation", "params": {"freq": {"lfo": {"rate": 0.5, "min": 20, "max": 60}}, "mix": 0.4}},
    {"type": "ConvolutionReverb", "params": {"decay_s": 2.5, "mix": 0.35}}
  ]
}
```

**Node types:**
- **Filters and dynamics:** Gain, Biquad, ParametricEQ, NoiseGate, Compressor, SoftLimiter.
- **Pitch:** PitchShift, FormantPitchShifter (which also does auto-tune).
- **Colour:** Vocoder, Whisperize, Distortion, Bitcrusher, RingModulation, Tremolo, Oscillator.
- **Time and space:** Delay, ModDelay, ConvolutionReverb.
- **Routing:** Parallel (latency-aligned branches).

Any number can be modulated with `lfo`, `random` or `sequence`. See
[`quevox/dsp/nodes.py`](quevox/dsp/nodes.py) for every parameter.

## Command line

```powershell
python -m quevox voices                                 # list voices
python -m quevox live -v my-announcer --latency fast    # live, no window
python -m quevox convert in.wav out.wav -v demon        # offline
python -m quevox doctor                                 # audio routing report
```

## For developers

```
quevox/
  ai/        express.py (low-latency engine), Seed-VC streaming, ONNX export + runtime
  dsp/       streaming STFT, effect nodes, JSON voice graphs + modulators
  audio/     PortAudio engine (mic → voice → soundboard → limiter → virtual mic + monitor), VB-CABLE setup
  ui/        desktop app: controller.py (logic), app.py (WebView2 window + JS bridge), web/ (HTML/CSS/JS)
  cli.py · settings.py · paths.py · winsys.py (priority, hotkeys, tray, autostart)
launcher/    install.ps1 + Quevox.cmd: venv + Desktop/Start-menu shortcuts for a source checkout
packaging/   PyInstaller spec, Inno Setup script, build / publish scripts
tools/       latency, parity and quality benchmarks; ui_preview.py (page with a fake backend), ui_screenshots.py
```

- **Tests:** `.venv\Scripts\python -m pytest`.
- **Work on the UI without audio:** `python tools/ui_preview.py`, then open http://127.0.0.1:8765. It uses a fake backend, so your mic and cable stay untouched.
- **Installer:** `python packaging/build.py` builds `Quevox.exe` and the setup program (needs PyInstaller and Inno Setup 6).
- **PyTorch path:** a full developer install (`pip install -r requirements.txt` plus PyTorch with CUDA) adds the PyTorch voices and `python -m quevox export-onnx`.

## Responsible use

AI voices can imitate real people. Only convert to voices you have permission to use, and
don't use Quévox to deceive, harass or impersonate anyone.

## License and credits

Quévox is a derivative of **[VoxShift](https://github.com/Metrix187/voxshift) by
[Metrix187](https://github.com/Metrix187)**, and both are licensed under **GPL-3.0**
([LICENSE](LICENSE)). VoxShift's history is preserved in this repository. Quévox adds the
Express engine (`quevox/ai/express.py` and related changes), the WebView2 interface
(`quevox/ui/`), the launcher and the new branding.

**Privacy:** Quévox only goes online when you ask it to: to download the AI voice pack
(from VoxShift's GitHub releases) and the VB-CABLE driver (from vb-audio.com).

**Third-party components** (full list and model licenses in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)):
- AI voice conversion: [Seed-VC](https://github.com/Plachtaa/seed-vc) (GPL-3.0).
- Vocoder: [BigVGAN](https://github.com/NVIDIA/BigVGAN) (MIT).
- Content encoder: [Whisper](https://huggingface.co/openai/whisper-small) (Apache-2.0).
- Speaker embedding: [CAMPPlus](https://huggingface.co/funasr/campplus) (Apache-2.0).
- Window: [pywebview](https://github.com/r0x0r/pywebview) on Microsoft Edge WebView2 (BSD-3).
- Virtual microphone: [VB-CABLE](https://vb-audio.com/Cable/), donationware by VB-Audio. It's downloaded from their site, not redistributed.
