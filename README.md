<p align="center">
  <img src="assets/banner.jpg" alt="ldiag" width="100%">
</p>

<p align="center">
  <strong>See what's heating up, filling up, or slowing down your Linux machine.</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/platform-Linux-38BDF8?style=flat-square" alt="Linux">
  <img src="https://img.shields.io/badge/python-3.10%2B-4ADE80?style=flat-square" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/dependencies-none-E6ECF5?style=flat-square" alt="No dependencies">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-FACC15?style=flat-square" alt="MIT License"></a>
</p>

`ldiag` is a fast, single-command terminal diagnostics and benchmark tool for Linux. It reads directly from `/proc`, `/sys`, `hwmon`, and standard system utilities using only the Python 3 standard library — no `pip install`, no compiling, and no background daemon.

Type `ldiag` and it opens in its own full-screen terminal window. Press `q` when you're done and it closes cleanly, leaving nothing behind in your terminal history.

## Screenshots

<table>
  <tr>
    <td><img src="assets/screenshots/overview.png" alt="ldiag Overview tab"></td>
    <td><img src="assets/screenshots/storage.png" alt="ldiag Storage tab"></td>
  </tr>
  <tr>
    <td align="center"><sub>Overview — live CPU, RAM, temps, disk R/W, network, and ranked findings</sub></td>
    <td align="center"><sub>Storage — NVMe info, filesystem fullness, LUKS flags, and latency</sub></td>
  </tr>
  <tr>
    <td><img src="assets/screenshots/memory.png" alt="ldiag Memory tab"></td>
    <td><img src="assets/screenshots/cpu_gpu.png" alt="ldiag CPU and GPU tab"></td>
  </tr>
  <tr>
    <td align="center"><sub>Memory — zram/swap, dirty-page sysctls, and apps grouped by RAM and CPU%</sub></td>
    <td align="center"><sub>CPU/GPU — per-core clocks, throttle counters, battery wear, and hybrid GPUs</sub></td>
  </tr>
</table>

## What It Checks

- **Thermals & Fans:** `hwmon` CPU/GPU/NVMe/Wi-Fi temperatures, fan RPMs, and consolidated CPU overheat warnings.
- **Storage, NVMe & LUKS:** Filesystem fullness (flagging QLC SSD fill cliffs), `/proc/diskstats` read/write latency, `/etc/crypttab` workqueue flags (`no-read-workqueue`, `no-write-workqueue`), `fstrim.timer`, and optional `dmsetup` / `smartctl` via `--priv`.
- **Memory & Swap:** Live RAM usage, `zram` priority, dirty-page sysctls, PSI stall pressure, and top apps aggregated across child processes (like Chrome or Electron).
- **CPU, Power & GPUs:** Per-core MHz and usage, scaling driver/governor/EPP, power profile switching, thermal throttle counts, battery wear, and hybrid AMD/NVIDIA GPU status.
- **Services & Logs:** Failed systemd units (system and user), user coredumps, journal disk usage, and filtered kernel warning traces.
- **Network & Posture:** Live `rx/tx` KB/s, listening sockets, AppArmor state, and non-interactive `sudo` check.
- **Built-in Benchmarks:** Sequential read/write, random 4K IOPS with `p50`/`p95`/`p99` latency, tiny-file metadata ops, archive extract, opt-in 2 GiB QLC write-cliff test, single/multi-core SHA-256, thermal ramp, scheduler jitter, RAM bandwidth/latency, compression ratio, DNS latency, loopback throughput, gateway ping, and GPU wake latency.

## Install

### Linux (quick install from source)

```bash
curl -fsSL https://raw.githubusercontent.com/itsadityapidurkar/ldiag/main/install.sh | bash
```

Or clone manually:

```bash
git clone https://github.com/itsadityapidurkar/ldiag.git
cd ldiag
chmod +x ldiag-bin
ln -sf "$(pwd)/ldiag-bin" ~/.local/bin/ldiag
```

### Package Managers

Packaging manifests are included in [`packaging/`](packaging/) and ready for the first tagged release (`v0.1.0`). See [`packaging/RELEASING.md`](packaging/RELEASING.md) for publish steps.

| Channel | Config in repo | Planned install command (after publish) |
| :--- | :--- | :--- |
| **PyPI** | Live on [PyPI](https://pypi.org/project/ldiag-cli/) | `pipx install ldiag-cli` or `pip install ldiag-cli` |
| **npm** | Live on [npm](https://www.npmjs.com/package/ldiag-cli) | `npx ldiag-cli` or `npm install -g ldiag-cli` |
| **Homebrew** | Live on [homebrew-ldiag](https://github.com/itsadityapidurkar/homebrew-ldiag) | `brew install itsadityapidurkar/ldiag/ldiag` |
| **Arch Linux (AUR)** | [`packaging/aur/PKGBUILD`](packaging/aur/PKGBUILD) | `yay -S ldiag` |
| **Fedora (COPR / RPM)** | [`packaging/fedora/ldiag.spec`](packaging/fedora/ldiag.spec) | `sudo dnf copr enable itsadityapidurkar/ldiag && sudo dnf install ldiag` |
| **Flathub (Flatpak)** | [`packaging/flatpak/`](packaging/flatpak/) | `flatpak install flathub io.github.itsadityapidurkar.ldiag` |

## Usage

Run the full-screen window:

```bash
ldiag
```

### Keyboard & Mouse Controls

| Key | Action |
| :--- | :--- |
| `1`–`9`, `Tab`, `←`/`→`, or click | Switch tabs (`Overview`, `Thermals`, `Storage`, `Memory`, `CPU/GPU`, `Services`, `Network`, `Fixes`, `Bench`) |
| `↑`/`↓`, `j`/`k`, `PgUp`/`PgDn`, wheel | Move cursor and scroll |
| `/` | Live-filter rows on the current tab (`Esc` clears) |
| `Enter` | Open detail popup (process cmdline/FDs, failed unit logs, filesystem info, full finding/fix) |
| `o` | Cycle sort order (`Memory`: RAM / CPU / procs; `Storage`: % used / free space) |
| `d` | Find the biggest folders in `~` and `~/.cache` (`Storage` tab) |
| `b` | Run a safe 256 MiB SSD write benchmark (`Storage` / `Bench` tab, asks first) |
| `c` | Open quick cleanup menu (empty Trash or clear thumbnails) |
| `p` | Cycle power profile (`power-saver` / `balanced` / `performance`) |
| `x` | Stop selected app's lead PID or restart selected failed user service (asks `[y/N]` first) |
| `f` | Toggle `WARN`/`CRIT` filter |
| `Space` / `r` | Pause auto-refresh / refresh immediately |
| `s` / `m` | Export JSON snapshot / Markdown report to current directory |
| `q` / `Esc` | Quit cleanly (restores terminal with no scrollback left behind) |

### One-Shot CLI Commands

| Command | What it does |
| :--- | :--- |
| `ldiag diagnose` | Run every check once and print a summary |
| `ldiag diagnose --md [file]` | Export report as Markdown (stdout or file) |
| `ldiag diagnose --json` | Print machine-readable JSON |
| `ldiag temps` | Temperatures and fan RPMs |
| `ldiag io [--priv]` | Storage, NVMe, LUKS flags, latency (`--priv` adds `dmsetup` and `smartctl`) |
| `ldiag mem` | RAM, `zram`, dirty pages, PSI, and top apps |
| `ldiag cpu` | Scaling, per-core clocks, throttle counters, battery, and GPUs |
| `ldiag logs` | Failed systemd units, coredumps, and kernel warnings |
| `ldiag net` | Listening ports, interfaces, AppArmor, and sudo check |
| `ldiag fix` | Print copyable commands for active warnings (never runs them) |
| `ldiag bench [--full] [--cliff] [--history]` | Run benchmarks and save history to `~/.local/share/ldiag/benchmarks.json` |
| `ldiag alert [-n 15]` | Watch quietly and send `notify-send` alerts on hot temps, full disks, or I/O stalls |

## Optional System Tools

`ldiag` works with zero external packages, and uses these automatically when present:

- `smartmontools` (`smartctl`) — NVMe SMART health with `--priv`
- `lvm2` (`dmsetup`) — live LUKS table flags with `--priv`
- `power-profiles-daemon` (`powerprofilesctl`) — view and switch power profiles
- `libnotify` (`notify-send`) — desktop notifications for `ldiag alert`
- `iputils-ping` (`ping`) — default gateway latency in `ldiag bench`

## Development & Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

[MIT](LICENSE) — Copyright (c) 2026 Aditya Pidurkar
