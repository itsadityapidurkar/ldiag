"""Unit tests for ldiag parsers, engine, and CLI."""

from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stdout

from ldiag import actions, bench, braille, cli, engine, rates, tui
from ldiag.checks.memory import parse_meminfo
from ldiag.checks.storage import parse_diskstats


class TestParsers(unittest.TestCase):
    def test_parse_meminfo(self) -> None:
        sample = (
            "MemTotal:       15759812 kB\n"
            "MemAvailable:    7095460 kB\n"
            "Dirty:             21076 kB\n"
            "BadLineWithoutColon\n"
        )
        parsed = parse_meminfo(sample)
        self.assertEqual(parsed["MemTotal"], 15759812)
        self.assertEqual(parsed["MemAvailable"], 7095460)
        self.assertEqual(parsed["Dirty"], 21076)

    def test_parse_diskstats_filters_partitions(self) -> None:
        sample = (
            " 259       0 nvme0n1 100 0 1000 200 50 0 500 100 0 300 300 0 0 0 0\n"
            " 259       1 nvme0n1p1 10 0 100 20 5 0 50 10 0 30 30 0 0 0 0\n"
            "   8       0 sda 10 0 100 20 2 0 20 40 0 60 60 0 0 0 0\n"
            "   8       1 sda1 1 0 10 2 0 0 0 0 0 2 2 0 0 0 0\n"
        )
        rows = parse_diskstats(sample)
        names = [r["name"] for r in rows]
        self.assertEqual(names, ["nvme0n1", "sda"])
        self.assertEqual(rows[0]["avg_read_ms"], 2.0)
        self.assertEqual(rows[0]["avg_write_ms"], 2.0)
        self.assertEqual(rows[1]["avg_write_ms"], 20.0)


class TestEngineAndCLI(unittest.TestCase):
    def test_run_all_returns_sorted_findings(self) -> None:
        report = engine.run_all(privileged=False)
        self.assertIn("summary", report)
        self.assertIn("checks", report)
        order = {"CRIT": 0, "WARN": 1, "INFO": 2, "OK": 3}
        ranks = [order[f["severity"]] for f in report["findings"]]
        self.assertEqual(ranks, sorted(ranks))

    def test_cli_json_subcommands(self) -> None:
        for cmd in ("diagnose", "temps", "io", "mem", "cpu", "logs", "net"):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli.main([cmd, "--json"])
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertIn("timestamp", payload)

    def test_cli_md_export(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli.main(["diagnose", "--md"])
        self.assertEqual(rc, 0)
        self.assertIn("# ldiag report", buf.getvalue())

    def test_cli_fix_runs_cleanly(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli.main(["fix"])
        self.assertEqual(rc, 0)
        self.assertIn("ldiag fix", buf.getvalue())

    def test_rates_and_small_bench(self) -> None:
        tracker = rates.RateTracker()
        s1 = tracker.sample()
        self.assertIn("cpu_pct", s1)
        self.assertIn("disk_read_mbs", s1)
        res = actions.bench_ssd_write(size_mb=4, target_dir="/tmp")
        self.assertTrue(res["ok"])
        self.assertGreater(res["write_mbs"], 0.0)

    def test_benchmark_functions(self) -> None:
        self.assertTrue(bench.bench_seq_rw(size_mb=4, target_dir="/tmp")["ok"])
        self.assertTrue(bench.bench_random_4k(ops=32, target_dir="/tmp")["ok"])
        self.assertTrue(bench.bench_metadata(count=40, target_dir="/tmp")["ok"])
        self.assertTrue(bench.bench_archive_extract(files=20, target_dir="/tmp")["ok"])
        self.assertTrue(bench.bench_cpu_sha256(seconds=0.1)["ok"])
        self.assertTrue(bench.bench_jitter(samples=5, sleep_ms=5.0)["ok"])
        self.assertTrue(bench.bench_ram_bandwidth(size_mb=8)["ok"])
        self.assertTrue(bench.bench_ram_latency(iters=10000)["ok"])
        self.assertTrue(bench.bench_zram_compress(size_mb=1)["ok"])
        self.assertTrue(bench.bench_loopback(size_mb=4)["ok"])

    def test_braille_plot(self) -> None:
        blk = braille.braille_plot([0.0, 25.0, 50.0, 75.0, 100.0], width=12, height=3, min_val=0.0, max_val=100.0)
        self.assertEqual(len(blk), 3)
        self.assertTrue(all(len(r) == 12 for r in blk))
        rows = braille.braille_plot([0.0, 25.0, 50.0, 75.0, 100.0], width=12, height=3, min_val=0.0, max_val=100.0, mode="braille")
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(len(r) == 12 for r in rows))
        for r in rows:
            for ch in r:
                self.assertTrue(0x2800 <= ord(ch) <= 0x28FF)
        cur, avg, pk = braille.stats([10.0, 20.0, 30.0])
        self.assertEqual((cur, avg, pk), (30.0, 20.0, 30.0))
        self.assertEqual(braille.fan_frame(0, now=1.0), "·")
        self.assertIn(braille.fan_frame(3600, now=1.2), ("|", "/", "─", "\\"))
        self.assertEqual(braille.fan_pct(0), 0.0)
        self.assertEqual(braille.fan_pct(3000, max_rpm=6000), 50.0)
        self.assertEqual(braille.fan_pct(9000, max_rpm=6000), 100.0)
        art = braille.fan_art(3600, now=1.0)
        self.assertEqual(len(art), 7)
        self.assertTrue(all(len(line) == 13 for line in art))

    def test_tui_helpers_tabs_sort_and_search(self) -> None:
        self.assertEqual(tui.health_score({"CRIT": 0, "WARN": 0, "INFO": 0, "OK": 5}), 100)
        self.assertEqual(tui.health_score({"CRIT": 1, "WARN": 2, "INFO": 1, "OK": 0}), 53)
        self.assertEqual(len(tui.sparkline([10, 50, 100], max_val=100.0, width=10)), 3)
        report = engine.run_all(privileged=False)
        for _, key in tui.TABS:
            lines = tui._build_lines(report, key, False, [30.0, 31.0], [65.0, 68.0], [0.1, 0.2], app_sort="cpu", fs_sort="avail_kb")
            self.assertTrue(len(lines) > 0)
        filtered = tui._build_lines(report, "memory", False, [], [], [], search="zzz-no-such-match-zzz")
        self.assertIn("No rows matching", filtered[0][0])


if __name__ == "__main__":
    unittest.main()
