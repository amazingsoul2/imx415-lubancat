#!/usr/bin/env python3
"""Compare 1080p and 4K NV12 output with the CAM0 sensor in 4K90 mode."""
import argparse
from contextlib import ExitStack
from datetime import datetime
import fcntl
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time


RECORDS = Path(__file__).resolve().parents[1] / '问题记录'
DEVICE = '/dev/video11'
ISP = Path('/proc/rkisp0-vir0')
CIF = Path('/proc/rkcif-mipi-lvds')
CIF_DEBUG = Path('/sys/module/video_rkcif/parameters/debug')
ISP_DEBUG = Path('/sys/module/video_rkisp/parameters/debug')
FRAME_COUNT = 240
PARAMETERS = {
    '/sys/module/imx415_dev/parameters/dcphy_4k90_escclk': 'Y',
    '/sys/module/imx415_dev/parameters/dcphy_4k90_skew': '1',
    '/sys/module/video_rkisp/parameters/rdbk_auto': 'Y',
}


def require_idle(boot):
    paths = (RECORDS / 'board-monitor' / boot).glob('samples-*.ndjson')
    latest = max((p.stat().st_mtime for p in paths), default=0)
    if not 0 <= time.time() - latest < 5:
        raise RuntimeError('Board monitor has no recent sample for the current boot')
    if 'Input Info:' in CIF.read_text() or re.search(r'^Output\s', ISP.read_text(), re.M):
        raise RuntimeError('CAM0 is already streaming through CIF or ISP')


def video_command(*args, check=True):
    return subprocess.run(['v4l2-ctl', '-d', DEVICE, *args], check=check,
                          capture_output=True, text=True, timeout=5).stdout


def read_format():
    info = video_command('--get-fmt-video')
    size = re.search(r'Width/Height\s+: (\d+)/(\d+)', info)
    pixel = re.search(r"Pixel Format\s+: '([^']+)'", info)
    if not size or not pixel:
        raise RuntimeError(f'Could not read {DEVICE} format')
    return (*map(int, size.groups()), pixel[1])


def format_option(fmt):
    width, height, pixel = fmt
    return f'--set-fmt-video=width={width},height={height},pixelformat={pixel}'


def emit(log, line):
    print(line, flush=True)
    print(line, file=log, flush=True)
    os.fsync(log.fileno())


def measure(log, boot, fmt):
    require_idle(boot)
    video_command(format_option(fmt))
    if read_format() != fmt:
        raise RuntimeError(f'{DEVICE} did not negotiate {fmt}')
    emit(log, f'{datetime.now().astimezone().isoformat()} start {fmt}')
    start = time.monotonic()
    command = ['timeout', '-k', '2s', '9s', 'v4l2-ctl', '-d', DEVICE, '--verbose',
               '--stream-mmap=6', '--stream-poll', f'--stream-count={FRAME_COUNT}',
               '--stream-to=/dev/null']
    with tempfile.TemporaryFile(mode='w+t') as capture:
        process = subprocess.Popen(command, stdout=capture, stderr=subprocess.STDOUT)
        try:
            while process.poll() is None:
                time.sleep(0.3)
                if process.poll() is not None:
                    break
                print(f'elapsed={time.monotonic()-start:.3f}s', file=log)
                for path in (CIF, ISP):
                    print(path.read_text(), file=log)
                log.flush()
        finally:
            process.wait()
        capture.seek(0)
        output = capture.read()
    print(output, file=log)
    frames = re.findall(r'^cap dqbuf:.*?seq:\s*(\d+) bytesused: \d+ ts: ([0-9.]+)',
                        output, re.M)
    elapsed = time.monotonic() - start
    stalled = 'select timeout' in output
    emit(log, f'{fmt[0]}x{fmt[1]} frames={len(frames)}/{FRAME_COUNT} '
         f'exit={process.returncode} poll_timeout={stalled} elapsed={elapsed:.3f}s')
    if len(frames) > 1:
        span = float(frames[-1][1]) - float(frames[0][1])
        if span > 0:
            jumps = sum(int(b[0]) != (int(a[0]) + 1) % 2**32 for a, b in zip(frames, frames[1:]))
            emit(log, f'timestamp_span={span:.6f}s fps_over_span={(len(frames)-1)/span:.3f} '
                 f'sequence_jumps={jumps}')


def enable_trace(log, restore, trace_isp):
    before = kernel_messages()
    debug_levels = {CIF_DEBUG: '5'}
    if trace_isp:
        # Level 2 logs rkisp_rx_qbuf and the readback trigger FIFO.
        debug_levels[ISP_DEBUG] = '2'
    for path, level in debug_levels.items():
        restore.callback(path.write_text, path.read_text())
        path.write_text(level + "\n")
    restore.callback(save_trace, log, before[-1] if before else None)


def kernel_messages():
    return subprocess.check_output(['dmesg', '--color=never'], text=True, timeout=5).splitlines()


def save_trace(log, previous):
    after = kernel_messages()
    marker_present = previous in after
    if marker_present:
        after = after[len(after) - after[::-1].index(previous):]
    else:
        after = after[-5000:]
    print(f'Kernel trace ({len(after)} lines; previous marker present: {marker_present})', file=log)
    for line in after:
        print(line, file=log)
    log.flush()
    os.fsync(log.fileno())


def stop(signum, _frame):
    raise SystemExit(128 + signum)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    trace = parser.add_mutually_exclusive_group()
    trace.add_argument('--trace', action='store_true', help='Capture CIF debug logs during one 4K NV12 run')
    trace.add_argument('--isp-trace', action='store_true',
                       help='Capture CIF and RKISP readback debug logs during one 4K NV12 run')
    parser.add_argument('--raw-buffers', type=int, choices=(3, 6, 8), default=6,
                        help='Set the internal RAW buffer count for rkisp0-vir0 (default: 6)')
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error('Run on the board with sudo to configure the module parameters.')
    sensor = Path('/sys/bus/i2c/devices/1-001a/of_node/rockchip,imx415-capture-mode')
    if int.from_bytes(sensor.read_bytes(), 'big') != 11:
        parser.error('Boot into CAM0 mode 11 first.')
    boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    signal.signal(signal.SIGTERM, stop)
    with Path('/run/lock/imx415-readback-test.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require_idle(boot)
        original_fmt = read_format()
        log_path = RECORDS / f'4k90-nv12-output-compare-{datetime.now():%Y%m%d-%H%M%S}.log'
        with log_path.open('x') as log, ExitStack() as restore:
            emit(log, f'boot={boot} log={log_path}')
            raw_buf_parameter = '/sys/module/video_rkisp/parameters/vicap_raw_buf'
            parameters = {**PARAMETERS, raw_buf_parameter: f'{args.raw_buffers},0,0,0,0,0,0,0'}
            trace_cif = args.trace or args.isp_trace
            emit(log, f'readback RAW buffers={args.raw_buffers}, CIF trace={trace_cif}, ISP trace={args.isp_trace}')
            for name, value in parameters.items():
                path = Path(name)
                old = path.read_text()
                restore.callback(path.write_text, old)
                path.write_text(f'{value}\n')
                if path.read_text().strip() != value:
                    raise RuntimeError(f'Invalid readback for {path}')
            restore.callback(video_command, format_option(original_fmt))
            if trace_cif:
                enable_trace(log, restore, args.isp_trace)
                measure(log, boot, (3840, 2160, 'NV12'))
            else:
                for fmt in ((1920, 1080, 'NV12'), (3840, 2160, 'NV12')):
                    measure(log, boot, fmt)
        print('Restored capture format and module parameters', flush=True)


if __name__ == '__main__':
    main()
