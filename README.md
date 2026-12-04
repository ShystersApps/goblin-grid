# Goblin Grid

*A goblin-run light show for the Akai APC mini mk2.*

![The Goblin Grid window, with the live preview of the pads](docs/screenshot.png)

<img src="docs/lightshow.gif" width="300" alt="Goblin Grid visualizers on the 8x8 pads">

*The window, and a few of the visualizers as rendered for the pads (demo audio).*

Goblin Grid turns the 8x8 pads of an **Akai APC mini mk2** into a sound-reactive light show, a clock, a PC monitor and a per-app volume mixer. The goblins listen to whatever your PC is playing (or your microphone), do the maths, and paint the pads in true 24-bit colour at 30 frames per second. A small goblin-themed window shows a live preview of the pads, so you can play with it even when the APC is not plugged in.

Not affiliated with Akai. Windows 10/11 only.

## Features
- 9 sound visualizers, plus clock, PC stats and mixer modes
- True RGB on every pad (not just the built-in palette), gamma-corrected, brightness and sensitivity sliders
- React to **Outputs** (what your PC plays), **Inputs** (mic / line-in) or **Both**
- Auto-rotate through the visualizers you pick
- Faders always control the mixer: faders 1-8 = app volumes, fader 9 = master volume (soft takeover, so nothing jumps)
- Steps aside automatically when a music app (Ableton Live, FL Studio, REAPER...) wants the APC, and comes back afterwards
- Optional Voicemeeter support; starts with Windows if you want
- Nothing leaves your PC

## Modes

| # | Mode | What it does |
|---|------|--------------|
| 1 | ember_ice | Spectrum bars in an ember-to-ice gradient with falling peak caps |
| 2 | tide | A glowing core that breathes with loudness; beats send out rings |
| 3 | rainbow | Mirrored rainbow bars that flow and flash on beats |
| 4 | fireworks | Beats launch rockets that burst into sparks; treble twinkles |
| 5 | cauldron | Goblin-green bubbles rise from a glowing brew; beats pop them |
| 6 | waterfall | A scrolling spectrogram in black, purple, magenta, orange, yellow-white |
| 7 | lightning | A stormy sky; treble hits fork a jagged bolt, big beats flash the grid |
| 8 | scope | A real oscilloscope: the live waveform as a phosphor-green trace |
| 9 | hoard | Gold coins rain per frequency band and stack into piles; beats make them jump |
| 10 | clock | Digits, binary or ring clock (pick the style in `settings.json`: `clock_style`) |
| 11 | pc_stats | 8 bars: CPU, busiest core, RAM, commit, GPU, disk, network down, network up |
| 12 | mixer | Per-app meters (8 apps, each its own colour) with a marker at each app's volume |

## Controls

| Control | Action |
|---|---|
| Scene 1 / Scene 2 | Previous / next mode |
| Scene 3 | Toggle auto-rotate |
| Scene 4 / 5 / 6 | Clock / PC stats / Mixer |
| Scene 7 | Back to the last visualizer |
| Scene 8 | Blackout / pause (blinks while paused) |
| Shift + pad | Jump to mode *n*; pads count row by row from the top-left (pad 1 = ember_ice ... pad 12 = mixer) |
| Faders 1-8 | Volume of the app in that mixer column (works in every mode) |
| Fader 9 | Master volume |
| Track buttons 1-8 | Light shows the current mode (modes 1-8 solid, modes 9-12 blink on track 1-4) |

Auto-rotate only moves between visualizers; if you pick the clock, stats or mixer it stays there.

## Audio sources

Pick them in the window. Everything here is **capture only**: Goblin Grid never plays, routes or changes your audio.

- **React to: Outputs** (default) - loopback of an output device. Choose *Windows default* (it follows when you switch speakers or headphones) or a specific device.
- **React to: Inputs** - a recording device such as a mic or line-in. *Windows default* is your default recording device.
- **React to: Both** - mixes the two. Each side is auto-gained separately, so a quiet mic still shows up next to loud music.
- **Voicemeeter (optional)** - appears in the Output list only if Voicemeeter is installed. Pick a bus (A1...). The spectrum comes from loopback of the virtual strips routed to that bus, the loudness from the bus meter.

If numpy, PyAudioWPatch or Voicemeeter are missing, the window says so in plain words instead of crashing.

## Step aside for music apps

Windows lets only one program use a MIDI port. So Goblin Grid checks the running programs every ~2 seconds. When one from the list (default: Ableton Live, FL Studio, Bitwig, REAPER, Cubase, Studio One, Reason, Cakewalk, Traktor, Serato, Resolume, Mixxx, VirtualDJ) appears, it clears the pads, **releases the APC** and tells you ("The goblins have stepped aside for ..."). Edit the list in the window (comma separated, `*` wildcards allowed).

- **Come back automatically when the music app closes** (default on): when none is running and the APC can be opened again, Goblin Grid reconnects and resumes the last mode. If off, press **Take the APC back**.
- If the APC is not found, is unplugged, or is held by a program that is *not* on the list, Goblin Grid keeps retrying quietly every ~3 seconds and shows the status (or waits for **Retry** if auto-reconnect is off).

## Install

- **Installer:** download the latest installer from this project's GitHub Releases page and run it.
- **From source:** Python 3.11+ on Windows, then

```
pip install -r requirements.txt
python run_goblin_grid.py
```

Settings are saved to `%APPDATA%\Goblin Grid\settings.json`.

## Troubleshooting

- **"APC not found" / "Could not open the APC"** - close anything else using it (Ableton Live, other MIDI tools) or add that program to the step-aside list. Goblin Grid retries on its own.
- **Pads stay dark in Ableton** - that is by design: Goblin Grid let go of the APC so Live can use it. Close Live and it comes back (or press *Take the APC back*).
- **No reaction to music** - check the status line under "The goblins are listening". Make sure *React to* matches what you want, raise *Sensitivity*, and that sound is really playing on the chosen device.
- **Mixer shows few apps** - only apps that currently have an audio session on the default output appear.
- **Voicemeeter option missing** - it is only offered when `VoicemeeterRemote64.dll` is found. Only one program per process may log in; Goblin Grid shares a single session.

## Development

```
python -m unittest discover tests
```

The tests need no APC and no sound. See `docs/ARCHITECTURE.md`. Not hardware-tested on every Windows setup; reports welcome.

## Credits and links

Made by ShysApps (Bry Shy). MIT licensed.

- Discord: https://discord.gg/5e5CUZZHk
- GitHub: https://github.com/ShystersApps

Goblin Grid is free. If it makes your desk happier, you can [tip the goblins a coffee](https://buymeacoffee.com/shysapps). Totally optional.

Privacy: Goblin Grid has no network code (the coffee link in the window only opens your browser when you click it). Audio is analysed in memory and never stored or sent anywhere.
