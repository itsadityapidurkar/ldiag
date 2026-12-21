"""Safe filesystem and subprocess helpers for ldiag."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional


def read_text(path: str | Path, default: str = "") -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return default


def read_int(path: str | Path, default: Optional[int] = None) -> Optional[int]:
    raw = read_text(path)
    if not raw:
        return default
    try:
        return int(raw.splitlines()[0].strip())
    except ValueError:
        return default


def run_cmd(
    args: list[str],
    timeout: float = 8.0,
    privileged: bool = False,
) -> tuple[int, str, str]:
    """Run a command without a shell. Uses pkexec/sudo only when privileged=True."""
    if not args or not shutil.which(args[0]):
        return (127, "", f"command not found: {args[0] if args else ''}")

    cmd = list(args)
    if privileged and os.geteuid() != 0:
        if shutil.which("pkexec"):
            cmd = ["pkexec", *cmd]
        elif shutil.which("sudo"):
            cmd = ["sudo", *cmd]
        else:
            return (126, "", "neither pkexec nor sudo available for privileged check")

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return (proc.returncode, proc.stdout, proc.stderr)
    except subprocess.TimeoutExpired:
        return (124, "", f"timeout after {timeout}s")
    except OSError as exc:
        return (126, "", str(exc))


def human_bytes(num_bytes: float) -> str:
    val = float(num_bytes)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(val) < 1024.0 or unit == "TiB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{val:.1f} TiB"


def parse_psi(path: str) -> dict[str, dict[str, float]]:
    """Parse /proc/pressure/{cpu,io,memory} into nested dict."""
    out: dict[str, dict[str, float]] = {}
    raw = read_text(path)
    for line in raw.splitlines():
        parts = line.split()
        if not parts:
            continue
        kind = parts[0]
        metrics: dict[str, float] = {}
        for token in parts[1:]:
            if "=" in token:
                k, v = token.split("=", 1)
                try:
                    metrics[k] = float(v)
                except ValueError:
                    pass
        out[kind] = metrics
    return out


def finding(
    category: str,
    severity: str,
    title: str,
    detail: str,
    fix: str = "",
) -> dict[str, str]:
    """Build a normalized diagnostic finding."""
    return {
        "category": category,
        "severity": severity.upper(),  # OK, INFO, WARN, CRIT
        "title": title,
        "detail": detail,
        "fix": fix,
    }
