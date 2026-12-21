"""Zero-dependency real-world benchmarks for storage, CPU, thermals, memory, network, and GPU."""

from __future__ import annotations

import concurrent.futures
import hashlib
import io
import json
import os
import random
import shutil
import socket
import tarfile
import tempfile
import threading
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ldiag.checks import cpu_gpu, thermals
from ldiag.util import read_text, run_cmd

HISTORY_PATH = Path.home() / ".local" / "share" / "ldiag" / "benchmarks.json"


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return round(s[idx], 3)


def _drop_cache(fd: int) -> None:
    if hasattr(os, "posix_fadvise") and hasattr(os, "POSIX_FADV_DONTNEED"):
        try:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        except OSError:
            pass


def bench_seq_rw(size_mb: int = 256, target_dir: str | None = None) -> dict[str, Any]:
    """Sequential random-byte write (with fsync) and uncached read-back."""
    base = target_dir or str(Path.home())
    chunk = os.urandom(1024 * 1024)
    fd, path = tempfile.mkstemp(prefix=".ldiag-seq-", dir=base)
    try:
        t0 = time.monotonic()
        with os.fdopen(fd, "wb") as fh:
            for _ in range(size_mb):
                fh.write(chunk)
            fh.flush()
            os.fsync(fh.fileno())
            w_elapsed = max(0.001, time.monotonic() - t0)
            _drop_cache(fh.fileno())

        r0 = time.monotonic()
        with open(path, "rb") as rf:
            _drop_cache(rf.fileno())
            while rf.read(1024 * 1024):
                pass
        r_elapsed = max(0.001, time.monotonic() - r0)
        return {
            "name": "seq_rw",
            "ok": True,
            "size_mb": size_mb,
            "write_mbs": round(size_mb / w_elapsed, 1),
            "read_mbs": round(size_mb / r_elapsed, 1),
        }
    except OSError as exc:
        return {"name": "seq_rw", "ok": False, "error": str(exc)}
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def bench_random_4k(ops: int = 512, target_dir: str | None = None) -> dict[str, Any]:
    """Random 4 KiB write+fsync/read latency percentiles (p50/p95/p99) and IOPS."""
    base = target_dir or str(Path.home())
    file_mb = 32
    blocks = (file_mb * 1024 * 1024) // 4096
    fd, path = tempfile.mkstemp(prefix=".ldiag-4k-", dir=base)
    block = os.urandom(4096)
    rng = random.Random(42)
    w_lat: list[float] = []
    r_lat: list[float] = []
    try:
        with os.fdopen(fd, "r+b") as fh:
            fh.truncate(file_mb * 1024 * 1024)
            os.fsync(fh.fileno())
            t0 = time.monotonic()
            for _ in range(ops):
                off = rng.randrange(0, blocks) * 4096
                s = time.monotonic()
                fh.seek(off)
                fh.write(block)
                os.fdatasync(fh.fileno()) if hasattr(os, "fdatasync") else os.fsync(fh.fileno())
                w_lat.append((time.monotonic() - s) * 1000.0)
            w_tot = max(0.001, time.monotonic() - t0)

            _drop_cache(fh.fileno())
            t1 = time.monotonic()
            for _ in range(ops):
                off = rng.randrange(0, blocks) * 4096
                s = time.monotonic()
                fh.seek(off)
                fh.read(4096)
                r_lat.append((time.monotonic() - s) * 1000.0)
            r_tot = max(0.001, time.monotonic() - t1)

        return {
            "name": "random_4k",
            "ok": True,
            "ops": ops,
            "write_iops": round(ops / w_tot, 1),
            "read_iops": round(ops / r_tot, 1),
            "w_p50_ms": _pct(w_lat, 50),
            "w_p95_ms": _pct(w_lat, 95),
            "w_p99_ms": _pct(w_lat, 99),
            "r_p50_ms": _pct(r_lat, 50),
            "r_p95_ms": _pct(r_lat, 95),
        }
    except OSError as exc:
        return {"name": "random_4k", "ok": False, "error": str(exc)}
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def bench_metadata(count: int = 1000, target_dir: str | None = None) -> dict[str, Any]:
    """Create, stat, and delete tiny files to mimic copy/paste and folder creation."""
    base = target_dir or str(Path.home())
    tdir = tempfile.mkdtemp(prefix=".ldiag-meta-", dir=base)
    try:
        t0 = time.monotonic()
        for i in range(count):
            p = os.path.join(tdir, f"f{i}")
            with open(p, "wb") as fh:
                fh.write(b"x")
        c_t = max(0.001, time.monotonic() - t0)

        t1 = time.monotonic()
        for i in range(count):
            os.stat(os.path.join(tdir, f"f{i}"))
        s_t = max(0.001, time.monotonic() - t1)

        t2 = time.monotonic()
        for i in range(count):
            os.unlink(os.path.join(tdir, f"f{i}"))
        d_t = max(0.001, time.monotonic() - t2)

        return {
            "name": "metadata",
            "ok": True,
            "count": count,
            "create_ops_s": round(count / c_t, 1),
            "stat_ops_s": round(count / s_t, 1),
            "delete_ops_s": round(count / d_t, 1),
        }
    except OSError as exc:
        return {"name": "metadata", "ok": False, "error": str(exc)}
    finally:
        shutil.rmtree(tdir, ignore_errors=True)


def bench_qlc_cliff(size_mb: int = 2048, step_mb: int = 256, target_dir: str | None = None) -> dict[str, Any]:
    """Opt-in larger burst write in chunks to reveal QLC SLC-cache speed drops."""
    base = target_dir or str(Path.home())
    chunk = os.urandom(1024 * 1024)
    fd, path = tempfile.mkstemp(prefix=".ldiag-cliff-", dir=base)
    samples: list[float] = []
    try:
        with os.fdopen(fd, "wb") as fh:
            written = 0
            while written < size_mb:
                take = min(step_mb, size_mb - written)
                t0 = time.monotonic()
                for _ in range(take):
                    fh.write(chunk)
                fh.flush()
                os.fsync(fh.fileno())
                dt = max(0.001, time.monotonic() - t0)
                samples.append(round(take / dt, 1))
                written += take
        return {
            "name": "qlc_cliff",
            "ok": True,
            "size_mb": size_mb,
            "step_mb": step_mb,
            "chunk_mbs": samples,
            "min_mbs": min(samples) if samples else 0.0,
            "max_mbs": max(samples) if samples else 0.0,
        }
    except OSError as exc:
        return {"name": "qlc_cliff", "ok": False, "error": str(exc)}
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def bench_archive_extract(files: int = 200, target_dir: str | None = None) -> dict[str, Any]:
    """Build an in-memory tar.gz and time real extraction to disk."""
    buf = io.BytesIO()
    payload = (b"ldiag-archive-test-" * 512)[:8192]
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for i in range(files):
            info = tarfile.TarInfo(name=f"dir_{i % 10}/file_{i}.bin")
            info.size = len(payload)
            tf.addfile(info, io.BytesIO(payload))
    raw_tar = buf.getvalue()
    base = target_dir or str(Path.home())
    tdir = tempfile.mkdtemp(prefix=".ldiag-tar-", dir=base)
    try:
        t0 = time.monotonic()
        with tarfile.open(fileobj=io.BytesIO(raw_tar), mode="r:gz") as tf:
            tf.extractall(tdir)
        dt = max(0.001, time.monotonic() - t0)
        return {
            "name": "archive_extract",
            "ok": True,
            "files": files,
            "elapsed_ms": round(dt * 1000.0, 1),
            "files_per_s": round(files / dt, 1),
        }
    except (OSError, tarfile.TarError) as exc:
        return {"name": "archive_extract", "ok": False, "error": str(exc)}
    finally:
        shutil.rmtree(tdir, ignore_errors=True)


def _sha256_loop(seconds: float) -> int:
    data = b"A" * (1024 * 1024)
    end = time.monotonic() + seconds
    mb = 0
    while time.monotonic() < end:
        hashlib.sha256(data).digest()
        mb += 1
    return mb


def bench_cpu_sha256(seconds: float = 1.5) -> dict[str, Any]:
    """Single-core and multi-core SHA-256 throughput (also proxies crypto speed)."""
    t0 = time.monotonic()
    single_mb = _sha256_loop(seconds)
    s_dt = max(0.001, time.monotonic() - t0)

    workers = max(1, os.cpu_count() or 1)
    t1 = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        multi_mb = sum(ex.map(_sha256_loop, [seconds] * workers))
    m_dt = max(0.001, time.monotonic() - t1)
    return {
        "name": "cpu_sha256",
        "ok": True,
        "threads": workers,
        "single_mbs": round(single_mb / s_dt, 1),
        "multi_mbs": round(multi_mb / m_dt, 1),
    }


def bench_thermal_ramp(seconds: float = 10.0) -> dict[str, Any]:
    """Load CPU briefly and record temp rise, fan RPM climb, and throttle delta."""
    th_start = thermals.collect()
    cg_start = cpu_gpu.collect()
    start_t = max((t["temp_c"] for t in th_start["temps"]), default=0.0)
    start_fan = max((f["rpm"] for f in th_start["fans"]), default=0)
    throt_0 = cg_start["throttle"]["core_throttle_events"] + cg_start["throttle"]["package_throttle_events"]

    workers = max(1, os.cpu_count() or 1)
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(_sha256_loop, [seconds] * workers))

    th_end = thermals.collect()
    cg_end = cpu_gpu.collect()
    end_t = max((t["temp_c"] for t in th_end["temps"]), default=0.0)
    end_fan = max((f["rpm"] for f in th_end["fans"]), default=0)
    throt_1 = cg_end["throttle"]["core_throttle_events"] + cg_end["throttle"]["package_throttle_events"]
    return {
        "name": "thermal_ramp",
        "ok": True,
        "duration_s": seconds,
        "start_c": round(start_t, 1),
        "peak_c": round(end_t, 1),
        "start_rpm": start_fan,
        "end_rpm": end_fan,
        "throttle_delta": max(0, throt_1 - throt_0),
    }


def bench_jitter(samples: int = 80, sleep_ms: float = 10.0) -> dict[str, Any]:
    """Measure kernel wake-up latency jitter (proxy for UI stutter)."""
    target = sleep_ms / 1000.0
    lat_ms: list[float] = []
    for _ in range(samples):
        t0 = time.monotonic()
        time.sleep(target)
        delta_ms = max(0.0, (time.monotonic() - t0 - target) * 1000.0)
        lat_ms.append(delta_ms)
    return {
        "name": "jitter",
        "ok": True,
        "samples": samples,
        "p50_ms": _pct(lat_ms, 50),
        "p95_ms": _pct(lat_ms, 95),
        "p99_ms": _pct(lat_ms, 99),
    }


def bench_ram_bandwidth(size_mb: int = 256) -> dict[str, Any]:
    """In-memory bytearray copy throughput in GiB/s."""
    src = bytearray(os.urandom(size_mb * 1024 * 1024))
    dst = bytearray(len(src))
    loops = 3
    t0 = time.monotonic()
    for _ in range(loops):
        dst[:] = src
    dt = max(0.001, time.monotonic() - t0)
    gb = (size_mb * loops) / 1024.0
    return {"name": "ram_bw", "ok": True, "size_mb": size_mb, "copy_gbs": round(gb / dt, 2)}


def bench_ram_latency(iters: int = 150000) -> dict[str, Any]:
    """Simple pointer-chasing style index-chain latency in ns/hop."""
    n = 65536
    rng = random.Random(7)
    arr = list(range(n))
    rng.shuffle(arr)
    idx = 0
    t0 = time.monotonic()
    for _ in range(iters):
        idx = arr[idx]
    dt = max(1e-9, time.monotonic() - t0)
    return {"name": "ram_latency", "ok": True, "iters": iters, "ns_per_hop": round((dt * 1e9) / iters, 1), "_sink": idx}


def bench_zram_compress(size_mb: int = 32) -> dict[str, Any]:
    """Compression ratio and speed on realistic mixed text data."""
    sample = (b"kernel log entry cpu=0 temp=71.2C status=ok path=/var/log/syslog\n" * 16384)[: size_mb * 1024 * 1024]
    t0 = time.monotonic()
    comp = zlib.compress(sample, level=3)
    dt = max(0.001, time.monotonic() - t0)
    ratio = round(len(sample) / max(1, len(comp)), 2)
    return {
        "name": "compress",
        "ok": True,
        "algo": "zlib-3",
        "ratio": ratio,
        "speed_mbs": round((len(sample) / (1024 * 1024)) / dt, 1),
    }


def bench_dns(domains: tuple[str, ...] = ("deb.debian.org", "github.com", "cloudflare.com")) -> dict[str, Any]:
    """Time DNS resolution latency across public domains."""
    times: list[float] = []
    errors = 0
    for d in domains:
        t0 = time.monotonic()
        try:
            socket.getaddrinfo(d, 443)
            times.append((time.monotonic() - t0) * 1000.0)
        except OSError:
            errors += 1
    if not times:
        return {"name": "dns", "ok": False, "error": "DNS lookup failed for all domains"}
    return {
        "name": "dns",
        "ok": True,
        "avg_ms": round(sum(times) / len(times), 1),
        "max_ms": round(max(times), 1),
        "errors": errors,
    }


def bench_loopback(size_mb: int = 64) -> dict[str, Any]:
    """Local TCP loopback throughput in MB/s."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    total_bytes = size_mb * 1024 * 1024
    received = [0]

    def server() -> None:
        conn, _ = srv.accept()
        try:
            while True:
                data = conn.recv(65536)
                if not data:
                    break
                received[0] += len(data)
        finally:
            conn.close()
            srv.close()

    th = threading.Thread(target=server, daemon=True)
    th.start()
    cli = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    chunk = b"L" * 65536
    try:
        t0 = time.monotonic()
        cli.connect(("127.0.0.1", port))
        sent = 0
        while sent < total_bytes:
            cli.sendall(chunk)
            sent += len(chunk)
        cli.close()
        th.join(timeout=5.0)
        dt = max(0.001, time.monotonic() - t0)
        return {"name": "loopback", "ok": True, "size_mb": size_mb, "mbs": round(size_mb / dt, 1)}
    except OSError as exc:
        return {"name": "loopback", "ok": False, "error": str(exc)}


def _default_gateway() -> str | None:
    raw = read_text("/proc/net/route")
    for line in raw.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 3 and parts[1] == "00000000":
            hex_ip = parts[2]
            try:
                octets = [str(int(hex_ip[i : i + 2], 16)) for i in (6, 4, 2, 0)]
                return ".".join(octets)
            except ValueError:
                return None
    return None


def bench_gateway_ping(count: int = 4) -> dict[str, Any]:
    """Ping default gateway for average latency and packet loss."""
    gw = _default_gateway()
    if not gw:
        return {"name": "gateway_ping", "ok": False, "error": "No default gateway found"}
    rc, out, err = run_cmd(["ping", "-c", str(count), "-W", "1", gw], timeout=8.0)
    if rc != 0:
        return {"name": "gateway_ping", "ok": False, "gateway": gw, "error": err.strip() or "ping failed"}
    avg_ms = None
    loss_pct = None
    for line in out.splitlines():
        if "packet loss" in line:
            for tok in line.split(","):
                if "packet loss" in tok:
                    loss_pct = tok.strip()
        if "rtt min/avg/max" in line and "=" in line:
            stats = line.split("=", 1)[1].strip().split()[0].split("/")
            if len(stats) >= 2:
                avg_ms = float(stats[1])
    return {"name": "gateway_ping", "ok": True, "gateway": gw, "avg_ms": avg_ms, "loss": loss_pct}


def bench_gpu_wake() -> dict[str, Any]:
    """Measure NVIDIA query/wake latency and report optional glmark2/vkcube availability."""
    has_glmark = shutil.which("glmark2") is not None
    has_vkcube = shutil.which("vkcube") is not None
    t0 = time.monotonic()
    rc, out, _ = run_cmd(["nvidia-smi", "--query-gpu=name,power.draw,temperature.gpu", "--format=csv,noheader"], timeout=6.0)
    elapsed_ms = round((time.monotonic() - t0) * 1000.0, 1)
    return {
        "name": "gpu_wake",
        "ok": rc == 0,
        "nvidia_smi_ms": elapsed_ms if rc == 0 else None,
        "info": out.strip() if rc == 0 else "nvidia-smi unavailable",
        "glmark2": has_glmark,
        "vkcube": has_vkcube,
    }


def run_suite(quick: bool = True, include_cliff: bool = False) -> dict[str, Any]:
    """Run all benchmarks and save entry to ~/.local/share/ldiag/benchmarks.json."""
    results: dict[str, Any] = {
        "seq_rw": bench_seq_rw(size_mb=128 if quick else 256),
        "random_4k": bench_random_4k(ops=256 if quick else 512),
        "metadata": bench_metadata(count=500 if quick else 1000),
        "archive_extract": bench_archive_extract(files=150 if quick else 250),
        "cpu_sha256": bench_cpu_sha256(seconds=0.8 if quick else 1.5),
        "jitter": bench_jitter(samples=40 if quick else 80),
        "ram_bw": bench_ram_bandwidth(size_mb=128 if quick else 256),
        "ram_latency": bench_ram_latency(iters=100000 if quick else 200000),
        "compress": bench_zram_compress(size_mb=16 if quick else 32),
        "dns": bench_dns(),
        "loopback": bench_loopback(size_mb=32 if quick else 64),
        "gateway_ping": bench_gateway_ping(count=4),
        "gpu_wake": bench_gpu_wake(),
    }
    if not quick:
        results["thermal_ramp"] = bench_thermal_ramp(seconds=10.0)
    if include_cliff:
        results["qlc_cliff"] = bench_qlc_cliff(size_mb=2048)

    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "quick": quick,
        "results": results,
    }
    save_history(entry)
    return entry


def load_history(limit: int = 20) -> list[dict[str, Any]]:
    if not HISTORY_PATH.exists():
        return []
    try:
        data = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        return data[-limit:] if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def save_history(entry: dict[str, Any], keep: int = 30) -> None:
    try:
        HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
        hist = load_history(keep)
        hist.append(entry)
        HISTORY_PATH.write_text(json.dumps(hist[-keep:], indent=2), encoding="utf-8")
    except OSError:
        pass
