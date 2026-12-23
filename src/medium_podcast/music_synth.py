"""Royalty-free background beds synthesized from scratch with numpy.

Nothing here samples or imitates existing recordings, so the output is free to use
on YouTube. Styles:
  ambient — slow, warm chord pad (calm, reflective topics)
  lofi    — soft electric-piano chords with a gentle, laid-back beat
  tech    — light plucked arpeggio over a pad with a soft pulse (upbeat, product topics)
Each bed is 64 s with fades so it loops cleanly.
"""
from __future__ import annotations

import subprocess
import wave
from pathlib import Path

import numpy as np

SR = 44100
DUR = 64.0
STYLES = ("ambient", "lofi", "tech")
# Am7 – Fmaj7 – Cmaj7 – G6 (MIDI)
PROGRESSION = [[57, 60, 64, 67], [53, 57, 60, 64], [48, 55, 59, 64], [55, 59, 62, 64]]


def _hz(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def _t(n: int) -> np.ndarray:
    return np.arange(n) / SR


def _lowpass(x: np.ndarray, cutoff: float) -> np.ndarray:
    spec = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    spec *= 1 / np.sqrt(1 + (f / cutoff) ** 4)
    return np.fft.irfft(spec, len(x))


def _highpass(x: np.ndarray, cutoff: float) -> np.ndarray:
    return x - _lowpass(x, cutoff)


def _reverb(x: np.ndarray, seconds: float = 2.5, mix: float = 0.35, seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    ir = rng.standard_normal(n) * np.exp(-_t(n) * 6.9 / seconds)
    ir = _lowpass(ir, 4000)
    ir /= np.sqrt(np.sum(ir ** 2))
    size = 1 << int(np.ceil(np.log2(len(x) + n)))
    wet = np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(ir, size), size)[: len(x)]
    return (1 - mix) * x + mix * wet


def _pad(total: int, chord_len: float, attack: float = 1.5) -> np.ndarray:
    out = np.zeros(total)
    seg = int(chord_len * SR)
    tail = int(1.5 * SR)
    t = _t(seg + tail)
    env = np.minimum(t / attack, 1.0) * np.where(t > chord_len, np.exp(-(t - chord_len) * 3), 1.0)
    for i, start in enumerate(range(0, total, seg)):
        chord = PROGRESSION[i % len(PROGRESSION)]
        tone = np.zeros_like(t)
        for m in chord:
            for det in (-0.003, 0.003):
                f = _hz(m) * (1 + det)
                tone += np.sin(2 * np.pi * f * t) + 0.15 * np.sin(4 * np.pi * f * t)
        tone += 0.6 * np.sin(2 * np.pi * _hz(chord[0] - 12) * t)  # bass
        tone *= env
        end = min(total, start + len(t))
        out[start:end] += tone[: end - start]
    return _lowpass(out, 1600)


def _keys_hit(freqs: list[float], length: float, decay: float) -> np.ndarray:
    t = _t(int(length * SR))
    x = np.zeros_like(t)
    for f in freqs:
        x += (np.sin(2 * np.pi * f * t) + 0.35 * np.sin(4 * np.pi * f * t) * np.exp(-t * 6)
              + 0.1 * np.sin(6 * np.pi * f * t) * np.exp(-t * 10))
    return x * np.exp(-t / decay) * np.minimum(t / 0.005, 1)


def _kick(length: float = 0.35) -> np.ndarray:
    t = _t(int(length * SR))
    f = 50 + 70 * np.exp(-t * 30)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 12)


def _noise_hit(length: float, decay: float, lo: float, hi: float, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(length * SR)
    x = _highpass(_lowpass(rng.standard_normal(n), hi), lo)
    return x * np.exp(-_t(n) / decay)


def _place(out: np.ndarray, hit: np.ndarray, at: float, gain: float) -> None:
    s = int(at * SR)
    if s >= len(out):
        return
    e = min(len(out), s + len(hit))
    out[s:e] += gain * hit[: e - s]


def _norm(x: np.ndarray, peak: float = 0.8) -> np.ndarray:
    return x / (np.max(np.abs(x)) + 1e-9) * peak


def render(style: str) -> np.ndarray:
    total = int(DUR * SR)
    if style == "ambient":
        x = _norm(_pad(total, 8.0, attack=2.5))
        x = _reverb(x, 3.5, 0.5)
    elif style == "lofi":
        bpm, beat = 78, 60 / 78
        bar = 4 * beat
        x = np.zeros(total)
        snare = _noise_hit(0.25, 0.06, 800, 5000, 2)
        hat = _noise_hit(0.08, 0.015, 6000, 14000, 3)
        kick = _kick()
        for b in range(int(DUR / bar) + 1):
            chord = [_hz(m) for m in PROGRESSION[b % len(PROGRESSION)]]
            t0 = b * bar
            _place(x, _keys_hit(chord, 2.6, 0.9), t0, 0.22)
            _place(x, _keys_hit(chord[1:], 2.0, 0.7), t0 + 2.5 * beat, 0.14)
            _place(x, _keys_hit([chord[0] / 2], 3.0, 1.2), t0, 0.35)
            for k in (0, 2.5):
                _place(x, kick, t0 + k * beat, 0.55)
            for s in (1, 3):
                _place(x, snare, t0 + s * beat, 0.12)
            for h in range(8):
                swing = 0.08 * beat if h % 2 else 0
                _place(x, hat, t0 + h * beat / 2 + swing, 0.05)
        x = _lowpass(x, 3500)  # warm, slightly muffled
        x = _norm(_reverb(x, 1.6, 0.25))
    elif style == "tech":
        bpm, beat = 108, 60 / 108
        bar = 4 * beat
        x = _norm(_pad(total, 2 * bar, attack=0.8)) * 0.45
        kick = _kick(0.3)
        pattern = [0, 1, 2, 3, 2, 1, 3, 2]
        for b in range(int(DUR / bar) + 1):
            chord = PROGRESSION[(b // 2) % len(PROGRESSION)]
            t0 = b * bar
            for i in range(16):
                m = chord[pattern[i % 8]] + 12
                _place(x, _keys_hit([_hz(m)], 0.4, 0.12), t0 + i * beat / 4, 0.18)
            for k in range(4):
                _place(x, kick, t0 + k * beat, 0.3)
        x = _norm(_reverb(_lowpass(x, 6000), 1.8, 0.3))
    else:
        raise ValueError(f"未知的音樂風格：{style}，可用：{', '.join(STYLES)}")
    fade = int(3 * SR)
    ramp = np.linspace(0, 1, fade)
    x[:fade] *= ramp
    x[-fade:] *= ramp[::-1]
    return _norm(x, 0.7)


def write(style: str, out: Path) -> Path:
    """Render a style to an .m4a (via a temporary .wav)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    data = render(style)
    stereo = np.stack([data, np.roll(data, 300)], axis=1)  # slight width
    pcm = (np.clip(stereo, -1, 1) * 32767).astype("<i2")
    tmp = out.with_suffix(".wav")
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(tmp),
                    "-c:a", "aac", "-b:a", "160k", str(out)], check=True)
    tmp.unlink()
    return out
