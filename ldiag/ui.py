"""Minimal ANSI formatting helpers (auto-disabled on non-TTY or NO_COLOR)."""

from __future__ import annotations

import os
import sys


def _color_enabled() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    return sys.stdout.isatty()


def _wrap(code: str, text: str) -> str:
    if not _color_enabled():
        return text
    return f"\033[{code}m{text}\033[0m"


def bold(text: str) -> str:
    return _wrap("1", text)


def dim(text: str) -> str:
    return _wrap("2", text)


def red(text: str) -> str:
    return _wrap("31;1", text)


def yellow(text: str) -> str:
    return _wrap("33;1", text)


def green(text: str) -> str:
    return _wrap("32;1", text)


def cyan(text: str) -> str:
    return _wrap("36;1", text)


def badge(severity: str) -> str:
    sev = severity.upper()
    if sev == "CRIT":
        return red("[CRIT]")
    if sev == "WARN":
        return yellow("[WARN]")
    if sev == "OK":
        return green("[ OK ]")
    return cyan("[INFO]")


def bar(pct: float, width: int = 20) -> str:
    clamped = max(0.0, min(100.0, pct))
    filled = int(round((clamped / 100.0) * width))
    body = "#" * filled + "-" * (width - filled)
    if clamped >= 85:
        return red(f"[{body}]")
    if clamped >= 70:
        return yellow(f"[{body}]")
    return green(f"[{body}]")


def section(title: str) -> str:
    return f"\n{bold(title)}"
