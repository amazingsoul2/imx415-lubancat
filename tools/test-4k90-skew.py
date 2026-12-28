#!/usr/bin/env python3
"""Compare 4K90 RAW10 reception with several D-PHY lane skew codes."""
import argparse
from datetime import datetime
import os
from pathlib import Path
import re
import subprocess
import time


RECORDS = Path(__file__).resolve().parents[1] / '问题记录'
PARAMETERS = Path('/sys/module/imx415_dev/parameters')
RAW_DEVICE = '/dev/video0'
CIF_STATUS = Path('/proc/rkcif-mipi-lvds')
ISP_STATUS = Path('/proc/rkisp0-vir0')
FRAME_COUNT = 180


def is_rkaiq_listener(pid):
    task = Path('/proc') / pid
    try:
        name = (task / 'comm').read_text().strip()
        groups = (task / 'cgroup').read_text().splitlines()
    except FileNotFoundError:
        return False
    return name == 'rkaiq_3A_server' and any(
        group.rsplit(':', 1)[-1].endswith('/rkaiq_3A.service') for group in groups
    )


def require_idle_monitor(boot):
    logs = RECORDS / 'board-monitor' / boot
    newest = max((p.stat().st_mtime for p in logs.glob('samples-*.ndjson')), default=0)
    if not 0 <= time.time() - newest < 5:
        raise RuntimeError('Board monitor has no recent sample for the current boot')
    if 'Input Info:' in CIF_STATUS.read_text() or re.search(r'^Output\s', ISP_STATUS.read_text(), re.M):
        raise RuntimeError('CAM0 is already streaming through CIF or ISP')
    holder = subprocess.run(['fuser', RAW_DEVICE], capture_output=True, text=True)
    if holder.returncode == 0:
        # RKAIQ keeps the capture node open while waiting for stream events.
        pids = holder.stdout.split()
        conflicts = [pid for pid in pids if not is_rkaiq_listener(pid)]
        if conflicts or not pids:
            raise RuntimeError(f'{RAW_DEVICE} is open (PID {" ".join(conflicts) or "unknown"})')


def measure(log, skew, boot):
    require_idle_monitor(boot)
    (PARAMETERS / 'dcphy_4k90_skew').write_text(f'{skew}\n')
    print(f'Skew {skew} at {datetime.now().astimezone().isoformat()}', file=log, flush=True)
    os.fsync(log.fileno())
    counters = []
    command = ['timeout', '-k', '2s', '7s', 'v4l2-ctl', '-d', RAW_DEVICE,
               '--stream-mmap=6', f'--stream-count={FRAME_COUNT}',
               '--stream-to=/dev/null', '--stream-poll']
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as process:
        try:
            for _ in range(2):
                time.sleep(0.82)
                if process.poll() is not None:
                    break
                status = CIF_STATUS.read_text()
                print(status, file=log, flush=True)
                crc = re.search(r'err crc:\s*(\d+)', status)
                ecc = re.search(r'err ecc2:\s*(\d+)', status)
                sizes = re.search(r'csi size err:\s*(\d+)', status)
                if crc and ecc and sizes:
                    counters.append(tuple(int(value[1]) for value in (crc, ecc, sizes)))
        finally:
            output, _ = process.communicate()
    print(output, file=log, flush=True)
    frames = output.count('<')
    errors = tuple(map(max, zip(*counters))) if counters else None
    counts = '/'.join(map(str, errors)) if errors is not None else 'unavailable'
    result = 'clean samples' if (process.returncode == 0 and 'timeout' not in output.lower()
                                 and frames == FRAME_COUNT and errors == (0, 0, 0)) else 'needs review'
    summary = f'skew={skew:2} frames={frames:3} CRC/ECC2/size={counts} | {result}'
    print(summary, flush=True)
    print(summary, file=log, flush=True)
    os.fsync(log.fileno())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    if os.geteuid() != 0:
        parser.error('Run on the board with sudo to change the module parameters.')
    sensor = Path('/sys/bus/i2c/devices/1-001a/of_node/rockchip,imx415-capture-mode')
    if int.from_bytes(sensor.read_bytes(), 'big') != 11:
        parser.error('Boot into CAM0 mode 11 first.')
    boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    try:
        require_idle_monitor(boot)
    except RuntimeError as error:
        parser.error(str(error))
    skew = PARAMETERS / 'dcphy_4k90_skew'
    polarity = PARAMETERS / 'dcphy_4k90_escclk'
    original_skew, original_polarity = skew.read_text(), polarity.read_text()
    log_path = RECORDS / f'4k90-raw-skew-{datetime.now():%Y%m%d-%H%M%S}.log'
    print(log_path, flush=True)
    try:
        polarity.write_text('Y\n')
        with log_path.open('x') as log:
            print(f'boot={boot}', file=log, flush=True)
            for value in (-1, 0, 1, 2, 3, 4, 5, 6):
                measure(log, value, boot)
    finally:
        try:
            skew.write_text(original_skew)
        finally:
            polarity.write_text(original_polarity)


if __name__ == '__main__':
    main()
