"""PC stats: 8 colour bars from Windows' own performance counters (PDH, built in).

Columns, left -> right:
  0 CPU total %   1 busiest CPU core %   2 RAM used %   3 commit charge %
  4 GPU 3D %      5 disk busy %          6 network down 7 network up
Network bars are logarithmic: 1 pad ~ 1 KB/s ... 8 pads ~ 100 MB/s.
"""
from __future__ import annotations

import ctypes
import math
from ctypes import wintypes

from .surface import Canvas

PDH_FMT_DOUBLE = 0x00000200
PDH_FMT_NOCAP100 = 0x00008000
COLUMNS = ["CPU", "CPU busiest core", "RAM", "Commit", "GPU", "Disk", "Net down", "Net up"]
COLORS = ["green", "lime", "sky", "blue", "purple", "orange", "cyan", "pink"]


class _FMT(ctypes.Structure):
    _fields_ = [("CStatus", wintypes.DWORD), ("doubleValue", ctypes.c_double)]


class _ITEM(ctypes.Structure):
    _fields_ = [("szName", ctypes.c_wchar_p), ("FmtValue", _FMT)]


class _MEM(ctypes.Structure):
    _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


class Pdh:
    COUNTERS = {
        "cpu": r"\Processor(_Total)\% Processor Time",
        "cores": r"\Processor(*)\% Processor Time",
        "gpu": r"\GPU Engine(*engtype_3D)\Utilization Percentage",
        "disk": r"\PhysicalDisk(_Total)\% Idle Time",
        "down": r"\Network Interface(*)\Bytes Received/sec",
        "up": r"\Network Interface(*)\Bytes Sent/sec",
    }

    def __init__(self):
        self.pdh = ctypes.WinDLL("pdh")
        self.q = ctypes.c_void_p()
        if self.pdh.PdhOpenQueryW(None, None, ctypes.byref(self.q)) != 0:
            raise OSError("PdhOpenQuery failed")
        self.h: dict[str, ctypes.c_void_p] = {}
        self.missing: list[str] = []
        for k, path in self.COUNTERS.items():
            h = ctypes.c_void_p()
            if self.pdh.PdhAddEnglishCounterW(self.q, path, None, ctypes.byref(h)) == 0:
                self.h[k] = h
            else:
                self.missing.append(k)
        self.pdh.PdhCollectQueryData(self.q)

    def _array(self, h):
        size, count = wintypes.DWORD(0), wintypes.DWORD(0)
        fmt = PDH_FMT_DOUBLE | PDH_FMT_NOCAP100
        self.pdh.PdhGetFormattedCounterArrayW(h, fmt, ctypes.byref(size), ctypes.byref(count), None)
        if not size.value:
            return []
        buf = ctypes.create_string_buffer(size.value)
        if self.pdh.PdhGetFormattedCounterArrayW(h, fmt, ctypes.byref(size), ctypes.byref(count), buf) != 0:
            return []
        items = ctypes.cast(buf, ctypes.POINTER(_ITEM))
        return [(items[i].szName, items[i].FmtValue.doubleValue) for i in range(count.value)
                if items[i].FmtValue.CStatus in (0, 1)]

    def sample(self) -> dict:
        self.pdh.PdhCollectQueryData(self.q)
        out: dict = {k: None for k in self.COUNTERS}
        for k, h in self.h.items():
            vals = self._array(h)
            if not vals:
                continue
            if k == "cores":
                out[k] = max((v for n, v in vals if n != "_Total"), default=None)
            elif k in ("gpu", "down", "up"):
                out[k] = sum(v for _, v in vals)
            else:
                out[k] = vals[0][1]
        if out["disk"] is not None:
            out["disk"] = max(0.0, 100.0 - out["disk"])
        return out

    def close(self) -> None:
        self.pdh.PdhCloseQuery(self.q)


def memory() -> tuple[float, float]:
    m = _MEM()
    m.dwLength = ctypes.sizeof(m)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
    commit = 100.0 * (1 - m.ullAvailPageFile / m.ullTotalPageFile) if m.ullTotalPageFile else 0.0
    return float(m.dwMemoryLoad), commit


def net_level(bps: float) -> float:
    if bps <= 1000:
        return 0.0
    return max(0.0, min(1.0, (math.log10(bps) - 3) / 5 + 1 / 8))


class PcStatsApp:
    name = "pc_stats"

    def __init__(self, sampler=None, mem_fn=memory, log=print):
        self.log = log
        self.mem_fn = mem_fn
        self.sampler = sampler
        if sampler is None:
            try:
                self.sampler = Pdh()
            except Exception as exc:
                log(f"[pc_stats] performance counters unavailable: {exc}")
        self.values = [0.0] * 8
        self.real = [True] * 8
        self.next_sample = 0.0

    def update(self, now: float, dt: float) -> None:
        if now < self.next_sample:
            return
        self.next_sample = now + 0.5
        try:
            s = self.sampler.sample() if self.sampler else {}
        except Exception:
            s = {}
        ram, commit = self.mem_fn()
        raw = [s.get("cpu"), s.get("cores"), ram, commit, s.get("gpu"), s.get("disk"),
               s.get("down"), s.get("up")]
        for i, v in enumerate(raw):
            self.real[i] = v is not None
            if v is None:
                target = 0.0
            elif i >= 6:
                target = net_level(v)
            else:
                target = max(0.0, min(1.0, v / 100.0))
            self.values[i] += (target - self.values[i]) * 0.6

    def render(self) -> Canvas:
        cv = Canvas()
        for x in range(8):
            if not self.real[x]:
                cv.set(x, 7, "dark_red")
                continue
            n = math.ceil(self.values[x] * 8 - 0.05) if self.values[x] > 0.01 else 0
            for i in range(n):
                cv.set(x, 7 - i, "red" if (i == 7 and x < 6) else COLORS[x])
        return cv

    def close(self) -> None:
        if self.sampler and hasattr(self.sampler, "close"):
            self.sampler.close()
