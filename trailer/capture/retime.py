#!/usr/bin/env python3
"""Ускорение дубля с плавным разгоном и размытием движения.

Кадры исходника усредняются по «затвору»: при скорости ×3 каждый кадр результата — смесь двух-трёх соседних
кадров съёмки, поэтому быстрые куски не прыгают, а смазываются, как на камере.

python3 capture/retime.py month month_fast "0:1,359:1,479:3.2,1650:3.2,1760:1"
Ключи: кадр_исходника:скорость; между ключами скорость меняется плавно (косинус).
"""
import json
import math
import os
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
TAKES = os.path.join(HERE, '..', 'out', 'public', 'takes')


def speed_at(keys, p):
    if p <= keys[0][0]:
        return keys[0][1]
    for (a, sa), (b, sb) in zip(keys, keys[1:]):
        if p <= b:
            k = (p - a) / max(1e-9, b - a)
            k = 0.5 - 0.5 * math.cos(math.pi * k)
            return sa + (sb - sa) * k
    return keys[-1][1]


def main():
    src, dst, spec = sys.argv[1], sys.argv[2], sys.argv[3]
    shutter = float(sys.argv[4]) if len(sys.argv) > 4 else 0.75
    keys = sorted((float(a), float(b)) for a, b in (x.split(':') for x in spec.split(',')))
    meta = json.load(open(os.path.join(TAKES, src + '.json')))
    W, H, N, fps = meta['w'], meta['h'], meta['frames'], meta['fps']

    # где в исходнике каждый кадр результата
    pos, p = [], 0.0
    while p <= N - 1:
        s = speed_at(keys, p)
        pos.append((p, s))
        p += s
    print(f'{src}: {N} кадров → {len(pos)} кадров ({len(pos) / fps:.2f} с)')

    dec = subprocess.Popen(['ffmpeg', '-loglevel', 'error', '-i', os.path.join(TAKES, src + '.mp4'), '-vf', 'scale=in_color_matrix=bt709:in_range=tv,format=rgb24', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], stdout=subprocess.PIPE)
    enc = subprocess.Popen(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(fps), '-i', '-',
                            '-vf', 'scale=out_color_matrix=bt709:out_range=tv,format=yuv420p', '-c:v', 'libx264', '-preset', 'medium', '-crf', '12', '-color_range', 'tv', '-color_primaries', 'bt709', '-color_trc', 'bt709',
                            '-colorspace', 'bt709', '-movflags', '+faststart', os.path.join(TAKES, dst + '.mp4')], stdin=subprocess.PIPE)
    size = W * H * 3
    cache, nxt = {}, 0

    def frame(i):
        nonlocal nxt
        i = max(0, min(N - 1, i))
        while nxt <= i:
            buf = dec.stdout.read(size)
            if len(buf) < size:
                break
            cache[nxt] = np.frombuffer(buf, np.uint8).reshape(H, W, 3)
            nxt += 1
        return cache[min(i, nxt - 1)]

    vts = meta['vts']
    out_vts = []
    for k, (p, s) in enumerate(pos):
        win = max(1.0, s * shutter)
        a, b = p - (win - 1) / 2, p + (win - 1) / 2
        idx = list(range(int(math.floor(a)), int(math.ceil(b)) + 1))
        if len(idx) == 1 or win <= 1.0001:
            i = int(round(p))
            img = frame(i)
        else:
            acc = np.zeros((H, W, 3), np.float32)
            tot = 0.0
            for i in idx:
                w = max(0.0, min(i + 0.5, b + 0.5) - max(i - 0.5, a - 0.5))   # доля пикселя окна
                if w <= 0:
                    continue
                acc += frame(i).astype(np.float32) * w
                tot += w
            img = (acc / tot + 0.5).astype(np.uint8)
        enc.stdin.write(img.tobytes())
        i0 = int(math.floor(p)); f = p - i0
        out_vts.append(vts[min(i0, N - 1)] * (1 - f) + vts[min(i0 + 1, N - 1)] * f)
        for old in [j for j in cache if j < int(math.floor(a)) - 12]:
            del cache[old]
        if k % 200 == 0:
            print(f'  {k}/{len(pos)}', flush=True)
    enc.stdin.close(); enc.wait(); dec.kill()

    def map_frame(fr):
        best = min(range(len(pos)), key=lambda k: abs(pos[k][0] - fr))
        return best
    out = dict(meta, name=dst, frames=len(pos), seconds=len(pos) / fps, vts=out_vts, source=src, speed=spec,
               marks=[dict(m, frame=map_frame(m['frame'])) for m in meta['marks']])
    json.dump(out, open(os.path.join(TAKES, dst + '.json'), 'w'))
    print('готово', dst, out['marks'])


if __name__ == '__main__':
    main()
