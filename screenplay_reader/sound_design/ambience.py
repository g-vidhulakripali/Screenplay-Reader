"""Scene atmosphere: an ambience bed (rain, sea, wind ...) plus a quiet
musical score bed (tension, sad, warm ...), both synthesised as seamless
stereo loops and chosen per scene from the screenplay itself.

* Ambience comes from place/weather words in the scene heading and action
  lines ("Rain hammers the windows" -> rain; "EXT. BEACH" -> sea).
* Score mood comes from the emotions of the scene's sentences (explicit
  directions first, then inference): suspense/fear -> tension, sad -> sad,
  happy/calm -> warm, excited/shouting -> action, otherwise a neutral pad.

The score is an ambient drone/pad, not composed music; it adds tone and
mood under the voices without competing with them.
"""
from __future__ import annotations

import re
import zlib
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from ..emotion_engine import Emotion
from .synth import SR, env, normalize, place, seamless, secs, spectral, tone, white

LOOP_S = 16.0

AMBIENCE_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("storm", ("storm", "stormy", "thunder", "lightning", "gale", "hurricane", "tempest")),
    ("rain", ("rain", "raining", "rains", "downpour", "drizzle", "rainy", "rain-streaked")),
    ("sea", ("sea", "ocean", "waves", "wave", "beach", "shore", "harbor", "harbour", "dock",
             "pier", "surf", "tide", "coast", "lighthouse", "deck", "ship")),
    ("wind", ("wind", "windy", "blizzard", "snowstorm", "gust", "gusts", "cliff", "rooftop",
              "mountain", "desert", "gallery")),
    ("city", ("street", "city", "traffic", "avenue", "downtown", "highway", "intersection",
              "sidewalk", "subway", "station", "market")),
    ("night", ("forest", "woods", "field", "garden", "countryside", "swamp", "campsite",
               "backyard", "meadow")),
]
AMBIENCE_LABELS = {"storm": "storm", "rain": "rain", "sea": "sea and waves", "wind": "wind",
                   "city": "city", "night": "night outdoors", "room": "quiet room"}
MUSIC_LABELS = {"tension": "tension drone", "sad": "melancholy pad", "warm": "warm pad",
                "action": "pulsing action bed", "neutral": "soft neutral pad"}

_MOOD_OF = {
    Emotion.SUSPENSEFUL: "tension", Emotion.FEARFUL: "tension", Emotion.ANGRY: "tension",
    Emotion.SAD: "sad", Emotion.HAPPY: "warm", Emotion.CALM: "warm",
    Emotion.EXCITED: "action", Emotion.SHOUTING: "action",
}


@dataclass(frozen=True)
class ScenePlan:
    ambience: str
    music: str

    @property
    def label(self) -> str:
        return f"{AMBIENCE_LABELS.get(self.ambience, self.ambience)} · " \
               f"{MUSIC_LABELS.get(self.music, self.music)}"


def plan_scene(heading: str, narration: list[str], emotions: list[Emotion]) -> ScenePlan:
    text = " ".join([heading] + narration).lower()
    words = Counter(re.findall(r"[a-z][a-z\-]+", text))
    weight = {"storm": 2.0, "rain": 2.0}  # audible weather beats scenery words
    scores = {name: weight.get(name, 1.0) * sum(words[k] for k in keys)
              for name, keys in AMBIENCE_KEYWORDS}
    ambience = max(scores, key=lambda n: (scores[n], -[a for a, _ in AMBIENCE_KEYWORDS].index(n)))
    if scores[ambience] == 0:
        ambience = "room" if re.match(r"\s*(\d+\s+)?int", heading.lower()) else "wind"
    elif ambience == "night" and "night" not in heading.lower():
        ambience = "wind"
    moods = Counter(_MOOD_OF[e] for e in emotions if e in _MOOD_OF)
    music = moods.most_common(1)[0][0] if moods else "neutral"
    return ScenePlan(ambience, music)


# ------------------------------------------------------------------ synthesis
def _stereo(left: np.ndarray, right: np.ndarray) -> np.ndarray:
    return np.stack([left, right], axis=1).astype(np.float32)


def _pink(n: int, seed: int, lo=None, hi=None, tilt=-1.0) -> np.ndarray:
    return normalize(spectral(white(n, seed), lo=lo, hi=hi, tilt=tilt), 0.5)


def _slow_lfo(n: int, seed: int, rate_hz: float) -> np.ndarray:
    """Smooth random modulation in [0, 1] (circular, loops cleanly)."""
    x = spectral(white(n, seed), hi=rate_hz, order=2)
    x = (x - x.min()) / max(1e-9, x.max() - x.min())
    return x.astype(np.float32)


def _amb_rain(n, seed):
    out = []
    for ch in range(2):
        hiss = _pink(n, seed + ch, lo=400, hi=9000, tilt=-0.5) * 0.6
        drops = np.zeros(n, np.float32)
        r = np.random.default_rng(seed + 10 + ch)
        for at in r.integers(0, n - secs(0.02), int(n / SR * 60)):
            m = secs(r.uniform(0.004, 0.015))
            place(drops, spectral(white(m, int(at)), lo=1500, hi=8000) * env(m, 0.0005, 0.003),
                  int(at), r.uniform(0.1, 0.5))
        out.append(hiss + drops)
    return _stereo(*out)


def _amb_storm(n, seed):
    rain = _amb_rain(n, seed)
    rumble = spectral(white(n, seed + 20), hi=90, tilt=-2)
    rumble = normalize(rumble * _slow_lfo(n, seed + 21, 0.15) ** 2, 0.7)
    return rain * 0.9 + rumble[:, None]


def _amb_sea(n, seed):
    out = []
    for ch in range(2):
        surf = _pink(n, seed + ch, lo=150, hi=3500, tilt=-1.2)
        swell = 0.25 + 0.75 * (0.5 + 0.5 * np.sin(2 * np.pi * np.arange(n) / n * 2 + ch * 0.7)) ** 3
        out.append(surf * swell.astype(np.float32))
    return _stereo(*out)


def _amb_wind(n, seed):
    out = []
    for ch in range(2):
        base = spectral(white(n, seed + ch), lo=120, hi=900, tilt=-1)
        whistle = spectral(white(n, seed + 5 + ch), lo=700, hi=1400, order=6) * 0.4
        mod = 0.35 + 0.65 * _slow_lfo(n, seed + 7, 0.25)
        out.append(normalize((base + whistle) * mod, 0.6))
    return _stereo(*out)


def _amb_city(n, seed):
    out = []
    for ch in range(2):
        rumble = _pink(n, seed + ch, hi=400, tilt=-1.5) * 0.8
        hum = _pink(n, seed + 3 + ch, lo=800, hi=4000) * 0.15 * _slow_lfo(n, seed + 4, 0.3)
        out.append(rumble + hum)
    return _stereo(*out)


def _amb_night(n, seed):
    base = _amb_wind(n, seed) * 0.35
    r = np.random.default_rng(seed + 30)
    crickets = np.zeros((n, 2), np.float32)
    for at in r.integers(0, n - secs(0.4), int(n / SR * 1.5)):
        m = secs(0.25)
        chirp = tone(r.uniform(4200, 4800), m) * (tone(30, m, "square") * 0.5 + 0.5) * env(m, 0.01, 0.1)
        side = r.integers(0, 2)
        place(crickets[:, side], chirp, int(at), r.uniform(0.05, 0.15))
    return base + crickets


def _amb_room(n, seed):
    return _stereo(_pink(n, seed, lo=40, hi=600, tilt=-1.5) * 0.35,
                   _pink(n, seed + 1, lo=40, hi=600, tilt=-1.5) * 0.35)


_AMBIENCE = {"rain": _amb_rain, "storm": _amb_storm, "sea": _amb_sea, "wind": _amb_wind,
             "city": _amb_city, "night": _amb_night, "room": _amb_room}

# chords as frequencies (Hz)
_CHORDS = {
    "tension": (55.0, 82.41, 58.27, 116.54),  # A1, E2, Bb1 (minor 2nd), Bb2
    "sad": (110.0, 130.81, 164.81, 220.0),  # A minor
    "warm": (130.81, 164.81, 196.0, 293.66),  # C major add9
    "action": (73.42, 110.0, 87.31, 146.83),  # D minor power
    "neutral": (98.0, 146.83, 196.0),  # open fifth G
}


def _pad(n: int, freqs, seed: int, bright: float = 0.3) -> np.ndarray:
    chans = []
    for ch, detune in enumerate((0.998, 1.002)):
        x = np.zeros(n, np.float32)
        for k, f in enumerate(freqs):
            amp = 1.0 / (1 + 0.4 * k)
            x += amp * (tone(f * detune, n, "triangle") * (1 - bright) + tone(f * detune * 2, n) * bright)
        trem = 0.75 + 0.25 * _slow_lfo(n, seed + ch, 0.2)
        chans.append(normalize(spectral(x, hi=1800) * trem, 0.5))
    return _stereo(*chans)


def _music(kind: str, n: int, seed: int) -> np.ndarray:
    pad = _pad(n, _CHORDS[kind], seed, bright=0.15 if kind in ("tension", "sad") else 0.3)
    if kind == "tension":
        swell = 0.6 + 0.4 * np.sin(2 * np.pi * np.arange(n) / n * 2) ** 2
        pad = pad * swell[:, None].astype(np.float32)
        beat = np.zeros(n, np.float32)
        for at in np.arange(0, n / SR, 1.25):  # slow heartbeat pulse
            m = secs(0.35)
            place(beat, tone(np.geomspace(70, 45, m), m) * env(m, 0.003, 0.08), secs(at) if at else 0, 0.6)
        pad = pad + beat[:, None] * 0.6
    elif kind == "action":
        pulse = np.zeros(n, np.float32)
        step = 60 / 132 / 2  # eighth notes at 132 bpm
        for k, at in enumerate(np.arange(0, n / SR, step)):
            m = secs(step * 0.9)
            note = 73.42 if k % 8 not in (6, 7) else 87.31
            place(pulse, tone(note, m, "saw") * env(m, 0.003, 0.09), secs(at) if at else 0,
                  0.9 if k % 4 == 0 else 0.55)
        pad = pad * 0.6 + spectral(pulse, hi=700)[:, None] * 0.7
    return pad


@lru_cache(maxsize=16)
def make_bed(kind: str, name: str) -> np.ndarray:
    """Seamless stereo loop (float32, shape (n, 2)) at ``SR`` Hz."""
    n = secs(LOOP_S + 1.0)
    seed = zlib.crc32(f"{kind}:{name}".encode()) % 10000
    if kind == "ambience":
        x = _AMBIENCE.get(name, _amb_room)(n, seed)
    else:
        x = _music(name if name in _CHORDS else "neutral", n, seed)
    return normalize(seamless(x, 1.0), 0.8)
