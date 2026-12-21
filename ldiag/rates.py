"""Real-time delta rate sampling for CPU, disk MB/s, and network KB/s."""

from __future__ import annotations

import time
from typing import Any

from ldiag.util import read_text


def _read_cpu_stat() -> dict[str, tuple[int, int]]:
    """Return {cpu_id: (idle, total)} from /proc/stat."""
    out: dict[str, tuple[int, int]] = {}
    for line in read_text("/proc/stat").splitlines():
        if not line.startswith("cpu"):
            continue
        parts = line.split()
        if len(parts) < 5:
            continue
        vals = [int(v) for v in parts[1:] if v.isdigit()]
        if len(vals) < 4:
            continue
        idle = vals[3] + (vals[4] if len(vals) > 4 else 0)
        total = sum(vals)
        out[parts[0]] = (idle, total)
    return out


def _read_disk_sectors() -> dict[str, tuple[int, int]]:
    """Return {dev: (sectors_read, sectors_written)} from /proc/diskstats."""
    out: dict[str, tuple[int, int]] = {}
    for line in read_text("/proc/diskstats").splitlines():
        parts = line.split()
        if len(parts) < 14:
            continue
        name = parts[2]
        if (name.startswith("nvme") and "p" not in name) or (
            name.startswith("sd") and not any(ch.isdigit() for ch in name)
        ):
            out[name] = (int(parts[5]), int(parts[9]))
    return out


def _read_net_bytes() -> dict[str, tuple[int, int]]:
    """Return {iface: (rx_bytes, tx_bytes)} from /proc/net/dev."""
    out: dict[str, tuple[int, int]] = {}
    for line in read_text("/proc/net/dev").splitlines()[2:]:
        if ":" not in line:
            continue
        iface, _, rest = line.partition(":")
        iface = iface.strip()
        if iface == "lo":
            continue
        cols = rest.split()
        if len(cols) >= 10:
            out[iface] = (int(cols[0]), int(cols[8]))
    return out


class RateTracker:
    """Computes live per-second rates between consecutive sample() calls."""

    def __init__(self) -> None:
        self._ts: float | None = None
        self._cpu: dict[str, tuple[int, int]] = {}
        self._disk: dict[str, tuple[int, int]] = {}
        self._net: dict[str, tuple[int, int]] = {}

    def sample(self) -> dict[str, Any]:
        now = time.monotonic()
        cpu_now = _read_cpu_stat()
        disk_now = _read_disk_sectors()
        net_now = _read_net_bytes()

        cpu_pct = 0.0
        per_core: dict[str, float] = {}
        disk_r_mbs = 0.0
        disk_w_mbs = 0.0
        net_rx_kbs = 0.0
        net_tx_kbs = 0.0

        if self._ts is not None and (now - self._ts) > 0.05:
            dt = now - self._ts
            if "cpu" in cpu_now and "cpu" in self._cpu:
                idle_d = cpu_now["cpu"][0] - self._cpu["cpu"][0]
                tot_d = cpu_now["cpu"][1] - self._cpu["cpu"][1]
                if tot_d > 0:
                    cpu_pct = round(max(0.0, min(100.0, (1.0 - idle_d / tot_d) * 100.0)), 1)
            for k, (i1, t1) in cpu_now.items():
                if k == "cpu" or k not in self._cpu:
                    continue
                i0, t0 = self._cpu[k]
                tot_d = t1 - t0
                if tot_d > 0:
                    per_core[k] = round(max(0.0, min(100.0, (1.0 - (i1 - i0) / tot_d) * 100.0)), 1)

            for dev, (r1, w1) in disk_now.items():
                if dev not in self._disk:
                    continue
                r0, w0 = self._disk[dev]
                disk_r_mbs += max(0, r1 - r0) * 512 / (1024 * 1024) / dt
                disk_w_mbs += max(0, w1 - w0) * 512 / (1024 * 1024) / dt

            for iface, (rx1, tx1) in net_now.items():
                if iface not in self._net:
                    continue
                rx0, tx0 = self._net[iface]
                net_rx_kbs += max(0, rx1 - rx0) / 1024.0 / dt
                net_tx_kbs += max(0, tx1 - tx0) / 1024.0 / dt

        self._ts = now
        self._cpu = cpu_now
        self._disk = disk_now
        self._net = net_now

        return {
            "cpu_pct": cpu_pct,
            "per_core": per_core,
            "disk_read_mbs": round(disk_r_mbs, 2),
            "disk_write_mbs": round(disk_w_mbs, 2),
            "net_rx_kbs": round(net_rx_kbs, 1),
            "net_tx_kbs": round(net_tx_kbs, 1),
        }
