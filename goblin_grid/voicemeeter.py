"""Voicemeeter Remote API via the official VoicemeeterRemote64.dll (ctypes).

The DLL ships with Voicemeeter; its folder is read from the registry
(uninstall key), never hard-coded.
"""
from __future__ import annotations

import ctypes
import math
import os
import threading
import winreg
from ctypes import wintypes

KINDS = {1: "Voicemeeter", 2: "Voicemeeter Banana", 3: "Voicemeeter Potato"}
# (physical strips, virtual strips, physical buses, virtual buses)
LAYOUT = {1: (2, 1, 1, 1), 2: (3, 2, 3, 2), 3: (5, 3, 5, 3)}


def _dll_path() -> str:
    key = r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\VB:Voicemeeter {17359A74-1236-5467}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
            uninst, _ = winreg.QueryValueEx(k, "UninstallString")
            folder = os.path.dirname(uninst.strip('"'))
    except OSError:
        folder = os.path.join(os.environ.get("ProgramFiles(x86)", ""), "VB", "Voicemeeter")
    return os.path.join(folder, "VoicemeeterRemote64.dll")


class VoicemeeterError(RuntimeError):
    pass


class Voicemeeter:
    def __init__(self):
        path = _dll_path()
        if not os.path.exists(path):
            raise VoicemeeterError(f"VoicemeeterRemote64.dll not found ({path})")
        self.dll = ctypes.WinDLL(path)
        d = self.dll
        d.VBVMR_Login.restype = ctypes.c_long
        d.VBVMR_Logout.restype = ctypes.c_long
        d.VBVMR_GetVoicemeeterType.argtypes = [ctypes.POINTER(ctypes.c_long)]
        d.VBVMR_IsParametersDirty.restype = ctypes.c_long
        d.VBVMR_GetParameterFloat.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_float)]
        d.VBVMR_SetParameterFloat.argtypes = [ctypes.c_char_p, ctypes.c_float]
        d.VBVMR_GetParameterStringW.argtypes = [ctypes.c_char_p, ctypes.c_wchar_p]
        d.VBVMR_GetLevel.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.POINTER(ctypes.c_float)]
        self.lock = threading.Lock()
        self.logged_in = False
        self.kind = 0

    # -- session --
    def login(self) -> None:
        rc = self.dll.VBVMR_Login()
        if rc < 0:
            raise VoicemeeterError(f"VBVMR_Login failed ({rc})")
        if rc == 1:
            raise VoicemeeterError("Voicemeeter is not running (login rc=1)")
        self.logged_in = True
        t = ctypes.c_long()
        if self.dll.VBVMR_GetVoicemeeterType(ctypes.byref(t)) != 0:
            raise VoicemeeterError("could not read Voicemeeter type")
        self.kind = t.value
        self.dirty()  # first call primes the parameter cache

    def logout(self) -> None:
        if self.logged_in:
            self.dll.VBVMR_Logout()
            self.logged_in = False

    def __enter__(self):
        self.login()
        return self

    def __exit__(self, *exc):
        self.logout()

    @property
    def kind_name(self) -> str:
        return KINDS.get(self.kind, f"unknown({self.kind})")

    @property
    def layout(self) -> tuple[int, int, int, int]:
        return LAYOUT.get(self.kind, (0, 0, 0, 0))

    @property
    def n_strips(self) -> int:
        a, b, _, _ = self.layout
        return a + b

    @property
    def n_buses(self) -> int:
        _, _, c, d = self.layout
        return c + d

    # -- parameters --
    def dirty(self) -> bool:
        with self.lock:
            return self.dll.VBVMR_IsParametersDirty() == 1

    def get(self, name: str) -> float:
        v = ctypes.c_float()
        with self.lock:
            rc = self.dll.VBVMR_GetParameterFloat(name.encode(), ctypes.byref(v))
        if rc != 0:
            raise VoicemeeterError(f"get {name} failed ({rc})")
        return v.value

    def get_str(self, name: str) -> str:
        buf = ctypes.create_unicode_buffer(512)
        with self.lock:
            rc = self.dll.VBVMR_GetParameterStringW(name.encode(), buf)
        if rc != 0:
            raise VoicemeeterError(f"get_str {name} failed ({rc})")
        return buf.value

    def set(self, name: str, value: float) -> None:
        with self.lock:
            rc = self.dll.VBVMR_SetParameterFloat(name.encode(), ctypes.c_float(value))
        if rc != 0:
            raise VoicemeeterError(f"set {name} failed ({rc})")

    # -- levels --
    def _level(self, typ: int, ch: int) -> float:
        v = ctypes.c_float()
        with self.lock:
            rc = self.dll.VBVMR_GetLevel(typ, ch, ctypes.byref(v))
        return v.value if rc == 0 else 0.0

    def _strip_channels(self, i: int) -> range:
        phys, _, _, _ = self.layout
        if i < phys:
            return range(i * 2, i * 2 + 2)
        base = phys * 2 + (i - phys) * 8
        return range(base, base + 8)

    def strip_level(self, i: int, post_fader: bool = True) -> float:
        """Peak linear amplitude (1.0 = 0 dBFS) of a strip; 1 = post-fader."""
        typ = 1 if post_fader else 0
        return max((self._level(typ, c) for c in self._strip_channels(i)), default=0.0)

    def bus_level(self, i: int) -> float:
        return max((self._level(3, c) for c in range(i * 8, i * 8 + 8)), default=0.0)

    def level(self, target: str) -> float:
        kind, idx = parse_target(target)
        return self.strip_level(idx) if kind == "Strip" else self.bus_level(idx)


def parse_target(t: str) -> tuple[str, int]:
    """'Strip[2]' or 'Strip[2].Gain' -> ('Strip', 2)."""
    head = t.split(".")[0]
    kind, _, rest = head.partition("[")
    if kind not in ("Strip", "Bus") or not rest.endswith("]"):
        raise ValueError(f"bad target {t!r}; expected Strip[n] or Bus[n]")
    return kind, int(rest[:-1])


def to_db(lin: float) -> float:
    return -200.0 if lin <= 1e-10 else 20.0 * math.log10(lin)


# ---- one shared session per process (VBVMR_Login only works once) -----------
_shared: Voicemeeter | None = None
_shared_lock = threading.Lock()


def dll_available() -> bool:
    try:
        return os.path.exists(_dll_path())
    except Exception:
        return False


def shared_session() -> Voicemeeter:
    """Login once and reuse. Raises VoicemeeterError when unavailable."""
    global _shared
    with _shared_lock:
        if _shared is not None and _shared.logged_in:
            return _shared
        vm = Voicemeeter()
        vm.login()
        _shared = vm
        return vm


def close_shared() -> None:
    global _shared
    with _shared_lock:
        if _shared is not None:
            try:
                _shared.logout()
            except Exception:
                pass
            _shared = None
