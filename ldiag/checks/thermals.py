"""Thermals, fan RPMs, and throttling diagnostics via /sys/class/hwmon."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ldiag.util import finding, read_int, read_text


def collect(privileged: bool = False) -> dict[str, Any]:
    del privileged
    temps: list[dict[str, Any]] = []
    fans: list[dict[str, Any]] = []
    findings: list[dict[str, str]] = []

    hwmon_root = Path("/sys/class/hwmon")
    warm_cpu: tuple[str, str, float] | None = None
    if hwmon_root.exists():
        for hdir in sorted(hwmon_root.iterdir()):
            chip = read_text(hdir / "name", hdir.name)

            for tpath in sorted(hdir.glob("temp*_input")):
                raw = read_int(tpath)
                if raw is None:
                    continue
                idx = tpath.name.split("_")[0]
                label = read_text(hdir / f"{idx}_label", idx)
                c = raw / 1000.0
                high_raw = read_int(hdir / f"{idx}_max")
                crit_raw = read_int(hdir / f"{idx}_crit")
                entry = {
                    "chip": chip,
                    "label": label,
                    "temp_c": round(c, 1),
                    "max_c": round(high_raw / 1000.0, 1) if high_raw else None,
                    "crit_c": round(crit_raw / 1000.0, 1) if crit_raw else None,
                }
                temps.append(entry)

                if crit_raw and c >= (crit_raw / 1000.0) - 5.0:
                    findings.append(
                        finding(
                            "thermals",
                            "CRIT",
                            f"Critical temperature on {chip}/{label} ({c:.1f} C)",
                            f"Within 5 C of critical limit ({crit_raw / 1000.0:.1f} C).",
                            "Check vents, fan curve, and heavy background processes.",
                        )
                    )
                elif ("k10temp" in chip or "coretemp" in chip or "acpitz" in chip) and c >= 80.0:
                    if warm_cpu is None or c > warm_cpu[2]:
                        warm_cpu = (chip, label, c)

            for fpath in sorted(hdir.glob("fan*_input")):
                rpm = read_int(fpath)
                if rpm is None:
                    continue
                idx = fpath.name.split("_")[0]
                label = read_text(hdir / f"{idx}_label", idx)
                fans.append({"chip": chip, "label": label, "rpm": rpm})

    if warm_cpu is not None:
        chip, label, c = warm_cpu
        findings.append(
            finding(
                "thermals",
                "WARN",
                f"Hot CPU temperature on {chip}/{label} ({c:.1f} C)",
                "CPU die temperature is above 80 C.",
                "Check heavy background apps, power profile (powerprofilesctl), or vents/thermal paste.",
            )
        )

    # Fallback to thermal_zone if no hwmon temps found
    if not temps:
        for zdir in sorted(Path("/sys/class/thermal").glob("thermal_zone*")):
            raw = read_int(zdir / "temp")
            if raw is None:
                continue
            ztype = read_text(zdir / "type", zdir.name)
            temps.append(
                {
                    "chip": ztype,
                    "label": zdir.name,
                    "temp_c": round(raw / 1000.0, 1),
                    "max_c": None,
                    "crit_c": None,
                }
            )

    if fans and all(f["rpm"] == 0 for f in fans):
        max_temp = max((t["temp_c"] for t in temps), default=0.0)
        if max_temp >= 70.0:
            findings.append(
                finding(
                    "thermals",
                    "WARN",
                    "Fans reporting 0 RPM while hot",
                    f"Highest sensor is {max_temp:.1f} C with all fans at 0 RPM.",
                    "Inspect fan controller driver or BIOS/platform fan curve.",
                )
            )

    if not findings:
        findings.append(
            finding(
                "thermals",
                "OK",
                "Thermals and fans nominal",
                f"{len(temps)} temperature sensors and {len(fans)} fan sensors checked.",
            )
        )

    return {"temps": temps, "fans": fans, "findings": findings}
