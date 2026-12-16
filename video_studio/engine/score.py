"""Synthesized cinematic score that follows the edit (no licensed music needed).

score(duration, sections, cuts) -> mono float32 at audio.SR
  sections: [(t0, t1, mood)] with mood in "hook" | "hype" | "sad" | "end"
  cuts: times of scene cuts (impact + riser into each hype cut)
Hype = 4-on-the-floor kick, clap, hats, pumping saw bass, epic pad (Am F C G), pluck arpeggio.
Sad = drums out, soft pad + slow piano arpeggio. Hook = pad + rising toms into the first cut.
"""
import numpy as np
from scipy.signal import butter, sosfilt

from .audio import SR

PROG = [(57, [57, 60, 64]), (53, [53, 57, 60]), (48, [55, 60, 64]), (55, [55, 59, 62])]   # Am F C G (midi)


def _hz(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def _lp(x, f, order=2):
    return sosfilt(butter(order, f, btype="low", fs=SR, output="sos"), x)


def _hp(x, f, order=2):
    return sosfilt(butter(order, f, btype="high", fs=SR, output="sos"), x)


def _saw(f, n, ph=0.0):
    t = np.arange(n) / SR
    return 2 * ((t * f + ph) % 1.0) - 1


def _add(out, x, s):
    s = int(s)
    if s >= len(out) or s + len(x) <= 0:
        return
    a, b = max(0, s), min(len(out), s + len(x))
    out[a:b] += x[a - s:b - s]


def _kick():
    n = int(0.35 * SR)
    t = np.arange(n) / SR
    f = 45 + 110 * np.exp(-t * 28)
    return (np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 9) * 0.9).astype(np.float32)


def _clap(rng):
    n = int(0.22 * SR)
    t = np.arange(n) / SR
    x = rng.standard_normal(n) * (np.exp(-t * 22) + 0.5 * np.exp(-((t - 0.012) % 0.011) * 300) * (t < 0.035))
    x = sosfilt(butter(2, [900, 5000], btype="band", fs=SR, output="sos"), x)
    return (x * 0.35).astype(np.float32)


def _hat(rng, open_=False):
    n = int((0.18 if open_ else 0.05) * SR)
    t = np.arange(n) / SR
    x = _hp(rng.standard_normal(n), 7500) * np.exp(-t * (18 if open_ else 80))
    return (x * 0.12).astype(np.float32)


def _impact(rng):
    n = int(2.2 * SR)
    t = np.arange(n) / SR
    boom = np.sin(2 * np.pi * np.cumsum(38 + 70 * np.exp(-t * 10)) / SR) * np.exp(-t * 2.2) * 0.9
    crash = _lp(rng.standard_normal(n), 6000) * np.exp(-t * 2.8) * 0.25
    return (boom + crash).astype(np.float32)


def _riser(rng, dur=1.4):
    n = int(dur * SR)
    t = np.linspace(0, 1, n)
    x = rng.standard_normal(n)
    out = np.zeros(n)
    for k, c in enumerate([500, 1200, 2600, 5200]):
        band = sosfilt(butter(2, [c * 0.7, min(c * 1.5, SR / 2 - 100)], btype="band", fs=SR, output="sos"), x)
        w = np.clip(1 - np.abs(t * 3 - k), 0, 1)
        out += band * w
    return (out * t ** 2 * 0.35).astype(np.float32)


def _piano(m, dur=2.5):
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = _hz(m)
    x = sum(a * np.sin(2 * np.pi * f * h * t) * np.exp(-t * (1.6 + h)) for h, a in [(1, 1), (2, .45), (3, .2), (4, .1)])
    return (x * np.clip(t * 300, 0, 1) * 0.22).astype(np.float32)


def _pluck(m, dur=0.35):
    n = int(dur * SR)
    t = np.arange(n) / SR
    x = _lp(_saw(_hz(m), n), 3200) * np.exp(-t * 11)
    return (x * 0.10).astype(np.float32)


def score(duration, sections, cuts=(), bpm=120, seed=5):
    rng = np.random.default_rng(seed)
    n = int(duration * SR) + SR
    drums, bass, pad, lead, fx = (np.zeros(n, np.float32) for _ in range(5))
    beat = 60.0 / bpm
    bar = 4 * beat
    kick, clap, hat, ohat = _kick(), _clap(rng), _hat(rng), _hat(rng, True)

    def mood_at(t):
        for a, b, m in sections:
            if a <= t < b:
                return m
        return "end"

    # pad: one chord per bar, detuned saws, low-passed (darker in sad parts)
    nb = int(duration / bar) + 2
    for b in range(nb):
        t0 = b * bar
        mood = mood_at(t0 + 0.01)
        root, chord = PROG[b % 4]
        L = int(bar * SR)
        tt = np.arange(L) / SR
        env = np.clip(tt / 0.25, 0, 1) * np.clip((bar - tt) / 0.2, 0, 1)
        x = np.zeros(L)
        for m in chord:
            for det in (-0.08, 0.0, 0.09):
                x += _saw(_hz(m) * 2 ** (det / 12), L, rng.random())
        x = _lp(x, {"sad": 900, "tense": 650, "travel": 1300}.get(mood, 1800)) * env * (0.045 if mood in ("sad", "tense") else 0.035)
        _add(pad, x.astype(np.float32), t0 * SR)
        if mood in ("hype", "end"):
            # pumping saw bass on 8ths
            for e in range(8):
                Le = int(beat / 2 * SR)
                te = np.arange(Le) / SR
                bx = _lp(_saw(_hz(root - 24), Le) + 0.5 * np.sin(2 * np.pi * _hz(root - 24) * te), 420)
                bx *= np.clip(te / 0.02, 0, 1) * (0.55 + 0.45 * np.clip(te / (beat / 2), 0, 1)) * np.exp(-te * 3)
                _add(bass, (bx * 0.32).astype(np.float32), (t0 + e * beat / 2) * SR)
            # pluck arpeggio on 8ths
            arp = chord + [chord[0] + 12, chord[1] + 12, chord[2], chord[1], chord[0] + 12]
            for e in range(8):
                _add(lead, _pluck(arp[e % len(arp)] + 12), (t0 + e * beat / 2) * SR)
        elif mood == "travel":           # soft bed under a talking voice: pad + gentle quarter-note pluck
            arp = [chord[0], chord[1], chord[2], chord[1] + 12 - 12]
            for e in range(4):
                _add(lead, _pluck(arp[e % 4] + 12) * 0.45, (t0 + e * beat) * SR)
            _add(bass, _piano(root - 12, 3.0) * 0.45, t0 * SR)
        elif mood == "sad":
            for e, m in enumerate([chord[0], chord[1] + 12, chord[2] + 12, chord[1] + 12]):
                _add(lead, _piano(m + 12), (t0 + e * beat) * SR)
            _add(bass, _piano(root - 12, 3.5) * 0.8, t0 * SR)

    # drums by beat
    for k in range(int(duration / beat) + 1):
        t = k * beat
        mood = mood_at(t)
        if mood in ("hype", "end"):
            _add(drums, kick, t * SR)
            if k % 2 == 1:
                _add(drums, clap, t * SR)
            _add(drums, hat, (t + beat / 2) * SR)
            if k % 4 == 3:
                _add(drums, ohat, (t + beat / 2) * SR)
        elif mood == "travel":
            if k % 4 == 0:
                _add(drums, kick * 0.35, t * SR)
            _add(drums, hat * 0.18, (t + beat / 2) * SR)
        elif mood == "hook":
            if k % 2 == 0:
                _add(drums, kick * 0.8, t * SR)
        elif mood == "tense":            # heartbeat: lub-dub every 2 beats + ticking hat
            if k % 2 == 0:
                _add(drums, kick * 0.9, t * SR)
                _add(drums, kick * 0.6, (t + 0.22) * SR)
            _add(drums, hat * 0.7, t * SR)

    for c in cuts:
        m = mood_at(c + 0.05)
        _add(fx, _impact(rng) * (0.5 if m in ("sad", "tense") else 1.0), c * SR)
        if m != "sad" and c > 1.5:
            r = _riser(rng)
            _add(fx, r, (c - len(r) / SR) * SR)

    out = drums * 0.9 + bass + pad + lead + fx * 0.8
    out = np.tanh(out * 1.2) / 1.2
    t = np.arange(n) / SR
    out *= np.clip(t / 0.05, 0, 1) * np.clip((duration - t) / 1.2, 0, 1)
    return out[: int(duration * SR)].astype(np.float32)
