<p align="center">
  <img src="assets/banner.jpg" alt="ldiag banner" width="100%">
</p>

# ldiag

A small command-line tool that checks what's heating up, filling up, or slowing down your Linux machine.

It only uses the Python 3 standard library. No `pip install`, no compiling, no web server. It runs out of the box on Kali, Debian, Ubuntu, Fedora, Arch, and most other Linux distros.

## Run it

Type `ldiag` and it opens in its own full-screen terminal window. Press `q` or `Esc` when you're done and it closes cleanly, leaving nothing behind in your terminal history.

```bash
ldiag
```

### Keys inside the window

- `1` to `9`, `Tab`, left/right arrows, or mouse click to switch tabs
- Up/down arrows, `j`/`k`, `PgUp`/`PgDn`, or mouse wheel to scroll
- `/` to live-filter rows on any tab (`Esc` clears)
- `Enter` on a process, failed unit, filesystem, folder, or finding for details
- `o` to cycle sort order (`Memory`: RAM / CPU / procs; `Storage`: % used / free space)
- `d` in `Storage` to find the biggest folders in `~` and `~/.cache`
- `b` in `Storage` or `Bench` to run a safe 256 MiB SSD write test
- `c` for quick cleanup (empty Trash or clear thumbnails cache)
- `p` to cycle power profiles (`power-saver` / `balanced` / `performance`)
- `x` on a top app or failed user service to stop/restart it (asks `[y/N]` first)
- `f` to show only warnings and critical issues
- `Space` to pause or resume live refresh
- `r` to refresh right now
- `s` to save a JSON snapshot, `m` to save a Markdown report
- `q` or `Esc` to quit

## One-shot commands

```bash
ldiag diagnose        # run every check once
ldiag diagnose --md   # export as Markdown (pass a file path or omit for stdout)
ldiag diagnose --json # machine-readable output
ldiag temps           # temps and fan speeds
ldiag io --priv       # disks, NVMe, LUKS flags, plus dmsetup/smartctl via pkexec
ldiag mem             # RAM, zram, dirty pages, and top apps by memory
ldiag cpu             # CPU scaling, per-core clocks, throttle counts, battery, GPUs
ldiag logs            # failed services, crashes, and recent kernel warnings
ldiag net             # open ports, network traffic, AppArmor, sudo check
ldiag fix             # copyable commands for anything flagged (never runs them)
ldiag bench           # run quick storage/CPU/memory/network benchmarks (saves history)
ldiag bench --full    # include longer runs + 10s thermal ramp test
ldiag bench --cliff   # include 2 GiB QLC write-cliff burst test
ldiag bench --history # view saved benchmark runs
ldiag alert -n 15     # watch quietly and send desktop alerts on spikes
```

## Install on your PATH

```bash
ln -sf ~/ai/Projects/ldiag/ldiag-bin ~/.local/bin/ldiag
```

## Run tests

```bash
cd ~/ai/Projects/ldiag
python3 -m unittest discover -s tests -v
```
