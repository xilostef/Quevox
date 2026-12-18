<p align="center"><img src="voxshift/assets/voxshift.png" width="96" alt="VoxShift"></p>

# Quévox

**Quévox is a low-latency real-time voice changer for Windows, built on
[VoxShift](https://github.com/Metrix187/voxshift) by
[Metrix187](https://github.com/Metrix187).** It keeps the VoxShift app, voices
and AI voice pack, and rebuilds the AI voice engine: you hear the converted voice
in **about 0.3 s instead of 1–3 s**, and it stays that way while a game is
hammering the GPU. See [Express engine](#express-engine) for what changed and the
measurements.

> **Credit:** everything except the express engine and its supporting changes is
> VoxShift's work, by Metrix187, licensed GPL-3.0. Quévox is a derivative under
> the same license, and the full VoxShift commit history is kept in this repository.
> Inside the code and app the program is still called VoxShift (package
> `voxshift`); only this repository is renamed.

<p align="center">
<a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0-blue" alt="GPL-3.0"></a>
</p>

**VoxShift is a free, open-source real-time voice changer for Windows and an
alternative to commercial voice changers.** It offers the features you'd
expect from those apps:
* Live voice effects
* AI voice conversion
* A soundboard
* A virtual microphone for Discord, OBS and games
* Hotkeys and a tray icon

Everything runs locally on your PC. There's no account, subscription or
telemetry.

<p align="center"><img src="docs/screenshot-ai-voice.png" width="760" alt="VoxShift with an AI voice: quality, smoothing, pitch and formant controls"></p>

**Hear it** (6-second clips of a synthetic test voice): [original](docs/samples/original.wav) → [robot](docs/samples/robot.wav) · [demon](docs/samples/demon.wav) · [deep](docs/samples/deep.wav) · [male to female](docs/samples/male-to-female.wav). AI voice: [target voice](docs/samples/ai-target.wav) → [the original converted to it](docs/samples/ai-clone.wav).

If VoxShift is useful to you, a star helps other people find it.

## Download

> Quévox has no installer of its own yet: run it from source (see
> [Build from source](#build-from-source)). The installers below are upstream
> VoxShift's, from [its Releases page](https://github.com/Metrix187/voxshift/releases/latest),
> and have the original (slower) AI engine. Its AI voice pack is the same one Quévox uses.

Get **`VoxShift-Setup-<version>.exe`** (about 60 MB) from
[VoxShift's Releases](https://github.com/Metrix187/voxshift/releases/latest) and run it.

For a PC with no internet, or to keep a full copy, take
**`VoxShift-Setup-<version>-offline.exe`** (about 880 MB) instead. It has the
AI voices built in.

The standard installer is a web installer:

* **Per-user install.** It goes into `%LOCALAPPDATA%\Programs\VoxShift`, with shortcuts and an uninstaller. The app itself needs no admin rights.
* **AI voices.** Leave **"Download AI voices now"** checked to fetch the 820 MB AI voice pack during setup. It comes in 25 MB pieces, and each one is SHA-256 checked. If you skip it, the app offers the download the first time you use an AI voice, and it resumes if interrupted.
* **Virtual microphone.** Leave **"Install the virtual microphone"** checked. Setup downloads the free [VB-CABLE](https://vb-audio.com/Cable/) driver from vb-audio.com and only runs it if VB-Audio's code signature checks out. Approve the two Windows prompts (admin + driver), once.
* In Discord, OBS or your game, choose **CABLE Output (VB-Audio Virtual Cable)** as the microphone.

> The installer isn't code-signed yet, so Windows SmartScreen may say
> "unrecognized app". Choose **More info → Run anyway**.

## Features

- [x] **20 real-time voices**: robot, demon, deep, chipmunk, male↔female, radio, telephone, megaphone, cave, alien, ghost, auto-tune and more.
- [x] **AI voices from your own recording.** Click **New AI voice**, then pick a clip or record 10 s of someone talking. It uses Seed-VC (Whisper encoder → diffusion transformer → BigVGAN) running locally on ONNX Runtime + DirectML, so it works on any DirectX 12 GPU.
  * **Quality (diffusion steps)**: more steps sound cleaner, with diminishing returns past about 10–15. Each step costs GPU time, so if the voice starts stuttering, lower it or raise smoothing. 6–8 is a good start; up to 30 is allowed.
  * **Latency**: `ultra` / `fast` (default) / `balanced` / `smooth` / `studio`. Lower modes convert in smaller chunks (100 ms … 600 ms) for less delay; higher ones give the model bigger chunks and a peek at what you say next, which is steadier for recording. If your GPU can't keep up with the chosen mode, VoxShift steps up on its own and says so in the status bar, which also shows the total delay. CLI: `--latency`, or `--block-time` and `--lookahead`.
  * **Pitch** and **Formant (voice size)**: move the converted voice up or down in half-semitone steps while you talk, for example a cloned voice a little deeper or smaller. Each AI voice remembers its own setting; anything but 0 adds about 45 ms. CLI: `--pitch` and `--formant`; in a voice file: `pitch_semitones`, `formant_semitones`.
- [x] **Soundboard**: point it at a folder of sounds and they mix into your mic.
- [x] **Virtual microphone** (VB-CABLE), plus **hear myself** monitoring on your headphones.
- [x] **Global hotkeys**: <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>F9</kbd> voice changer · <kbd>F10</kbd> hear myself · <kbd>F11</kbd> mute mic · <kbd>F12</kbd> stop sounds. You can change them in Settings.
- [x] **Tray icon**, start with Windows, remembers your devices and last voice.
- [x] **Make your own voices**: every effect is a small JSON file of DSP nodes. See [Custom voices](#custom-voices).
- [x] **100 % offline and private**: no account, no telemetry, no cloud processing.
- [x] **Command line** too: `voxshift-cli convert in.wav out.wav -v demon`.

## Other apps can't hear you?

VoxShift plays your changed voice into **CABLE Input**, and other apps pick it
up from **CABLE Output**. If Discord, OBS or a game hears nothing, or hears
your normal voice, check these in order:

1. **In the other app, the microphone must be `CABLE Output (VB-Audio Virtual Cable)`**, not "Default" and not your real microphone. In Discord that's *User Settings → Voice & Video → Input Device*.
2. **In VoxShift, *Settings → Audio → Voice output* must be `virtual`.** If it points at your speakers or headset you hear the voice yourself, but nothing reaches other apps. To listen to yourself, switch on **Hear myself** instead.
3. **VoxShift's status bar** (bottom of the window) should read *In Discord/OBS/games pick the microphone "CABLE Output …"*. The **Voice changer** switch must be on and **Mute mic** off, and VoxShift has to keep running (closing the window leaves it in the tray).
4. ***Settings → Virtual microphone → Test virtual microphone*** plays a tone through the cable and says whether it arrived.
5. **In Windows sound settings**, your real speakers and microphone should be the default devices, not the CABLE ones. Installing an audio driver can change the defaults.
6. In Discord, if the meter moves in VoxShift but not in Discord, turn off *Noise Suppression* and *Automatically determine input sensitivity* to rule them out.

Still stuck? Run `voxshift-cli doctor` in the install folder (or
*Settings → Virtual microphone → Copy diagnostics*) and paste the output
into an [issue](../../issues). It lists your audio devices, where the voice
is going and what looks wrong; it contains no personal data.

## How it compares

| | **VoxShift** | Typical commercial voice changer |
|---|:---:|:---:|
| Price | ✅ Free | 💲 Free tier + subscription |
| Open source | ✅ | ❌ |
| Account required | ✅ No | ❌ Usually |
| Works offline | ✅ Fully | ⚠️ Often needs sign-in / online voice library |
| Telemetry / analytics | ✅ None | ⚠️ Common |
| Real-time voice effects | ✅ 20 built in | ✅ Usually hundreds |
| AI voice from your own recording | ✅ Local, unlimited | ⚠️ Often paid or cloud |
| Make / edit your own effects | ✅ JSON voice graphs | ⚠️ Limited |
| Soundboard | ✅ | ✅ |
| Virtual microphone | ✅ via free VB-CABLE | ✅ own driver |
| Hotkeys + tray | ✅ | ✅ |
| macOS | ❌ (Windows app; the CLI runs elsewhere) | ⚠️ Varies |

**Where commercial apps are still ahead:**
* They have much bigger, professionally designed voice libraries.
* Their virtual mic needs no separate driver install.
* Their AI voices can lag less still. VoxShift Express's AI voices lag about 0.3 s on DirectML (upstream VoxShift: about 1 s), while its regular effects stay under 100 ms.
* Their UIs are more polished.

Pull requests welcome.

## Measured (RTX 5070 Laptop, 48 kHz)

| voice | CPU/GPU load (real-time factor) | algorithmic latency |
|---|---|---|
| radio, telephone | 0.002 | 0 ms |
| deep, male↔female, auto-tune | ≈0.02 | 43 ms |
| cave, demon, ghost (convolution reverb) | 0.08–0.12 | 0–43 ms |
| AI voice, upstream engine, DirectML, 6 steps, 0.5 s blocks | 0.45–0.79 | ≈1.1 s end to end |
| AI voice, **express engine**, DirectML, 6 steps, 0.16 s blocks | 0.35–0.40 | **≈0.33 s end to end** |

AI quality was measured as speaker similarity to the target recording
(CAMPPlus embeddings, 0–1):

| clip | similarity |
|---|---|
| your own voice, unconverted | 0.45 |
| VoxShift's AI voice | 0.81 |
| two halves of the same target recording | 0.85 |

## Express engine

The AI voice runs the same Seed-VC networks and weights as upstream VoxShift
(Whisper encoder → diffusion transformer → BigVGAN). The delay came from how
they were driven, not from Python: the GPU work is the cost, and Python's
share of it is well under 1 ms per block. So the fix is in
[`voxshift/ai/express.py`](voxshift/ai/express.py):

| change | effect |
|---|---|
| **Static-shape GPU graphs.** Every network is opened with its batch and sequence length pinned to the stream's exact sizes, so ONNX Runtime folds about 2000 shape ops and DirectML compiles one fused graph. | DiT step 15 → 5.6 ms, vocoder 31 → 18 ms (RTX 4090) |
| **Fused diffusion solver.** All N Euler / guidance steps are one ONNX graph (weights shared), so a block is one GPU submission instead of N round trips. Bit-identical output. | ~10 % faster, less jitter; much better under game load |
| **Windowed Whisper front-end.** Upstream computes the 30 s log-mel of a 3 s window every block; only the frames that touch audio are computed now (bit-identical). | 16 ms → 1 ms per block |
| **Trimmed vocoder.** BigVGAN renders only the mel frames that are played (+ 0.25 s left context). | ~10 % less vocoder work, same output |
| **Realtime GPU priority.** `D3DKMTSetProcessSchedulingPriorityClass(REALTIME)` (what OBS does) plus HIGH CPU priority and an MMCSS "Pro Audio" worker thread. | With Rainbow Six Siege holding the GPU at ~60 %: 145–230 ms → **57 ms** per block |
| **Small blocks + auto-tune.** 160 ms blocks by default (upstream: 500 ms; "high" smoothing: 1500 ms); steps up automatically on slower GPUs. | the biggest single cut in delay |
| **Self-correcting jitter buffer.** Headroom is sized from the measured worst-case inference time instead of a fixed fraction of the block, and delay left behind by a GPU stall is trimmed back out (5 ms crossfade) instead of staying for the rest of the call. | upstream: every stall adds delay permanently |

Measured end to end (speech in → converted speech out, real-time simulation, RTX 4090,
6 diffusion steps, while Rainbow Six Siege used 55–86 % of the GPU):

| engine / setting | delay | underruns |
|---|---|---|
| upstream, default (0.5 s blocks) | 1348 ms | 28 |
| upstream, "high" smoothing, 12 steps | ≈2860 ms | – |
| **express, `fast`** | **327 ms** | **0** |
| express, `ultra` | 282 ms | 12 (recovered) |
| express, `fast`, 12 steps | 359 ms | 2 |

Quality is unchanged: on the sample clip, speaker similarity to the target is 0.916 for
both engines, and the express output differs from upstream's by 0.04 log-mel L1, against
0.49 between two upstream runs with different noise seeds.

Reproduce: `python tools/e2e_latency.py express fast 6`, `python tools/parity.py 0.15 6`,
`python tools/quality_sweep.py`. Classic engine: `--classic` on the CLI, or
`"express": false` in a voice file. Options in a voice file: `"turbo_content": true`
(Whisper on the audio window + 5 s instead of 30 s; ~8 ms faster, slightly different
features), `"auto_tune": false`. `gpu_priority` in settings.json: `realtime` (default),
`high` or `normal`.

**Tip for gaming:** cap your game's frame rate (e.g. at your monitor's refresh rate). An
uncapped game takes every GPU cycle, which leaves less time for the voice.

## Custom voices

Put a `.json` file in `%APPDATA%\VoxShift\voices\` and it appears in the
voice list:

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

Available node types:
* **Filters and dynamics:** Gain, Biquad, ParametricEQ, NoiseGate, Compressor, SoftLimiter.
* **Pitch:** PitchShift, FormantPitchShifter (also does auto-tune).
* **Colour:** Vocoder, Whisperize, Distortion, Bitcrusher, RingModulation, Tremolo, Oscillator.
* **Time and space:** Delay, ModDelay, ConvolutionReverb.
* **Routing:** Parallel (latency-aligned branches).

Any numeric parameter can be modulated with `lfo`, `random` or `sequence`.
See `voxshift/dsp/nodes.py` for every parameter.

## Build from source

You need Python 3.12. An NVIDIA GPU is only needed for the PyTorch developer
path.

```bash
git clone --recurse-submodules https://github.com/xilostef/Quevox.git
cd Quevox
python -m venv .venv
.venv\Scripts\python -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu128
.venv\Scripts\python -m pip install -r requirements.txt pyinstaller pystray pillow sv-ttk
.venv\Scripts\python -m voxshift export-onnx      # downloads the open weights, writes models/onnx (~1.2 GB)
.venv\Scripts\python packaging/build.py           # app + web installer + AI voice pack chunks (needs Inno Setup 6)
.venv\Scripts\python -m pytest                     # 46 tests
```

`build.py --bundle-models` makes an offline installer (about 880 MB)
instead. `packaging/publish.py --models` and `--app` upload the voice pack
and installer to GitHub releases. They go one file at a time with retries,
and files already uploaded are skipped.

Official releases are built by GitHub Actions
([`.github/workflows/release.yml`](.github/workflows/release.yml)) from
`packaging/requirements-build.txt` and the published AI voice pack, so no
PyTorch is involved. The workflow signs the executables and installers
(see [Code signing policy](#code-signing-policy)) and publishes the release
with the notes in `packaging/notes/<version>.md`.

`packaging/build_msix.py` packs the same app folder as an MSIX for the
Microsoft Store, which signs the package itself. Store rules don't let an app
install drivers, so a Store copy of VoxShift doesn't set up VB-CABLE for you:
it opens vb-audio.com instead. It is not in the Store yet.

The developer install can also run the AI voices in PyTorch with a CUDA-graph
solver (`ai-whisper-small`, `ai-realtime`). These have lower latency on
NVIDIA GPUs.

```
voxshift/
  dsp/       streaming STFT, effect nodes, JSON voice graphs + modulators
  ai/        Seed-VC streaming (PyTorch), ONNX export, ONNX Runtime + numpy backend
  audio/     PortAudio engine (mic -> voice -> soundboard -> limiter -> virtual mic + monitor), cable setup
  gui.py     desktop app · cli.py command line · settings/paths/winsys: app plumbing
packaging/   PyInstaller spec, Inno Setup script, build.py / publish.py, release notes, SignPath configs
```

## Responsible use

AI voices can imitate real people. Only convert to voices you have permission
to use, and don't use VoxShift to deceive, harass or impersonate anyone.

## Code signing policy

Free code signing provided by [SignPath.io](https://about.signpath.io),
certificate by [SignPath Foundation](https://signpath.org).

* Committers and reviewers: [Metrix187](https://github.com/Metrix187)
* Approvers: [Metrix187](https://github.com/Metrix187)

Only VoxShift's own files are signed: `VoxShift.exe`, `voxshift-cli.exe` and
the two setup programs. They are built from this repository by GitHub Actions,
and every release is approved by hand before it is signed. Third-party
libraries bundled with the app (listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)) keep their own signatures.
Signing starts with the first release after SignPath approves the project;
earlier installers are unsigned.

**Privacy:** This program will not transfer any information to other networked
systems unless specifically requested by the user or the person installing or
operating it. VoxShift only goes online when you ask it to: setup and the app
download the AI voice pack from this repository's GitHub releases, and setup
downloads the VB-CABLE driver from vb-audio.com if you leave that box checked.
Those downloads fall under
[GitHub's privacy statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement)
and VB-Audio's own terms.

## License and credits

Quévox is based on [VoxShift](https://github.com/Metrix187/voxshift) by
[Metrix187](https://github.com/Metrix187); the express engine
(`voxshift/ai/express.py` and the related changes) was added in Quévox.
Both are licensed under **GPL-3.0**. Third-party components and model
licenses are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
* AI voice conversion: [Seed-VC](https://github.com/Plachtaa/seed-vc) (GPL-3.0).
* Vocoder: [BigVGAN](https://github.com/NVIDIA/BigVGAN) (MIT).
* Content encoder: [Whisper](https://huggingface.co/openai/whisper-small) (Apache-2.0).
* Speaker embedding: [CAMPPlus](https://huggingface.co/funasr/campplus) (Apache-2.0).
* Virtual microphone: [VB-CABLE](https://vb-audio.com/Cable/), donationware by VB-Audio, downloaded from their site and not redistributed.
