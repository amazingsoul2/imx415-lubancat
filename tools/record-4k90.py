#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0
"""Record CAM0 as a 3840x2160 90 FPS H.264 MP4 using asynchronous MPP."""
import argparse
import csv
from datetime import datetime
from fractions import Fraction
import fcntl
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile

TOOLS = Path(__file__).resolve().parent
LOCK = Path('/run/lock/imx415-readback-test.lock')
BOOT = Path('/proc/sys/kernel/random/boot_id')
FPS = 90


def check_recording(video, metadata, frame_count):
    with metadata.open(newline='') as stream:
        frames = list(csv.DictReader(stream))
    if len(frames) != frame_count or any(int(row['index']) != i for i, row in enumerate(frames)):
        raise RuntimeError('Frame log does not match the requested recording length')
    elapsed_us = int(frames[-1]['dequeue_us']) - int(frames[0]['dequeue_us'])
    if elapsed_us <= 0:
        raise RuntimeError('Invalid capture timestamps')
    capture_fps = (frame_count - 1) * 1e6 / elapsed_us
    jumps = sum((int(after['sequence']) - int(before['sequence'])) % 2**32 != 1
                for before, after in zip(frames, frames[1:]))
    print(f'Capture {capture_fps:.3f} FPS, V4L2 sequence jumps {jumps}', flush=True)
    if not 89.5 <= capture_fps <= 90.7:
        raise RuntimeError('Capture rate fell outside 89.5–90.7 FPS. Inspect frames.csv and camera.h264')
    result = subprocess.check_output(
        ['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-count_packets',
         '-show_entries', 'stream=codec_name,width,height,avg_frame_rate,nb_read_packets',
         '-of', 'json', video], text=True)
    (stream,) = json.loads(result)['streams']
    if ((stream['codec_name'], stream['width'], stream['height']) != ('h264', 3840, 2160)
            or Fraction(stream['avg_frame_rate']) != FPS
            or int(stream['nb_read_packets']) != frame_count):
        raise RuntimeError('MP4 verification failed')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--duration', type=int, default=30, help='Recording length in seconds (default: 30)')
    parser.add_argument('--output-dir', type=Path, help='New directory for the MP4 and capture records')
    args = parser.parse_args()
    if args.duration < 1:
        parser.error('--duration must be positive')
    output = (args.output_dir or TOOLS.parent / 'out' / 'recordings'
              / datetime.now().strftime('4k90-%Y%m%d-%H%M%S-%f')).resolve()
    frames = args.duration * FPS
    camera = runpy.run_path(str(TOOLS / 'test-4k90-readback.py'))
    boot = BOOT.read_text().strip()
    mode = int.from_bytes((camera['SENSOR'] / 'of_node/rockchip,imx415-capture-mode').read_bytes(), 'big')
    if mode != 11 or camera['ISP'].name != 'rkisp-unite0':
        raise RuntimeError('Boot into the --4k90-unite mode before recording')
    for name, expected in camera['PARAMETERS'].items():
        required = 'N' if Path(name).name == 'rdbk_auto' else expected
        if Path(name).read_text().strip() != required:
            raise RuntimeError(f'{name} must be {required}')

    with tempfile.TemporaryDirectory(prefix='imx415-record-') as work:
        binary = Path(work) / 'record-4k90-mpp'
        subprocess.run(['c++', '-O2', '-std=c++17', '-Wall', '-Wextra',
                        str(TOOLS / 'record-4k90-mpp.cpp'), '-lrockchip_mpp', '-o', binary], check=True)
        fd = os.open(LOCK, os.O_CREAT | os.O_RDONLY | os.O_CLOEXEC, 0o644)
        with os.fdopen(fd) as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            camera['require_idle'](boot)
            output.mkdir(parents=True)
            raw = output / 'camera.h264'
            metadata = output / 'frames.csv'
            print(f'Recording {frames} frames to {output}', flush=True)
            subprocess.run(['timeout', '--kill-after=5s', f'{args.duration + 10}s', binary,
                            camera['mainpath_device'](), str(frames), raw, metadata], check=True)

    staging = output / 'camera.partial.mp4'
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-r', str(FPS), '-i', raw,
                    '-map', '0:v:0', '-c:v', 'copy', '-movflags', '+faststart', staging], check=True)
    check_recording(staging, metadata, frames)
    video = output / 'camera.mp4'
    staging.rename(video)
    print(video)


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        raise SystemExit(f'Recording failed: {error}') from error
