#!/usr/bin/env python3
"""Run a continuous CAM0 4K90 NV12 capture and persist per-second status."""
import argparse
from datetime import datetime
import fcntl
import os
from pathlib import Path
import re
import runpy
import selectors
import signal
import subprocess
import tempfile
import time

TOOLS = Path(__file__).resolve().parent
RECORDS = TOOLS.parent / '问题记录'
BOOT = Path('/proc/sys/kernel/random/boot_id')
LOCK = Path('/run/lock/imx415-readback-test.lock')


def sync(file):
    file.flush()
    os.fsync(file.fileno())


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def emit(log, message):
    line = f'{datetime.now().astimezone().isoformat(timespec="milliseconds")} {message}'
    print(line, flush=True)
    print(line, file=log)
    sync(log)


def counters(cif, isp):
    values = {}
    for label, pattern, source in (
        ('crc', r'err crc:\s*(\d+)', cif),
        ('ecc2', r'err ecc2:\s*(\d+)', cif),
        ('size', r'csi size err:\s*(\d+)', cif),
        ('overflow', r'csi over flow:\s*(\d+)', cif),
        ('bandwidth', r'csi bandwidth lack:\s*(\d+)', cif),
        ('sot', r'err sot sync:\s*(\d+)', cif),
        ('isp', r'ErrCnt:\s*(\d+)', isp),
        ('isp_loss', r'frameloss:\s*(\d+)', isp),
    ):
        match = re.search(pattern, source)
        if match:
            values[label] = int(match[1])
    return values


def board_status(monitor, camera, maxima):
    sample = monitor['sample']()
    cif, isp = camera['CIF'].read_text(), camera['ISP'].read_text()
    errors = counters(cif, isp)
    for name, value in errors.items():
        maxima[name] = max(value, maxima.get(name, 0))
    temperature = max(sample['thermal_mC'].values(), default=0) / 1000
    maxima['temperature_C'] = max(temperature, maxima.get('temperature_C', 0))
    memory = sample['mem_kB'].get('MemAvailable', 0) / 1024
    newest = max((p.stat().st_mtime for p in monitor['BOOT_DIR'].glob('samples-*.ndjson')), default=0)
    if not 0 <= time.time() - newest < 5:
        maxima['monitor_stale'] = 1
    fields = ' '.join(f'{name}={value}' for name, value in errors.items())
    return (f'sys temp={temperature:.1f}C peak={maxima["temperature_C"]:.1f}C mem={memory:.0f}MiB '
            f'monitor_stale={maxima.get("monitor_stale", 0)} {fields}')


def run_capture(log, frames, binary, device, duration, monitor, camera):
    maxima = {}
    progress = {}
    stopped = False
    interrupted = False
    last_progress = time.monotonic()
    pending = b''
    process = subprocess.Popen([str(binary), device, str(duration), str(frames)],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    previous = {}
    frame_fd = None

    def stop(_signum, _frame):
        nonlocal interrupted
        interrupted = True
        if process.poll() is None:
            process.terminate()

    for signum in (signal.SIGINT, signal.SIGTERM):
        previous[signum] = signal.signal(signum, stop)
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            deadline = time.monotonic() + duration + 15
            while selector.get_map():
                for key, _ in selector.select(timeout=1):
                    chunk = os.read(key.fd, 65536)
                    if not chunk:
                        selector.unregister(key.fileobj)
                        break
                    pending += chunk
                    while b'\n' in pending:
                        line, pending = pending.split(b'\n', 1)
                        message = line.decode(errors='replace')
                        emit(log, message)
                        if message == 'cam STREAMON OK':
                            frame_fd = os.open(frames, os.O_RDONLY | os.O_CLOEXEC)
                            sync_dir(frames.parent)
                        elif message.startswith('cam elapsed='):
                            if frame_fd is not None:
                                os.fsync(frame_fd)
                            progress = dict(item.split('=', 1) for item in message.split()[1:])
                            last_progress = time.monotonic()
                            if not stopped:
                                emit(log, board_status(monitor, camera, maxima))
                        elif message == 'cam STREAMOFF OK':
                            stopped = True
                now = time.monotonic()
                if process.poll() is None and (now >= deadline or now - last_progress > 10):
                    emit(log, 'capture progress timeout; terminating')
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                if process.poll() is not None and not selector.get_map():
                    break
            if pending:
                emit(log, pending.decode(errors='replace'))
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        process.stdout.close()
        if frame_fd is not None:
            os.fsync(frame_fd)
            os.close(frame_fd)
        for signum, handler in previous.items():
            signal.signal(signum, handler)

    result = process.wait()
    same_boot = BOOT.read_text().strip() == monitor['BOOT_ID']
    emit(log, f'capture_exit={result} streamoff={stopped} same_boot={same_boot} interrupted={interrupted}')
    emit(log, 'sample_max ' + ' '.join(f'{k}={v}' for k, v in maxima.items()))
    required = ('crc', 'ecc2', 'size', 'overflow', 'bandwidth', 'isp', 'isp_loss')
    complete = (result == 0 and stopped and same_boot and not interrupted
                and float(progress.get('elapsed', 0)) >= duration)
    clean = (complete and all(maxima.get(k) == 0 for k in required)
             and maxima.get('monitor_stale', 0) == 0
             and all(int(progress.get(k, 1)) == 0 for k in ('drops', 'sequence_errors', 'buffer_errors', 'black'))
             and 89.5 <= float(progress.get('fps', 0)) <= 90.7
             and int(progress.get('samples', 0)) > 0)
    emit(log, f'result={"PASS" if clean else "REVIEW" if complete else "INCOMPLETE"}')
    return 0 if clean else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--duration', type=int, default=1800, help='Capture seconds (default 1800)')
    args = parser.parse_args()
    if not 1 <= args.duration <= 86400:
        parser.error('Duration must be 1–86400 seconds')
    camera = runpy.run_path(str(TOOLS / 'test-4k90-readback.py'))
    monitor = runpy.run_path(str(TOOLS / 'board-monitor.py'))
    boot = BOOT.read_text().strip()
    mode = int.from_bytes((camera['SENSOR'] / 'of_node/rockchip,imx415-capture-mode').read_bytes(), 'big')
    if mode != 11 or camera['ISP'].name != 'rkisp-unite0':
        parser.error('Boot into --4k90-unite before testing')
    expected_params = {
        '/sys/module/imx415_dev/parameters/dcphy_4k90_escclk': 'Y',
        '/sys/module/imx415_dev/parameters/dcphy_4k90_skew': '1',
        '/sys/module/video_rkisp/parameters/rdbk_auto': 'N',
    }
    for path, expected in expected_params.items():
        if Path(path).read_text().strip() != expected:
            parser.error(f'{path} must be {expected}')
    if camera['read_format']() != (3840, 2160, 'NV12'):
        parser.error('Set the CAM0 mainpath format to 3840x2160 NV12')
    # Read-only open supports the existing root-owned lock created by short tests.
    try:
        fd = os.open(LOCK, os.O_RDONLY | os.O_CREAT | os.O_CLOEXEC, 0o644)
    except OSError as error:
        parser.error(str(error))
    with os.fdopen(fd, 'r') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        camera['require_idle'](boot)
        device = camera['mainpath_device']()
        prefix = RECORDS / f'4k90-stability-{datetime.now():%Y%m%d-%H%M%S}'
        with tempfile.TemporaryDirectory(prefix='imx415-stability-') as tmp:
            binary = Path(tmp) / 'capture'
            subprocess.run(['cc', '-O2', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            str(TOOLS / 'capture-4k90-stability.c'), '-o', str(binary)], check=True)
            with prefix.with_suffix('.log').open('x') as log:
                frames = prefix.with_suffix('.frames.log')
                emit(log, f'boot={boot} duration={args.duration}s device={device} format=3840x2160/NV12 ISP={camera["ISP"].name}')
                emit(log, f'frame_log={frames}')
                sync_dir(RECORDS)
                camera['require_idle'](boot)
                return run_capture(log, frames, binary, device, args.duration, monitor, camera)


if __name__ == '__main__':
    raise SystemExit(main())
