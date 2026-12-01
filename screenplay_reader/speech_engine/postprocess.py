"""Engine-independent audio post-processing.

* Loudness normalisation to a common speech level, so switching engines or
  voices does not jump in volume (SAPI is ~6 dB louder than Kokoro raw).
* Emotional gain (e.g. +2.6 dB shouting, -7 dB whispering) applied on top.
* A soft limiter instead of peak scaling: peak scaling would silently undo a
  positive gain; the limiter keeps the loudness and only rounds the peaks.
"""
from __future__ import annotations

import numpy as np

TARGET_RMS_DBFS = -24.0
LIMIT = 0.92


def _active_rms(x: np.ndarray) -> float:
    """RMS of the louder frames (ignores pauses so short sentences are not boosted)."""
    if len(x) == 0:
        return 0.0
    frame = 480
    n = len(x) // frame
    if n < 2:
        return float(np.sqrt(np.mean(x ** 2)))
    frames = x[: n * frame].reshape(n, frame)
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    active = rms[rms > 0.2 * np.max(rms)]
    return float(np.sqrt(np.mean(active ** 2))) if len(active) else float(np.sqrt(np.mean(x ** 2)))


def soft_limit(x: np.ndarray, limit: float = LIMIT) -> np.ndarray:
    over = np.abs(x) > limit
    if not np.any(over):
        return x
    y = x.copy()
    head = 1.0 - limit
    y[over] = np.sign(x[over]) * (limit + head * np.tanh((np.abs(x[over]) - limit) / head))
    return y


def emphasize_words(samples: np.ndarray, sr: int, timings, emphasis: set[int],
                    gain_db: float, pause_ms: int) -> np.ndarray:
    """Make emphasised words stand out using their measured timing: a short
    pause before the word (like a reader leaning into it) and extra loudness
    on the word itself. ``timings`` (WordTiming list) is shifted in place so
    word highlighting stays exact."""
    x = samples.astype(np.float32, copy=True)
    g = 10 ** (gain_db / 20.0)
    fade = max(1, int(0.012 * sr))
    order = sorted((t for t in timings if t.word_index in emphasis and t.source == "engine"),
                   key=lambda t: t.start_ms, reverse=True)
    first_start = min((t.start_ms for t in timings), default=0)
    for t in order:  # back to front so earlier offsets stay valid
        a, b = int(t.start_ms * sr / 1000), int(t.end_ms * sr / 1000)
        a, b = max(0, min(a, len(x))), max(0, min(b, len(x)))
        if b - a > 2 * fade and g != 1.0:
            env = np.ones(b - a, np.float32) * g
            env[:fade] = np.linspace(1.0, g, fade)
            env[-fade:] = np.linspace(g, 1.0, fade)
            x[a:b] *= env
        if pause_ms > 0 and t.start_ms > first_start:
            gap = int(pause_ms * sr / 1000)
            x = np.concatenate([x[:a], np.zeros(gap, np.float32), x[a:]])
            for u in timings:
                if u.start_ms >= t.start_ms:
                    u.start_ms += pause_ms
                    u.end_ms += pause_ms
    return soft_limit(x)


def finalise(samples: np.ndarray, gain: float = 1.0, normalise: bool = True) -> np.ndarray:
    x = samples.astype(np.float32, copy=True)
    if len(x) == 0:
        return x
    if normalise:
        rms = _active_rms(x)
        if rms > 1e-5:
            x *= (10 ** (TARGET_RMS_DBFS / 20.0)) / rms
    if gain != 1.0:
        x *= gain
    return soft_limit(x).astype(np.float32)
