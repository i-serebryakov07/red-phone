# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy", "scipy", "soundfile", "pyloudnorm"]
# ///
"""Compose the music and the effects, add the voices and write build/film/mix.wav.

With --local, use the local voices and write mix-local.wav.

Every sound is synthesized here. The times come from timeline.json.
"""

import json
import sys
from pathlib import Path

import numpy as np
import pyloudnorm
import soundfile as sf
from scipy.signal import butter, fftconvolve, resample_poly, sosfilt

ROOT = Path(__file__).parent
FILM = ROOT / "build" / "film"
TIME = json.loads((ROOT / "timeline.json").read_text())
SET = "-local" if "--local" in sys.argv else ""
if SET:
    TIME["events"].update(TIME["local"])
E, SHOTS, RATE = TIME["events"], TIME["shots"], 48000
LENGTH = int(TIME["duration"] * RATE)
random = np.random.default_rng(7)


def seconds(d):
    return np.arange(int(d * RATE)) / RATE


def band(x, low=None, high=None, order=2):
    if low:
        x = sosfilt(butter(order, low, "high", fs=RATE, output="sos"), x, axis=0)
    if high:
        x = sosfilt(butter(order, high, "low", fs=RATE, output="sos"), x, axis=0)
    return x


def noise(d):
    return random.standard_normal(int(d * RATE))


class Track:
    def __init__(self):
        self.data = np.zeros((LENGTH, 2))

    def add(self, sound, at, gain=1.0, pan=0.0):
        sound = np.asarray(sound)
        if sound.ndim == 1:
            angle = (pan + 1) * np.pi / 4
            sound = sound[:, None] * np.array([np.cos(angle), np.sin(angle)]) * 1.414
        start = int(at * RATE)
        skip = max(0, -start)
        end = min(LENGTH, start + len(sound))
        self.data[start + skip:end] += gain * sound[skip:end - start]


def room(d, decay, bright=6000):
    """The impulse response of a room, different in each ear."""
    t = seconds(d)
    tail = random.standard_normal((len(t), 2)) * np.exp(-t / decay)[:, None]
    tail = band(tail, 180, bright)
    return tail / np.sqrt((tail ** 2).sum(axis=0))


def reverb(x, d=1.8, decay=0.38, bright=6000):
    return np.stack([fftconvolve(x[:, c], room(d, decay, bright)[:, c])[:len(x)] for c in (0, 1)], 1)


# ---- Effects
def click(weight=1.0):
    """A spring switch: two contacts and the shell."""
    out = np.zeros(int(0.2 * RATE))
    for at, level, freq in ((0, 1, 2900), (0.011, 0.6, 2100), (0.019, 0.25, 3600)):
        t = seconds(0.03)
        hit = (np.sin(2 * np.pi * freq * t) * 0.35 + band(noise(0.03), 1500, 9000) * 0.5) * np.exp(-t * 330)
        i = int(at * RATE)
        out[i:i + len(hit)] += level * hit
    t = seconds(0.2)
    return out + weight * 0.5 * np.sin(2 * np.pi * 310 * t) * np.exp(-t * 70)


def knock():
    """The plastic handset lands on the hollow case."""
    t = seconds(0.4)
    body = sum(g * np.sin(2 * np.pi * f * t + p) * np.exp(-t * d)
               for f, g, d, p in ((118, 1.0, 26, 0), (236, 0.6, 34, 1), (410, 0.4, 48, 2), (870, 0.22, 75, 0.5), (1430, 0.1, 95, 1)))
    second = np.zeros_like(t)
    lag = int(0.034 * RATE)
    second[lag:] = 0.35 * body[:-lag]
    return body + second + band(noise(0.4), 700, 5200) * np.exp(-t * 170) * 0.6


def bell(d):
    """Two brass gongs and a striker at 17 beats per second."""
    out = np.zeros(int((d + 1.4) * RATE))
    beat = 1 / 34.6
    for i in range(int(d / beat)):
        t = seconds(1.2)
        base = 1180 if i % 2 else 1435
        gong = sum(g * np.sin(2 * np.pi * base * r * t) * np.exp(-t * k)
                   for r, g, k in ((1, 1, 4.5), (2.01, 0.45, 7), (2.74, 0.5, 9), (4.1, 0.25, 15), (5.4, 0.16, 22)))
        gong += band(noise(1.2), 3000) * np.exp(-t * 500) * 0.5
        at = int((i * beat + random.normal(0, 0.0007) + 0.002) * RATE)
        end = min(len(out), at + len(gong))
        out[at:end] += gong[:end - at] * (0.85 + 0.15 * random.random())
    # The hand stops the gongs shortly after the last strike.
    fade = np.ones(len(out))
    stop = int((d + 0.05) * RATE)
    fade[stop:] = np.exp(-np.arange(len(out) - stop) / RATE * 7)
    return out * fade


def key_press():
    t = seconds(0.09)
    return (band(noise(0.09), 900, 7000) * np.exp(-t * 210) * 0.7 + np.sin(2 * np.pi * 190 * t) * np.exp(-t * 80) * 0.8)


def whoosh(d, low=240, high=2600, peak=0.6):
    """Filtered air. The center frequency rises and falls."""
    t = seconds(d) / d
    shape = np.where(t < peak, (t / peak) ** 2.2, ((1 - t) / (1 - peak)) ** 1.6)
    air = noise(d)
    out = np.zeros(len(t))
    edges = np.geomspace(low, high, 7)
    for i, (a, b) in enumerate(zip(edges, edges[1:])):
        focus = np.exp(-((shape * 5.5 - i) ** 2) / 1.6)
        out += band(air, a, b) * focus
    return out * shape


def effects():
    fx = Track()
    t = seconds(TIME["duration"])
    hush = np.stack([band(noise(TIME["duration"]), 60, 420, 1) for _ in (0, 1)], 1)
    fx.data += hush[:LENGTH] * 0.0016
    # Off the hook
    fx.add(whoosh(1.3, 180, 1400), E["lift"], 0.05, -0.1)
    fx.add(click(), E["lift"] + 0.24, 0.42, -0.1)
    a, b = E["tone"]
    tone = np.sin(2 * np.pi * 425 * seconds(b - a)) + 0.12 * np.sin(2 * np.pi * 1275 * seconds(b - a))
    ramp = np.minimum(1, np.minimum(seconds(b - a) / 0.02, (b - a - seconds(b - a)) / 0.25))
    fx.add(band(tone * ramp, 300, 3200), a, 0.045, -0.05)
    # Hangups
    for land in (E["land"], E["land2"]):
        fx.add(whoosh(0.8, 160, 1200, 0.7), land - 0.72, 0.05)
        fx.add(click(0.4), land - 0.075, 0.24)
        fx.add(knock(), land, 0.36)
    # The signal: a low hum with a bright rising edge
    a, b = E["pulse"]
    d = b - a
    s = seconds(d)
    u = s / d
    hum = np.sin(2 * np.pi * (70 * s + 14 * s ** 2)) + 0.5 * np.sin(2 * np.pi * (140 * s + 28 * s ** 2 + 0.3))
    buzz = band(np.sign(np.sin(2 * np.pi * (110 * s + 20 * s ** 2))), 400, 2400) * (0.6 + 0.4 * np.sin(2 * np.pi * 23 * s))
    shimmer = np.sin(2 * np.pi * (700 * s + 260 * s ** 2)) * np.sin(2 * np.pi * 9 * s) ** 2
    env = np.minimum(1, s / 0.12) * np.minimum(1, (d - s) / 0.07)
    pan = 0.75 * (u * 2 - 1)
    signal = (hum * 0.12 + buzz * 0.024 + shimmer * 0.017 + band(noise(d), 900, 4200) * 0.022) * env
    angle = (pan + 1) * np.pi / 4
    fx.add(signal[:, None] * np.stack([np.cos(angle), np.sin(angle)], 1) * 1.3, a)
    q = seconds(0.9)
    fx.add((np.sin(2 * np.pi * 82 * q) * np.exp(-q * 8) + 0.25 * np.sin(2 * np.pi * 1318 * q) * np.exp(-q * 7)), b, 0.30, 0.4)
    # Typing on the Mac
    for i in range(13):
        fx.add(key_press(), E["prompt"] + i * 0.073 + random.normal(0, 0.008), 0.05 + 0.03 * random.random(), random.uniform(-0.2, 0.2))
    for at in (0.1, 0.55, 1.05, 1.5, 2.0, 2.5):
        q = seconds(0.25)
        fx.add(np.sin(2 * np.pi * 1760 * q) * np.exp(-q * 34), E["split"] + at, 0.022, 0.25)
    # The callback
    fx.add(whoosh(0.9, 200, 2200, 0.9), E["display"] - 0.85, 0.07)
    q = seconds(0.12)
    fx.add(np.sin(2 * np.pi * 2093 * q) * np.exp(-q * 40), E["display"], 0.05)
    for (a, b), near in zip(E["rings"], (0.8, 1.0)):
        fx.add(bell(b - a), a, 0.050 * near, -0.15)
        fx.add(band(bell(b - a), None, 700), a, 0.03 * near)
    fx.add(click(), E["answer"] + 0.12, 0.42, -0.1)
    fx.add(whoosh(1.0, 180, 1400), E["answer"], 0.05)
    # Key 2 and its DTMF pair, then the house lights fall
    fx.add(key_press(), E["press"] - 0.02, 0.5)
    q = seconds(E["release"] - E["press"])
    edge = np.minimum(1, np.minimum(q / 0.006, (q[-1] - q) / 0.012))
    fx.add((np.sin(2 * np.pi * 697 * q) + np.sin(2 * np.pi * 1336 * q)) * edge, E["press"], 0.075)
    fx.add(key_press(), E["release"] + 0.03, 0.22)
    q = seconds(2.6)
    drop = np.sin(2 * np.pi * (38 * q + 46 * (1 - np.exp(-q * 5)) / 5)) * np.exp(-q * 1.7)
    fx.add(np.tanh(drop * 1.6), E["press"] + 0.06, 0.46)
    fx.add(whoosh(1.1, 120, 1700, 0.25), E["press"] + 0.03, 0.13)
    fx.add(whoosh(1.0, 220, 2600, 0.6), E["open"] - 0.05, 0.07)
    wet = reverb(fx.data, 1.4, 0.24, 5200)
    return fx.data + 0.20 * wet


# ---- Music: 96 beats per minute, D minor to F. Bars start at MUSIC_AT.
BEAT = 60 / 96


def hz(note):
    return 440 * 2 ** ((note - 69) / 12)


def pluck(note, d=1.1, bright=1.0):
    """An electric piano made from two operators."""
    t = seconds(d)
    mod = np.sin(2 * np.pi * hz(note) * 2 * t) * np.exp(-t * 9) * 1.5 * bright
    return np.sin(2 * np.pi * hz(note) * t + mod) * np.exp(-t * 3.6) * np.minimum(1, t / 0.003)


def pad(notes, d):
    t = seconds(d + 1.2)
    out = np.zeros((len(t), 2))
    for note in notes:
        for c in (0, 1):
            for detune in (-0.05, 0.04, 0.09):
                f = hz(note + detune * (1 if c else -1))
                phase = random.random() * 6.28
                out[:, c] += sum(np.sin(2 * np.pi * f * k * t + phase * k) / k ** 1.7 for k in (1, 2, 3, 4))
    env = np.minimum(1, t / 0.7) * np.minimum(1, np.maximum(0, d + 1.2 - t) / 1.2)
    return band(out, 130, 2100) * env[:, None] / len(notes) / 5


def kick():
    t = seconds(0.34)
    return np.sin(2 * np.pi * (46 * t + 92 * (1 - np.exp(-t * 32)) / 32)) * np.exp(-t * 11)


def hat():
    t = seconds(0.06)
    return band(noise(0.06), 7500) * np.exp(-t * 90)


def bass(note, d):
    t = seconds(d)
    wave = np.sin(2 * np.pi * hz(note) * t) + 0.35 * np.sin(4 * np.pi * hz(note) * t)
    return np.tanh(wave * 1.3) * np.minimum(1, t / 0.008) * np.minimum(1, (d - t) / 0.05)


CHORDS = [((62, 65, 69, 72), 38), ((58, 62, 65, 69), 34), ((65, 69, 72, 76), 41), ((60, 64, 67, 74), 36)]


def groove(music, start, end, level=1.0, drums=True, first=0):
    bar = 4 * BEAT
    pattern = (0, 2, 1, 3, 2, 1, 3, 2)
    n = 0
    while start + n * bar < end - 0.05:
        at = start + n * bar
        chord, root = CHORDS[(n + first) % 4]
        music.add(pad(chord, min(bar, end - at)), at, 0.20 * level)
        for i in range(8):
            when = at + i * BEAT / 2
            if when >= end - 0.02:
                break
            music.add(pluck(chord[pattern[i]] + 12, 0.9, 0.7 + 0.3 * (i % 2 == 0)), when + (i % 2) * 0.012,
                      0.060 * level * (1 if i % 2 == 0 else 0.7), 0.5 * (-1) ** i)
            if drums:
                music.add(hat(), when + BEAT / 4, 0.030 * level, 0.3)
                if i % 2 == 0:
                    music.add(kick(), when, 0.30 * level)
                if i in (0, 3, 6):
                    music.add(bass(root, min(BEAT * 0.7, end - when)), when, 0.115 * level)
        n += 1


def swell(chord, d):
    return pad(chord, d)


def music():
    m = Track()
    # Opening: single notes over a soft chord. It gives way to the dial tone.
    m.add(pad((50, 57, 65, 69), 4.7), 0.0, 0.26)
    for i, note in enumerate((74, 69, 77, 72, 74, 81, 76)):
        m.add(pluck(note, 1.8, 0.6), 0.15 + i * BEAT, 0.095, 0.4 * (-1) ** i)
    # The work: the beat starts as the Mac appears and stops at the question.
    start = SHOTS["08-mac"][0]
    m.add(pad((50, 57, 62), 3.2), E["pulse"][0], 0.16)
    groove(m, start, E["waiting"])
    # The question: one held note leaves room for the voice.
    m.add(pad((57, 62, 69), 5.4), E["question"] - 0.2, 0.09)
    # The result: the dark half gets a deeper groove.
    drop = E["open"]
    groove(m, drop, E["land2"] - 0.4, 0.95, True, 2)
    # Closing chord on the title.
    m.add(pad((46, 58, 62, 65, 69), 1.7), E["land2"] + 0.05, 0.20)
    end = E["title"]
    m.add(pad((41, 53, 60, 65, 69, 72), 3.6), end, 0.34)
    m.add(kick(), end, 0.42)
    m.add(bass(29, 2.6) * np.exp(-seconds(2.6) * 1.2), end, 0.16)
    for i, note in enumerate((77, 81, 84, 88)):
        m.add(pluck(note, 2.6, 0.5), end + i * 0.10, 0.085, -0.45 + 0.3 * i)
    return m.data + 0.42 * reverb(m.data, 2.6, 0.62, 5200)


def voices():
    out = Track()
    spans = []
    for name, gain in (("caller", 0.9), ("question", 0.95), ("ready", 0.95)):
        samples, rate = sf.read(FILM / f"voice{SET}" / f"{name}.wav", always_2d=True)
        line = resample_poly(samples.mean(axis=1), RATE, rate)
        line = line / np.sqrt(np.mean(line[np.abs(line) > 0.02] ** 2)) * 0.11
        if name == "caller":
            line = band(line, 80)
        else:
            # The agent speaks through the earpiece: a narrow band with a little grit.
            line = band(np.tanh(band(line, 330, 3700, 3) * 3.2) / 2.6, 300, 4200)
        out.add(line, E[name], gain)
        spans.append((E[name], E[name] + len(line) / RATE))
    return out.data + 0.05 * reverb(out.data, 0.6, 0.10, 5000), spans


def duck(track, spans, depth):
    t = np.arange(LENGTH) / RATE
    curve = np.ones(LENGTH)
    for a, b in spans:
        inside = np.clip((t - a + 0.25) / 0.25, 0, 1) * np.clip((b + 0.4 - t) / 0.4, 0, 1)
        curve = np.minimum(curve, 1 - (1 - depth) * inside)
    return track * curve[:, None]


if __name__ == "__main__":
    voice, spans = voices()
    score = duck(music(), spans, 0.42)
    mix = voice + score + duck(effects(), spans, 0.9)
    fade = np.minimum(1, (LENGTH - np.arange(LENGTH)) / (0.9 * RATE))[:, None]
    mix *= fade
    meter = pyloudnorm.Meter(RATE)
    mix *= 10 ** ((-15.5 - meter.integrated_loudness(mix)) / 20)
    # A soft ceiling keeps the peaks below -1 dB.
    knee, top = 0.7, 0.89
    over = np.abs(mix) > knee
    mix[over] = np.sign(mix[over]) * (knee + (top - knee) * np.tanh((np.abs(mix[over]) - knee) / (top - knee)))
    sf.write(FILM / f"mix{SET}.wav", mix, RATE, subtype="PCM_24")
    print(f"{meter.integrated_loudness(mix):.1f} LUFS, peak {np.abs(mix).max():.2f}")
    for name, (a, b) in SHOTS.items():
        part = mix[int(a * RATE):int(b * RATE)]
        print(f"{name:14} rms {20 * np.log10(np.sqrt((part ** 2).mean()) + 1e-9):6.1f} dB  peak {np.abs(part).max():.2f}")
