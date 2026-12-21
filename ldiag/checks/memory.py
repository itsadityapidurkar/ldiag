"""Memory, zram, dirty pages, vm sysctls, PSI, and per-app RSS aggregation."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from ldiag.util import finding, parse_psi, read_int, read_text, run_cmd


def parse_meminfo(raw: str) -> dict[str, int]:
    data: dict[str, int] = {}
    for line in raw.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        tokens = v.strip().split()
        if tokens and tokens[0].isdigit():
            data[k.strip()] = int(tokens[0])  # KiB
    return data


def _parse_swaps() -> list[dict[str, Any]]:
    swaps: list[dict[str, Any]] = []
    raw = read_text("/proc/swaps")
    for line in raw.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 5:
            continue
        swaps.append(
            {
                "name": parts[0],
                "type": parts[1],
                "size_kb": int(parts[2]),
                "used_kb": int(parts[3]),
                "priority": int(parts[4]),
            }
        )
    return swaps


def _top_apps(limit: int = 15) -> list[dict[str, Any]]:
    rc, out, _ = run_cmd(["ps", "-eo", "pid,comm,rss,%cpu", "--no-headers"])
    if rc != 0:
        return []
    rss_sum: dict[str, int] = defaultdict(int)
    cpu_sum: dict[str, float] = defaultdict(float)
    proc_cnt: dict[str, int] = defaultdict(int)
    lead_pid: dict[str, tuple[int, int]] = {}  # name -> (rss_kb, pid)
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 4 or not parts[0].isdigit() or not parts[2].isdigit():
            continue
        pid, name, rss_kb = int(parts[0]), parts[1], int(parts[2])
        try:
            cpu = float(parts[3])
        except ValueError:
            cpu = 0.0
        rss_sum[name] += rss_kb
        cpu_sum[name] += cpu
        proc_cnt[name] += 1
        prev = lead_pid.get(name)
        if prev is None or rss_kb > prev[0]:
            lead_pid[name] = (rss_kb, pid)
    ranked = sorted(rss_sum.items(), key=lambda kv: kv[1], reverse=True)[:limit]
    return [
        {
            "app": name,
            "pid": lead_pid[name][1],
            "procs": proc_cnt[name],
            "rss_mib": round(kb / 1024.0, 1),
            "cpu_pct": round(cpu_sum[name], 1),
        }
        for name, kb in ranked
    ]


def _sysctls() -> dict[str, int | None]:
    keys = {
        "vm.swappiness": "/proc/sys/vm/swappiness",
        "vm.dirty_ratio": "/proc/sys/vm/dirty_ratio",
        "vm.dirty_background_ratio": "/proc/sys/vm/dirty_background_ratio",
        "vm.dirty_bytes": "/proc/sys/vm/dirty_bytes",
        "vm.dirty_background_bytes": "/proc/sys/vm/dirty_background_bytes",
        "vm.vfs_cache_pressure": "/proc/sys/vm/vfs_cache_pressure",
    }
    return {k: read_int(p) for k, p in keys.items()}


def collect(privileged: bool = False) -> dict[str, Any]:
    del privileged
    mem = parse_meminfo(read_text("/proc/meminfo"))
    swaps = _parse_swaps()
    vm = _sysctls()
    psi_mem = parse_psi("/proc/pressure/memory")
    psi_io = parse_psi("/proc/pressure/io")
    apps = _top_apps(12)
    findings: list[dict[str, str]] = []

    total_kb = mem.get("MemTotal", 0)
    avail_kb = mem.get("MemAvailable", 0)
    used_pct = round(((total_kb - avail_kb) / total_kb) * 100.0, 1) if total_kb else 0.0
    dirty_mib = round(mem.get("Dirty", 0) / 1024.0, 1)

    has_zram = any("zram" in s["name"] for s in swaps)
    if not has_zram:
        findings.append(
            finding(
                "memory",
                "WARN",
                "No zram swap device active",
                "Without zram, memory pressure spills straight to disk swap.",
                "sudo apt install -y zram-tools && printf 'ALGO=zstd\\nPERCENT=50\\nPRIORITY=100\\n' | sudo tee /etc/default/zramswap && sudo systemctl enable --now zramswap",
            )
        )
    else:
        findings.append(
            finding(
                "memory",
                "OK",
                "zram swap is active",
                "Compressed in-RAM swap protects UI responsiveness under pressure.",
            )
        )

    dirty_bytes = vm.get("vm.dirty_bytes") or 0
    dirty_ratio = vm.get("vm.dirty_ratio") or 0
    if dirty_bytes == 0 and dirty_ratio >= 10:
        findings.append(
            finding(
                "memory",
                "WARN",
                f"Ratio-based dirty limit (vm.dirty_ratio={dirty_ratio})",
                "On 16 GiB+ RAM this allows gigabytes of buffered writes before flushing, causing UI stalls.",
                "Set `vm.dirty_background_bytes = 67108864` and `vm.dirty_bytes = 268435456` in /etc/sysctl.d/99-performance.conf and run `sudo sysctl --system`.",
            )
        )

    io_full_300 = psi_io.get("full", {}).get("avg300", 0.0)
    if io_full_300 >= 2.0:
        findings.append(
            finding(
                "memory",
                "WARN",
                f"Elevated I/O stall pressure (PSI full avg300={io_full_300}%)",
                "Processes are frequently blocked waiting on disk I/O.",
                "Check `ldiag io` for LUKS workqueues, disk fullness, or heavy extract/copy jobs.",
            )
        )

    if used_pct >= 85.0:
        findings.append(
            finding(
                "memory",
                "WARN",
                f"High RAM usage ({used_pct}%)",
                f"Only {avail_kb // 1024} MiB available.",
                "Close idle browser tabs or background Electron/Steam helpers.",
            )
        )

    return {
        "total_mib": round(total_kb / 1024.0, 1),
        "available_mib": round(avail_kb / 1024.0, 1),
        "used_pct": used_pct,
        "dirty_mib": dirty_mib,
        "swaps": swaps,
        "sysctls": vm,
        "psi_memory": psi_mem,
        "psi_io": psi_io,
        "top_apps": apps,
        "findings": findings,
    }
