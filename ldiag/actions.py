"""Safe on-demand actions for ldiag (disk hog scan, SSD bench, cleanup, power profile, reports)."""

from __future__ import annotations

import os
import shutil
import signal
import tempfile
import time
from pathlib import Path
from typing import Any

from ldiag.util import human_bytes, run_cmd


def scan_disk_hogs(limit: int = 10) -> list[dict[str, Any]]:
    """Return biggest top-level folders in ~ and ~/.cache using du."""
    home = Path.home()
    targets = [str(home), str(home / ".cache")]
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for base in targets:
        if not Path(base).is_dir():
            continue
        rc, out, _ = run_cmd(["du", "-sk", "--max-depth=1", base], timeout=15.0)
        if rc != 0:
            continue
        for line in out.splitlines():
            parts = line.split("\t", 1)
            if len(parts) != 2 or not parts[0].isdigit():
                continue
            kb = int(parts[0])
            path = parts[1].strip()
            if path in (base, str(home)) or path in seen:
                continue
            seen.add(path)
            results.append({"path": path, "size_kb": kb, "size": human_bytes(kb * 1024)})
    results.sort(key=lambda r: r["size_kb"], reverse=True)
    return results[:limit]


def bench_ssd_write(size_mb: int = 256, target_dir: str | None = None) -> dict[str, Any]:
    """Safely write a temporary file, fsync, measure MB/s, and delete it immediately."""
    base = target_dir or str(Path.home())
    chunk = os.urandom(1024 * 1024)  # 1 MiB random block (avoids sparse/compression cheating)
    fd, path = tempfile.mkstemp(prefix=".ldiag-bench-", dir=base)
    try:
        t0 = time.monotonic()
        with os.fdopen(fd, "wb") as fh:
            for _ in range(size_mb):
                fh.write(chunk)
            fh.flush()
            os.fsync(fh.fileno())
        elapsed = max(0.001, time.monotonic() - t0)
        mbs = size_mb / elapsed
        return {"ok": True, "size_mb": size_mb, "elapsed_s": round(elapsed, 2), "write_mbs": round(mbs, 1)}
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def empty_trash() -> str:
    trash = Path.home() / ".local" / "share" / "Trash"
    freed_files = 0
    for sub in ("files", "info"):
        d = trash / sub
        if not d.is_dir():
            continue
        for item in list(d.iterdir()):
            try:
                if item.is_dir() and not item.is_symlink():
                    shutil.rmtree(item)
                else:
                    item.unlink()
                freed_files += 1
            except OSError:
                pass
    return f"Removed {freed_files} Trash item(s)."


def clear_thumbnails() -> str:
    thumbs = Path.home() / ".cache" / "thumbnails"
    if not thumbs.is_dir():
        return "No thumbnails cache found."
    removed = 0
    for item in list(thumbs.rglob("*")):
        if item.is_file() or item.is_symlink():
            try:
                item.unlink()
                removed += 1
            except OSError:
                pass
    return f"Cleared {removed} cached thumbnail(s)."


def cycle_power_profile() -> tuple[bool, str]:
    profiles = ["power-saver", "balanced", "performance"]
    rc, out, err = run_cmd(["powerprofilesctl", "get"])
    if rc != 0:
        return (False, err.strip() or "powerprofilesctl unavailable")
    cur = out.strip()
    nxt = profiles[(profiles.index(cur) + 1) % len(profiles)] if cur in profiles else "balanced"
    rc2, _, err2 = run_cmd(["powerprofilesctl", "set", nxt])
    if rc2 != 0:
        return (False, err2.strip() or f"Failed to switch to {nxt}")
    return (True, f"Power profile switched: {cur} -> {nxt}")


def kill_pid(pid: int) -> tuple[bool, str]:
    try:
        os.kill(pid, signal.SIGTERM)
        return (True, f"Sent SIGTERM to PID {pid}.")
    except OSError as exc:
        return (False, f"Could not signal PID {pid}: {exc}")


def restart_user_unit(unit: str) -> tuple[bool, str]:
    rc, _, err = run_cmd(["systemctl", "--user", "restart", unit])
    if rc == 0:
        return (True, f"Restarted {unit}.")
    return (False, err.strip() or f"Failed to restart {unit}.")


def process_details(pid: int) -> list[str]:
    """Return quick details for a PID (full command line, status, open files count)."""
    pdir = Path(f"/proc/{pid}")
    if not pdir.exists():
        return [f"PID {pid} is no longer running."]
    lines = [f"PID: {pid}"]
    try:
        cmd = (pdir / "cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="replace").strip()
        if cmd:
            lines.append(f"CMD: {cmd[:240]}")
    except OSError:
        pass
    try:
        fds = len(list((pdir / "fd").iterdir()))
        lines.append(f"Open FDs: {fds}")
    except OSError:
        pass
    return lines


def unit_logs(unit: str, user: bool = True, lines: int = 12) -> list[str]:
    args = ["journalctl", "-u", unit, "-n", str(lines), "--no-pager"]
    if user:
        args.insert(1, "--user")
    rc, out, err = run_cmd(args)
    if rc != 0:
        return [err.strip() or f"No logs available for {unit}."]
    return [ln.strip() for ln in out.splitlines() if ln.strip()]


def render_markdown(report: dict[str, Any]) -> str:
    """Format a full diagnostic report as clean Markdown."""
    s = report["summary"]
    out = [
        f"# ldiag report — {report['host']}",
        "",
        f"- **Timestamp:** `{report['timestamp']}`",
        f"- **Kernel:** `{report['kernel']}`",
        f"- **Summary:** CRIT={s['CRIT']} | WARN={s['WARN']} | INFO={s['INFO']} | OK={s['OK']}",
        "",
        "## Findings",
        "",
    ]
    for f in report["findings"]:
        out.append(f"- **[{f['severity']}]** {f['title']} (`{f['category']}`)")
        if f.get("detail"):
            out.append(f"  - {f['detail']}")
        if f.get("fix"):
            out.append(f"  - Fix: `{f['fix']}`")
    th = report["checks"]["thermals"]
    out += ["", "## Thermals & Fans", ""]
    for fan in th["fans"]:
        out.append(f"- Fan `{fan['chip']}/{fan['label']}`: **{fan['rpm']} RPM**")
    for t in th["temps"]:
        out.append(f"- Temp `{t['chip']}/{t['label']}`: **{t['temp_c']} C**")
    st = report["checks"]["storage"]
    out += ["", "## Storage", ""]
    for fs in st["filesystems"]:
        out.append(f"- `{fs['mount']}` ({fs['fstype']}): **{fs['use_pct']}%** used ({fs['avail_kb'] // (1024*1024)} GiB free)")
    for ds in st["diskstats"]:
        if ds["writes"] > 0 or ds["reads"] > 0:
            out.append(f"- `{ds['label']}`: avg_r `{ds['avg_read_ms']} ms`, avg_w `{ds['avg_write_ms']} ms`")
    mem = report["checks"]["memory"]
    out += [
        "",
        "## Memory & Swap",
        "",
        f"- RAM: **{mem['used_pct']}%** used (`{mem['available_mib']:.0f}` / `{mem['total_mib']:.0f}` MiB available)",
    ]
    for sw in mem["swaps"]:
        out.append(f"- Swap `{sw['name']}`: `{sw['size_kb'] / (1024*1024):.1f}` GiB, used `{sw['used_kb'] / 1024:.1f}` MiB, prio `{sw['priority']}`")
    out.append("")
    return "\n".join(out)
