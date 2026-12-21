"""Systemd failed units, coredumps, kernel warnings, and journal usage."""

from __future__ import annotations

from typing import Any

from ldiag.util import finding, run_cmd


def _failed_units(user: bool = False) -> list[str]:
    args = ["systemctl", "--failed", "--no-legend", "--no-pager"]
    if user:
        args.insert(1, "--user")
    rc, out, _ = run_cmd(args)
    if rc != 0:
        return []
    units: list[str] = []
    for line in out.splitlines():
        parts = line.split()
        if parts:
            unit = parts[1] if parts[0] in ("●", "*", "×") and len(parts) > 1 else parts[0]
            units.append(unit)
    return units


def collect(privileged: bool = False) -> dict[str, Any]:
    del privileged
    findings: list[dict[str, str]] = []
    sys_failed = _failed_units(user=False)
    usr_failed = _failed_units(user=True)

    rc, jusage_out, _ = run_cmd(["journalctl", "--disk-usage"])
    journal_usage = jusage_out.strip() if rc == 0 else "unavailable"

    rc, warn_out, _ = run_cmd(["journalctl", "-k", "-b", "-p", "4", "--no-pager", "-n", "120"])
    noise = (
        "kernel: RIP:",
        "kernel: Code:",
        "kernel: RSP:",
        "kernel: RAX:",
        "kernel: RDX:",
        "kernel: RBP:",
        "kernel: R10:",
        "kernel: R13:",
        "kernel: FS:",
        "kernel: CS:",
        "kernel: CR2:",
        "kernel: PKRU:",
        "kernel:  </TASK>",
        "kernel:  <TASK>",
        "---[ end trace",
        "kernel:  ?",
    )
    kernel_warnings = []
    if rc == 0:
        for ln in warn_out.splitlines():
            s = ln.strip()
            if s and not any(tok in s for tok in noise):
                kernel_warnings.append(s)
        kernel_warnings = kernel_warnings[-12:]

    rc, core_out, _ = run_cmd(["journalctl", "--user", "-b", "--no-pager"])
    coredumps: list[str] = []
    if rc == 0:
        for ln in core_out.splitlines():
            if "dumped core" in ln or "code=dumped" in ln:
                coredumps.append(ln.strip())
    coredumps = coredumps[-8:]

    if sys_failed:
        findings.append(
            finding(
                "services",
                "WARN",
                f"{len(sys_failed)} failed system systemd unit(s)",
                ", ".join(sys_failed[:6]),
                "Inspect with `systemctl status <unit>`.",
            )
        )
    if usr_failed:
        findings.append(
            finding(
                "services",
                "WARN",
                f"{len(usr_failed)} failed user systemd unit(s)",
                ", ".join(usr_failed[:6]),
                "Inspect with `systemctl --user status <unit>` or mask if unneeded.",
            )
        )
    if coredumps:
        findings.append(
            finding(
                "services",
                "WARN",
                f"{len(coredumps)} user coredump event(s) this boot",
                coredumps[-1],
                "Review crashing service with `journalctl --user -b | grep -i dumped`.",
            )
        )

    # Flag common desktop indexing / clipboard lag culprits if active
    for svc, desc in (
        ("localsearch-3.service", "Tracker3 file indexer"),
        ("org.gnome.GPaste.service", "GPaste clipboard daemon"),
    ):
        rc_s, state_out, _ = run_cmd(["systemctl", "--user", "is-active", svc])
        if rc_s == 0 and state_out.strip() == "active":
            findings.append(
                finding(
                    "services",
                    "INFO",
                    f"{svc} is running ({desc})",
                    "Can add I/O or clipboard overhead during large file copies/extractions.",
                    f"If you experience copy/paste lag: `systemctl --user mask --now {svc}`.",
                )
            )

    if not findings:
        findings.append(
            finding(
                "services",
                "OK",
                "Services and logs nominal",
                "No failed systemd units or recent user coredumps detected.",
            )
        )

    return {
        "failed_system_units": sys_failed,
        "failed_user_units": usr_failed,
        "coredumps": coredumps,
        "kernel_warnings": kernel_warnings,
        "journal_usage": journal_usage,
        "findings": findings,
    }
