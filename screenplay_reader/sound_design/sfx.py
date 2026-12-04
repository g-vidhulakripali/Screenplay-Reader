"""Sound-effect library.

Every effect is *synthesised* from noise, oscillators and envelopes, so the
app ships no recorded audio and needs no download or licence. Synthesis gives
convincing low/percussive sounds (booms, thunder, knocks, thuds, gunshots,
footsteps, heartbeats) and recognisable but simpler tonal ones (phone ring,
siren, horn, beeps). For more realism, drop your own WAV files named after an
effect (e.g. ``boom.wav``) into a sounds folder (see ``user_sound_dirs``);
they replace the synthetic versions automatically.
"""
from __future__ import annotations

import logging
import os
import wave
from pathlib import Path
from typing import Callable

import numpy as np

from .synth import SR, env, fade, normalize, place, secs, spectral, tone, white

log = logging.getLogger(__name__)


# ----------------------------------------------------------------- generators
def _boom(seed=1) -> np.ndarray:
    n = secs(2.6)
    body = tone(np.geomspace(85, 28, n), n) * env(n, 0.004, 0.7)
    rumble = spectral(white(n, seed), hi=180, tilt=-2) * env(n, 0.01, 1.1)
    crack = spectral(white(n, seed + 1), lo=300, hi=5000) * env(n, 0.001, 0.05)
    return fade(normalize(0.9 * body + 1.4 * normalize(rumble) + 0.5 * normalize(crack)), 0.001, 0.3)


def _bang(seed=2) -> np.ndarray:
    n = secs(0.7)
    crack = spectral(white(n, seed), lo=600, hi=9000) * env(n, 0.0005, 0.035)
    body = spectral(white(n, seed + 1), hi=400, tilt=-1) * env(n, 0.001, 0.12)
    tail = spectral(white(n, seed + 2), lo=200, hi=2500) * env(n, 0.01, 0.25) * 0.15
    return fade(normalize(normalize(crack) + 0.8 * normalize(body) + normalize(tail) * 0.3), 0.0005, 0.1)


def _shots() -> np.ndarray:
    out = np.zeros(secs(1.3), np.float32)
    for k, at in enumerate((0.0, 0.32, 0.55)):
        place(out, _bang(10 + k), secs(at) if at else 0, 0.95 - 0.1 * k)
    return normalize(out)


def _crash(seed=3) -> np.ndarray:
    n = secs(1.6)
    out = spectral(white(n, seed), lo=400, hi=8000) * env(n, 0.001, 0.25)
    r = np.random.default_rng(seed)
    for _ in range(40):  # glass tinkles
        f = r.uniform(2500, 7000)
        m = secs(r.uniform(0.04, 0.18))
        place(out, tone(f, m) * env(m, 0.001, 0.05) * r.uniform(0.2, 0.6), secs(r.uniform(0.0, 0.9)))
    thud = spectral(white(n, seed + 1), hi=300, tilt=-1) * env(n, 0.002, 0.15)
    return fade(normalize(normalize(out) + 0.6 * normalize(thud)), 0.0005, 0.2)


def _thud(seed=4, size=1.0) -> np.ndarray:
    n = secs(0.5 * size)
    body = tone(np.geomspace(110 * size ** -0.3, 55, n), n) * env(n, 0.002, 0.09 * size)
    knock = spectral(white(n, seed), lo=80, hi=900) * env(n, 0.001, 0.03)
    return fade(normalize(body + 0.7 * normalize(knock)), 0.0005, 0.05)


def _knock() -> np.ndarray:
    out = np.zeros(secs(0.9), np.float32)
    for k, at in enumerate((0.0, 0.2, 0.4)):
        hit = spectral(white(secs(0.18), 20 + k), lo=150, hi=1800) * env(secs(0.18), 0.001, 0.025)
        hit = normalize(hit) + 0.6 * tone(180, secs(0.18)) * env(secs(0.18), 0.001, 0.03)
        place(out, hit, secs(at) if at else 0, 0.9)
    return normalize(out)


def _slam() -> np.ndarray:
    out = _thud(5, 1.6)
    n = len(out)
    rattle = spectral(white(n, 6), lo=300, hi=3000) * env(n, 0.002, 0.12) * 0.4
    return normalize(out + rattle)


def _creak(seed=7) -> np.ndarray:
    n = secs(1.4)
    r = np.random.default_rng(seed)
    f = 180 + 90 * np.sin(np.linspace(0, 2.2, n)) + 25 * spectral(r.standard_normal(n), hi=6)
    s = tone(f, n, "saw")
    s = spectral(s, lo=250, hi=2500)
    grain = (np.abs(spectral(r.standard_normal(n), hi=40)) * 4).clip(0, 1)
    return fade(normalize(s * (0.3 + grain)), 0.05, 0.25)


def _ring() -> np.ndarray:
    out = np.zeros(secs(3.0), np.float32)
    m = secs(1.0)
    burst = (tone(440, m) + tone(480, m)) * (0.5 + 0.5 * tone(20, m, "square")) * env(m, 0.01, 5)
    burst = fade(burst, 0.01, 0.05)
    place(out, burst, 0, 0.6)
    place(out, burst, secs(1.6), 0.6)
    return normalize(out, 0.7)


def _beep() -> np.ndarray:
    out = np.zeros(secs(0.6), np.float32)
    b = fade(tone(1000, secs(0.14)), 0.005, 0.01)
    place(out, b, 0)
    place(out, b, secs(0.3))
    return normalize(out, 0.6)


def _thunder(seed=8) -> np.ndarray:
    n = secs(4.0)
    r = np.random.default_rng(seed)
    rumble = spectral(white(n, seed), hi=120, tilt=-2)
    swell = env(n, 0.15, 1.3)
    flutter = 0.6 + 0.4 * np.abs(spectral(r.standard_normal(n), hi=4)) * 3
    crack = spectral(white(n, seed + 1), lo=200, hi=4000) * env(n, 0.003, 0.18)
    return fade(normalize(normalize(rumble * swell * flutter.clip(0, 1.6)) + 0.45 * normalize(crack)),
                0.002, 0.8)


def _splash(seed=9) -> np.ndarray:
    n = secs(1.0)
    s = spectral(white(n, seed), lo=700, hi=6000) * env(n, 0.005, 0.22)
    body = spectral(white(n, seed + 1), hi=500) * env(n, 0.003, 0.08)
    return fade(normalize(normalize(s) + 0.5 * normalize(body)), 0.002, 0.2)


def _footsteps() -> np.ndarray:
    out = np.zeros(secs(2.2), np.float32)
    for k in range(4):
        step = spectral(white(secs(0.15), 30 + k), lo=100, hi=1500) * env(secs(0.15), 0.002, 0.03)
        place(out, normalize(step) + 0.5 * _thud(40 + k, 0.4)[: secs(0.15)], secs(0.5 * k), 0.7 - 0.05 * k)
    return normalize(out, 0.8)


def _horn() -> np.ndarray:
    n = secs(2.2)
    s = tone(98, n, "saw") + 0.6 * tone(147, n, "saw") + 0.3 * tone(196, n, "saw")
    s = spectral(s, hi=900) * env(n, 0.15, 2.5, hold=1.4)
    return fade(normalize(s, 0.75), 0.1, 0.5)


def _siren() -> np.ndarray:
    n = secs(3.5)
    f = 900 + 350 * np.sin(2 * np.pi * 0.45 * np.arange(n) / SR)
    return fade(normalize(tone(f, n) + 0.3 * tone(2 * f, n), 0.55), 0.3, 0.8)


def _whoosh(seed=11) -> np.ndarray:
    n = secs(0.9)
    x = white(n, seed)
    a = spectral(x, lo=300, hi=1200)
    b = spectral(x, lo=1500, hi=5000)
    m = np.linspace(0, 1, n, dtype=np.float32)
    return fade(normalize((a * (1 - m) + b * m) * np.sin(np.pi * m)), 0.01, 0.1)


def _heartbeat() -> np.ndarray:
    out = np.zeros(secs(1.8), np.float32)
    for at in (0.0, 0.9):
        place(out, _thud(50, 0.8), secs(at) if at else 0, 0.9)
        place(out, _thud(51, 0.6), secs(at + 0.22), 0.6)
    return normalize(out, 0.8)


def _tick() -> np.ndarray:
    out = np.zeros(secs(2.1), np.float32)
    for k in range(4):
        c = spectral(white(secs(0.02), 60 + k), lo=2000, hi=8000) * env(secs(0.02), 0.0005, 0.004)
        place(out, normalize(c), secs(0.5 * k), 0.5 if k % 2 else 0.7)
    return out


def _buzz() -> np.ndarray:
    n = secs(0.9)
    return fade(normalize(spectral(tone(120, n, "square"), hi=2000), 0.5), 0.02, 0.1)


def _click() -> np.ndarray:
    n = secs(0.08)
    return normalize(spectral(white(n, 70), lo=1500, hi=7000) * env(n, 0.0005, 0.006), 0.6)


def _crack() -> np.ndarray:
    n = secs(0.5)
    return fade(normalize(spectral(white(n, 80), lo=800, hi=9000) * env(n, 0.0005, 0.02)
                          + 0.4 * spectral(white(n, 81), hi=600) * env(n, 0.001, 0.08)), 0.0005, 0.1)


def _bell(f0: float, decay: float = 1.4, seed: int = 90) -> np.ndarray:
    """Struck bell: inharmonic partials (bell ratios) with individual decays."""
    n = secs(decay * 1.6)
    out = np.zeros(n, np.float32)
    for k, (ratio, amp) in enumerate(((1.0, 1.0), (2.76, 0.55), (5.40, 0.3), (8.93, 0.15),
                                      (0.5, 0.25))):
        out += amp * tone(f0 * ratio, n) * env(n, 0.002, decay / (1 + 0.6 * k))
    strike = spectral(white(n, seed), lo=2000, hi=9000) * env(n, 0.0005, 0.01) * 0.3
    return fade(normalize(out + strike, 0.75), 0.001, 0.2)


def _ding() -> np.ndarray:
    return _bell(1318.5, 1.2)  # E6


def _dong() -> np.ndarray:
    return _bell(659.3, 1.8)  # E5


def _doorbell() -> np.ndarray:
    out = np.zeros(secs(2.4), np.float32)
    place(out, _bell(830.6, 1.0), 0)  # G#5
    place(out, _bell(659.3, 1.4), secs(0.55))  # E5
    return normalize(out, 0.75)


def _clang(seed=95) -> np.ndarray:
    n = secs(1.3)
    out = np.zeros(n, np.float32)
    for ratio, amp in ((1.0, 1.0), (1.59, 0.8), (2.14, 0.6), (2.30, 0.5), (2.65, 0.4), (3.91, 0.3)):
        out += amp * tone(410 * ratio, n) * env(n, 0.001, 0.35)
    hit = spectral(white(n, seed), lo=800, hi=8000) * env(n, 0.0005, 0.02)
    return fade(normalize(out + 0.8 * normalize(hit), 0.85), 0.0005, 0.25)


def _roar(seed=96) -> np.ndarray:
    n = secs(1.8)
    growl = tone(70 + 15 * np.sin(np.linspace(0, 9, n)), n, "saw")
    growl = spectral(growl, hi=700) * (0.6 + 0.4 * np.abs(spectral(white(n, seed), hi=30)) * 5).clip(0, 1.3)
    breath = spectral(white(n, seed + 1), lo=200, hi=2500) * 0.4
    shape = env(n, 0.15, 0.9, hold=0.4)
    return fade(normalize((normalize(growl) + breath) * shape, 0.85), 0.05, 0.4)


def _hum() -> np.ndarray:
    n = secs(1.6)
    x = tone(120, n) + 0.5 * tone(240, n) + 0.25 * tone(360, n)
    return fade(normalize(x * (0.85 + 0.15 * tone(3, n)), 0.45), 0.2, 0.4)


def _vroom() -> np.ndarray:
    n = secs(1.8)
    f = np.concatenate([np.linspace(45, 120, n // 2), np.linspace(120, 90, n - n // 2)])
    x = spectral(tone(f, n, "saw") + 0.5 * tone(f * 2, n, "square"), hi=1500)
    return fade(normalize(x * env(n, 0.1, 1.2, hold=0.6), 0.8), 0.05, 0.4)


def _zap() -> np.ndarray:
    n = secs(0.45)
    x = tone(np.geomspace(3200, 180, n), n, "square") * env(n, 0.002, 0.15)
    return fade(normalize(spectral(x, hi=6000) + 0.3 * spectral(white(n, 97), lo=2000) * env(n, 0.001, 0.05), 0.6), 0.001, 0.05)


GENERATORS: dict[str, Callable[[], np.ndarray]] = {
    "boom": _boom, "bang": _bang, "shots": _shots, "crash": _crash, "thud": _thud,
    "knock": _knock, "slam": _slam, "creak": _creak, "ring": _ring, "beep": _beep,
    "thunder": _thunder, "splash": _splash, "footsteps": _footsteps, "horn": _horn,
    "siren": _siren, "whoosh": _whoosh, "heartbeat": _heartbeat, "tick": _tick,
    "buzz": _buzz, "click": _click, "crack": _crack, "ding": _ding, "dong": _dong,
    "doorbell": _doorbell, "clang": _clang, "roar": _roar, "hum": _hum, "vroom": _vroom, "zap": _zap,
}

DESCRIPTIONS = {
    "boom": "explosion / deep boom", "bang": "single gunshot or bang", "shots": "burst of gunfire",
    "crash": "crash with breaking glass", "thud": "heavy thud", "knock": "three knocks",
    "slam": "door slam", "creak": "creaking wood or door", "ring": "telephone ring",
    "beep": "electronic beeps", "thunder": "thunderclap and rumble", "splash": "water splash",
    "footsteps": "footsteps", "horn": "ship or car horn", "siren": "siren",
    "whoosh": "whoosh", "heartbeat": "heartbeat", "tick": "clock ticking", "buzz": "buzzer",
    "click": "click", "crack": "sharp crack / snap", "ding": "small bell (ding)",
    "dong": "deep bell (dong)", "doorbell": "doorbell (ding-dong)", "clang": "metal clang / clash",
    "roar": "roar / growl", "hum": "electric hum", "vroom": "engine revving", "zap": "electric zap",
}


def user_sound_dirs() -> list[Path]:
    """Folders searched for user-supplied WAVs that override synthetic sounds."""
    from ..app.paths import assets_dir, data_dir
    dirs = [data_dir() / "sounds", assets_dir() / "sounds"]
    env_dir = os.environ.get("SCREENPLAY_READER_SOUNDS")
    if env_dir:
        dirs.insert(0, Path(env_dir))
    return dirs


def _load_wav(path: Path) -> np.ndarray | None:
    try:
        with wave.open(str(path), "rb") as wf:
            sr, ch, width = wf.getframerate(), wf.getnchannels(), wf.getsampwidth()
            raw = wf.readframes(wf.getnframes())
        if width != 2:
            log.warning("ignoring %s: only 16-bit WAV is supported", path)
            return None
        x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        if ch > 1:
            x = x.reshape(-1, ch).mean(axis=1)
        if sr != SR:
            n = max(1, int(round(len(x) * SR / sr)))
            x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)
        return normalize(x)
    except Exception as exc:
        log.warning("could not load sound %s: %s", path, exc)
        return None


class SfxLibrary:
    """Returns effects at ``SR`` Hz; user WAVs win over synthetic sounds."""

    def __init__(self, dirs: list[Path] | None = None):
        self.dirs = dirs if dirs is not None else user_sound_dirs()
        self._cache: dict[str, np.ndarray] = {}
        self.sources: dict[str, str] = {}

    def get(self, name: str) -> np.ndarray | None:
        if name in self._cache:
            return self._cache[name]
        x = None
        for d in self.dirs:
            p = d / f"{name}.wav"
            if p.is_file():
                x = _load_wav(p)
                if x is not None:
                    self.sources[name] = str(p)
                    break
        if x is None and name in GENERATORS:
            x = GENERATORS[name]()
            self.sources[name] = "synthesised"
        if x is not None:
            self._cache[name] = x
        return x

    def clear(self) -> None:
        self._cache.clear()
        self.sources.clear()
