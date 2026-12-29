"""The guide video's sound: an original upbeat bed (120 BPM, F major, F C Dm Bb)
plus effects placed from the video's own events. build.js runs it.

    python music.py out/events.json out/music.wav out/sfx.wav

Music: pad and plucked chords from the start; kick, clap, hats and bass enter
with the first section; a short hook from the second; drums drop for the outro
and a held F chord closes it. Effects: a soft pop per click, a whoosh per page
change, a sparkle per burst, a chime per "what you get". Written as two files
so they are levelled separately. Needs numpy and scipy (requirements/video.txt).
"""
import json
import sys
import numpy as np
from scipy.io import wavfile
from scipy.signal import butter, sosfilt

SR = 44100
ev = json.load(open(sys.argv[1]))
DUR = ev['end'] + 1.0
n = int(DUR * SR)
rng = np.random.default_rng(11)
BPM = 120; BEAT = 60 / BPM; BAR = 4 * BEAT
START = ev['stamps'][0]           # drums enter with section 01
HOOK = ev['stamps'][1]
OUTRO = ev['outro']

def hz(m): return 440 * 2 ** ((m - 69) / 12)
def buf(): return np.zeros((n, 2))
def add(b, sig, t, pan=0.0, g=1.0):
    i = int(t * SR)
    if i >= n or i < 0: return
    sig = sig[: n - i] * g
    b[i:i + len(sig), 0] += sig * np.cos((pan + 1) * np.pi / 4)
    b[i:i + len(sig), 1] += sig * np.sin((pan + 1) * np.pi / 4)
def tt(d): return np.arange(int(d * SR)) / SR
def bp(x, lo, hi): return sosfilt(butter(2, [lo, hi], btype='band', fs=SR, output='sos'), x)

def pluck(f, d=.5, v=.5):
    t = tt(d); env = np.exp(-t * 7) * (1 - np.exp(-t * 600))
    return (np.sin(2 * np.pi * f * t) + .5 * np.sin(4 * np.pi * f * t) * np.exp(-t * 12) + .2 * np.sin(6 * np.pi * f * t) * np.exp(-t * 18)) * env * v
def pad(f, d):
    t = tt(d); a = np.minimum(1, t / .4) * np.clip((d - t) / .4, 0, 1)
    return sum(np.sin(2 * np.pi * f * (1 + k) * t + p) for k, p in ((0, 0), (.004, 1), (-.004, 2))) * a / 3
def kick():
    t = tt(.35); f = 50 + 90 * np.exp(-t * 30)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 9)
def clap():
    t = tt(.2); return bp(rng.standard_normal(len(t)), 900, 3500) * np.exp(-t * 22)
def hat(d=.05):
    t = tt(d); return bp(rng.standard_normal(len(t)), 7000, 14000) * np.exp(-t * 70)
def bass(f, d):
    t = tt(d); env = np.minimum(1, t / .005) * np.exp(-t * 3)
    return (np.sin(2 * np.pi * f * t) + .3 * np.sin(4 * np.pi * f * t)) * env

CH = [([53, 57, 60, 65], 41), ([52, 55, 60, 64], 36), ([53, 57, 62, 65], 38), ([53, 58, 62, 65], 34)]
HOOKN = [[72, 69, 72, 74], [72, 67, 64, 67], [69, 72, 74, 77], [74, 72, 70, 69]]

M = buf()
t0, bar = 0.0, 0
while t0 < OUTRO:
    notes, b = CH[bar % 4]
    for m in notes[:3]: add(M, pad(hz(m), BAR + .3), t0, rng.uniform(-.5, .5), .045)
    for k in range(8):                                  # plucked chord stabs on the off-beats
        if k % 2: [add(M, pluck(hz(m), .35, .05), t0 + k * BEAT / 2, rng.uniform(-.3, .3)) for m in notes[1:]]
    if t0 >= START - .01:
        for k in range(4):
            add(M, kick(), t0 + k * BEAT, 0, .55)
            add(M, hat(), t0 + k * BEAT + BEAT / 2, .3, .10)
            if k in (1, 3): add(M, clap(), t0 + k * BEAT, -.1, .16)
        for k in range(8): add(M, bass(hz(b), BEAT / 2 * .9), t0 + k * BEAT / 2, 0, .22)
    if t0 >= HOOK - .01:
        for k, m in enumerate(HOOKN[bar % 4]): add(M, pluck(hz(m), .45, .09), t0 + k * BEAT, .15)
    t0 += BAR; bar += 1
# outro: drums out, held chord
for m in (41, 53, 57, 60, 65, 69):
    add(M, pad(hz(m), 4.2), OUTRO, 0, .06); add(M, pluck(hz(m), 2.5, .07), OUTRO + .05)
# sidechain-ish pump on the pad/stabs under each kick
pump = np.ones(n)
t0 = START
while t0 < OUTRO:
    i = int(t0 * SR); L = int(.18 * SR); pump[i:i + L] = np.minimum(pump[i:i + L], .55 + .45 * np.linspace(0, 1, len(pump[i:i + L])))
    t0 += BEAT
M *= pump[:, None]
fi, fo = int(.8 * SR), int(2.5 * SR)
M[:fi] *= np.linspace(0, 1, fi)[:, None]; M[-fo:] *= np.linspace(1, 0, fo)[:, None]
M = sosfilt(butter(2, 9000, btype='low', fs=SR, output='sos'), M, axis=0)
M /= np.max(np.abs(M)) * 1.1

X = buf()
def pop():
    t = tt(.07); f = 1500 * np.exp(-t * 25) + 500
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 60)
def whoosh():
    t = tt(.4); x = rng.standard_normal(len(t)); env = np.sin(np.pi * t / .4) ** 2
    lo = sosfilt(butter(2, [400, 2500], btype='band', fs=SR, output='sos'), x)
    hi = sosfilt(butter(2, [2500, 7000], btype='band', fs=SR, output='sos'), x)
    mixw = np.linspace(0, 1, len(t))
    return (lo * (1 - mixw) + hi * mixw) * env
def sparkle():
    out = np.zeros(int(1.0 * SR))
    for k in range(14):
        f = hz(rng.choice([84, 86, 88, 89, 91, 93, 96])); s = int(rng.uniform(0, .5) * SR); t = tt(.35)
        tone = np.sin(2 * np.pi * f * t) * np.exp(-t * 14) * .5
        out[s:s + len(tone)] += tone[: len(out) - s]
    return out
for c in ev['clicks']: add(X, pop(), c, .1, .35)
for w in ev['whooshes']: add(X, whoosh(), max(0, w - .12), 0, .5)
for b in ev['bursts']: add(X, sparkle(), b, 0, .45)
def chime():
    out = np.zeros(int(1.2 * SR))
    for k, m in enumerate((84, 91)):                 # C then G, a bright 'done'
        t = tt(1.0); s0 = int(k * .09 * SR)
        tone = (np.sin(2 * np.pi * hz(m) * t) + .3 * np.sin(4 * np.pi * hz(m) * t)) * np.exp(-t * 5)
        out[s0:s0 + len(tone)] += tone[: len(out) - s0]
    return out
for c in ev.get('pays', []): add(X, chime(), c, 0, .4)
X /= max(1e-9, np.max(np.abs(X))) * 1.1

wavfile.write(sys.argv[2], SR, (M * 32767).astype(np.int16))
wavfile.write(sys.argv[3], SR, (X * 32767).astype(np.int16))
print('ok', round(DUR, 1))
