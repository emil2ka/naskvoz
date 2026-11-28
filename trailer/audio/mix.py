#!/usr/bin/env python3
"""Музыка и звук трейлера — всё синтезируется здесь, без чужих записей (нет авторских прав).

Музыка: 100 уд/мин, ре мажор, мягкий пэд, стеклянные колокольчики (FM-синтез), бас, тихие ударные.
Каждый раздел монтажа начинается со своей доли, нарастание перед «Месяцем», удар на итоге.
Звуки программы (надрез, привод портала, излом, воздушная подушка, тиканье месяца) собраны так же,
как их делает WebAudio в web/picker.js и web/app.js, — по журналу съёмки, в те же кадры.

out/venv/bin/python audio/mix.py  →  out/public/mix.wav
"""
import json
import os
import subprocess

import numpy as np
from scipy import signal
import soundfile as sf

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, '..', 'out')
SR = 48000
rng = np.random.default_rng(20261129)

EV = json.load(open(os.path.join(OUT, 'audio_events.json')))
LEN = EV['seconds'] + 0.5
N = int(LEN * SR)
SEC = EV['sections']
BPM = 100.0
BEAT = 60.0 / BPM

music = np.zeros((N, 2))
sfx = np.zeros((N, 2))
duck = np.ones(N)          # сайдчейн от бочки


def mtof(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def t_arr(dur):
    return np.arange(int(dur * SR)) / SR


def add(bus, at, x, pan=0.0, gain=1.0):
    i = int(at * SR)
    if i >= N or len(x) == 0:
        return
    if i < 0:
        x = x[-i:]
        i = 0
    x = x[: N - i]
    if x.ndim == 1:
        l, r = np.cos((pan + 1) * np.pi / 4), np.sin((pan + 1) * np.pi / 4)
        bus[i:i + len(x), 0] += x * gain * l * 1.414
        bus[i:i + len(x), 1] += x * gain * r * 1.414
    else:
        bus[i:i + len(x)] += x * gain


def lp(x, f, order=2):
    return signal.sosfilt(signal.butter(order, min(f, SR * 0.45), 'low', fs=SR, output='sos'), x, axis=0)


def hp(x, f, order=2):
    return signal.sosfilt(signal.butter(order, f, 'high', fs=SR, output='sos'), x, axis=0)


def bp(x, f, q=1.0):
    lo, hi = f / (2 ** (0.5 / q)), min(f * (2 ** (0.5 / q)), SR * 0.45)
    return signal.sosfilt(signal.butter(2, [lo, hi], 'band', fs=SR, output='sos'), x, axis=0)


def noise(dur):
    return rng.standard_normal(int(dur * SR))


def env_adsr(n, a, d, s, r, hold):
    t = np.arange(n) / SR
    e = np.where(t < a, t / max(a, 1e-4), 1.0)
    e = np.where((t >= a) & (t < a + d), 1 - (1 - s) * (t - a) / max(d, 1e-4), e)
    e = np.where((t >= a + d) & (t < hold), s, e)
    e = np.where(t >= hold, s * np.exp(-(t - hold) / max(r, 1e-4)), e)
    return e


def saw(f, dur, detune=0.0, top=7000):
    t = t_arr(dur)
    f = f * 2 ** (detune / 1200)
    out = np.zeros_like(t)
    ph = rng.uniform(0, 2 * np.pi)
    k = 1
    while f * k < top and k < 60:
        out += np.sin(2 * np.pi * f * k * t + ph * k) / k
        k += 1
    return out * 0.55


# ---------------------------------------------------------------- реверберация (синтетический зал)
def make_ir(sec=2.6, damp=5200):
    n = int(sec * SR)
    t = np.arange(n) / SR
    ir = np.stack([rng.standard_normal(n), rng.standard_normal(n)], 1) * np.exp(-t / (sec / 6.2))[:, None]
    ir = lp(ir, damp)
    ir[: int(0.012 * SR)] *= np.linspace(0, 1, int(0.012 * SR))[:, None]
    return ir / np.sqrt((ir ** 2).sum(0)).max()


IR = make_ir()


def reverb(x, wet=0.3, ir=IR):
    if x.ndim == 1:
        x = np.stack([x, x], 1)
    y = np.stack([signal.fftconvolve(x[:, c], ir[:, c])[: len(x)] for c in range(2)], 1)
    return x * (1 - wet) + y * wet * 2.2


# ---------------------------------------------------------------- инструменты
def bell(f, dur=2.2, idx=2.2, ratio=3.5, decay=1.1):
    """Стеклянный колокольчик: FM с негармоническим отношением, индекс модуляции гаснет быстро."""
    t = t_arr(dur)
    I = idx * np.exp(-t / 0.18)
    mod = np.sin(2 * np.pi * f * ratio * t) * I
    x = np.sin(2 * np.pi * f * t + mod) * np.exp(-t / decay)
    x += 0.25 * np.sin(2 * np.pi * f * 2.756 * t) * np.exp(-t / (decay * 0.35))
    att = np.minimum(1, t / 0.002)
    return x * att * 0.5


def kick(gain=1.0):
    t = t_arr(0.6)
    f = 44 + 80 * np.exp(-t / 0.04)
    ph = 2 * np.pi * np.cumsum(f) / SR
    x = np.sin(ph) * np.exp(-t / 0.26)
    x[:150] += hp(noise(150 / SR), 2500)[:150] * 0.25 * np.linspace(1, 0, 150)
    return np.tanh(x * 1.4) * 0.8 * gain


def hat(open_=False):
    d = 0.22 if open_ else 0.05
    t = t_arr(d)
    x = hp(noise(d), 7500, 3) * np.exp(-t / (0.08 if open_ else 0.014))
    return x * 0.12


def clap():
    t = t_arr(0.3)
    x = bp(noise(0.3), 1700, 0.9) * np.exp(-t / 0.085)
    for o in (0.0, 0.011, 0.022):
        i = int(o * SR)
        x[i:i + 60] *= 1.6
    x += np.sin(2 * np.pi * 190 * t) * np.exp(-t / 0.05) * 0.35
    return x * 0.32


def bass_note(f, dur):
    t = t_arr(dur)
    x = np.sin(2 * np.pi * f * t) + 0.35 * np.sin(2 * np.pi * 2 * f * t) + 0.12 * np.sin(2 * np.pi * 3 * f * t)
    e = np.minimum(1, t / 0.006) * np.exp(-t / (dur * 0.6))
    return lp(x * e, 900) * 0.5


def pad_chord(notes, dur, bright=1600, a=0.5, r=1.2):
    n = int((dur + r * 2) * SR)
    L = np.zeros(n); R = np.zeros(n)
    for m in notes:
        f = mtof(m)
        for dt, side in ((-7, 0), (6, 1), (0, None)):
            v = saw(f, dur + r * 2, dt, top=5000)[:n]
            if side == 0: L += v
            elif side == 1: R += v
            else: L += v * 0.6; R += v * 0.6
    st = np.stack([L, R], 1)
    st = lp(st, bright, 2)
    e = env_adsr(n, a, 0.3, 0.85, r, dur)
    return st * e[:, None] * (0.06 / np.sqrt(len(notes)))


CHORDS = [  # D major: Dmaj9, Bm9, Gmaj9, Asus2 — по такту
    ([50, 57, 61, 64, 66], 38),
    ([47, 54, 57, 61, 62], 35),
    ([43, 50, 54, 57, 59], 31),
    ([45, 52, 57, 59, 64], 33),
]
ARP = [74, 78, 81, 85, 83, 81, 78, 76]


# ---------------------------------------------------------------- музыка по разделам
def section_music(t0, t1, style):
    bars = int(np.ceil((t1 - t0) / (BEAT * 4)))
    for b in range(bars):
        bt = t0 + b * BEAT * 4
        if bt >= t1:
            break
        notes, root = CHORDS[b % 4]
        cd = min(BEAT * 4, t1 - bt + 0.4)
        bright = {'intro': 1200, 'groove': 1700, 'ai': 2100, 'drive': 900 + 2600 * (b / max(1, bars - 1)), 'break': 1300, 'big': 2400, 'outro': 1500}[style]
        add(music, bt, pad_chord(notes, cd, bright, a=0.6 if style in ('intro', 'outro', 'break') else 0.25), gain=1.0 if style != 'drive' else 0.8)
        for beat in range(4):
            tb = bt + beat * BEAT
            if tb >= t1 - 0.05:
                break
            if style in ('groove', 'ai', 'drive') or (style == 'outro' and b == 0):
                if style == 'drive' or beat in (0, 2):
                    add(music, tb, kick(0.9 if style == 'drive' else 0.75), gain=0.55)
                    i = int(tb * SR); n = int(0.32 * SR)
                    if i + n < N:
                        duck[i:i + n] = np.minimum(duck[i:i + n], 1 - 0.45 * np.exp(-np.arange(n) / SR / 0.12))
                for e8 in range(2 if style != 'drive' else 4):
                    th = tb + e8 * BEAT / (2 if style != 'drive' else 4)
                    if style != 'drive' and e8 == 0 and beat in (0, 2):
                        continue
                    add(music, th, hat(), pan=0.25, gain=0.7 if style == 'drive' else 0.5)
                if style in ('groove', 'drive') and beat in (1, 3) and (style == 'drive' or b % 2 == 1):
                    add(music, tb, clap(), pan=-0.05, gain=0.5)
                # бас восьмыми
                for e8 in range(2):
                    add(music, tb + e8 * BEAT / 2, bass_note(mtof(root + 12 * (e8 == 1 and style == 'drive')), BEAT / 2 * 0.95), gain=0.55 if style != 'drive' else 0.65)
            # стеклянное арпеджио
            if style in ('intro', 'groove', 'ai', 'drive', 'outro', 'big'):
                steps = 4 if style in ('ai', 'drive') else 2 if style in ('groove', 'big') else 1
                for s in range(steps):
                    ta = tb + s * BEAT / steps
                    if ta >= t1 - 0.05:
                        break
                    if style == 'intro' and beat % 2:
                        continue
                    m = ARP[(b * 4 + beat * steps + s) % len(ARP)] - (12 if style == 'drive' and s % 2 else 0)
                    add(music, ta, bell(mtof(m), 1.6, idx=1.6, decay=0.7), pan=0.35 * np.sin(b + beat + s), gain=0.09 if style != 'intro' else 0.13)
    if style == 'drive':                                 # дробь на две доли перед ударом, ровно в конец раздела
        for k in range(8):
            add(music, t1 - BEAT * 2 + k * BEAT / 4, clap(), gain=0.25 + 0.06 * k)


def riser(at, dur, tone=True):
    n = int(dur * SR)
    t = np.arange(n) / SR
    x = noise(dur)
    out = np.zeros(n)
    blk = 2048
    for i in range(0, n, blk):
        k = i / n
        f = 300 * (20 ** k)
        out[i:i + blk] = bp(x[max(0, i - 512):i + blk], f, 1.4)[-len(out[i:i + blk]):]
    f = mtof(50) * 2 ** (np.cumsum(np.ones(n)) / n)
    tone_on = tone
    tone = np.sin(2 * np.pi * np.cumsum(f) / SR) * 0.3
    e = (t / dur) ** 2.2
    st = reverb((out * 0.5 + (tone if tone_on else 0)) * e * 0.35, 0.35)
    add(music if TONAL else sfx, at, st, gain=1.0 if TONAL else 0.6)


def impact(at):
    t = t_arr(4.5)
    f = 30 + 55 * np.exp(-t / 0.35)
    boom = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 1.3)
    burst = lp(noise(4.5), 2200) * np.exp(-t / 0.18) * 0.5
    x = np.tanh((boom + burst) * 1.3) * 0.75
    add(sfx, at, reverb(x, 0.35), gain=0.32)
    for k in range(9):                                   # стеклянный звон после удара
        fq = rng.uniform(2200, 6500)
        add(sfx, at + rng.uniform(0, 0.25), reverb(bell(fq, 2.6, idx=3.0, ratio=rng.uniform(2.6, 4.1), decay=0.9), 0.5), pan=rng.uniform(-0.7, 0.7), gain=0.05)
    if TONAL:
        add(music, at, pad_chord([50, 57, 62, 66, 69, 73], 3.0, 2600, a=0.02, r=1.6), gain=1.4)


def whoosh(at, gain=1.0):
    d = 0.75
    n = int(d * SR)
    x = noise(d)
    out = np.zeros(n)
    for i in range(0, n, 1024):
        k = i / n
        fc = 500 + 2600 * np.sin(np.pi * k) ** 1.5
        seg = bp(x[max(0, i - 400):i + 1024], fc, 1.2)
        out[i:i + 1024] = seg[-len(out[i:i + 1024]):]
    e = np.sin(np.pi * np.linspace(0, 1, n)) ** 2
    y = out * e * 0.22 * gain
    st = np.stack([y * np.linspace(1.2, 0.5, n), y * np.linspace(0.5, 1.2, n)], 1)
    add(sfx, at - 0.35, reverb(st, 0.25))


def ting(at, pitch=1.0, gain=1.0):
    add(sfx, at, reverb(bell(1568 * pitch, 2.4, idx=2.4, decay=0.8), 0.45), pan=-0.2, gain=0.085 * gain)


def ui_click(at, soft=False):
    t = t_arr(0.05)
    x = hp(noise(0.05), 2000) * np.exp(-t / 0.004) * 0.25 + np.sin(2 * np.pi * (2600 if not soft else 1900) * t) * np.exp(-t / 0.012) * 0.2
    add(sfx, at, x, pan=0.1, gain=0.5 if soft else 0.6)


def send_fx(at):
    whoosh(at + 0.25, 0.8)
    add(sfx, at, reverb(bell(2093, 1.8, idx=1.5, decay=0.6), 0.4), gain=0.08)
    add(sfx, at + 0.09, reverb(bell(2637, 1.8, idx=1.5, decay=0.6), 0.4), gain=0.07)


def hit(at, pitch=1.0):
    add(sfx, at, kick(0.8), gain=0.5)
    add(sfx, at, reverb(bell(1175 * pitch, 2.4, idx=2.0, decay=1.0), 0.5), gain=0.09)


# ---------------------------------------------------------------- звуки программы (как в WebAudio)
def app_sound(e):
    d = e['dur']
    if e['src'] == 'noise' and e.get('ftype') == 'bandpass':          # колесо по стеклу
        t = t_arr(d)
        g = np.interp(t, [0, 0.05, max(0.06, d - 0.08), d], [0, 0.05, 0.05, 0])
        x = bp(noise(d), 5200, 1.3) * g
        return x * 3.2, 0.15
    if e['src'] == 'osc' and e.get('otype') == 'sawtooth':               # привод портала
        t = t_arr(d)
        f = np.interp(t, [0, d * 0.5, d], [140, 230, 150])
        x = signal.sawtooth(2 * np.pi * np.cumsum(f) / SR)
        g = np.interp(t, [0, 0.08, d], [0, 0.014, 0])
        return lp(x, 900) * g * 3.5, -0.2
    if e['src'] == 'noise' and e.get('ftype') == 'highpass':            # излом: щелчок
        t = t_arr(0.12)
        x = hp(noise(0.12), 1800) * 0.45 * np.exp(-t / 0.016)
        return x * 1.6, 0.05
    if e['src'] == 'osc' and e.get('otype') == 'sine' and (e.get('freq') or 0) in (2900, 4650):   # излом: звон
        t = t_arr(0.32)
        v = 0.05 if e['freq'] == 2900 else 0.025
        return np.sin(2 * np.pi * e['freq'] * t) * v * np.exp(-t / 0.05) * 2.2, 0.0
    if e['src'] == 'noise' and e.get('ftype') == 'lowpass':             # воздушная подушка
        t = t_arr(d)
        g = np.interp(t, [0, 0.08, d], [0, 0.035, 0])
        return lp(noise(d), 650) * g * 4.0, 0.25
    if e['src'] == 'osc' and e.get('otype') == 'sine':                   # тиканье «Месяца»
        f = e.get('freq') or 2400
        loud = abs(f - 1320) < 1
        t = t_arr(0.62 if loud else 0.08)
        g = (0.08 if loud else 0.018) * np.exp(-t / (0.12 if loud else 0.014))
        return np.sin(2 * np.pi * f * t) * g * (2.0 if loud else 3.0), rng.uniform(-0.4, 0.4)
    return None, 0


# ---------------------------------------------------------------- готовый трек (audio/music.json)
# Трек из бесплатной библиотеки с лицензией. Ставится по сетке тактов: «дроп» трека — на появлении стола резки,
# удар итога «Месяца» — на сильную долю, концовка трека — на финальной карточке. Чтобы всё сошлось,
# в ровной середине повторяются N одинаковых тактов. Перед «Месяцем» — «вдох»: фильтр закрывается и открывается к дропу.
CFG_PATH = os.path.join(HERE, 'music.json')
TRACK = None
if os.path.exists(CFG_PATH) and os.environ.get('NASKVOZ_SYNTH') != '1':
    TRACK = json.load(open(CFG_PATH))


def load_track(path):
    raw = subprocess.run(['ffmpeg', '-loglevel', 'error', '-i', path, '-ac', '2', '-ar', str(SR), '-f', 'f32le', '-'], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, 2).astype(np.float64)


def place_track(cfg, S):
    tr = load_track(os.path.join(HERE, '..', cfg['track']))
    bar = 4 * 60.0 / cfg['bpm']
    bl = lambda k: cfg['phase'] + k * bar                     # начало такта k в треке
    best = None
    for L in range(2, 6):                                     # сколько тактов повторить
        for k in range(20, 60):                               # такт трека, на который ляжет удар
            o2 = bl(k) - S['monthEnd']                        # время трека − время видео после повтора
            o1 = o2 + L * bar
            drop_v = bl(cfg['drop_bar']) - o1
            outro_v = bl(cfg['outro_bar']) - o2
            if o1 < 0 or drop_v < S['cut'] - 0.3:
                continue
            sc = abs(drop_v - (S['cut'] + 0.5)) + 0.6 * abs(outro_v - S['final'])
            if best is None or sc < best[0]:
                best = (sc, L, k, o1, o2, drop_v, outro_v)
    _, L, k, o1, o2, drop_v, outro_v = best
    # повтор — на границе такта в разделе AI-менеджера (там ровная середина трека)
    kins = int(np.ceil((S['ai'] + 4 + o1 - cfg['phase']) / bar))
    t_ins = bl(kins) - o1
    out = np.zeros((N, 2))
    def seg(v0, v1, off):
        a, b = int(v0 * SR), min(N, int(v1 * SR))
        ta = int((v0 + off) * SR)
        chunk = tr[ta: ta + (b - a)]
        out[a: a + len(chunk)] += chunk
    xf = int(0.015 * SR)
    seg(0, t_ins + 0.015, o1)
    i = int(t_ins * SR)
    out[i: i + xf] *= np.cos(np.linspace(0, np.pi / 2, xf))[:, None]
    tail = np.zeros_like(out)
    a = i; ta = int((t_ins + o2) * SR)
    chunk = tr[ta: ta + (N - a)]
    tail[a: a + len(chunk)] = chunk
    tail[i: i + xf] *= np.sin(np.linspace(0, np.pi / 2, xf))[:, None]
    out[i + xf:] = 0
    out += tail
    drop2 = bl(int(np.ceil((S['monthRun'] + o2 - cfg['phase']) / bar))) - o2    # первая сильная доля после старта «Месяца»
    print(f"трек: «{cfg['title']}» ({cfg['author']}), с {o1:.2f} с трека; дроп на {drop_v:.2f} с видео; повтор {L} такта(ов) в {t_ins:.2f} с; "
          f"удар на такте {k}; концовка трека с {outro_v:.2f} с; «Месяц» стартует в такт на {drop2:.2f} с")
    return out, drop2


def breath(x, t0, t1, closed=520.0):
    """«Вдох» перед «Месяцем»: фильтр закрывается за 0,5 с, держится, открывается за 1,6 с к t1."""
    a, b = int((t0 - 0.05) * SR), int((t1 + 0.05) * SR)
    seg = x[a:b].copy()
    n = len(seg)
    t = t0 - 0.05 + np.arange(n) / SR
    cut = np.where(t < t0 + 0.5, 18000 * (closed / 18000) ** np.clip((t - t0) / 0.5, 0, 1),
          np.where(t < t1 - 1.6, closed, closed * (18000 / closed) ** np.clip((t - (t1 - 1.6)) / 1.6, 0, 1)))
    gain = np.where((t > t0 + 0.3) & (t < t1 - 1.2), 10 ** (-4 / 20), 1.0)
    y = np.zeros_like(seg)
    zi = np.zeros((1, 2, 2))
    blk = 256
    for i in range(0, n, blk):
        sos = signal.butter(2, min(cut[i], SR * 0.45), 'low', fs=SR, output='sos')
        y[i:i + blk], zi = signal.sosfilt(sos, seg[i:i + blk], axis=0, zi=zi)
    y *= gain[:, None]
    # мягкие края, чтобы не щёлкнуло
    e = int(0.05 * SR)
    w = np.ones(n); w[:e] = np.linspace(0, 1, e); w[-e:] = np.linspace(1, 0, e)
    x[a:b] = seg * (1 - w[:, None]) + y * w[:, None]


# ---------------------------------------------------------------- сборка
S = SEC
plan = [
    ('open', 'cut', 'intro'), ('cut', 'client', 'groove'), ('client', 'ai', 'groove'), ('ai', 'month', 'ai'),
    ('month', 'monthRun', 'break'), ('monthRun', 'monthEnd', 'drive'), ('monthEnd', 'numbers', 'big'),
    ('numbers', 'final', 'groove'), ('final', 'end', 'outro'),
]
if TRACK:
    music, DROP2 = place_track(TRACK, S)
else:
    for a, b, style in plan:
        section_music(S[a], S[b], style)
    add(music, 0, reverb(np.sin(2 * np.pi * mtof(26) * t_arr(6)) * np.minimum(1, t_arr(6) / 3) * np.exp(-t_arr(6) / 4) * 0.25, 0.2))   # гул в начале
TONAL = not TRACK            # тональные звонки и аккорды — только со своей музыкой, чтобы не спорить с тональностью трека

for e in EV['events']:
    k, t = e['kind'], e['t']
    if k == 'app':
        x, pan = app_sound(e)
        if x is not None:
            add(sfx, t, x, pan=pan)
    elif k in ('click', 'tap'):
        ui_click(t, soft=(k == 'tap'))
    elif k == 'swell':
        pass
    elif k == 'ting':
        if TONAL: ting(t, e.get('pitch', 1.0), e.get('gain', 1.0))
    elif k == 'whoosh':
        whoosh(t, e.get('gain', 1.0))
    elif k == 'riser':
        if TONAL: riser(t, e.get('dur', 240) / 60)
        else: riser(t, DROP2 - t, tone=False)
    elif k == 'impact':
        impact(t)
    elif k == 'send':
        if TONAL: send_fx(t)
        else: whoosh(t + 0.25, 0.8)
    elif k == 'hit':
        if TONAL: hit(t, e.get('pitch', 1.0))
    elif k == 'final' and TONAL:
        add(sfx, t, reverb(bell(mtof(86), 4.0, idx=2.0, decay=1.6), 0.55), gain=0.1)
        add(sfx, t + 0.66, reverb(bell(mtof(93), 4.0, idx=2.0, decay=1.6), 0.55), gain=0.08)

# музыка: общая реверберация, сайдчейн, тихо; звуки поверх
def lufs(x):
    """Интегральная громкость по ITU-R BS.1770 (K-взвешивание, стробирование)."""
    k1 = signal.lfilter([1.53512485958697, -2.69169618940638, 1.19839281085285], [1, -1.69065929318241, 0.73248077421585], x, axis=0)
    k = signal.lfilter([1.0, -2.0, 1.0], [1, -1.99004745483398, 0.99007225036621], k1, axis=0)
    blk, hop = int(0.4 * SR), int(0.1 * SR)
    ms = np.array([(k[i:i + blk] ** 2).mean(0).sum() for i in range(0, len(k) - blk, hop)])
    lk = -0.691 + 10 * np.log10(ms + 1e-12)
    g = ms[lk > -70]
    rel = -0.691 + 10 * np.log10(g.mean() + 1e-12) - 10
    g = ms[(lk > -70) & (lk > rel)]
    return -0.691 + 10 * np.log10(g.mean() + 1e-12)


def limiter(x, ceil=0.84, att=0.002, rel=0.12):
    """Пиковый лимитер с упреждением: усиление не выше ceil/|x|, сглажено."""
    pk = np.abs(x).max(1)
    look = int(att * SR)
    need = np.minimum(1.0, ceil / np.maximum(pk, 1e-9))
    need = np.minimum.accumulate(np.concatenate([need[look:], np.ones(look)])[::-1])[::-1] if False else need
    # упреждение: минимум по окну look вперёд
    from numpy.lib.stride_tricks import sliding_window_view
    padded = np.concatenate([need, np.ones(look)])
    need = sliding_window_view(padded, look + 1).min(1)[: len(need)]
    g = np.empty_like(need)
    a_r = np.exp(-1 / (rel * SR))
    cur = 1.0
    for i in range(len(need)):            # быстрый спад, плавное восстановление
        v = need[i]
        cur = v if v < cur else v + (cur - v) * a_r
        g[i] = cur
    return x * g[:, None]


if TRACK:
    breath(music, S['month'], DROP2)
    i = int(S['monthEnd'] * SR); n = int(0.9 * SR)          # трек чуть уступает удару
    music[i:i + n] *= (1 - 0.45 * np.exp(-np.arange(n) / SR / 0.25))[:, None]
else:
    music = reverb(music, 0.18)
music *= duck[:, None]
fade = np.ones(N)
end = int(S['end'] * SR)
fade[max(0, end - int(1.6 * SR)):] = np.linspace(1, 0, N - max(0, end - int(1.6 * SR)))
music *= fade[:, None]
music = hp(music, 30)
sfx = hp(sfx, 30)
gm = 10 ** (((-21.0 if TRACK else -23.0) - lufs(music)) / 20)   # музыка тихо: −21 LUFS (трек) / −23 (свой синтез)
mix = music * gm + sfx * gm * 2.2                # звуки программы и акценты заметно над музыкой
gt = 10 ** ((-18.5 - lufs(mix)) / 20)            # всё вместе около −18,5 LUFS
mix = limiter(mix * gt, ceil=0.84)               # пик не выше −1,5 дБ
print(f'музыка {lufs(music * gm * gt):.1f} LUFS, звуки {lufs(sfx * gm * gt):.1f} LUFS, итог {lufs(mix):.1f} LUFS, пик {20 * np.log10(np.abs(mix).max()):.1f} дБ')
sf.write(os.path.join(OUT, 'public', 'mix.wav'), mix.astype(np.float32), SR, subtype='PCM_24')
print(f'mix.wav: {LEN:.2f} с')
