#!/usr/bin/env python3
"""Sample board health without opening camera device nodes."""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import time
from datetime import datetime

ROOT = Path(__file__).resolve().parents[1] / "问题记录" / "board-monitor"
BOOT_ID = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
BOOT_DIR = ROOT / BOOT_ID
INTERVAL = 1.0
RETENTION = 7 * 86400
running = True


def read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def fields(directory, names):
    return {name: value for name in names
            if (value := read(directory / name)) is not None}


def number_fields(text, names):
    values = {}
    for line in (text or "").splitlines():
        key, _, value = line.partition(":")
        if key in names:
            values[key] = int(value.split()[0])
    return values


def sample():
    temperatures = {}
    for zone in Path("/sys/class/thermal").glob("thermal_zone*"):
        name, temp = read(zone / "type"), read(zone / "temp")
        if name and temp is not None:
            temperatures[name] = int(temp)
    cpu_freq = {p.name: fields(p, ("scaling_cur_freq", "scaling_max_freq"))
                for p in Path("/sys/devices/system/cpu/cpufreq").glob("policy*")}
    devfreq = {p.name: fields(p, ("cur_freq", "max_freq"))
               for p in Path("/sys/class/devfreq").iterdir()}
    power = {p.name: fields(p, ("type", "online", "status", "voltage_now",
                                "current_now", "voltage_max", "current_max", "usb_type"))
             for p in Path("/sys/class/power_supply").iterdir()}
    hwmon = {}
    for p in Path("/sys/class/hwmon").glob("hwmon*"):
        name = read(p / "name") or p.name
        inputs = [f.name for f in p.iterdir()
                  if re.fullmatch(r"(?:in|curr|power|fan)\d+_input|pwm\d+", f.name)]
        if inputs:
            hwmon[name] = fields(p, inputs)
    watchdog = {p.name: fields(p, ("identity", "bootstatus", "status", "state"))
                for p in Path("/sys/class/watchdog").glob("watchdog*")}
    camera = {}
    for name in ("rkisp0-vir0", "rkisp-unite0", "rkcif-mipi-lvds"):
        content = read("/proc/" + name) or ""
        camera[name] = [line.strip() for line in content.splitlines()
                        if re.search(r"Interrupt|^Output\s|^Isp online|frame amount|"
                                     r"fps:|all err count|csi (?:over flow|bandwidth lack|size err)|"
                                     r"err (?:sot sync|crc|ecc2|frm seq)", line)]
    mem = number_fields(read("/proc/meminfo"),
                        {"MemAvailable", "SwapFree", "CmaFree", "CmaAllocated"})
    cpu = (read("/proc/stat") or "").splitlines()
    cpu_ticks = [int(x) for x in cpu[0].split()[1:]] if cpu else []
    stat = os.statvfs(BOOT_DIR)
    return {
        "time": datetime.now().astimezone().isoformat(timespec="milliseconds"),
        "uptime_s": float(read("/proc/uptime").split()[0]),
        "thermal_mC": temperatures,
        "cpu_ticks": cpu_ticks,
        "loadavg": read("/proc/loadavg"),
        "cpu_freq_kHz": cpu_freq,
        "devfreq_Hz": devfreq,
        "mem_kB": mem,
        "power_supply_uV_uA": power,
        "hwmon": hwmon,
        "watchdog": watchdog,
        "camera": camera,
        "disk_free_bytes": stat.f_bavail * stat.f_frsize,
    }


def sync(file):
    file.flush()
    os.fsync(file.fileno())


def sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def snapshot():
    path = BOOT_DIR / "boot-info.txt"
    if path.exists():
        return
    with path.open("w") as file:
        for cmd in (["uname", "-a"], ["cat", "/proc/cmdline"],
                    ["journalctl", "--list-boots", "--no-pager"],
                    ["journalctl", "-k", "-b", "-1", "-n", "120", "--no-pager"],
                    ["journalctl", "-b", "-1", "-n", "60", "--no-pager"],
                    ["dmesg"]):
            file.write("\n$ " + " ".join(cmd) + "\n")
            try:
                result = subprocess.run(cmd, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, text=True, timeout=8)
                file.write(result.stdout)
            except (OSError, subprocess.TimeoutExpired) as error:
                file.write(str(error) + "\n")
        for path in Path("/sys/fs/pstore").glob("*"):
            value = read(path)
            if value is not None:
                file.write(f"\npstore {path.name}\n{value}\n")
        sync(file)
    sync_directory(BOOT_DIR)


def prune():
    cutoff = time.time() - RETENTION
    for path in ROOT.glob("*/*"):
        if path.name.startswith(("samples-", "kernel-")) and path.is_file():
            if path.stat().st_mtime < cutoff:
                path.unlink()


def stop(_signum, _frame):
    global running
    running = False


def main():
    BOOT_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    sync_directory(ROOT)
    snapshot()
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    print(f"monitor started boot={BOOT_ID} directory={BOOT_DIR}", flush=True)
    # Line-buffered kernel follower. Read via a nonblocking pipe each cycle.
    kernel = subprocess.Popen(["stdbuf", "-oL", "dmesg", "--follow-new",
                               "--time-format", "raw"],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    os.set_blocking(kernel.stdout.fileno(), False)
    sample_file = kernel_file = None
    segment = None
    count = 0
    deadline = time.monotonic()
    try:
        while running:
            data = sample()
            hour = int(data["uptime_s"] // 3600)
            if hour != segment:
                if sample_file:
                    sample_file.close()
                    kernel_file.close()
                prune()
                sample_file = (BOOT_DIR / f"samples-{hour:05d}.ndjson").open("a")
                kernel_file = (BOOT_DIR / f"kernel-{hour:05d}.log").open("ab")
                sync_directory(BOOT_DIR)
                segment = hour
            sample_file.write(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")
            sync(sample_file)
            chunk = os.read(kernel.stdout.fileno(), 262144) if kernel.poll() is not None else None
            if chunk is None:
                try:
                    chunk = os.read(kernel.stdout.fileno(), 262144)
                except BlockingIOError:
                    chunk = b""
            if chunk:
                kernel_file.write(chunk)
                sync(kernel_file)
            if kernel.poll() is not None:
                raise RuntimeError(f"kernel log follower exited with {kernel.returncode}")
            if count % 5 == 0:
                peak = max(data["thermal_mC"].values(), default=0) / 1000
                isp = next((line for name in ("rkisp0-vir0", "rkisp-unite0")
                            for line in data["camera"][name]
                            if line.startswith("Interrupt")), "ISP unavailable")
                memory = data["mem_kB"].get("MemAvailable", 0) / 1024
                print(f'{data["time"]} uptime={data["uptime_s"]:.1f}s '
                      f'temp_max={peak:.1f}C mem_available={memory:.0f}MiB {isp}', flush=True)
            count += 1
            deadline += INTERVAL
            if deadline < time.monotonic():
                deadline = time.monotonic() + INTERVAL
            time.sleep(max(0, deadline - time.monotonic()))
    finally:
        if sample_file:
            sample_file.write(json.dumps({"time": datetime.now().astimezone().isoformat(),
                                         "event": "monitor_stop"}) + "\n")
            sync(sample_file)
            sample_file.close()
        if kernel_file:
            kernel_file.close()
        kernel.terminate()
        try:
            kernel.wait(timeout=2)
        except subprocess.TimeoutExpired:
            kernel.kill()
            kernel.wait()


if __name__ == "__main__":
    main()
