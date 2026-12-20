"""Run inside the diagnostic script's private mount namespace."""
import ctypes
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time


def monitor():
    temperatures = [int(p.read_text()) for p in Path('/sys/class/thermal').glob('thermal_zone*/temp')]
    status = Path('/proc/rkisp0-vir0').read_text().splitlines()
    print(time.strftime('%T'), max(temperatures) / 1000, '°C',
          next((line for line in status if 'ErrCnt' in line), 'ISP idle'))


def summarize(data):
    pixels = 1280 * 720
    size = pixels * 3 // 2
    if len(data) != 10 * size:
        raise ValueError(f'NV12 文件长度异常 {len(data)}')
    for i in range(10):
        frame = data[i * size:(i + 1) * size]
        y, uv = frame[:pixels], frame[pixels:]
        print(i, 'Y', min(y), max(y), 'UV', min(uv), max(uv))


def capture(path):
    cmd = ['v4l2-ctl', '-d', '/dev/video11', '--stream-mmap=4', '--stream-skip=90',
           '--stream-count=10', f'--stream-to={path}', '--stream-poll']
    with subprocess.Popen(cmd) as stream:
        try:
            deadline = time.monotonic() + 10
            while stream.poll() is None:
                monitor()
                if time.monotonic() >= deadline:
                    raise TimeoutError('采集超时')
                time.sleep(0.25)
            if stream.returncode:
                raise subprocess.CalledProcessError(stream.returncode, cmd)
        finally:
            if stream.poll() is None:
                stream.kill()
    monitor()
    summarize(path.read_bytes())


def verify_current(preview):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'current.nv12'
        capture(path)
        frame = path.read_bytes()[-1382400:]
        if frame == bytes(921600) + bytes([128]) * 460800:
            sys.exit('末帧为纯黑，跳过预览')
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'nv12',
                        '-video_size', '1280x720', '-color_range', 'pc', '-i', 'pipe:0',
                        '-frames:v', '1', '-n', preview], input=frame, check=True)
        print('末帧预览', Path(preview).resolve())


def main(iq):
    config = json.loads(iq.read_text())
    flags = [scene['scene_isp30']['lsc_v2']['common']['enable']
             for group in config['main_scene'] for scene in group['sub_scene']]
    if not flags or any(flags):
        raise ValueError('测试 IQ 未关闭 LSC')
    libc = ctypes.CDLL(None, use_errno=True)
    fd = libc.inotify_init1(os.O_CLOEXEC)
    if fd < 0 or libc.inotify_add_watch(fd, os.fsencode(iq), 0x1) < 0:  # IN_ACCESS
        raise OSError(ctypes.get_errno(), 'inotify')
    with tempfile.TemporaryDirectory() as tmp, subprocess.Popen(['/usr/bin/rkaiq_3A_server']) as server:
        try:
            if not select.select([fd], [], [], 6)[0]:
                raise RuntimeError('等待 IQ 文件读取超时')
            print('检测到 IQ 文件读取', iq, 'LSC enable', flags)
            time.sleep(2)
            if server.poll() is not None:
                raise RuntimeError('3A 进程提前退出')
            capture(Path(tmp) / 'test.nv12')
            if server.poll() is not None:
                raise RuntimeError('采集期间 3A 进程退出')
        finally:
            server.terminate()
            try:
                server.wait(timeout=3)
            except subprocess.TimeoutExpired:
                server.kill()
            os.close(fd)


if __name__ == '__main__':
    if sys.argv[1] == '--current':
        verify_current(sys.argv[2])
    else:
        main(Path(sys.argv[1]))
