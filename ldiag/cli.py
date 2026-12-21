"""Command-line interface for ldiag."""

from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Any

from ldiag import __version__, actions, alert, bench, engine, tui
from ldiag.ui import badge, bar, bold, dim, section


def _print_findings(findings: list[dict[str, str]], show_fix: bool = True) -> None:
    if not findings:
        print("  No findings.")
        return
    for item in findings:
        print(f"  {badge(item['severity'])} {bold(item['title'])} {dim('(' + item['category'] + ')')}")
        if item.get("detail"):
            print(f"         {item['detail']}")
        if show_fix and item.get("fix"):
            print(f"         {dim('Fix:')} {item['fix']}")


def _render_thermals(data: dict[str, Any]) -> None:
    print(section("Thermals & Fans"))
    if data["fans"]:
        for f in data["fans"]:
            print(f"  FAN  {f['chip']}/{f['label']:<12} {f['rpm']:>6} RPM")
    else:
        print("  No fan RPM sensors exposed by hwmon.")
    for t in data["temps"]:
        limit = f" (crit {t['crit_c']} C)" if t.get("crit_c") else ""
        print(f"  TEMP {t['chip']}/{t['label']:<12} {t['temp_c']:>5.1f} C{dim(limit)}")
    _print_findings(data["findings"])


def _render_storage(data: dict[str, Any]) -> None:
    print(section("Storage, NVMe & LUKS"))
    for d in data["nvme"]:
        print(f"  NVME {d['device']}: {d['model']} {dim('fw=' + d['firmware'] + ' state=' + d['state'])}")
    print(f"  TRIM fstrim.timer: {data['fstrim_timer']}")
    for fs in data["filesystems"]:
        if fs["mount"] in ("/", "/boot", "/boot/efi", "/home") or fs["use_pct"] >= 70:
            avail_g = fs["avail_kb"] / (1024 * 1024)
            print(f"  FS   {fs['mount']:<12} {bar(fs['use_pct'], 16)} {fs['use_pct']:>3}% ({avail_g:.1f} GiB free, {fs['fstype']})")
    for ds in data["diskstats"]:
        if ds["writes"] > 0 or ds["reads"] > 0:
            print(f"  IO   {ds['label']:<16} avg_r={ds['avg_read_ms']:>6.2f}ms  avg_w={ds['avg_write_ms']:>6.2f}ms  writes={ds['writes']}")
    for c in data["crypttab"]:
        print(f"  LUKS {c['name']}: {c['options']}")
    for name, table in data.get("dm_tables", {}).items():
        print(f"  DM   {name}: {table}")
    for dev, status in data.get("smart", {}).items():
        print(f"  SMART {dev}: {status}")
    _print_findings(data["findings"])


def _render_memory(data: dict[str, Any]) -> None:
    print(section("Memory & Swap"))
    print(
        f"  RAM  {bar(data['used_pct'], 16)} {data['used_pct']:>5.1f}%  "
        f"(avail {data['available_mib']:.0f} / {data['total_mib']:.0f} MiB, dirty {data['dirty_mib']:.1f} MiB)"
    )
    for sw in data["swaps"]:
        size_g = sw["size_kb"] / (1024 * 1024)
        used_m = sw["used_kb"] / 1024
        print(f"  SWAP {sw['name']:<16} {size_g:>5.1f} GiB  used={used_m:>6.1f} MiB  prio={sw['priority']}")
    vm = data["sysctls"]
    print(
        f"  VM   swappiness={vm['vm.swappiness']}  dirty_bytes={vm['vm.dirty_bytes']}  "
        f"dirty_bg_bytes={vm['vm.dirty_background_bytes']}  vfs_cache_pressure={vm['vm.vfs_cache_pressure']}"
    )
    io_full = data["psi_io"].get("full", {}).get("avg300", 0.0)
    mem_full = data["psi_memory"].get("full", {}).get("avg300", 0.0)
    print(f"  PSI  io_full_avg300={io_full}%  mem_full_avg300={mem_full}%")
    if data["top_apps"]:
        print(f"  {dim('Top Apps (aggregated RSS):')}")
        for app in data["top_apps"][:8]:
            print(f"    {app['rss_mib']:>7.1f} MiB  ({app['procs']:>2} procs)  {app['app']}")
    _print_findings(data["findings"])


def _render_cpu(data: dict[str, Any]) -> None:
    print(section("CPU, Power & GPU"))
    print(f"  CPU  {data['model']}")
    print(
        f"  GOV  driver={data['driver']}  governor={data['governor']}  "
        f"epp={data['epp']}  profile={data['power_profile']}"
    )
    print(f"  LOAD {' '.join(data['loadavg'])}")
    for b in data["batteries"]:
        health = f" health={b['health_pct']}%" if b["health_pct"] is not None else ""
        print(f"  BAT  {b['name']}: {b['capacity_pct']}% ({b['status']}){health}")
    for g in data["gpus"]:
        print(f"  GPU  {g['slot']} [{g['runtime_status']}] {g['name']}")
    _print_findings(data["findings"])


def _render_services(data: dict[str, Any]) -> None:
    print(section("Services & Logs"))
    print(f"  JRNL {data['journal_usage']}")
    print(
        f"  FAIL system={len(data['failed_system_units'])}  "
        f"user={len(data['failed_user_units'])}  "
        f"user_coredumps={len(data['coredumps'])}"
    )
    if data["kernel_warnings"]:
        print(f"  {dim('Recent kernel warnings (latest 5):')}")
        for line in data["kernel_warnings"][-5:]:
            print(f"    {line[:110]}")
    _print_findings(data["findings"])


def _render_network(data: dict[str, Any]) -> None:
    print(section("Network & Posture"))
    print(f"  POSTURE apparmor={data['apparmor_enabled']}  nopasswd_sudo={data['nopasswd_sudo']}")
    for iface in data["interfaces"]:
        print(f"  NIC  {iface['iface']:<14} rx={iface['rx_mib']:>8.1f} MiB  tx={iface['tx_mib']:>8.1f} MiB")
    print(f"  SOCK {len(data['listeners'])} listening sockets")
    _print_findings(data["findings"])


RENDERERS = {
    "thermals": _render_thermals,
    "storage": _render_storage,
    "memory": _render_memory,
    "cpu_gpu": _render_cpu,
    "services": _render_services,
    "network": _render_network,
}

SUBCMD_MAP = {
    "temps": "thermals",
    "io": "storage",
    "mem": "memory",
    "cpu": "cpu_gpu",
    "logs": "services",
    "net": "network",
}


def _render_diagnose(report: dict[str, Any]) -> None:
    s = report["summary"]
    print(
        bold(f"ldiag {__version__}")
        + f"  host={report['host']}  kernel={report['kernel']}  "
        + f"CRIT={s['CRIT']} WARN={s['WARN']} INFO={s['INFO']} OK={s['OK']}"
    )
    for name, renderer in RENDERERS.items():
        renderer(report["checks"][name])
    print(section("Ranked Findings Summary"))
    _print_findings([f for f in report["findings"] if f["severity"] in ("CRIT", "WARN", "INFO")])


def _render_fix(report: dict[str, Any]) -> None:
    actionable = [f for f in report["findings"] if f.get("fix") and f["severity"] in ("CRIT", "WARN")]
    print(bold("ldiag fix") + dim(" (nothing runs automatically — copy what you want)"))
    if not actionable:
        print("  Everything looks good. No fixes needed right now.")
        return
    for i, item in enumerate(actionable, start=1):
        print(f"\n  {i}. {badge(item['severity'])} {bold(item['title'])}")
        print(f"     {item['detail']}")
        print(f"     Command: {item['fix']}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ldiag",
        description="Checks what's slowing down, heating up, or filling up your Linux machine.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--json", action="store_true", help="Print output as JSON")
    parser.add_argument("--priv", action="store_true", help="Allow pkexec/sudo for dmsetup and smartctl")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="Print output as JSON")
    common.add_argument("--priv", action="store_true", help="Allow pkexec/sudo for dmsetup and smartctl")

    sub = parser.add_subparsers(dest="command")
    diag_p = sub.add_parser("diagnose", parents=[common], help="Run every check once and print the report")
    diag_p.add_argument("--md", nargs="?", const="-", default=None, help="Export report as Markdown (optional file path)")
    sub.add_parser("temps", parents=[common], help="Temps and fan speeds")
    sub.add_parser("io", parents=[common], help="Disks, NVMe, LUKS flags, and write latency")
    sub.add_parser("mem", parents=[common], help="RAM, zram, dirty pages, and top apps")
    sub.add_parser("cpu", parents=[common], help="CPU scaling, power profile, battery, and GPUs")
    sub.add_parser("logs", parents=[common], help="Failed services, crashes, and kernel warnings")
    sub.add_parser("net", parents=[common], help="Open ports, network traffic, and basic checks")
    sub.add_parser("fix", parents=[common], help="Print copyable commands for active warnings")

    tui_p = sub.add_parser("tui", parents=[common], help="Open the full-screen window (leaves no history)")
    tui_p.add_argument("-n", "--interval", type=float, default=2.0, help="Seconds between refreshes")

    watch_p = sub.add_parser("watch", parents=[common], help="Same as tui")
    watch_p.add_argument("-n", "--interval", type=float, default=2.0, help="Seconds between refreshes")

    alert_p = sub.add_parser("alert", help="Watch quietly and send desktop alerts on spikes")
    alert_p.add_argument("-n", "--interval", type=float, default=15.0, help="Seconds between checks")
    alert_p.add_argument("--cooldown", type=float, default=300.0, help="Seconds between repeat alerts")

    bench_p = sub.add_parser("bench", parents=[common], help="Run storage, CPU, memory, and network benchmarks")
    bench_p.add_argument("--full", action="store_true", help="Run longer suite including 10s thermal ramp")
    bench_p.add_argument("--cliff", action="store_true", help="Include 2 GiB QLC write-cliff burst test")
    bench_p.add_argument("--history", action="store_true", help="Show saved benchmark history")
    return parser


def _render_bench(entry: dict[str, Any]) -> None:
    r = entry.get("results", {})
    print(section(f"Benchmark Results ({entry.get('timestamp', '')})"))
    for key, val in r.items():
        if not val.get("ok"):
            print(f"  {badge('WARN')} {key}: {val.get('error', 'failed')}")
            continue
        if key == "seq_rw":
            print(f"  SEQ  write={val['write_mbs']} MB/s  read={val['read_mbs']} MB/s ({val['size_mb']} MiB)")
        elif key == "random_4k":
            print(f"  4K   w={val['write_iops']} IOPS (p50={val['w_p50_ms']}ms p95={val['w_p95_ms']}ms p99={val['w_p99_ms']}ms)  r={val['read_iops']} IOPS (p50={val['r_p50_ms']}ms)")
        elif key == "metadata":
            print(f"  META create={val['create_ops_s']}/s  stat={val['stat_ops_s']}/s  delete={val['delete_ops_s']}/s ({val['count']} files)")
        elif key == "archive_extract":
            print(f"  TAR  {val['files']} files in {val['elapsed_ms']} ms ({val['files_per_s']} files/s)")
        elif key == "qlc_cliff":
            print(f"  QLC  min={val['min_mbs']} MB/s  max={val['max_mbs']} MB/s  chunks={val['chunk_mbs']}")
        elif key == "cpu_sha256":
            print(f"  CPU  single={val['single_mbs']} MB/s  multi({val['threads']}T)={val['multi_mbs']} MB/s")
        elif key == "thermal_ramp":
            print(f"  HEAT {val['start_c']}C -> {val['peak_c']}C  fan {val['start_rpm']} -> {val['end_rpm']} RPM  throttle_delta={val['throttle_delta']}")
        elif key == "jitter":
            print(f"  JIT  p50={val['p50_ms']}ms  p95={val['p95_ms']}ms  p99={val['p99_ms']}ms")
        elif key == "ram_bw":
            print(f"  RAM  copy={val['copy_gbs']} GiB/s")
        elif key == "ram_latency":
            print(f"  MLAT {val['ns_per_hop']} ns/hop")
        elif key == "compress":
            print(f"  COMP {val['algo']} ratio={val['ratio']}x  speed={val['speed_mbs']} MB/s")
        elif key == "dns":
            print(f"  DNS  avg={val['avg_ms']} ms  max={val['max_ms']} ms  errors={val['errors']}")
        elif key == "loopback":
            print(f"  LOOP {val['mbs']} MB/s ({val['size_mb']} MiB)")
        elif key == "gateway_ping":
            print(f"  PING gw={val['gateway']} avg={val['avg_ms']} ms ({val['loss']})")
        elif key == "gpu_wake":
            print(f"  GPU  nvidia-smi={val['nvidia_smi_ms']} ms  glmark2={val['glmark2']}  vkcube={val['vkcube']}")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    cmd = args.command
    as_json = bool(getattr(args, "json", False))
    privileged = bool(getattr(args, "priv", False))

    if cmd == "alert":
        return alert.watch_alerts(interval=float(args.interval), cooldown=float(args.cooldown))

    if cmd == "bench":
        if getattr(args, "history", False):
            hist = bench.load_history(15)
            if as_json:
                print(json.dumps(hist, indent=2))
            elif not hist:
                print("No saved benchmark runs yet. Run `ldiag bench`.")
            else:
                for item in hist:
                    _render_bench(item)
            return 0
        entry = bench.run_suite(quick=not args.full, include_cliff=bool(args.cliff))
        if as_json:
            print(json.dumps(entry, indent=2))
        else:
            _render_bench(entry)
        return 0

    try:
        # Plain `ldiag` in an interactive terminal opens the alternate-screen TUI
        if cmd is None and not as_json and sys.stdout.isatty() and sys.stdin.isatty():
            return tui.run(interval=2.0, privileged=privileged)

        if cmd in ("tui", "watch"):
            return tui.run(interval=float(getattr(args, "interval", 2.0)), privileged=privileged)

        cmd = cmd or "diagnose"

        if cmd in SUBCMD_MAP:
            mod_name = SUBCMD_MAP[cmd]
            payload = engine.run_one(mod_name, privileged=privileged)
            if as_json:
                print(json.dumps(payload, indent=2))
            else:
                RENDERERS[mod_name](payload["data"])
            return 0

        report = engine.run_all(privileged=privileged)
        md_target = getattr(args, "md", None)
        if md_target is not None:
            md = actions.render_markdown(report)
            if md_target == "-":
                print(md)
            else:
                with open(md_target, "w", encoding="utf-8") as fh:
                    fh.write(md)
                print(f"Saved Markdown report to {md_target}")
        elif as_json:
            print(json.dumps(report, indent=2))
        elif cmd == "fix":
            _render_fix(report)
        else:
            _render_diagnose(report)
        return 0
    except KeyboardInterrupt:
        return 0
