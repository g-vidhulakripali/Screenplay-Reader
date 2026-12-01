"""Small DSP toolkit for procedural sound (numpy only, no extra packages).

Filtering is done in the frequency domain on whole buffers. That is exact,
cheap for the few-second sounds used here, and *circular*, which makes
looped ambience beds seamless by construction.
"""
from __future__ import annotations

import numpy as np

SR = 24000


def rng(seed: int) -> np.random.Generator:
    return np.random.default_rng(seed)


def secs(s: float) -> int:
    return max(1, int(s * SR))


def white(n: int, seed: int = 0) -> np.ndarray:
    return rng(seed).standard_normal(n).astype(np.float32)


def spectral(x: np.ndarray, lo: float | None = None, hi: float | None = None,
             tilt: float = 0.0, order: int = 4) -> np.ndarray:
    """Band-limit ``x`` (smooth Butterworth-like magnitude) and apply a
    spectral tilt (``tilt=-1`` gives pink-ish noise, ``-2`` brown)."""
    n = len(x)
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(n, 1.0 / SR)
    f[0] = 1e-3
    mag = np.ones_like(f)
    if hi:
        mag *= 1.0 / np.sqrt(1.0 + (f / hi) ** (2 * order))
    if lo:
        mag *= 1.0 / np.sqrt(1.0 + (lo / f) ** (2 * order))
    if tilt:
        mag *= (np.maximum(f, 20.0) / 1000.0) ** (tilt / 2.0)
    y = np.fft.irfft(X * mag, n).astype(np.float32)
    return y


def tone(freq, n: int, shape: str = "sine", phase: float = 0.0) -> np.ndarray:
    """Oscillator; ``freq`` may be a scalar or a per-sample array (sweeps)."""
    f = np.broadcast_to(np.asarray(freq, dtype=np.float64), (n,))
    ph = phase + 2 * np.pi * np.cumsum(f) / SR
    if shape == "sine":
        y = np.sin(ph)
    elif shape == "saw":
        y = 2.0 * ((ph / (2 * np.pi)) % 1.0) - 1.0
    elif shape == "square":
        y = np.sign(np.sin(ph))
    else:  # triangle
        y = 2.0 * np.abs(2.0 * ((ph / (2 * np.pi)) % 1.0) - 1.0) - 1.0
    return y.astype(np.float32)


def env(n: int, attack: float = 0.005, decay: float = 0.5, hold: float = 0.0) -> np.ndarray:
    """Attack / hold / exponential decay envelope over ``n`` samples."""
    t = np.arange(n) / SR
    a = max(attack, 1e-4)
    e = np.where(t < a, t / a, np.exp(-np.maximum(0.0, t - a - hold) / max(decay, 1e-3)))
    return e.astype(np.float32)


def fade(x: np.ndarray, fin: float = 0.005, fout: float = 0.05) -> np.ndarray:
    y = x.copy()
    a, b = min(len(y), secs(fin)), min(len(y), secs(fout))
    if a > 1:
        y[:a] *= np.linspace(0, 1, a, dtype=np.float32)
    if b > 1:
        y[-b:] *= np.linspace(1, 0, b, dtype=np.float32)
    return y


def normalize(x: np.ndarray, peak: float = 0.9) -> np.ndarray:
    m = float(np.max(np.abs(x))) if len(x) else 0.0
    return (x * (peak / m)).astype(np.float32) if m > 1e-9 else x.astype(np.float32)


def place(dst: np.ndarray, src: np.ndarray, at: int, gain: float = 1.0) -> None:
    """Mix ``src`` into ``dst`` starting at sample ``at`` (clipped to dst)."""
    if at >= len(dst):
        return
    end = min(len(dst), at + len(src))
    dst[at:end] += src[: end - at] * gain


def seamless(x: np.ndarray, xfade_s: float = 1.0) -> np.ndarray:
    """Turn ``x`` into a loop: blend its tail into its head with an
    equal-power crossfade; the result is ``xfade`` shorter."""
    k = min(secs(xfade_s), len(x) // 3)
    if k < 2:
        return x
    t = np.linspace(0, np.pi / 2, k, dtype=np.float32)
    shape = (k,) + (1,) * (x.ndim - 1)
    head = x[:k] * np.sin(t).reshape(shape) + x[-k:] * np.cos(t).reshape(shape)
    return np.concatenate([head, x[k:-k]]).astype(np.float32)
