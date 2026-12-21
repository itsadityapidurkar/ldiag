"""Network listening ports, interface stats, and basic security posture checks."""

from __future__ import annotations

from typing import Any

from ldiag.util import finding, read_text, run_cmd


def _listeners() -> list[dict[str, str]]:
    rc, out, _ = run_cmd(["ss", "-tulnpH"])
    if rc != 0:
        rc, out, _ = run_cmd(["ss", "-tulnH"])
    if rc != 0:
        return []
    rows: list[dict[str, str]] = []
    for line in out.splitlines()[:40]:
        parts = line.split()
        if len(parts) < 5:
            continue
        rows.append(
            {
                "proto": parts[0],
                "state": parts[1],
                "local": parts[4],
                "process": parts[6] if len(parts) > 6 else "",
            }
        )
    return rows


def _interfaces() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    raw = read_text("/proc/net/dev")
    for line in raw.splitlines()[2:]:
        if ":" not in line:
            continue
        iface, _, rest = line.partition(":")
        iface = iface.strip()
        if iface == "lo":
            continue
        cols = rest.split()
        if len(cols) < 10:
            continue
        items.append(
            {
                "iface": iface,
                "rx_mib": round(int(cols[0]) / (1024 * 1024), 1),
                "tx_mib": round(int(cols[8]) / (1024 * 1024), 1),
            }
        )
    return items


def collect(privileged: bool = False) -> dict[str, Any]:
    del privileged
    findings: list[dict[str, str]] = []
    listeners = _listeners()
    interfaces = _interfaces()

    # Non-interactive sudo check (read-only)
    rc_sudo, _, _ = run_cmd(["sudo", "-n", "true"], timeout=2.0)
    nopasswd_sudo = rc_sudo == 0
    if nopasswd_sudo:
        findings.append(
            finding(
                "network",
                "INFO",
                "Passwordless sudo is active for this session",
                "Revoke any temporary NOPASSWD drop-ins in /etc/sudoers.d/ when finished.",
            )
        )

    # Check wildcard-bound listening sockets
    wildcard = [r["local"] for r in listeners if r["local"].startswith(("0.0.0.0:", "[::]:", "*:"))]
    if wildcard:
        findings.append(
            finding(
                "network",
                "INFO",
                f"{len(wildcard)} socket(s) bound on all interfaces",
                ", ".join(sorted(set(wildcard))[:8]),
                "Ensure exposed services are intended and restricted by firewall rules.",
            )
        )

    # AppArmor status
    apparmor = read_text("/sys/module/apparmor/parameters/enabled", "unknown")

    if not findings:
        findings.append(
            finding(
                "network",
                "OK",
                "Network and posture checks nominal",
                f"{len(listeners)} listening sockets, AppArmor enabled={apparmor}.",
            )
        )

    return {
        "listeners": listeners,
        "interfaces": interfaces,
        "nopasswd_sudo": nopasswd_sudo,
        "apparmor_enabled": apparmor,
        "findings": findings,
    }
