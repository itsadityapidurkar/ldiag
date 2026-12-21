"""Storage, NVMe, LUKS dm-crypt, diskstats latency, and TRIM diagnostics."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ldiag.util import finding, read_text, run_cmd


def parse_diskstats(raw: str) -> list[dict[str, Any]]:
    """Parse /proc/diskstats rows for physical and dm devices."""
    devices: list[dict[str, Any]] = []
    for line in raw.splitlines():
        parts = line.split()
        if len(parts) < 14:
            continue
        name = parts[2]
        if not (name.startswith("nvme") and "p" not in name) and not name.startswith(("sd", "dm-")):
            continue
        if name.startswith("sd") and any(ch.isdigit() for ch in name):
            continue
        reads = int(parts[3])
        read_ms = int(parts[6])
        writes = int(parts[7])
        write_ms = int(parts[10])
        io_ms = int(parts[12])
        dm_name = read_text(f"/sys/block/{name}/dm/name") if name.startswith("dm-") else ""
        devices.append(
            {
                "name": name,
                "label": dm_name or name,
                "reads": reads,
                "writes": writes,
                "avg_read_ms": round(read_ms / reads, 2) if reads else 0.0,
                "avg_write_ms": round(write_ms / writes, 2) if writes else 0.0,
                "io_ms": io_ms,
            }
        )
    return devices


def _parse_filesystems() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    rc, out, _ = run_cmd(
        ["df", "-P", "-k", "-T", "-x", "tmpfs", "-x", "devtmpfs", "-x", "squashfs", "-x", "efivarfs"]
    )
    if rc != 0:
        return items
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 7:
            continue
        use_pct = int(parts[5].rstrip("%")) if parts[5].rstrip("%").isdigit() else 0
        items.append(
            {
                "device": parts[0],
                "fstype": parts[1],
                "size_kb": int(parts[2]),
                "used_kb": int(parts[3]),
                "avail_kb": int(parts[4]),
                "use_pct": use_pct,
                "mount": parts[6],
            }
        )
    return items


def _nvme_models() -> list[dict[str, str]]:
    models: list[dict[str, str]] = []
    for dev in sorted(Path("/sys/block").glob("nvme*n*")):
        if "p" in dev.name:
            continue
        model = read_text(dev / "device" / "model", "unknown")
        fw = read_text(dev / "device" / "firmware_rev", "")
        state = read_text(dev / "device" / "state", "")
        models.append({"device": dev.name, "model": model, "firmware": fw, "state": state})
    return models


def _check_crypttab() -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    raw = read_text("/etc/crypttab")
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split()
        if len(parts) >= 4:
            entries.append({"name": parts[0], "options": parts[3]})
    return entries


def collect(privileged: bool = False) -> dict[str, Any]:
    findings: list[dict[str, str]] = []
    filesystems = _parse_filesystems()
    nvme = _nvme_models()
    diskstats = parse_diskstats(read_text("/proc/diskstats"))
    crypttab = _check_crypttab()

    # Check filesystem fullness
    for fs in filesystems:
        if fs["mount"] == "/boot" and fs["use_pct"] >= 85:
            findings.append(
                finding(
                    "storage",
                    "CRIT",
                    f"/boot is {fs['use_pct']}% full",
                    f"Only {fs['avail_kb'] // 1024} MiB available on /boot.",
                    "Check old kernels or orphan inodes: `sudo e2fsck -n /dev/nvme0n1p2` or remove old kernels.",
                )
            )
        elif fs["use_pct"] >= 90:
            findings.append(
                finding(
                    "storage",
                    "CRIT",
                    f"Filesystem {fs['mount']} is {fs['use_pct']}% full",
                    f"Device {fs['device']} has low free space ({fs['avail_kb'] // 1024} MiB left).",
                    "Free up space immediately to prevent write stalls and SSD wear.",
                )
            )
        elif fs["use_pct"] >= 75 and fs["mount"] in ("/", "/home"):
            findings.append(
                finding(
                    "storage",
                    "WARN",
                    f"Filesystem {fs['mount']} is {fs['use_pct']}% full",
                    "QLC/consumer SSDs lose SLC write cache speed rapidly past 70-75% full.",
                    "Free ~80-100 GiB of downloads, old archives, or caches to restore burst write speeds.",
                )
            )

    # Check diskstats average write latency
    for ds in diskstats:
        if ds["writes"] >= 5000 and ds["avg_write_ms"] >= 50.0:
            findings.append(
                finding(
                    "storage",
                    "WARN",
                    f"High average write wait on {ds['label']} ({ds['avg_write_ms']} ms/write)",
                    f"{ds['writes']} writes recorded with elevated queued wait time.",
                    "Check dm-crypt workqueue flags and SSD fullness.",
                )
            )

    # Check crypttab flags
    for entry in crypttab:
        opts = set(entry["options"].split(","))
        missing = [f for f in ("no-read-workqueue", "no-write-workqueue") if f not in opts]
        if missing and nvme:
            findings.append(
                finding(
                    "storage",
                    "WARN",
                    f"LUKS '{entry['name']}' missing {', '.join(missing)}",
                    "Default dm-crypt workqueues serialize NVMe I/O and stall desktop apps during big copies.",
                    f"Add {', '.join(missing)} to /etc/crypttab, run `sudo update-initramfs -u -k all`, and reboot.",
                )
            )
        elif not missing:
            findings.append(
                finding(
                    "storage",
                    "OK",
                    f"LUKS '{entry['name']}' workqueue bypass configured",
                    f"Options: {entry['options']}",
                )
            )

    # Check fstrim.timer
    rc, trim_out, _ = run_cmd(["systemctl", "is-enabled", "fstrim.timer"])
    trim_status = trim_out.strip() if rc == 0 else "not-enabled"
    if trim_status != "enabled" and nvme:
        findings.append(
            finding(
                "storage",
                "WARN",
                "fstrim.timer is not enabled",
                "Periodic TRIM keeps SSD write speeds healthy.",
                "sudo systemctl enable --now fstrim.timer",
            )
        )

    # Optional privileged checks: dmsetup table & smartctl
    dm_tables: dict[str, str] = {}
    smart: dict[str, str] = {}
    if privileged or os.geteuid() == 0:
        for entry in crypttab:
            rc, out, _ = run_cmd(["dmsetup", "table", entry["name"]], privileged=True)
            if rc == 0:
                dm_tables[entry["name"]] = out.strip()
        for dev in nvme:
            rc, out, _ = run_cmd(["smartctl", "-H", f"/dev/{dev['device']}"], privileged=True)
            if rc == 0:
                smart[dev["device"]] = " | ".join(
                    ln.strip() for ln in out.splitlines() if "result" in ln.lower() or "passed" in ln.lower()
                )

    if not findings:
        findings.append(finding("storage", "OK", "Storage checks nominal", "No critical storage warnings detected."))

    return {
        "nvme": nvme,
        "filesystems": filesystems,
        "diskstats": diskstats,
        "crypttab": crypttab,
        "fstrim_timer": trim_status,
        "dm_tables": dm_tables,
        "smart": smart,
        "findings": findings,
    }
