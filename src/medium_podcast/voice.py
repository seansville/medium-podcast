"""Guess whether the narration is mostly a male or a female voice, offline.

Per 40 ms frame we estimate pitch (F0) by autocorrelation on loud, clearly
voiced frames, label each frame male (F0 < 165 Hz) or female, and return the
majority. With two hosts this picks whoever talks longer.
"""
from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)
SR = 16000
SPLIT_HZ = 165.0


@dataclass
class VoiceGuess:
    gender: str        # "male" | "female"
    male_share: float  # share of voiced frames judged male
    median_f0: float


def _load(path: Path, max_seconds: int = 900) -> np.ndarray:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-t", str(max_seconds), "-vn", "-ac", "1",
         "-ar", str(SR), "-f", "s16le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768


def frame_f0(x: np.ndarray) -> np.ndarray:
    """F0 per voiced frame (Hz); unvoiced/quiet frames are dropped."""
    win, hop = int(0.04 * SR), int(0.02 * SR)
    if len(x) < win:
        return np.array([])
    n = 1 + (len(x) - win) // hop
    idx = np.arange(win)[None, :] + hop * np.arange(n)[:, None]
    frames = x[idx] * np.hanning(win)
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    frames = frames[rms > np.percentile(rms, 40)]
    if len(frames) == 0:
        return np.array([])
    spec = np.fft.rfft(frames, 2 * win, axis=1)
    ac = np.fft.irfft(np.abs(spec) ** 2, axis=1)[:, :win]
    ac /= ac[:, :1] + 1e-9
    lo, hi = int(SR / 350), int(SR / 70)
    band = ac[:, lo:hi]
    best = band.max(axis=1)
    # Take the shortest lag that is nearly as strong as the best one, so a
    # sub-harmonic (2x the period) is not mistaken for the pitch.
    ok = band >= 0.9 * best[:, None]
    lag = lo + np.argmax(ok, axis=1)
    return (SR / lag)[best > 0.45]


def guess_gender(path: Path) -> VoiceGuess:
    f0 = frame_f0(_load(path))
    if len(f0) < 20:
        raise RuntimeError("旁白太短或聽不出音高")
    male_share = float(np.mean(f0 < SPLIT_HZ))
    g = VoiceGuess("male" if male_share >= 0.5 else "female", male_share, float(np.median(f0)))
    log.info("旁白判斷：%s（男聲比例 %.0f%%，中位音高 %.0f Hz）", g.gender, g.male_share * 100, g.median_f0)
    return g
