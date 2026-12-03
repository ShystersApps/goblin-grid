# Changelog

## 0.1.0 - first release candidate
- 9 visualizers (ember_ice, tide, rainbow, fireworks, cauldron, waterfall, lightning, scope, hoard), clock, PC stats and per-app mixer.
- True 24-bit RGB on the pads (APC mini mk2 SysEx), 30 fps, frame diffing.
- Audio: React to outputs, inputs or both; Windows default or a chosen device; optional Voicemeeter bus.
- DAW guard: steps aside for music apps, auto-reconnects, quiet retry when the APC is missing.
- Goblin-themed tkinter window with live pad preview, settings in %APPDATA%\Goblin Grid.

## 0.1.0 - packaging hooks (no version bump)
- Hidden env overrides for packaging smoke tests: `GOBLIN_GRID_SETTINGS` (settings file path) and `GOBLIN_GRID_ALLOW_SECOND=1` (skip the single-instance mutex).
- Installer hand-off: `goblin_grid/installopts.py` applies `%APPDATA%\Goblin Grid\install-options.json` (startWithWindows) once per `writtenAt` stamp; new setting `applied_install_at`.
- Two new unit tests (44 total).
## 0.1.1
- Small "Tip the goblins a coffee" link in the window footer (opens Buy Me a Coffee in your browser only when clicked).
- Fixed a rare start-up crash when audio devices were scanned from two threads at once.
- Dark buttons now have readable text.
