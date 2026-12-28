"""
DARCK NEURAL CORE — Real System Health Monitoring (Phase 02)
Reads real OS memory (Windows GlobalMemoryStatusEx via ctypes), process RSS, disk usage,
thread counts, and engine uptime without requiring psutil or heavy dependencies.
"""

from __future__ import annotations

import ctypes
import os
import platform
import shutil
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

from .interfaces import utc_now_iso


@dataclass
class SystemHealthSnapshot:
    """Real point-in-time system and process health measurements."""

    timestamp: str
    platform_name: str
    python_version: str
    process_id: int
    thread_count: int
    uptime_s: float
    memory_total_mb: Optional[float]
    memory_available_mb: Optional[float]
    memory_used_percent: Optional[float]
    process_rss_mb: Optional[float]
    cpu_percent: Optional[float]
    disk_total_gb: float
    disk_free_gb: float
    disk_used_percent: float
    low_memory_warning: bool
    warnings: list[str]
    disk_io_mb_s: Optional[float] = None
    net_io_mb_s: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "platform": self.platform_name,
            "python_version": self.python_version,
            "process_id": self.process_id,
            "thread_count": self.thread_count,
            "uptime_s": round(self.uptime_s, 1),
            "memory_total_mb": round(self.memory_total_mb, 1) if self.memory_total_mb is not None else None,
            "memory_available_mb": round(self.memory_available_mb, 1) if self.memory_available_mb is not None else None,
            "memory_used_percent": round(self.memory_used_percent, 1) if self.memory_used_percent is not None else None,
            "process_rss_mb": round(self.process_rss_mb, 1) if self.process_rss_mb is not None else None,
            "cpu_percent": round(self.cpu_percent, 1) if self.cpu_percent is not None else None,
            "disk_total_gb": round(self.disk_total_gb, 1),
            "disk_free_gb": round(self.disk_free_gb, 1),
            "disk_used_percent": round(self.disk_used_percent, 1),
            "low_memory_warning": self.low_memory_warning,
            "warnings": list(self.warnings),
            "disk_io_mb_s": round(self.disk_io_mb_s, 3) if self.disk_io_mb_s is not None else None,
            "net_io_mb_s": round(self.net_io_mb_s, 3) if self.net_io_mb_s is not None else None,
        }


def _read_windows_memory() -> tuple[Optional[float], Optional[float], Optional[float]]:
    """Read real system RAM via Win32 GlobalMemoryStatusEx (stdlib ctypes only)."""

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    ok = ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    if not ok:
        return None, None, None
    total_mb = status.ullTotalPhys / (1024 * 1024)
    avail_mb = status.ullAvailPhys / (1024 * 1024)
    return total_mb, avail_mb, float(status.dwMemoryLoad)


def _read_windows_process_rss_mb() -> Optional[float]:
    """Read current Python process WorkingSetSize in MB on Windows."""
    from ctypes import wintypes

    class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    counters = PROCESS_MEMORY_COUNTERS()
    counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    handle = kernel32.GetCurrentProcess()

    fn = getattr(kernel32, "K32GetProcessMemoryInfo", None)
    if fn is None:
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        fn = psapi.GetProcessMemoryInfo

    fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wintypes.DWORD]
    fn.restype = wintypes.BOOL
    if fn(handle, ctypes.byref(counters), counters.cb):
        return counters.WorkingSetSize / (1024 * 1024)
    return None


_CPU_LOCK = threading.Lock()
_CPU_PREV: Dict[str, Optional[int]] = {"idle": None, "total": None}


def _compute_cpu_percent(idle: int, total: int) -> Optional[float]:
    """Compute CPU load percent from two cumulative idle/total samples."""
    with _CPU_LOCK:
        prev_idle = _CPU_PREV["idle"]
        prev_total = _CPU_PREV["total"]
        _CPU_PREV["idle"] = idle
        _CPU_PREV["total"] = total
    if prev_idle is None or prev_total is None or total <= prev_total:
        return None
    d_idle = idle - prev_idle
    d_total = total - prev_total
    if d_total <= 0:
        return None
    pct = (1.0 - (d_idle / d_total)) * 100.0
    return max(0.0, min(100.0, pct))


def _read_windows_cpu_percent() -> Optional[float]:
    """Read real system CPU load via Win32 GetSystemTimes (stdlib ctypes only)."""
    from ctypes import wintypes

    class FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

    def _to_int(ft: FILETIME) -> int:
        return (ft.dwHighDateTime << 32) | ft.dwLowDateTime

    idle, kernel, user = FILETIME(), FILETIME(), FILETIME()
    ok = ctypes.windll.kernel32.GetSystemTimes(
        ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
    )
    if not ok:
        return None
    return _compute_cpu_percent(_to_int(idle), _to_int(kernel) + _to_int(user))


def _read_posix_cpu_percent() -> Optional[float]:
    stat = Path("/proc/stat")
    if not stat.exists():
        return None
    try:
        first = stat.read_text(encoding="utf-8").splitlines()[0].split()
        if not first or first[0] != "cpu":
            return None
        values = [int(v) for v in first[1:9]]
    except (OSError, ValueError, IndexError):
        return None
    idle = values[3] + (values[4] if len(values) > 4 else 0)
    total = sum(values)
    return _compute_cpu_percent(idle, total)


def _read_posix_memory() -> tuple[Optional[float], Optional[float], Optional[float]]:
    meminfo = Path("/proc/meminfo")
    if not meminfo.exists():
        return None, None, None
    data: Dict[str, int] = {}
    for line in meminfo.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].isdigit():
            data[parts[0].rstrip(":")] = int(parts[1])
    total_kb = data.get("MemTotal")
    avail_kb = data.get("MemAvailable")
    if not total_kb or avail_kb is None:
        return None, None, None
    used_pct = ((total_kb - avail_kb) / total_kb) * 100.0
    return total_kb / 1024.0, avail_kb / 1024.0, used_pct


class _MIB_IFROW(ctypes.Structure):
    """Win32 MIB_IFROW row (iphlpapi GetIfTable) for real network byte counters."""

    _fields_ = [
        ("wszName", ctypes.c_wchar * 256),
        ("dwIndex", ctypes.c_uint32),
        ("dwType", ctypes.c_uint32),
        ("dwMtu", ctypes.c_uint32),
        ("dwSpeed", ctypes.c_uint32),
        ("dwPhysAddrLen", ctypes.c_uint32),
        ("bPhysAddr", ctypes.c_ubyte * 8),
        ("dwAdminStatus", ctypes.c_uint32),
        ("dwOperStatus", ctypes.c_uint32),
        ("dwLastChange", ctypes.c_uint32),
        ("dwInOctets", ctypes.c_uint32),
        ("dwInUcastPkts", ctypes.c_uint32),
        ("dwInNUcastPkts", ctypes.c_uint32),
        ("dwInDiscards", ctypes.c_uint32),
        ("dwInErrors", ctypes.c_uint32),
        ("dwInUnknownProtos", ctypes.c_uint32),
        ("dwOutOctets", ctypes.c_uint32),
        ("dwOutUcastPkts", ctypes.c_uint32),
        ("dwOutNUcastPkts", ctypes.c_uint32),
        ("dwOutDiscards", ctypes.c_uint32),
        ("dwOutErrors", ctypes.c_uint32),
        ("dwOutQLen", ctypes.c_uint32),
        ("dwDescrLen", ctypes.c_uint32),
        ("bDescr", ctypes.c_ubyte * 256),
    ]


def _read_windows_net_io_bytes() -> Optional[int]:
    """Read real cumulative network bytes (in+out) from Win32 GetIfTable."""
    try:
        iphlpapi = ctypes.WinDLL("iphlpapi")
        size = ctypes.c_ulong(0)
        if iphlpapi.GetIfTable(None, ctypes.byref(size)) != 122 or not size.value:
            return None
        buf = (ctypes.c_ubyte * size.value)()
        if iphlpapi.GetIfTable(ctypes.cast(buf, ctypes.c_void_p), ctypes.byref(size)) != 0:
            return None
        count = ctypes.c_uint32.from_buffer(buf).value
        if not count:
            return None
        offset = ctypes.sizeof(ctypes.c_uint32)
        table = (_MIB_IFROW * count).from_buffer(buf, offset)
        rows: list[tuple[str, int, int]] = []
        for row in table:
            if row.dwType in (0, 24):  # unspecified / loopback
                continue
            if row.dwOperStatus not in (4, 5):  # connected / operational
                continue
            length = min(int(row.dwDescrLen), 256)
            desc = bytes(row.bDescr[:length]).decode("ascii", "ignore").strip("\x00").strip()
            rows.append((desc, int(row.dwInOctets), int(row.dwOutOctets)))
        total = 0
        seen: set[tuple[int, int]] = set()
        for i, (desc, in_octets, out_octets) in enumerate(rows):
            # NDIS filter layers report the same counters with a longer description
            # that starts with the physical adapter description. Skip them.
            if desc and any(
                j != i and other and desc.startswith(other) and len(other) < len(desc)
                for j, (other, _, _) in enumerate(rows)
            ):
                continue
            pair = (in_octets, out_octets)
            if pair == (0, 0) or pair in seen:
                continue
            seen.add(pair)
            total += in_octets + out_octets
        return total
    except Exception:
        return None


_PDH_FMT_DOUBLE = 0x00000200
_PDH_LOCK = threading.Lock()
_PDH_STATE: Dict[str, Any] = {"handle": None, "counters": None, "ready": False}


class _PDH_FMT_COUNTERVALUE(ctypes.Structure):
    _fields_ = [("CStatus", ctypes.c_uint32), ("doubleValue", ctypes.c_double)]


def _read_windows_disk_io_bytes_per_s() -> Optional[float]:
    """Read real total disk read+write bytes/sec via Win32 PDH performance counters."""
    try:
        with _PDH_LOCK:
            state = _PDH_STATE
            pdh = ctypes.WinDLL("pdh")
            if state["handle"] is None:
                query = ctypes.c_void_p()
                if pdh.PdhOpenQueryW(None, 0, ctypes.byref(query)) != 0:
                    return None
                counters = []
                for path in (
                    r"\PhysicalDisk(_Total)\Disk Read Bytes/sec",
                    r"\PhysicalDisk(_Total)\Disk Write Bytes/sec",
                ):
                    counter = ctypes.c_void_p()
                    if pdh.PdhAddEnglishCounterW(query, ctypes.c_wchar_p(path), 0, ctypes.byref(counter)) != 0:
                        pdh.PdhCloseQuery(query)
                        return None
                    counters.append(counter)
                state["handle"] = query
                state["counters"] = counters
            if pdh.PdhCollectQueryData(state["handle"]) != 0:
                return None
            if not state["ready"]:
                state["ready"] = True
                return None  # first sample only seeds the counter rate
            total = 0.0
            for counter in state["counters"]:
                value = _PDH_FMT_COUNTERVALUE()
                status = pdh.PdhGetFormattedCounterValue(counter, _PDH_FMT_DOUBLE, None, ctypes.byref(value))
                if status != 0 or value.CStatus not in (0, 1):
                    return None
                total += float(value.doubleValue)
            return max(0.0, total)
    except Exception:
        return None


def _read_posix_net_io_bytes() -> Optional[int]:
    dev = Path("/proc/net/dev")
    if not dev.exists():
        return None
    try:
        total = 0
        for line in dev.read_text(encoding="utf-8").splitlines()[2:]:
            if ":" not in line:
                continue
            name, rest = line.split(":", 1)
            if name.strip() == "lo":
                continue
            fields = rest.split()
            if len(fields) >= 9:
                total += int(fields[0]) + int(fields[8])
        return total
    except (OSError, ValueError):
        return None


def _read_posix_disk_io_bytes() -> Optional[int]:
    stats = Path("/proc/diskstats")
    if not stats.exists():
        return None
    import re

    whole_disk = re.compile(r"^(sd[a-z]+|vd[a-z]+|xvd[a-z]+|hd[a-z]+|nvme\d+n\d+|mmcblk\d+)$")
    try:
        total = 0
        for line in stats.read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) < 10 or not whole_disk.match(parts[2]):
                continue
            sectors_read = int(parts[5])
            sectors_written = int(parts[9])
            total += (sectors_read + sectors_written) * 512
        return total
    except (OSError, ValueError):
        return None


class HealthMonitor:
    """Collects real host/process telemetry for the central engine."""

    def __init__(self, base_dir: Path | str, low_memory_threshold_mb: float = 512.0) -> None:
        self._base_dir = Path(base_dir)
        self._low_memory_threshold_mb = low_memory_threshold_mb
        self._started_monotonic = time.monotonic()
        self._last_snapshot: Optional[SystemHealthSnapshot] = None
        self._lock = threading.RLock()
        self._last_io_monotonic: Optional[float] = None
        self._last_net_bytes: Optional[int] = None
        self._last_disk_bytes: Optional[int] = None

    def reset_uptime(self) -> None:
        with self._lock:
            self._started_monotonic = time.monotonic()

    def collect(self) -> SystemHealthSnapshot:
        """Sample real OS RAM, process RSS, disk usage, and thread count."""
        total_mb: Optional[float] = None
        avail_mb: Optional[float] = None
        used_pct: Optional[float] = None
        rss_mb: Optional[float] = None
        cpu_pct: Optional[float] = None

        try:
            if sys.platform == "win32":
                total_mb, avail_mb, used_pct = _read_windows_memory()
                rss_mb = _read_windows_process_rss_mb()
                cpu_pct = _read_windows_cpu_percent()
            else:
                total_mb, avail_mb, used_pct = _read_posix_memory()
                cpu_pct = _read_posix_cpu_percent()
        except Exception:
            pass

        net_bytes: Optional[int] = None
        win_disk_rate: Optional[float] = None
        posix_disk_bytes: Optional[int] = None
        try:
            if sys.platform == "win32":
                net_bytes = _read_windows_net_io_bytes()
                win_disk_rate = _read_windows_disk_io_bytes_per_s()
            else:
                net_bytes = _read_posix_net_io_bytes()
                posix_disk_bytes = _read_posix_disk_io_bytes()
        except Exception:
            pass

        disk = shutil.disk_usage(self._base_dir)
        disk_total_gb = disk.total / (1024 ** 3)
        disk_free_gb = disk.free / (1024 ** 3)
        disk_used_pct = ((disk.total - disk.free) / disk.total * 100.0) if disk.total > 0 else 0.0

        warnings: list[str] = []
        low_mem = False
        if avail_mb is not None and avail_mb < self._low_memory_threshold_mb:
            low_mem = True
            warnings.append(
                f"Low available RAM: {avail_mb:.0f} MB (< {self._low_memory_threshold_mb:.0f} MB threshold)."
            )
        if disk_used_pct >= 92.0:
            warnings.append(f"Disk space high: {disk_used_pct:.1f}% used.")

        with self._lock:
            now_mono = time.monotonic()
            dt = (now_mono - self._last_io_monotonic) if self._last_io_monotonic is not None else None
            net_io_mb_s: Optional[float] = None
            disk_io_mb_s: Optional[float] = None
            if dt is not None and dt > 0.01:
                if net_bytes is not None and self._last_net_bytes is not None:
                    delta = net_bytes - self._last_net_bytes
                    if delta < 0 and 0 <= self._last_net_bytes < 2 ** 32 and 0 <= net_bytes < 2 ** 32:
                        delta = (2 ** 32 - self._last_net_bytes) + net_bytes
                    if delta >= 0:
                        net_io_mb_s = (delta / dt) / (1024 * 1024)
                if posix_disk_bytes is not None and self._last_disk_bytes is not None:
                    delta = posix_disk_bytes - self._last_disk_bytes
                    if delta >= 0:
                        disk_io_mb_s = (delta / dt) / (1024 * 1024)
            if win_disk_rate is not None:
                disk_io_mb_s = max(0.0, win_disk_rate) / (1024 * 1024)
            self._last_io_monotonic = now_mono
            self._last_net_bytes = net_bytes
            self._last_disk_bytes = posix_disk_bytes
            uptime = max(0.0, now_mono - self._started_monotonic)
            snap = SystemHealthSnapshot(
                timestamp=utc_now_iso(),
                platform_name=f"{platform.system()} {platform.release()}",
                python_version=platform.python_version(),
                process_id=os.getpid(),
                thread_count=threading.active_count(),
                uptime_s=uptime,
                memory_total_mb=total_mb,
                memory_available_mb=avail_mb,
                memory_used_percent=used_pct,
                process_rss_mb=rss_mb,
                cpu_percent=cpu_pct,
                disk_total_gb=disk_total_gb,
                disk_free_gb=disk_free_gb,
                disk_used_percent=disk_used_pct,
                low_memory_warning=low_mem,
                warnings=warnings,
                disk_io_mb_s=disk_io_mb_s,
                net_io_mb_s=net_io_mb_s,
            )
            self._last_snapshot = snap
            return snap

    def last_snapshot(self) -> Optional[SystemHealthSnapshot]:
        with self._lock:
            return self._last_snapshot
