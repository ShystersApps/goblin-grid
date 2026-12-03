# Architecture (short)

- `engine.py` runs a 30 fps loop on a background thread: audio features -> active mode -> `Canvas` (8x8 float RGB) -> `to_device` (gamma 2.2 + brightness) -> `LedRenderer` (sends only changed pads as true-RGB SysEx).
- `audio.py`: capture streams (WASAPI loopback for outputs, normal WASAPI input for inputs) fill ring buffers on PyAudio's thread; `poll()` analyses on the engine thread (8 log bands, auto-gain, beat flux, a 32-point trigger-stabilised waveform for the scope). `combine()` auto-gains each source separately before mixing.
- `visualizer.py`: one class holds shared analysis state; each mode is a `_draw_<name>` method.
- `device.py` is the only code that opens the APC MIDI ports. `engine.py` owns the link state machine (connected / aside / searching / manual), fed by `DawGuard` (process list every ~2 s).
- Everything hardware-, audio- and process-related is injectable; `tests/fakes.py` has the fakes, so `python -m unittest discover tests` needs no APC and no sound.
- Voicemeeter is optional and uses one shared login per process (`voicemeeter.shared_session`).
