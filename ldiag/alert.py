"""Quiet background alert watcher using notify-send."""

from __future__ import annotations

import time

from ldiag import engine
from ldiag.util import run_cmd


def watch_alerts(interval: float = 15.0, cooldown: float = 300.0) -> int:
    """Poll silently and notify only on critical temps, /boot >= 85%, or high I/O stalls."""
    last_sent: dict[str, float] = {}

    def maybe_notify(key: str, title: str, body: str, urgency: str = "normal") -> None:
        now = time.monotonic()
        if (now - last_sent.get(key, -1e9)) < cooldown:
            return
        run_cmd(["notify-send", "-u", urgency, "-a", "ldiag", title, body])
        last_sent[key] = now

    print(f"ldiag alert watcher running every {interval:.0f}s (Ctrl-C to stop)...")
    try:
        while True:
            report = engine.run_all(privileged=False)
            th = report["checks"]["thermals"]
            max_t = max((t["temp_c"] for t in th["temps"]), default=0.0)
            if max_t >= 92.0:
                maybe_notify("temp", f"ldiag: CPU/sensor hot ({max_t:.1f} C)", "Check `ldiag temps` or heavy apps.", "critical")

            for fs in report["checks"]["storage"]["filesystems"]:
                if fs["mount"] == "/boot" and fs["use_pct"] >= 85:
                    maybe_notify("boot", f"ldiag: /boot is {fs['use_pct']}% full", "Clear old kernels or orphan inodes.", "critical")
                elif fs["mount"] == "/" and fs["use_pct"] >= 90:
                    maybe_notify("root", f"ldiag: / is {fs['use_pct']}% full", "Low disk space on root partition.", "critical")

            io_full = report["checks"]["memory"]["psi_io"].get("full", {}).get("avg300", 0.0)
            if io_full >= 5.0:
                maybe_notify("io", f"ldiag: High I/O stall ({io_full:.1f}%)", "Processes are blocked waiting on disk.", "normal")

            time.sleep(max(3.0, interval))
    except KeyboardInterrupt:
        print("\nStopped.")
        return 0
