#!/usr/bin/env python3
"""Follow an IMX415 stability log without opening the camera."""
import argparse
from collections import deque
from datetime import datetime
from pathlib import Path
import re
import sys
import time


def minutes(seconds):
    return f'{int(seconds) // 60:02}:{int(seconds) % 60:02}'


def follow(path, once):
    samples = deque()
    peak = current = isp = startup = drops = resets = 0
    elapsed = frames = 0
    result = None
    last = None
    target = 1800
    cam = {}
    stopped = False
    with path.open(errors='replace') as stream:
        while True:
            while True:
                offset = stream.tell()
                line = stream.readline()
                if not line.endswith('\n'):
                    stream.seek(offset)
                    break
                timestamp, _, message = line.partition(' ')
                if message.startswith('boot='):
                    match = re.search(r'duration=(\d+)', message)
                    if match:
                        target = int(match[1])
                elif message.startswith('sys peak='):
                    current = int(message.split()[1].split('=')[1]) / 1000
                    peak = max(peak, current)
                    match = re.search(r'ErrCnt:\s*(\d+)', message)
                    if match:
                        isp = max(isp, int(match[1]))
                elif message.startswith('cam gap '):
                    fields = dict(item.split('=') for item in message.split()[2:])
                    prev, seq = int(fields['prev']), int(fields['seq'])
                    if float(fields['t']) < 1 and prev == 4294967294 and seq == 0:
                        startup += 1
                    else:
                        delta = (seq - prev) % (1 << 32)
                        if 1 < delta < (1 << 31):
                            drops += delta - 1
                        else:
                            resets += 1
                elif message.startswith('cam t='):
                    cam = dict(item.split('=') for item in message.split()[1:])
                    elapsed, frames = float(cam['t']), int(cam['frames'])
                    last = datetime.fromisoformat(timestamp)
                    samples.append((elapsed, frames))
                    while len(samples) > 2 and elapsed - samples[1][0] >= 10:
                        samples.popleft()
                elif message.startswith('cam STREAMOFF OK'):
                    stopped = True
                elif message.startswith('exit='):
                    result = int(message.split('=')[1])
            state = '采集中'
            if result is not None:
                state = '已完成' if result == 0 and stopped and elapsed >= target else '提前结束'
            elif not last or (datetime.now() - last).total_seconds() > 5:
                state = '等待采样，检查日志是否更新'
            bar = min(32, int(32 * elapsed / target))
            lines = [f'IMX415   1280×720 NV12   /dev/video11     {state}', '',
                     f'[{"#" * bar}{"-" * (32 - bar)}]  {minutes(elapsed)} / {minutes(target)}']
            if cam:
                dt = elapsed - samples[0][0]
                recent = (frames - samples[0][1]) / dt if dt else float(cam['fps'])
                lines.extend([
                    f'采样时刻  {last:%H:%M:%S}       累计帧数  {frames:,}',
                    f'近期帧率  {recent:.2f} FPS      平均帧率  {float(cam["fps"]):.3f} FPS',
                    f'当前温度  {current:.1f} °C       峰值温度  {peak:.1f} °C',
                    f'最大出队间隔  {cam["maxgap_ms"]} ms     ISP 错误峰值  {isp}',
                    '',
                    f'启动序号跳变  {startup} 次    后续缺帧  {drops}    序号异常  {resets}',
                    f'缓冲区异常  {max(0, int(cam["errors"]) - startup - resets)}    黑帧抽样  {cam["black"]}    重复抽样  {cam["repeat"]}',
                    f'每秒抽查一帧    Y {cam["Y"]}    UV {cam["UV"]}'])
            lines.extend(['', path.name, '关闭本窗口只会退出监视，采集独立运行。'])
            if sys.stdout.isatty() and not once:
                print('\033[H\033[J', end='')
            print('\n'.join(lines), flush=True)
            if once or result is not None:
                return
            time.sleep(1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('log', nargs='?', type=Path)
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args()
    folder = Path(__file__).resolve().parents[1] / '问题记录'
    log = args.log or max(folder.glob('stability-*.log'), default=None)
    if not log:
        parser.error('未找到稳定性测试日志')
    try:
        follow(log, args.once)
    except KeyboardInterrupt:
        pass
