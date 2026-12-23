"""Zero-dependency full-screen curses TUI for ldiag (alternate screen buffer)."""

from __future__ import annotations

import curses
import json
import time
from collections import deque
from datetime import datetime
from typing import Any

from ldiag import __version__, actions, bench, braille, engine
from ldiag.rates import RateTracker

SPARK_UNICODE = "▁▂▃▄▅▆▇█"

TABS = [
    ("Overview", "overview"),
    ("Thermals", "thermals"),
    ("Storage", "storage"),
    ("Memory", "memory"),
    ("CPU/GPU", "cpu_gpu"),
    ("Services", "services"),
    ("Network", "network"),
    ("Fixes", "fixes"),
    ("Bench", "bench"),
]

_CMD_PREFIXES = ("sudo ", "systemctl ", "rm ", "apt ", "journalctl ", "cat ", "df ", "swapon ")
_APP_SORTS = ("rss", "cpu", "procs")
_FS_SORTS = ("use_pct", "avail_kb")


def health_score(summary: dict[str, int]) -> int:
    score = 100 - summary.get("CRIT", 0) * 25 - summary.get("WARN", 0) * 10 - summary.get("INFO", 0) * 2
    return max(0, min(100, score))


def sparkline(values: list[float], max_val: float = 100.0, width: int = 20) -> str:
    if not values:
        return ""
    tail = values[-width:]
    scale = max(max_val, max(tail), 1.0)
    out = []
    for v in tail:
        idx = int(round((max(0.0, v) / scale) * (len(SPARK_UNICODE) - 1)))
        idx = max(0, min(len(SPARK_UNICODE) - 1, idx))
        out.append(SPARK_UNICODE[idx])
    return "".join(out)


def _bar(pct: float, width: int = 18) -> str:
    clamped = max(0.0, min(100.0, pct))
    filled = int(round((clamped / 100.0) * width))
    return "█" * filled + "░" * (width - filled)


def _is_shell_cmd(text: str) -> bool:
    return text.strip().startswith(_CMD_PREFIXES)


def _clean_gpu_name(name: str) -> str:
    for prefix in ("VGA compatible controller: ", "3D controller: ", "Display controller: "):
        if name.startswith(prefix):
            return name[len(prefix) :]
    return name


def _build_lines(
    report: dict[str, Any],
    tab_key: str,
    warn_only: bool,
    hist_ram: list[float],
    hist_temp: list[float],
    hist_io: list[float],
    rates: dict[str, Any] | None = None,
    app_sort: str = "rss",
    fs_sort: str = "use_pct",
    disk_hogs: list[dict[str, Any]] | None = None,
    bench_result: dict[str, Any] | None = None,
    bench_show_history: bool = False,
    search: str = "",
) -> list[tuple[str, int, dict[str, Any] | None]]:
    """Return list of (text, color_pair_id, optional_metadata) rows for the active tab."""
    rows: list[tuple[str, int, dict[str, Any] | None]] = []
    checks = report["checks"]
    rt = rates or {}

    def add(text: str, cp: int = 0, meta: dict[str, Any] | None = None) -> None:
        rows.append((text, cp, meta))

    def add_findings(items: list[dict[str, str]]) -> None:
        filtered = [f for f in items if (not warn_only or f["severity"] in ("CRIT", "WARN"))]
        if not filtered:
            add("  No matching findings.", 5)
            return
        for item in filtered:
            sev = item["severity"]
            cp = 4 if sev == "CRIT" else 3 if sev == "WARN" else 2 if sev == "OK" else 1
            tag = "[ OK ]" if sev == "OK" else f"[{sev:<4}]"
            meta = {"kind": "finding", "item": item}
            add(f"  {tag} {item['title']}  ({item['category']})", cp, meta)
            if item.get("detail"):
                add(f"         {item['detail']}", 0, meta)
            if item.get("fix"):
                prefix = "$ " if _is_shell_cmd(item["fix"]) else "Tip: "
                add(f"         {prefix}{item['fix']}", 5, meta)

    if tab_key == "overview":
        mem = checks["memory"]
        th = checks["thermals"]
        st = checks["storage"]
        cg = checks["cpu_gpu"]
        max_t = max((t["temp_c"] for t in th["temps"]), default=0.0)
        io_psi = mem["psi_io"].get("full", {}).get("avg300", 0.0)
        root_fs = next((f for f in st["filesystems"] if f["mount"] == "/"), None)
        boot_fs = next((f for f in st["filesystems"] if f["mount"] == "/boot"), None)
        cpu_pct = rt.get("cpu_pct", 0.0)

        add("  Live Metrics", 1)
        c_cp = 2 if cpu_pct < 60 else 3 if cpu_pct < 85 else 4
        add(f"    CPU   {_bar(cpu_pct)}  {cpu_pct:>5.1f}%  load {' '.join(cg['loadavg'])}", c_cp)
        ram_cp = 2 if mem["used_pct"] < 75 else 3 if mem["used_pct"] < 88 else 4
        add(f"    RAM   {_bar(mem['used_pct'])}  {mem['used_pct']:>5.1f}%  avail {mem['available_mib']:>6.0f} MiB   {sparkline(hist_ram, 100.0, 18)}", ram_cp)
        t_cp = 2 if max_t < 75 else 3 if max_t < 88 else 4
        add(f"    TEMP  {_bar(min(100.0, max_t))}  {max_t:>5.1f} C  peak sensor        {sparkline(hist_temp, 100.0, 18)}", t_cp)
        io_cp = 2 if io_psi < 2 else 3 if io_psi < 5 else 4
        add(
            f"    IO    {_bar(min(100.0, io_psi * 10))}  {io_psi:>5.2f}%  "
            f"R {rt.get('disk_read_mbs', 0.0):>5.1f}  W {rt.get('disk_write_mbs', 0.0):>5.1f} MB/s  {sparkline(hist_io, 10.0, 12)}",
            io_cp,
        )
        add(f"    NET   rx {rt.get('net_rx_kbs', 0.0):>7.1f} KB/s   tx {rt.get('net_tx_kbs', 0.0):>7.1f} KB/s   dirty {mem['dirty_mib']:.1f} MiB", 0)
        if root_fs:
            r_cp = 2 if root_fs["use_pct"] < 75 else 3 if root_fs["use_pct"] < 90 else 4
            add(f"    /     {_bar(root_fs['use_pct'])}  {root_fs['use_pct']:>5.0f}%  {root_fs['avail_kb'] / (1024*1024):>5.1f} GiB free", r_cp)
        if boot_fs:
            b_cp = 2 if boot_fs["use_pct"] < 80 else 4
            add(f"    /boot {_bar(boot_fs['use_pct'])}  {boot_fs['use_pct']:>5.0f}%  {boot_fs['avail_kb'] / 1024:>5.0f} MiB free", b_cp)
        if th["fans"]:
            add("    FANS  " + "   ".join(f"{f['label']}={f['rpm']} RPM" for f in th["fans"]), 0)
        add("", 0)
        add("  Findings" + (" (WARN/CRIT only)" if warn_only else ""), 1)
        add_findings(report["findings"])

    elif tab_key == "thermals":
        th = checks["thermals"]
        if hist_temp:
            cur_t, avg_t, pk_t = braille.stats(hist_temp)
            t_cp = 2 if cur_t < 75 else 3 if cur_t < 88 else 4
            add(f"  Peak Temp Graph (30-100 C)   cur {cur_t:.1f} C   avg {avg_t:.1f} C   peak {pk_t:.1f} C", 1)
            plot = braille.braille_plot(hist_temp, width=64, height=4, min_val=30.0, max_val=100.0)
            y_labels = ("100C", " 77C", " 53C", " 30C")
            for idx, prow in enumerate(plot):
                add(f"  {y_labels[idx]} │{prow}", t_cp)
            add("", 0)
        add("  Fans", 1)
        if th["fans"]:
            shown = th["fans"][:4]
            arts = [braille.fan_art(f["rpm"]) for f in shown]
            fan_colors = [
                5 if f["rpm"] <= 0 else 2 if braille.fan_pct(f["rpm"]) < 55 else 3 if braille.fan_pct(f["rpm"]) < 82 else 4
                for f in shown
            ]
            row_cp = max(fan_colors) if fan_colors else 2
            if 5 in fan_colors and len(set(fan_colors)) > 1:
                row_cp = max(c for c in fan_colors if c != 5)
            def _tier(rpm: int) -> str:
                p = braille.fan_pct(rpm)
                return "idle" if rpm <= 0 else "low" if p < 40 else "mid" if p < 70 else "high" if p < 90 else "max"
            # Outer dual-fan GPU-style cooling shroud
            cell_w = 15
            gap = "   "
            inner_w = len(shown) * cell_w + (len(shown) - 1) * len(gap) + 4
            hdr = " COOLING "
            top = "  ╭─" + hdr + "─" * max(0, inner_w - len(hdr) - 1) + "╮"
            mid = "  ├" + "─" * inner_w + "┤"
            bot = "  ╰" + "─" * inner_w + "╯"
            add(top, 1)
            for line_idx in range(len(arts[0])):
                combined = gap.join(a[line_idx] for a in arts)
                add(f"  │  {combined}  │", row_cp)
            lbl_row = gap.join(f"{f['label']:^{cell_w}}" for f in shown)
            rpm_row = gap.join(f"{str(f['rpm']) + ' RPM':^{cell_w}}" for f in shown)
            bar_row = gap.join(f"{_bar(braille.fan_pct(f['rpm']), 10)} {braille.fan_pct(f['rpm']):>3.0f}%" for f in shown)
            pct_row = gap.join(f"{_tier(f['rpm']):^{cell_w}}" for f in shown)
            add(mid, 1)
            add(f"  │  {lbl_row}  │", 0)
            add(f"  │  {rpm_row}  │", row_cp)
            add(f"  │  {bar_row}  │", row_cp)
            add(f"  │  {pct_row}  │", 5)
            add(bot, 1)
        else:
            add("    No fan RPM sensors exposed by hwmon.", 5)
        add("", 0)
        add("  Temperature Sensors", 1)
        for t in th["temps"]:
            name = f"{t['chip']}/{t['label']}"
            crit = f"  (crit {t['crit_c']} C)" if t.get("crit_c") else ""
            cp = 4 if (t.get("crit_c") and t["temp_c"] >= t["crit_c"] - 5) else 3 if t["temp_c"] >= 80 else 2
            add(f"    {name:<22} {t['temp_c']:>5.1f} C{crit}", cp)
        add("", 0)
        add("  Findings", 1)
        add_findings(th["findings"])

    elif tab_key == "storage":
        st = checks["storage"]
        add(f"  NVMe & Live I/O   (R {rt.get('disk_read_mbs', 0.0):.1f} MB/s  W {rt.get('disk_write_mbs', 0.0):.1f} MB/s)", 1)
        for d in st["nvme"]:
            add(f"    {d['device']}: {d['model']}   fw={d['firmware']}   state={d['state']}", 0)
        add(f"    fstrim.timer: {st['fstrim_timer']}   [d:DiskHogs  b:WriteBench  c:Cleanup  o:Sort({fs_sort})]", 5)
        if bench_result is not None:
            if bench_result.get("ok"):
                add(
                    f"    LAST BENCH: {bench_result['write_mbs']} MB/s ({bench_result['size_mb']} MiB in {bench_result['elapsed_s']}s, temp file deleted)",
                    2 if bench_result["write_mbs"] >= 300 else 3,
                )
            else:
                add(f"    LAST BENCH FAILED: {bench_result.get('error', 'unknown')}", 4)
        add("", 0)
        add(f"  Filesystems  (sorted by {fs_sort})", 1)
        fs_list = sorted(
            st["filesystems"],
            key=lambda f: f["use_pct"] if fs_sort == "use_pct" else f["avail_kb"],
            reverse=(fs_sort == "use_pct"),
        )
        for fs in fs_list:
            avail_g = fs["avail_kb"] / (1024 * 1024)
            cp = 4 if fs["use_pct"] >= 90 else 3 if fs["use_pct"] >= 75 else 2
            add(f"    {fs['mount']:<12} {_bar(fs['use_pct'], 16)}  {fs['use_pct']:>3}%  {avail_g:>6.1f} GiB free  ({fs['fstype']})", cp, {"kind": "fs", "item": fs})
        add("", 0)
        if disk_hogs is not None:
            add("  Biggest Folders (~ and ~/.cache)", 1)
            for h in disk_hogs:
                add(f"    {h['size']:>10}   {h['path']}", 0, {"kind": "dir", "item": h})
            add("", 0)
        add("  Device I/O Latency (since boot)", 1)
        for ds in st["diskstats"]:
            if ds["reads"] > 0 or ds["writes"] > 0:
                cp = 3 if ds["avg_write_ms"] >= 50 else 0
                add(f"    {ds['label']:<18} avg_r={ds['avg_read_ms']:>6.2f} ms   avg_w={ds['avg_write_ms']:>6.2f} ms   writes={ds['writes']}", cp)
        add("", 0)
        add("  LUKS / crypttab", 1)
        for c in st["crypttab"]:
            add(f"    {c['name']}: {c['options']}", 0)
        for name, tbl in st.get("dm_tables", {}).items():
            add(f"    dmsetup {name}: {tbl}", 1)
        for dev, sm in st.get("smart", {}).items():
            add(f"    SMART {dev}: {sm}", 2)
        add("", 0)
        add("  Findings", 1)
        add_findings(st["findings"])

    elif tab_key == "memory":
        mem = checks["memory"]
        add("  RAM Usage", 1)
        m_cp = 2 if mem["used_pct"] < 75 else 3 if mem["used_pct"] < 88 else 4
        add(f"    {_bar(mem['used_pct'], 22)}  {mem['used_pct']:>5.1f}%  avail {mem['available_mib']:.0f} / {mem['total_mib']:.0f} MiB  dirty {mem['dirty_mib']:.1f} MiB", m_cp)
        add("", 0)
        add("  Swap Devices", 1)
        for sw in mem["swaps"]:
            sz = sw["size_kb"] / (1024 * 1024)
            us = sw["used_kb"] / 1024
            add(f"    {sw['name']:<16} {sz:>5.1f} GiB   used={us:>6.1f} MiB   prio={sw['priority']}", 2 if "zram" in sw["name"] else 0)
        add("", 0)
        vm = mem["sysctls"]
        add("  VM Sysctls", 1)
        add(f"    swappiness={vm['vm.swappiness']}   dirty_bytes={vm['vm.dirty_bytes']}   dirty_bg_bytes={vm['vm.dirty_background_bytes']}   vfs_cache_pressure={vm['vm.vfs_cache_pressure']}", 0)
        add("", 0)
        add(f"  Top Apps  [o:Sort({app_sort})  Enter:Details  x:KillLeadPID]", 1)
        sort_key = {"rss": lambda a: a["rss_mib"], "cpu": lambda a: a.get("cpu_pct", 0.0), "procs": lambda a: a["procs"]}.get(app_sort, lambda a: a["rss_mib"])
        sorted_apps = sorted(mem["top_apps"], key=sort_key, reverse=True)
        max_rss = max((a["rss_mib"] for a in sorted_apps), default=1.0)
        for app in sorted_apps:
            unit = "proc " if app["procs"] == 1 else "procs"
            pct = (app["rss_mib"] / max_rss) * 100.0 if max_rss else 0.0
            cpu_p = app.get("cpu_pct", 0.0)
            add(
                f"    {app['app']:<17} {app['rss_mib']:>7.1f} MiB  {cpu_p:>5.1f}%  ({app['procs']:>2} {unit})  {_bar(pct, 12)}",
                3 if cpu_p >= 60.0 else 0,
                {"kind": "app", "item": app},
            )
        add("", 0)
        add("  Findings", 1)
        add_findings(mem["findings"])

    elif tab_key == "cpu_gpu":
        cg = checks["cpu_gpu"]
        th = cg.get("throttle", {})
        add("  CPU & Power   [p:CyclePowerProfile]", 1)
        add(f"    Model:    {cg['model']}", 0)
        add(f"    Scaling:  driver={cg['driver']}   governor={cg['governor']}   epp={cg['epp']}", 0)
        add(f"    Profile:  {cg['power_profile']}   Load: {' '.join(cg['loadavg'])}   Throttle: core={th.get('core_throttle_events', 0)} pkg={th.get('package_throttle_events', 0)}", 0)
        cores = cg.get("cores", [])
        per_core = rt.get("per_core", {})
        if cores:
            add("", 0)
            add("  Per-Core Clocks & Usage", 1)
            for i in range(0, len(cores), 4):
                chunk = []
                for c in cores[i : i + 4]:
                    u = per_core.get(c["core"], 0.0)
                    chunk.append(f"{c['core']:<5} {c['mhz']:>4}MHz {u:>4.0f}%")
                add("    " + "   ".join(chunk), 0)
        add("", 0)
        add("  Battery", 1)
        for b in cg["batteries"]:
            hl = f"   health={b['health_pct']}%" if b["health_pct"] is not None else ""
            add(f"    {b['name']}: {b['capacity_pct']}% ({b['status']}){hl}", 2 if (b["health_pct"] or 100) >= 75 else 3)
        add("", 0)
        add("  GPUs", 1)
        for g in cg["gpus"]:
            add(f"    {g['slot']}  [{g['runtime_status']:<6}]  {_clean_gpu_name(g['name'])}", 0)
        if cg.get("gpu_procs"):
            add("  Active NVIDIA Processes", 1)
            for gp in cg["gpu_procs"]:
                add(f"    {gp}", 3)
        add("", 0)
        add("  Findings", 1)
        add_findings(cg["findings"])

    elif tab_key == "services":
        sv = checks["services"]
        add(f"  Journal: {sv['journal_usage']}", 0)
        add(f"  Failed system: {len(sv['failed_system_units'])}   user: {len(sv['failed_user_units'])}   coredumps: {len(sv['coredumps'])}   [Enter:Logs  x:RestartUserUnit]", 0)
        if sv["failed_system_units"]:
            add("", 0)
            add("  Failed System Units", 1)
            for u in sv["failed_system_units"]:
                add(f"    {u}", 3, {"kind": "unit", "unit": u, "user": False})
        if sv["failed_user_units"]:
            add("", 0)
            add("  Failed User Units", 1)
            for u in sv["failed_user_units"]:
                add(f"    {u}", 3, {"kind": "unit", "unit": u, "user": True})
        if sv["kernel_warnings"]:
            add("", 0)
            add("  Recent Kernel Warnings", 1)
            for ln in sv["kernel_warnings"][-10:]:
                add(f"    {ln}", 5)
        add("", 0)
        add("  Findings", 1)
        add_findings(sv["findings"])

    elif tab_key == "network":
        nw = checks["network"]
        add(f"  Posture: apparmor={nw['apparmor_enabled']}   nopasswd_sudo={nw['nopasswd_sudo']}   rx={rt.get('net_rx_kbs', 0.0):.1f} KB/s   tx={rt.get('net_tx_kbs', 0.0):.1f} KB/s", 0)
        add("", 0)
        add("  Interfaces", 1)
        for nic in nw["interfaces"]:
            add(f"    {nic['iface']:<16} rx={nic['rx_mib']:>8.1f} MiB   tx={nic['tx_mib']:>8.1f} MiB", 0)
        add("", 0)
        add(f"  Listening Sockets ({len(nw['listeners'])})", 1)
        for sock in nw["listeners"][:30]:
            add(f"    {sock['proto']:<5} {sock['local']:<26} {sock['process']}", 0)
        add("", 0)
        add("  Findings", 1)
        add_findings(nw["findings"])

    elif tab_key == "fixes":
        actionable = [f for f in report["findings"] if f.get("fix") and f["severity"] in ("CRIT", "WARN")]
        add("  Nothing runs automatically — copy commands you want to run", 1)
        add("", 0)
        if not actionable:
            add("  Everything looks good. No fixes needed right now.", 2)
        else:
            for idx, item in enumerate(actionable, start=1):
                cp = 4 if item["severity"] == "CRIT" else 3
                meta = {"kind": "finding", "item": item}
                add(f"  {idx}. [{item['severity']}] {item['title']}", cp, meta)
                add(f"     {item['detail']}", 0, meta)
                prefix = "$ " if _is_shell_cmd(item["fix"]) else "Tip: "
                add(f"     {prefix}{item['fix']}", 1 if prefix == "$ " else 5, meta)
                add("", 0)

    elif tab_key == "bench":
        hist = bench.load_history(10)
        add("  Benchmarks   [b:QuickSuite  t:Full+ThermalRamp  w:2G-QLC-Cliff  v:History  a:Actions]", 1)
        add("", 0)
        if bench_result is not None:
            if bench_result.get("ok"):
                add(f"    Last quick write test: {bench_result['write_mbs']} MB/s ({bench_result['size_mb']} MiB in {bench_result['elapsed_s']}s)", 2)
            else:
                add(f"    Last quick write test failed: {bench_result.get('error', 'unknown')}", 4)
            add("", 0)
        if not hist:
            add("    No saved benchmark runs yet.", 5)
            add("    Press 'b' right here to run the quick suite (seq R/W, 4K IOPS, metadata,", 5)
            add("    archive extract, SHA-256 CPU, jitter, RAM BW/latency, DNS, loopback, ping).", 5)
        elif bench_show_history:
            add(f"  Saved Benchmark History ({len(hist)} runs, newest first)   [v:ShowLatest]", 1)
            for item in reversed(hist):
                r = item.get("results", {})
                sq = r.get("seq_rw", {})
                cp = r.get("cpu_sha256", {})
                rm = r.get("ram_bw", {})
                tag = "quick" if item.get("quick") else "full "
                add(
                    f"    {item.get('timestamp', '')[:19]}  [{tag}]  "
                    f"W={sq.get('write_mbs', '-')} R={sq.get('read_mbs', '-')} MB/s  "
                    f"CPU={cp.get('multi_mbs', '-')} MB/s  RAM={rm.get('copy_gbs', '-')} GiB/s",
                    0,
                )
        else:
            latest = hist[-1]
            add(f"  Latest Saved Run ({latest.get('timestamp', '')[:19]})   [{len(hist)} saved, v:History]", 1)
            r = latest.get("results", {})
            for key, val in r.items():
                if not val.get("ok"):
                    add(f"    {key:<16} FAILED: {val.get('error', 'error')}", 4)
                elif key == "seq_rw":
                    add(f"    {'seq_rw':<16} W {val['write_mbs']:>6.1f} MB/s   R {val['read_mbs']:>6.1f} MB/s", 2)
                elif key == "random_4k":
                    add(f"    {'random_4k':<16} W {val['write_iops']} IOPS (p95 {val['w_p95_ms']} ms)   R {val['read_iops']} IOPS", 0)
                elif key == "metadata":
                    add(f"    {'metadata':<16} create {val['create_ops_s']}/s   stat {val['stat_ops_s']}/s   del {val['delete_ops_s']}/s", 0)
                elif key == "archive_extract":
                    add(f"    {'archive_extract':<16} {val['elapsed_ms']} ms ({val['files_per_s']} files/s)", 0)
                elif key == "qlc_cliff":
                    add(f"    {'qlc_cliff':<16} min {val['min_mbs']} MB/s   max {val['max_mbs']} MB/s", 3 if val['min_mbs'] < val['max_mbs'] * 0.5 else 2)
                elif key == "cpu_sha256":
                    add(f"    {'cpu_sha256':<16} 1T {val['single_mbs']} MB/s   {val['threads']}T {val['multi_mbs']} MB/s", 0)
                elif key == "thermal_ramp":
                    add(f"    {'thermal_ramp':<16} {val['start_c']} C -> {val['peak_c']} C   fan {val['start_rpm']} -> {val['end_rpm']} RPM", 3 if val['peak_c'] >= 88 else 2)
                elif key == "jitter":
                    add(f"    {'jitter':<16} p50 {val['p50_ms']} ms   p95 {val['p95_ms']} ms   p99 {val['p99_ms']} ms", 0)
                elif key == "ram_bw":
                    add(f"    {'ram_bw':<16} {val['copy_gbs']} GiB/s", 0)
                elif key == "ram_latency":
                    add(f"    {'ram_latency':<16} {val['ns_per_hop']} ns/hop", 0)
                elif key == "compress":
                    add(f"    {'compress':<16} {val['ratio']}x   {val['speed_mbs']} MB/s ({val['algo']})", 0)
                elif key == "dns":
                    add(f"    {'dns':<16} avg {val['avg_ms']} ms   max {val['max_ms']} ms", 0)
                elif key == "loopback":
                    add(f"    {'loopback':<16} {val['mbs']} MB/s", 0)
                elif key == "gateway_ping":
                    add(f"    {'gateway_ping':<16} {val['gateway']}   avg {val['avg_ms']} ms ({val['loss']})", 0)
                elif key == "gpu_wake":
                    add(f"    {'gpu_wake':<16} nvidia-smi {val['nvidia_smi_ms']} ms   glmark2={val['glmark2']}   vkcube={val['vkcube']}", 0)

    if search.strip():
        q = search.strip().lower()
        rows = [r for r in rows if q in r[0].lower()]
        if not rows:
            rows = [(f"  No rows matching '{search.strip()}'. (Esc to clear)", 5, None)]
    return rows


def _safe_addstr(stdscr: Any, y: int, x: int, text: str, attr: int = 0) -> None:
    h, w = stdscr.getmaxyx()
    if y < 0 or y >= h or x < 0 or x >= w:
        return
    max_len = w - x
    if y == h - 1:
        max_len -= 1
    if max_len <= 0:
        return
    try:
        stdscr.addstr(y, x, text[:max_len], attr)
    except curses.error:
        pass


def _safe_border_right(stdscr: Any, y: int, ch: str, attr: int = 0) -> None:
    h, w = stdscr.getmaxyx()
    if 0 <= y < h - 1 and w >= 2:
        try:
            stdscr.addstr(y, w - 1, ch, attr)
        except curses.error:
            pass


def _draw_modal(stdscr: Any, title: str, body: list[str], footer: str) -> None:
    h, w = stdscr.getmaxyx()
    mw = min(w - 6, max(44, max((len(ln) for ln in body + [title, footer]), default=40) + 6))
    mh = min(h - 4, len(body) + 5)
    y0 = max(1, (h - mh) // 2)
    x0 = max(2, (w - mw) // 2)
    border_attr = curses.color_pair(1) | curses.A_BOLD

    _safe_addstr(stdscr, y0, x0, "╭" + "─" * (mw - 2) + "╮", border_attr)
    _safe_addstr(stdscr, y0 + 1, x0, "│" + f" {title}".ljust(mw - 2)[: mw - 2] + "│", border_attr)
    _safe_addstr(stdscr, y0 + 2, x0, "├" + "─" * (mw - 2) + "┤", border_attr)
    max_body = mh - 4
    for i in range(max_body):
        txt = body[i] if i < len(body) else ""
        _safe_addstr(stdscr, y0 + 3 + i, x0, "│" + f" {txt}".ljust(mw - 2)[: mw - 2] + "│", 0)
    _safe_addstr(stdscr, y0 + mh - 2, x0, "├" + "─" * (mw - 2) + "┤", border_attr)
    _safe_addstr(stdscr, y0 + mh - 1, x0, "╰" + f" {footer} ".center(mw - 2, "─")[: mw - 2] + "╯", border_attr)


def _draw_panel(
    stdscr: Any,
    y: int,
    x: int,
    h: int,
    w: int,
    title: str,
    border_cp: int,
    body_lines: list[tuple[str, int]],
) -> None:
    if h < 3 or w < 12:
        return
    b_attr = curses.color_pair(border_cp)
    t_str = f" {title} "
    top = "╭─" + t_str + "─" * max(0, w - 4 - len(t_str)) + "╮"
    _safe_addstr(stdscr, y, x, top[:w], b_attr | curses.A_BOLD)
    inner_w = w - 2
    for row in range(h - 2):
        yy = y + 1 + row
        _safe_addstr(stdscr, yy, x, "│", b_attr)
        if row < len(body_lines):
            txt, cp = body_lines[row]
            attr = curses.color_pair(cp) if cp else 0
            _safe_addstr(stdscr, yy, x + 1, txt[:inner_w], attr)
        _safe_addstr(stdscr, yy, x + w - 1, "│", b_attr)
    _safe_addstr(stdscr, y + h - 1, x, "╰" + "─" * (w - 2) + "╯", b_attr)


def _draw_btop_overview(stdscr: Any, state: dict[str, Any], h: int, w: int) -> None:
    """Render a btop-inspired 2x2 live Braille graph grid + compact Findings panel."""
    report = state["report"]
    checks = report["checks"]
    rt = state["rates"] or {}
    mem = checks["memory"]
    th = checks["thermals"]
    st = checks["storage"]
    cg = checks["cpu_gpu"]

    cpu_hist = list(state["hist_cpu"])
    ram_hist = list(state["hist_ram"])
    tmp_hist = list(state["hist_temp"])
    dsk_hist = list(state["hist_disk_w"])

    top_y = 5
    avail_h = h - 7  # rows 5 .. h-3
    # Keep at least 6 rows for Findings at the bottom
    grid_h = min(14, max(12, avail_h - 8))
    if grid_h % 2 == 1:
        grid_h -= 1
    box_h = grid_h // 2
    graph_h = max(2, box_h - 4)

    left_x = 2
    gap = 1
    total_w = w - 4
    box_w_l = (total_w - gap) // 2
    box_w_r = total_w - gap - box_w_l
    right_x = left_x + box_w_l + gap
    gw_l = max(10, box_w_l - 8)
    gw_r = max(10, box_w_r - 8)

    # Box 1: CPU
    cur_c, avg_c, pk_c = braille.stats(cpu_hist)
    c_cp = 2 if cur_c < 60 else 3 if cur_c < 85 else 4
    c_plot = braille.braille_plot(cpu_hist, gw_l, graph_h, min_val=0.0, max_val=100.0)
    c_lines: list[tuple[str, int]] = [
        (f" cur {cur_c:>4.1f}%  avg {avg_c:>4.1f}%  peak {pk_c:>4.1f}%  load {' '.join(cg['loadavg'][:2])}", c_cp),
    ]
    for i, prow in enumerate(c_plot):
        lbl = "100" if i == 0 else ("  0" if i == len(c_plot) - 1 else "   ")
        c_lines.append((f" {lbl}│{prow}", c_cp))
    c_lines.append((f" {cg['driver']} · {cg['power_profile']} · thr {cg.get('throttle', {}).get('core_throttle_events', 0)}", 5))
    _draw_panel(stdscr, top_y, left_x, box_h, box_w_l, "CPU", c_cp, c_lines)

    # Box 2: Memory & Swap
    cur_r, avg_r, pk_r = braille.stats(ram_hist)
    r_cp = 2 if cur_r < 75 else 3 if cur_r < 88 else 4
    r_plot = braille.braille_plot(ram_hist, gw_r, graph_h, min_val=0.0, max_val=100.0)
    zram = next((s for s in mem["swaps"] if "zram" in s["name"]), None)
    z_txt = f"zram {zram['used_kb']/1024:.0f}M/{zram['size_kb']/(1024*1024):.1f}G" if zram else "no zram"
    r_lines: list[tuple[str, int]] = [
        (f" {cur_r:>4.1f}%  avail {mem['available_mib']:.0f}/{mem['total_mib']:.0f} MiB  avg {avg_r:.0f}%", r_cp),
    ]
    for i, prow in enumerate(r_plot):
        lbl = "100" if i == 0 else ("  0" if i == len(r_plot) - 1 else "   ")
        r_lines.append((f" {lbl}│{prow}", r_cp))
    r_lines.append((f" {z_txt} · dirty {mem['dirty_mib']:.1f} MiB · pk {pk_r:.0f}%", 5))
    _draw_panel(stdscr, top_y, right_x, box_h, box_w_r, "Memory & Swap", 1, r_lines)

    # Box 3: Thermals & Fans
    cur_t, avg_t, pk_t = braille.stats(tmp_hist)
    t_cp = 2 if cur_t < 75 else 3 if cur_t < 88 else 4
    t_plot = braille.braille_plot(tmp_hist, gw_l, graph_h, min_val=30.0, max_val=100.0)
    fan_txt = "  ".join(f"[{braille.fan_frame(f['rpm'])}] {f['label']} {f['rpm']}" for f in th["fans"][:2]) or "no fans"
    t_lines: list[tuple[str, int]] = [
        (f" cur {cur_t:>4.1f} C  avg {avg_t:>4.1f} C  peak {pk_t:>4.1f} C", t_cp),
    ]
    for i, prow in enumerate(t_plot):
        lbl = "100" if i == 0 else (" 30" if i == len(t_plot) - 1 else "   ")
        t_lines.append((f" {lbl}│{prow}", t_cp))
    t_lines.append((f" {fan_txt}", 5))
    _draw_panel(stdscr, top_y + box_h, left_x, box_h, box_w_l, "Thermals & Fans", t_cp, t_lines)

    # Box 4: Disk & Net I/O
    d_max = max(max(dsk_hist, default=0.0), 10.0)
    d_plot = braille.braille_plot(dsk_hist, gw_r, graph_h, min_val=0.0, max_val=d_max)
    root_fs = next((f for f in st["filesystems"] if f["mount"] == "/"), None)
    io_psi = mem["psi_io"].get("full", {}).get("avg300", 0.0)
    io_cp = 2 if io_psi < 2 else 3 if io_psi < 5 else 4
    d_lines: list[tuple[str, int]] = [
        (f" R {rt.get('disk_read_mbs', 0.0):>4.1f} W {rt.get('disk_write_mbs', 0.0):>4.1f} MB/s  rx {rt.get('net_rx_kbs', 0.0):.0f} tx {rt.get('net_tx_kbs', 0.0):.0f} KB/s", 1),
    ]
    for i, prow in enumerate(d_plot):
        lbl = f"{int(d_max):>3}" if i == 0 else ("  0" if i == len(d_plot) - 1 else "   ")
        d_lines.append((f" {lbl}│{prow}", io_cp))
    fs_txt = f"/ {root_fs['use_pct']}% ({root_fs['avail_kb']/(1024*1024):.0f}G free)" if root_fs else ""
    d_lines.append((f" PSI {io_psi:.2f}% · {fs_txt}", 5))
    _draw_panel(stdscr, top_y + box_h, right_x, box_h, box_w_r, "Disk & Net I/O", io_cp, d_lines)

    # Compact Findings box below grid
    fy = top_y + grid_h
    fh = max(4, (h - 2) - fy)
    f_items = [f for f in report["findings"] if (not state["warn_only"] or f["severity"] in ("CRIT", "WARN"))]
    f_lines: list[tuple[str, int]] = []
    for item in f_items:
        sev = item["severity"]
        cp = 4 if sev == "CRIT" else 3 if sev == "WARN" else 2 if sev == "OK" else 1
        tag = "[ OK ]" if sev == "OK" else f"[{sev:<4}]"
        f_lines.append((f" {tag} {item['title']}  ({item['category']})", cp))
    if not f_lines:
        f_lines.append((" All clear.", 2))
    _draw_panel(stdscr, fy, left_x, fh, total_w, "Findings (a:Actions  Enter:Details)", 1, f_lines)


def _draw_screen(stdscr: Any, state: dict[str, Any]) -> tuple[list[tuple[int, int, int]], list[tuple[str, int, dict[str, Any] | None]]]:
    stdscr.erase()
    h, w = stdscr.getmaxyx()
    if h < 12 or w < 56:
        _safe_addstr(stdscr, 1, 2, "Terminal too small for ldiag (need >= 56x12). Press q to quit.", curses.A_BOLD)
        stdscr.refresh()
        return ([], [])

    border_attr = curses.color_pair(1)
    report = state["report"]
    summary = report["summary"]
    score = health_score(summary)
    score_cp = 2 if score >= 85 else 3 if score >= 65 else 4

    _safe_addstr(stdscr, 0, 0, "╭" + "─" * (w - 2) + "╮", border_attr)
    title = f" ldiag {__version__}  |  {report['host']}  |  {report['kernel']}"
    status = " PAUSED " if state["paused"] else f" live {state['interval']:.1f}s "
    score_txt = f"Health {score}/100  C:{summary['CRIT']} W:{summary['WARN']} I:{summary['INFO']} OK:{summary['OK']}"
    _safe_addstr(stdscr, 1, 0, "│", border_attr)
    _safe_addstr(stdscr, 1, 1, title, curses.A_BOLD)
    right_x = max(len(title) + 3, w - len(score_txt) - len(status) - 2)
    _safe_addstr(stdscr, 1, right_x, score_txt, curses.color_pair(score_cp) | curses.A_BOLD)
    _safe_addstr(stdscr, 1, w - len(status) - 1, status, curses.color_pair(3 if state["paused"] else 5))
    _safe_border_right(stdscr, 1, "│", border_attr)

    # Tab bar + clickable hitboxes
    tab_boxes: list[tuple[int, int, int]] = []
    _safe_addstr(stdscr, 2, 0, "├" + "─" * (w - 2) + "┤", border_attr)
    _safe_addstr(stdscr, 3, 0, "│", border_attr)
    tx = 2
    for idx, (label, _) in enumerate(TABS):
        chunk = f" {idx + 1}:{label} "
        if tx + len(chunk) >= w - 1:
            break
        tab_boxes.append((tx, tx + len(chunk) - 1, idx))
        if idx == state["tab"]:
            _safe_addstr(stdscr, 3, tx, chunk, curses.color_pair(1) | curses.A_REVERSE | curses.A_BOLD)
        else:
            _safe_addstr(stdscr, 3, tx, chunk, curses.color_pair(5))
        tx += len(chunk) + 1
    _safe_border_right(stdscr, 3, "│", border_attr)
    _safe_addstr(stdscr, 4, 0, "├" + "─" * (w - 2) + "┤", border_attr)

    tab_key = TABS[state["tab"]][1]
    rows = _build_lines(
        report,
        tab_key,
        state["warn_only"],
        list(state["hist_ram"]),
        list(state["hist_temp"]),
        list(state["hist_io"]),
        rates=state["rates"],
        app_sort=state["app_sort"],
        fs_sort=state["fs_sort"],
        disk_hogs=state["disk_hogs"],
        bench_result=state["bench_result"],
        bench_show_history=state["bench_show_history"],
        search=state["search"],
    )
    body_h = h - 7
    if tab_key == "overview" and not state["search"] and w >= 96 and h >= 25:
        for r_idx in range(body_h):
            y = 5 + r_idx
            _safe_addstr(stdscr, y, 0, "│", border_attr)
            _safe_border_right(stdscr, y, "│", border_attr)
        _draw_btop_overview(stdscr, state, h, w)
        visible = rows[:body_h]
    else:
        if rows:
            state["cursor"] = max(0, min(state["cursor"], len(rows) - 1))
            if state["cursor"] < state["scroll"]:
                state["scroll"] = state["cursor"]
            elif state["cursor"] >= state["scroll"] + body_h:
                state["scroll"] = state["cursor"] - body_h + 1
        max_scroll = max(0, len(rows) - body_h)
        state["scroll"] = max(0, min(state["scroll"], max_scroll))
        visible = rows[state["scroll"] : state["scroll"] + body_h]

        inner_w = max(1, w - 3)
        for r_idx in range(body_h):
            y = 5 + r_idx
            _safe_addstr(stdscr, y, 0, "│", border_attr)
            if r_idx < len(visible):
                txt, cp, _ = visible[r_idx]
                abs_idx = state["scroll"] + r_idx
                attr = curses.color_pair(cp) if cp else 0
                if abs_idx == state["cursor"] and state["cursor_visible"]:
                    attr = attr | curses.A_REVERSE
                _safe_addstr(stdscr, y, 1, txt[:inner_w].ljust(inner_w) if (abs_idx == state["cursor"] and state["cursor_visible"]) else txt[:inner_w], attr)
            _safe_border_right(stdscr, y, "│", border_attr)

    _safe_addstr(stdscr, h - 2, 0, "╰" + "─" * (w - 2) + "╯", border_attr)
    flash = state["flash"] if time.monotonic() < state["flash_until"] else ""
    if state["search_mode"]:
        _safe_addstr(stdscr, h - 1, 0, f" /{state['search']}_   (Enter:Apply  Esc:Clear)", curses.color_pair(3) | curses.A_BOLD)
    elif flash:
        _safe_addstr(stdscr, h - 1, 0, f" {flash}", curses.color_pair(2) | curses.A_BOLD)
    else:
        filt = "ON" if state["warn_only"] else "off"
        s_tag = f"  Search:'{state['search']}'" if state["search"] else ""
        footer = f" 1-9/Click:Tabs  a:Actions  /:Find  Enter:Details  f:Warn({filt})  q:Quit{s_tag}"
        _safe_addstr(stdscr, h - 1, 0, footer, curses.color_pair(5))
        if not (tab_key == "overview" and not state["search"] and w >= 96 and h >= 25) and len(rows) > body_h:
            pos = f"{state['scroll'] + 1}-{state['scroll'] + len(visible)}/{len(rows)}"
            _safe_addstr(stdscr, h - 1, w - len(pos) - 2, pos, curses.color_pair(1))

    if state["modal"]:
        m = state["modal"]
        _draw_modal(stdscr, m["title"], m["body"], m["footer"])

    stdscr.refresh()
    return (tab_boxes, rows)


def _curses_main(stdscr: Any, interval: float, privileged: bool) -> int:
    curses.curs_set(0)
    curses.start_color()
    curses.use_default_colors()
    curses.init_pair(1, curses.COLOR_CYAN, -1)
    curses.init_pair(2, curses.COLOR_GREEN, -1)
    curses.init_pair(3, curses.COLOR_YELLOW, -1)
    curses.init_pair(4, curses.COLOR_RED, -1)
    curses.init_pair(5, curses.COLOR_WHITE, -1)
    try:
        curses.mousemask(curses.ALL_MOUSE_EVENTS | curses.REPORT_MOUSE_POSITION)
    except curses.error:
        pass

    stdscr.keypad(True)
    stdscr.timeout(150)

    tracker = RateTracker()
    state: dict[str, Any] = {
        "tab": 0,
        "scroll": 0,
        "cursor": 0,
        "cursor_visible": False,
        "warn_only": False,
        "paused": False,
        "interval": max(0.5, interval),
        "hist_cpu": deque(maxlen=120),
        "hist_ram": deque(maxlen=120),
        "hist_temp": deque(maxlen=120),
        "hist_io": deque(maxlen=120),
        "hist_disk_w": deque(maxlen=120),
        "rates": {},
        "app_sort": "rss",
        "fs_sort": "use_pct",
        "disk_hogs": None,
        "bench_result": None,
        "bench_show_history": False,
        "privileged": privileged,
        "search": "",
        "search_mode": False,
        "modal": None,
        "flash": "",
        "flash_until": 0.0,
        "report": None,
    }

    def set_flash(msg: str, secs: float = 2.5) -> None:
        state["flash"] = msg
        state["flash_until"] = time.monotonic() + secs

    def refresh() -> None:
        rep = engine.run_all(privileged=state["privileged"])
        state["report"] = rep
        rt = tracker.sample()
        state["rates"] = rt
        state["hist_cpu"].append(rt.get("cpu_pct", 0.0))
        state["hist_ram"].append(rep["checks"]["memory"]["used_pct"])
        max_t = max((t["temp_c"] for t in rep["checks"]["thermals"]["temps"]), default=0.0)
        state["hist_temp"].append(max_t)
        io_p = rep["checks"]["memory"]["psi_io"].get("full", {}).get("avg300", 0.0)
        state["hist_io"].append(io_p)
        state["hist_disk_w"].append(rt.get("disk_write_mbs", 0.0))

    def run_quick_suite() -> None:
        set_flash("Running quick benchmark suite (seq R/W, 4K, CPU, RAM, net)...", 20.0)
        _draw_screen(stdscr, state)
        bench.run_suite(quick=True, include_cliff=False)
        state["tab"] = len(TABS) - 1
        state["bench_show_history"] = False
        set_flash("Quick benchmark suite complete and saved.", 4.0)

    def run_full_suite() -> None:
        set_flash("Running full benchmark suite + 10s thermal ramp...", 40.0)
        _draw_screen(stdscr, state)
        bench.run_suite(quick=False, include_cliff=False)
        state["tab"] = len(TABS) - 1
        state["bench_show_history"] = False
        set_flash("Full benchmark suite complete and saved.", 4.0)

    def run_cliff_suite() -> None:
        set_flash("Running 2 GiB QLC write-cliff burst test...", 40.0)
        _draw_screen(stdscr, state)
        bench.run_suite(quick=True, include_cliff=True)
        state["tab"] = len(TABS) - 1
        state["bench_show_history"] = False
        set_flash("QLC write-cliff test complete and saved.", 4.0)

    def open_actions_menu() -> None:
        priv_lbl = "ON" if state["privileged"] else "off"
        state["modal"] = {
            "kind": "menu",
            "title": "Actions Menu",
            "body": [
                "1) Run quick benchmark suite (saves to history)",
                "2) Run full benchmark suite (+ 10s thermal ramp)",
                "3) Run 2 GiB QLC write-cliff burst test",
                "4) Scan biggest folders (~ and ~/.cache)",
                "5) Quick cleanup (Empty Trash / Clear thumbnails)",
                "6) Cycle power profile (power-saver/balanced/perf)",
                f"7) Toggle privileged checks dmsetup/smartctl ({priv_lbl})",
                "8) Save JSON snapshot",
                "9) Save Markdown report",
            ],
            "footer": "1-9:Run  Esc/q:Close",
            "handlers": {
                ord("1"): run_quick_suite,
                ord("2"): run_full_suite,
                ord("3"): run_cliff_suite,
                ord("4"): lambda: (
                    set_flash("Scanning biggest folders in ~ and ~/.cache...", 5.0),
                    _draw_screen(stdscr, state),
                    state.__setitem__("disk_hogs", actions.scan_disk_hogs(10)),
                    state.__setitem__("tab", 2),
                    set_flash(f"Found {len(state['disk_hogs'])} largest folders."),
                ),
                ord("5"): lambda: state.__setitem__(
                    "modal",
                    {
                        "kind": "cleanup",
                        "title": "Quick Cleanup",
                        "body": [
                            "1) Empty Trash (~/.local/share/Trash)",
                            "2) Clear thumbnails cache (~/.cache/thumbnails)",
                            "",
                            "Note: journal logs require sudo (`sudo journalctl --vacuum-size=200M`).",
                        ],
                        "footer": "1/2:Run  Esc/q:Close",
                    },
                ),
                ord("6"): lambda: (
                    set_flash(actions.cycle_power_profile()[1], 3.0),
                    refresh(),
                ),
                ord("7"): lambda: (
                    state.__setitem__("privileged", not state["privileged"]),
                    set_flash(f"Privileged checks {'ON' if state['privileged'] else 'off'}", 2.5),
                    refresh(),
                ),
                ord("8"): lambda: (
                    _save_json(),
                ),
                ord("9"): lambda: (
                    _save_md(),
                ),
            },
        }

    def _save_json() -> None:
        fname = f"ldiag-report-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
        try:
            with open(fname, "w", encoding="utf-8") as fh:
                json.dump(state["report"], fh, indent=2)
            set_flash(f"Saved {fname}", 3.0)
        except OSError as exc:
            set_flash(f"Save failed: {exc}", 3.0)

    def _save_md() -> None:
        fname = f"ldiag-report-{datetime.now().strftime('%Y%m%d-%H%M%S')}.md"
        try:
            with open(fname, "w", encoding="utf-8") as fh:
                fh.write(actions.render_markdown(state["report"]))
            set_flash(f"Saved {fname}", 3.0)
        except OSError as exc:
            set_flash(f"Save failed: {exc}", 3.0)

    refresh()
    last_refresh = time.monotonic()
    tab_boxes, rows = _draw_screen(stdscr, state)

    while True:
        ch = stdscr.getch()
        now = time.monotonic()

        # Active modal intercepts keys
        if state["modal"] is not None:
            m = state["modal"]
            if ch != -1:
                if m.get("kind") == "confirm":
                    if ch in (ord("y"), ord("Y")):
                        cb = m["on_confirm"]
                        state["modal"] = None
                        cb()
                    elif ch in (ord("n"), ord("N"), 27, ord("q")):
                        state["modal"] = None
                elif m.get("kind") == "menu":
                    handlers = m.get("handlers", {})
                    if ch in handlers:
                        fn = handlers[ch]
                        state["modal"] = None
                        fn()
                    elif ch in (27, ord("q"), ord("Q")):
                        state["modal"] = None
                elif m.get("kind") == "cleanup":
                    if ch == ord("1"):
                        state["modal"] = None
                        set_flash(actions.empty_trash(), 3.0)
                    elif ch == ord("2"):
                        state["modal"] = None
                        set_flash(actions.clear_thumbnails(), 3.0)
                    elif ch in (27, ord("q"), ord("Q")):
                        state["modal"] = None
                else:
                    if ch in (27, ord("q"), ord("Q"), ord("\n"), 10, 13):
                        state["modal"] = None
            tab_boxes, rows = _draw_screen(stdscr, state)
            continue

        # Live search input mode
        if state["search_mode"]:
            if ch == 27:  # Esc clears
                state["search"] = ""
                state["search_mode"] = False
                state["scroll"] = 0
                state["cursor"] = 0
            elif ch in (10, 13):  # Enter keeps filter
                state["search_mode"] = False
            elif ch in (curses.KEY_BACKSPACE, 127, 8):
                state["search"] = state["search"][:-1]
                state["scroll"] = 0
            elif 32 <= ch <= 126:
                state["search"] += chr(ch)
                state["scroll"] = 0
                state["cursor"] = 0
            tab_boxes, rows = _draw_screen(stdscr, state)
            continue

        if ch == curses.KEY_MOUSE:
            try:
                _, mx, my, _, bstate = curses.getmouse()
                if bstate & curses.BUTTON4_PRESSED:
                    state["scroll"] = max(0, state["scroll"] - 3)
                elif bstate & curses.BUTTON5_PRESSED:
                    state["scroll"] += 3
                elif bstate & (curses.BUTTON1_CLICKED | curses.BUTTON1_RELEASED):
                    if my == 3:
                        for x0, x1, t_idx in tab_boxes:
                            if x0 <= mx <= x1:
                                state["tab"] = t_idx
                                state["scroll"] = 0
                                state["cursor"] = 0
                                state["cursor_visible"] = False
                                break
                    elif my >= 5:
                        clicked = state["scroll"] + (my - 5)
                        if 0 <= clicked < len(rows):
                            state["cursor"] = clicked
                            state["cursor_visible"] = True
            except curses.error:
                pass
        elif ch in (ord("q"), ord("Q")):
            return 0
        elif ch == 27:
            if state["search"]:
                state["search"] = ""
                state["scroll"] = 0
            else:
                return 0
        elif ch == ord("/"):
            state["search_mode"] = True
        elif ch in (ord("\t"), curses.KEY_RIGHT, ord("l")):
            state["tab"] = (state["tab"] + 1) % len(TABS)
            state["scroll"] = 0
            state["cursor"] = 0
            state["cursor_visible"] = False
        elif ch in (curses.KEY_BTAB, curses.KEY_LEFT, ord("h")):
            state["tab"] = (state["tab"] - 1) % len(TABS)
            state["scroll"] = 0
            state["cursor"] = 0
            state["cursor_visible"] = False
        elif ord("1") <= ch <= ord(str(len(TABS))):
            state["tab"] = ch - ord("1")
            state["scroll"] = 0
            state["cursor"] = 0
            state["cursor_visible"] = False
        elif ch in (curses.KEY_DOWN, ord("j")):
            state["cursor_visible"] = True
            state["cursor"] = min(max(0, len(rows) - 1), state["cursor"] + 1)
        elif ch in (curses.KEY_UP, ord("k")):
            state["cursor_visible"] = True
            state["cursor"] = max(0, state["cursor"] - 1)
        elif ch == curses.KEY_NPAGE:
            state["cursor_visible"] = True
            state["cursor"] = min(max(0, len(rows) - 1), state["cursor"] + 10)
        elif ch == curses.KEY_PPAGE:
            state["cursor_visible"] = True
            state["cursor"] = max(0, state["cursor"] - 10)
        elif ch in (10, 13):  # Enter -> detail drawer
            if 0 <= state["cursor"] < len(rows) and rows[state["cursor"]][2]:
                meta = rows[state["cursor"]][2]
                assert meta is not None
                if meta["kind"] == "app":
                    app = meta["item"]
                    body = [f"App: {app['app']}  |  RAM: {app['rss_mib']} MiB  |  CPU: {app.get('cpu_pct', 0.0)}%  |  Procs: {app['procs']}"]
                    body.extend(actions.process_details(app["pid"]))
                    state["modal"] = {"kind": "info", "title": f"Process Details: {app['app']}", "body": body, "footer": "Enter/Esc/q:Close"}
                elif meta["kind"] == "unit":
                    logs = actions.unit_logs(meta["unit"], user=meta["user"], lines=12)
                    state["modal"] = {"kind": "info", "title": f"Unit Logs: {meta['unit']}", "body": logs, "footer": "Enter/Esc/q:Close"}
                elif meta["kind"] == "finding":
                    it = meta["item"]
                    body = [f"Severity: {it['severity']}  |  Category: {it['category']}", "", it.get("detail", "")]
                    if it.get("fix"):
                        body += ["", f"Fix: {it['fix']}"]
                    state["modal"] = {"kind": "info", "title": it["title"][:60], "body": body, "footer": "Enter/Esc/q:Close"}
                elif meta["kind"] == "fs":
                    fs = meta["item"]
                    body = [
                        f"Device: {fs['device']}",
                        f"Mount:  {fs['mount']} ({fs['fstype']})",
                        f"Used:   {fs['use_pct']}%  |  Avail: {fs['avail_kb'] / (1024*1024):.1f} GiB",
                    ]
                    state["modal"] = {"kind": "info", "title": f"Filesystem: {fs['mount']}", "body": body, "footer": "Enter/Esc/q:Close"}
                elif meta["kind"] == "dir":
                    d = meta["item"]
                    state["modal"] = {"kind": "info", "title": "Disk Hog Folder", "body": [f"Path: {d['path']}", f"Size: {d['size']}"], "footer": "Enter/Esc/q:Close"}
        elif ch in (ord("x"), ord("X")):  # Kill app / restart failed user unit
            if 0 <= state["cursor"] < len(rows) and rows[state["cursor"]][2]:
                meta = rows[state["cursor"]][2]
                assert meta is not None
                if meta["kind"] == "app":
                    app = meta["item"]
                    def _do_kill(pid: int = app["pid"], name: str = app["app"]) -> None:
                        _, msg = actions.kill_pid(pid)
                        set_flash(f"{name}: {msg}", 3.0)
                        refresh()
                    state["modal"] = {
                        "kind": "confirm",
                        "title": "Confirm Stop Process",
                        "body": [f"Send SIGTERM to lead PID {app['pid']} of '{app['app']}'?", f"Current RAM: {app['rss_mib']} MiB   CPU: {app.get('cpu_pct', 0.0)}%"],
                        "footer": "y:Confirm  n/Esc:Cancel",
                        "on_confirm": _do_kill,
                    }
                elif meta["kind"] == "unit" and meta["user"]:
                    unit = meta["unit"]
                    def _do_restart(u: str = unit) -> None:
                        _, msg = actions.restart_user_unit(u)
                        set_flash(msg, 3.0)
                        refresh()
                    state["modal"] = {
                        "kind": "confirm",
                        "title": "Confirm Restart User Service",
                        "body": [f"Restart user systemd unit '{unit}'?"],
                        "footer": "y:Confirm  n/Esc:Cancel",
                        "on_confirm": _do_restart,
                    }
        elif ch in (ord("o"), ord("O")):
            tab_key = TABS[state["tab"]][1]
            if tab_key == "memory":
                idx = (_APP_SORTS.index(state["app_sort"]) + 1) % len(_APP_SORTS)
                state["app_sort"] = _APP_SORTS[idx]
                set_flash(f"Apps sorted by {state['app_sort']}")
            elif tab_key == "storage":
                idx = (_FS_SORTS.index(state["fs_sort"]) + 1) % len(_FS_SORTS)
                state["fs_sort"] = _FS_SORTS[idx]
                set_flash(f"Filesystems sorted by {state['fs_sort']}")
        elif ch in (ord("d"), ord("D")):
            set_flash("Scanning biggest folders in ~ and ~/.cache...", 5.0)
            _draw_screen(stdscr, state)
            state["disk_hogs"] = actions.scan_disk_hogs(10)
            set_flash(f"Found {len(state['disk_hogs'])} largest folders.")
        elif ch in (ord("a"), ord("A")):
            open_actions_menu()
        elif ch in (ord("v"), ord("V")):
            state["bench_show_history"] = not state["bench_show_history"]
            state["scroll"] = 0
            set_flash("Showing benchmark history" if state["bench_show_history"] else "Showing latest benchmark run", 2.0)
        elif ch in (ord("t"), ord("T")):
            state["modal"] = {
                "kind": "confirm",
                "title": "Run Full Benchmark Suite (+10s Thermal Ramp)",
                "body": [
                    "Runs storage, 4K IOPS, metadata, archive extract, CPU SHA-256,",
                    "10s thermal ramp, jitter, RAM, compression, DNS, loopback, ping, GPU.",
                ],
                "footer": "y:Run  n/Esc:Cancel",
                "on_confirm": run_full_suite,
            }
        elif ch in (ord("w"), ord("W")):
            state["modal"] = {
                "kind": "confirm",
                "title": "Run 2 GiB QLC Write-Cliff Test",
                "body": [
                    "Writes 2 GiB in 256 MiB chunks with fsync to check SLC cache drop,",
                    "then deletes the temporary file immediately.",
                ],
                "footer": "y:Run  n/Esc:Cancel",
                "on_confirm": run_cliff_suite,
            }
        elif ch in (ord("b"), ord("B")):
            if TABS[state["tab"]][1] == "bench":
                state["modal"] = {
                    "kind": "confirm",
                    "title": "Run Quick Benchmark Suite",
                    "body": [
                        "Runs seq R/W, 4K IOPS, metadata, archive extract, CPU SHA-256,",
                        "jitter, RAM BW/latency, compress, DNS, loopback, ping, GPU wake.",
                    ],
                    "footer": "y:Run  n/Esc:Cancel",
                    "on_confirm": run_quick_suite,
                }
            else:
                def _do_bench() -> None:
                    set_flash("Running 256 MiB temp write benchmark...", 10.0)
                    _draw_screen(stdscr, state)
                    res = actions.bench_ssd_write(256)
                    state["bench_result"] = res
                    if res.get("ok"):
                        set_flash(f"SSD write bench: {res['write_mbs']} MB/s ({res['elapsed_s']}s)", 4.0)
                    else:
                        set_flash(f"Bench failed: {res.get('error')}", 4.0)
                state["modal"] = {
                    "kind": "confirm",
                    "title": "Safe 256 MiB SSD Write Benchmark",
                    "body": [
                        "Writes 256 MiB of random bytes to a temp file in ~, calls fsync,",
                        "measures real MB/s, and deletes the file immediately.",
                    ],
                    "footer": "y:Run  n/Esc:Cancel",
                    "on_confirm": _do_bench,
                }
        elif ch in (ord("c"), ord("C")):
            state["modal"] = {
                "kind": "cleanup",
                "title": "Quick Cleanup",
                "body": [
                    "1) Empty Trash (~/.local/share/Trash)",
                    "2) Clear thumbnails cache (~/.cache/thumbnails)",
                    "",
                    "Note: journal logs require sudo (`sudo journalctl --vacuum-size=200M`).",
                ],
                "footer": "1/2:Run  Esc/q:Close",
            }
        elif ch == ord("P"):
            state["privileged"] = not state["privileged"]
            set_flash(f"Privileged checks {'ON' if state['privileged'] else 'off'}", 2.5)
            refresh()
        elif ch == ord("p"):
            _, msg = actions.cycle_power_profile()
            set_flash(msg, 3.0)
            refresh()
        elif ch in (ord("r"), ord("R")):
            refresh()
            last_refresh = now
            set_flash("Refreshed.", 1.5)
        elif ch in (ord("f"), ord("F")):
            state["warn_only"] = not state["warn_only"]
            state["scroll"] = 0
            state["cursor"] = 0
        elif ch == ord(" "):
            state["paused"] = not state["paused"]
        elif ch in (ord("s"), ord("S")):
            _save_json()
        elif ch in (ord("m"), ord("M")):
            _save_md()

        if not state["paused"] and (now - last_refresh) >= state["interval"]:
            refresh()
            last_refresh = now

        tab_boxes, rows = _draw_screen(stdscr, state)


def run(interval: float = 2.0, privileged: bool = False) -> int:
    """Launch full-screen curses UI; restores terminal cleanly on exit."""
    try:
        return curses.wrapper(_curses_main, interval, privileged)
    except KeyboardInterrupt:
        return 0
