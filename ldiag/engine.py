"""Diagnostic runner and finding aggregation engine."""

from __future__ import annotations

import platform
from datetime import datetime, timezone
from typing import Any

from ldiag.checks import cpu_gpu, memory, network, services, storage, thermals

SEVERITY_ORDER = {"CRIT": 0, "WARN": 1, "INFO": 2, "OK": 3}

MODULES = {
    "thermals": thermals.collect,
    "storage": storage.collect,
    "memory": memory.collect,
    "cpu_gpu": cpu_gpu.collect,
    "services": services.collect,
    "network": network.collect,
}


def run_all(privileged: bool = False) -> dict[str, Any]:
    results: dict[str, Any] = {}
    all_findings: list[dict[str, str]] = []
    for name, fn in MODULES.items():
        data = fn(privileged=privileged)
        results[name] = data
        all_findings.extend(data.get("findings", []))

    all_findings.sort(key=lambda f: SEVERITY_ORDER.get(f.get("severity", "INFO"), 9))
    counts = {sev: sum(1 for f in all_findings if f["severity"] == sev) for sev in SEVERITY_ORDER}

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "host": platform.node(),
        "kernel": platform.release(),
        "summary": counts,
        "findings": all_findings,
        "checks": results,
    }


def run_one(name: str, privileged: bool = False) -> dict[str, Any]:
    fn = MODULES[name]
    data = fn(privileged=privileged)
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "host": platform.node(),
        "kernel": platform.release(),
        "module": name,
        "data": data,
    }
