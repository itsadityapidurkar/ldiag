"""CPU scaling, power profile, battery health, and GPU diagnostics."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ldiag.util import finding, parse_psi, read_int, read_text, run_cmd


def _battery() -> list[dict[str, Any]]:
    bats: list[dict[str, Any]] = []
    for pdir in sorted(Path("/sys/class/power_supply").glob("BAT*")):
        cap = read_int(pdir / "capacity")
        status = read_text(pdir / "status", "unknown")
        full = read_int(pdir / "energy_full") or read_int(pdir / "charge_full")
        design = read_int(pdir / "energy_full_design") or read_int(pdir / "charge_full_design")
        health_pct = round((full / design) * 100.0, 1) if (full and design) else None
        bats.append(
            {
                "name": pdir.name,
                "capacity_pct": cap,
                "status": status,
                "health_pct": health_pct,
            }
        )
    return bats


def _core_freqs() -> list[dict[str, Any]]:
    cores: list[dict[str, Any]] = []
    for cdir in sorted(
        Path("/sys/devices/system/cpu").glob("cpu[0-9]*"),
        key=lambda p: int(p.name[3:]) if p.name[3:].isdigit() else 999,
    ):
        khz = read_int(cdir / "cpufreq" / "scaling_cur_freq")
        if khz is None:
            continue
        cores.append({"core": cdir.name, "mhz": round(khz / 1000.0)})
    return cores


def _throttle_counts() -> dict[str, int]:
    total_core = 0
    total_pkg = 0
    for cdir in Path("/sys/devices/system/cpu").glob("cpu[0-9]*"):
        tt = cdir / "thermal_throttle"
        if not tt.is_dir():
            continue
        c_val = read_int(tt / "core_throttle_count")
        p_val = read_int(tt / "package_throttle_count")
        if c_val:
            total_core += c_val
        if p_val:
            total_pkg = max(total_pkg, p_val)
    return {"core_throttle_events": total_core, "package_throttle_events": total_pkg}


def _gpu_procs() -> list[str]:
    rc, out, _ = run_cmd(
        ["nvidia-smi", "--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader"],
        timeout=3.0,
    )
    if rc != 0:
        return []
    return [ln.strip() for ln in out.splitlines() if ln.strip()][:8]


def _gpus() -> list[dict[str, str]]:
    rc, out, _ = run_cmd(["lspci"])
    if rc != 0:
        return []
    gpus: list[dict[str, str]] = []
    for line in out.splitlines():
        low = line.lower()
        if "vga compatible" in low or "3d controller" in low or "display controller" in low:
            slot, _, desc = line.partition(" ")
            runtime_state = read_text(f"/sys/bus/pci/devices/0000:{slot}/power/runtime_status", "unknown")
            gpus.append({"slot": slot, "name": desc.strip(), "runtime_status": runtime_state})
    return gpus


def collect(privileged: bool = False) -> dict[str, Any]:
    del privileged
    findings: list[dict[str, str]] = []

    model = ""
    for line in read_text("/proc/cpuinfo").splitlines():
        if line.lower().startswith("model name"):
            _, _, model = line.partition(":")
            model = model.strip()
            break

    loadavg = read_text("/proc/loadavg").split()[:3]
    driver = read_text("/sys/devices/system/cpu/cpu0/cpufreq/scaling_driver", "unknown")
    governor = read_text("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor", "unknown")
    epp = read_text("/sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference", "unknown")
    psi_cpu = parse_psi("/proc/pressure/cpu")

    rc, pp_out, _ = run_cmd(["powerprofilesctl", "get"])
    power_profile = pp_out.strip() if rc == 0 else "unavailable"

    batteries = _battery()
    gpus = _gpus()
    cores = _core_freqs()
    throttle = _throttle_counts()
    gpu_procs = _gpu_procs()

    if throttle["core_throttle_events"] > 0 or throttle["package_throttle_events"] > 0:
        findings.append(
            finding(
                "cpu_gpu",
                "WARN",
                "CPU thermal throttling detected",
                f"core_events={throttle['core_throttle_events']} pkg_events={throttle['package_throttle_events']}",
                "Check cooling vents, power profile (powerprofilesctl), and top CPU apps.",
            )
        )

    for b in batteries:
        if b["health_pct"] is not None and b["health_pct"] < 75.0:
            findings.append(
                finding(
                    "cpu_gpu",
                    "WARN",
                    f"Battery {b['name']} wear detected ({b['health_pct']}% health)",
                    "Full charge capacity is below 75% of original design capacity.",
                    "Consider enabling a charge threshold limit (e.g. 80%) when plugged in.",
                )
            )

    if len(gpus) >= 2:
        findings.append(
            finding(
                "cpu_gpu",
                "INFO",
                f"Hybrid GPU detected ({len(gpus)} GPUs)",
                "; ".join(f"{g['slot']} ({g['runtime_status']})" for g in gpus),
            )
        )

    cpu_full = psi_cpu.get("some", {}).get("avg300", 0.0)
    if cpu_full >= 15.0:
        findings.append(
            finding(
                "cpu_gpu",
                "WARN",
                f"Elevated CPU contention (PSI some avg300={cpu_full}%)",
                f"Load average: {' '.join(loadavg)}",
                "Inspect top CPU consumers with `top` or `ps -eo pid,%cpu,comm --sort=-%cpu | head`.",
            )
        )
    else:
        findings.append(
            finding(
                "cpu_gpu",
                "OK",
                "CPU scaling and load nominal",
                f"Driver: {driver}, governor: {governor}, EPP: {epp}, profile: {power_profile}",
            )
        )

    return {
        "model": model or "unknown",
        "loadavg": loadavg,
        "driver": driver,
        "governor": governor,
        "epp": epp,
        "power_profile": power_profile,
        "psi_cpu": psi_cpu,
        "cores": cores,
        "throttle": throttle,
        "batteries": batteries,
        "gpus": gpus,
        "gpu_procs": gpu_procs,
        "findings": findings,
    }
