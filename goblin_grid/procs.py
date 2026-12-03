"""Running-process names via the Windows Toolhelp API (stdlib ctypes) + pattern match."""
from __future__ import annotations

import ctypes
import fnmatch
from ctypes import wintypes

TH32CS_SNAPPROCESS = 0x2


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]


def list_processes() -> list[str]:
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == wintypes.HANDLE(-1).value:
        return []
    names = []
    try:
        e = PROCESSENTRY32W()
        e.dwSize = ctypes.sizeof(e)
        ok = k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            names.append(e.szExeFile)
            ok = k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        k32.CloseHandle(snap)
    return names


def match_running(patterns: list[str], names: list[str]) -> str | None:
    """First running process matching a wildcard pattern (case-insensitive), else None."""
    low = [n.lower() for n in names]
    for pat in patterns:
        p = pat.strip().lower()
        if not p:
            continue
        for n in low:
            if fnmatch.fnmatchcase(n, p):
                return n
    return None


def friendly(exe: str) -> str:
    """'ableton live 12 suite.exe' -> 'Ableton Live 12 Suite'."""
    base = exe[:-4] if exe.lower().endswith(".exe") else exe
    return " ".join(w.capitalize() if w.islower() else w for w in base.split())
