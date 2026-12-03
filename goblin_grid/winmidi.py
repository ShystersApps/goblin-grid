"""Minimal WinMM MIDI I/O through ctypes (no third-party dependencies).

Only what the bridge needs: list ports, open input with a callback,
open output, send short messages and SysEx.
"""
from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes

winmm = ctypes.WinDLL("winmm")

MAXPNAMELEN = 32
CALLBACK_FUNCTION = 0x00030000
MIM_DATA = 0x3C3
MIM_LONGDATA = 0x3C4
MHDR_DONE = 0x1


class MIDIINCAPSW(ctypes.Structure):
    _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD),
                ("vDriverVersion", wintypes.UINT),
                ("szPname", wintypes.WCHAR * MAXPNAMELEN),
                ("dwSupport", wintypes.DWORD)]


class MIDIOUTCAPSW(ctypes.Structure):
    _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD),
                ("vDriverVersion", wintypes.UINT),
                ("szPname", wintypes.WCHAR * MAXPNAMELEN),
                ("wTechnology", wintypes.WORD), ("wVoices", wintypes.WORD),
                ("wNotes", wintypes.WORD), ("wChannelMask", wintypes.WORD),
                ("dwSupport", wintypes.DWORD)]


class MIDIHDR(ctypes.Structure):
    pass


MIDIHDR._fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wintypes.DWORD),
                    ("dwBytesRecorded", wintypes.DWORD), ("dwUser", ctypes.c_size_t),
                    ("dwFlags", wintypes.DWORD), ("lpNext", ctypes.POINTER(MIDIHDR)),
                    ("reserved", ctypes.c_size_t), ("dwOffset", wintypes.DWORD),
                    ("dwReserved", ctypes.c_size_t * 8)]

MidiInProc = ctypes.WINFUNCTYPE(None, wintypes.HANDLE, wintypes.UINT,
                                ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t)

winmm.midiInGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(MIDIINCAPSW), wintypes.UINT]
winmm.midiOutGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(MIDIOUTCAPSW), wintypes.UINT]
winmm.midiInOpen.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.UINT, MidiInProc,
                             ctypes.c_size_t, wintypes.DWORD]
winmm.midiOutOpen.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.UINT, ctypes.c_size_t,
                              ctypes.c_size_t, wintypes.DWORD]
for fn in ("midiInStart", "midiInStop", "midiInReset", "midiInClose",
           "midiOutReset", "midiOutClose"):
    getattr(winmm, fn).argtypes = [wintypes.HANDLE]
winmm.midiOutShortMsg.argtypes = [wintypes.HANDLE, wintypes.DWORD]
for fn in ("midiOutPrepareHeader", "midiOutUnprepareHeader", "midiOutLongMsg",
           "midiInPrepareHeader", "midiInUnprepareHeader", "midiInAddBuffer"):
    getattr(winmm, fn).argtypes = [wintypes.HANDLE, ctypes.POINTER(MIDIHDR), wintypes.UINT]


class MidiError(RuntimeError):
    pass


def _check(rc: int, what: str) -> None:
    if rc != 0:
        raise MidiError(f"{what} failed (MMRESULT {rc})")


def list_inputs() -> list[str]:
    out = []
    for i in range(winmm.midiInGetNumDevs()):
        caps = MIDIINCAPSW()
        winmm.midiInGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps))
        out.append(caps.szPname)
    return out


def list_outputs() -> list[str]:
    out = []
    for i in range(winmm.midiOutGetNumDevs()):
        caps = MIDIOUTCAPSW()
        winmm.midiOutGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps))
        out.append(caps.szPname)
    return out


def find_port(names: list[str], wanted: str, exclude: tuple[str, ...] = ()) -> int:
    """Index of the first port whose name equals `wanted` (case-insensitive),
    else the first that contains it and none of `exclude`."""
    w = wanted.lower()
    for i, n in enumerate(names):
        if n.lower() == w:
            return i
    for i, n in enumerate(names):
        nl = n.lower()
        if w in nl and not any(e.lower() in nl for e in exclude):
            return i
    raise MidiError(f"MIDI port '{wanted}' not found. Available: {names}")


class MidiOut:
    def __init__(self, index: int, name: str = ""):
        self.name = name
        self.handle = wintypes.HANDLE()
        self._lock = threading.Lock()
        _check(winmm.midiOutOpen(ctypes.byref(self.handle), index, 0, 0, 0), f"midiOutOpen({name})")

    def send(self, msg: bytes | list[int] | tuple[int, ...]) -> None:
        if not msg:
            return
        if msg[0] == 0xF0:
            self.send_sysex(bytes(msg))
            return
        word = 0
        for i, b in enumerate(msg[:3]):
            word |= (b & 0xFF) << (8 * i)
        with self._lock:
            winmm.midiOutShortMsg(self.handle, word)

    def send_sysex(self, data: bytes) -> None:
        buf = ctypes.create_string_buffer(data, len(data))
        hdr = MIDIHDR()
        hdr.lpData = ctypes.cast(buf, ctypes.c_void_p)
        hdr.dwBufferLength = len(data)
        hdr.dwBytesRecorded = len(data)
        size = ctypes.sizeof(hdr)
        with self._lock:
            _check(winmm.midiOutPrepareHeader(self.handle, ctypes.byref(hdr), size), "prepare")
            try:
                _check(winmm.midiOutLongMsg(self.handle, ctypes.byref(hdr), size), "longmsg")
                # Synchronous for most drivers; spin briefly until done.
                for _ in range(2000):
                    if hdr.dwFlags & MHDR_DONE:
                        break
                    threading.Event().wait(0.0005)
            finally:
                for _ in range(200):
                    if winmm.midiOutUnprepareHeader(self.handle, ctypes.byref(hdr), size) == 0:
                        break
                    threading.Event().wait(0.001)

    def close(self) -> None:
        if self.handle:
            winmm.midiOutReset(self.handle)
            winmm.midiOutClose(self.handle)
            self.handle = wintypes.HANDLE()


class MidiIn:
    """Input port; `callback(bytes)` is called on the WinMM thread for every
    short message and every complete SysEx. Keep the callback fast."""

    SYSEX_BUFS = 4
    SYSEX_SIZE = 1024

    def __init__(self, index: int, callback, name: str = ""):
        self.name = name
        self.callback = callback
        self.handle = wintypes.HANDLE()
        self._closing = False
        self._proc = MidiInProc(self._on_msg)  # keep a reference
        _check(winmm.midiInOpen(ctypes.byref(self.handle), index, self._proc, 0, CALLBACK_FUNCTION),
               f"midiInOpen({name})")
        self._bufs = []
        for _ in range(self.SYSEX_BUFS):
            buf = ctypes.create_string_buffer(self.SYSEX_SIZE)
            hdr = MIDIHDR()
            hdr.lpData = ctypes.cast(buf, ctypes.c_void_p)
            hdr.dwBufferLength = self.SYSEX_SIZE
            winmm.midiInPrepareHeader(self.handle, ctypes.byref(hdr), ctypes.sizeof(hdr))
            winmm.midiInAddBuffer(self.handle, ctypes.byref(hdr), ctypes.sizeof(hdr))
            self._bufs.append((buf, hdr))
        self._sysex_acc = bytearray()
        _check(winmm.midiInStart(self.handle), "midiInStart")

    def _on_msg(self, hmi, wmsg, inst, p1, p2):
        try:
            if wmsg == MIM_DATA:
                st = p1 & 0xFF
                d1 = (p1 >> 8) & 0xFF
                d2 = (p1 >> 16) & 0xFF
                hi = st & 0xF0
                n = 2 if hi in (0xC0, 0xD0) else 3
                if st >= 0xF8:
                    n = 1
                self.callback(bytes((st, d1, d2)[:n]))
            elif wmsg == MIM_LONGDATA:
                hdr = ctypes.cast(p1, ctypes.POINTER(MIDIHDR)).contents
                if hdr.dwBytesRecorded:
                    data = ctypes.string_at(hdr.lpData, hdr.dwBytesRecorded)
                    self._sysex_acc += data
                    if self._sysex_acc and self._sysex_acc[-1] == 0xF7:
                        msg = bytes(self._sysex_acc)
                        self._sysex_acc.clear()
                        self.callback(msg)
                if not self._closing:
                    winmm.midiInAddBuffer(self.handle, ctypes.byref(hdr), ctypes.sizeof(hdr))
        except Exception as exc:  # never raise into WinMM
            print(f"[winmidi] callback error on {self.name}: {exc}")

    def close(self) -> None:
        if self.handle:
            self._closing = True
            winmm.midiInStop(self.handle)
            winmm.midiInReset(self.handle)
            for buf, hdr in self._bufs:
                winmm.midiInUnprepareHeader(self.handle, ctypes.byref(hdr), ctypes.sizeof(hdr))
            winmm.midiInClose(self.handle)
            self.handle = wintypes.HANDLE()


if __name__ == "__main__":
    print("Inputs:");  [print(f"  {i}: {n}") for i, n in enumerate(list_inputs())]
    print("Outputs:"); [print(f"  {i}: {n}") for i, n in enumerate(list_outputs())]
