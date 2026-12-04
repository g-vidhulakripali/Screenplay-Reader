"""Engine-neutral speech synthesis interface.

Any local TTS engine can be plugged in by implementing :class:`SpeechEngine`
and registering it in :mod:`speech_engine.registry`. Engines return raw audio
plus whatever timing information they genuinely have:

* ``char_timings`` – (char_start, char_end, t_start, t_end) relative to the
  request text (best; e.g. SAPI word-boundary events), or
* ``token_timings`` – (token_text, t_start, t_end) in order (e.g. Kokoro's
  duration-predictor timestamps), aligned to words by :mod:`synchronisation`.

An engine without timing returns neither and the app falls back to
sentence-level highlighting (and says so in the UI). Timings are never
invented by an engine.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

import numpy as np


AGE_ORDER = {"child": -1, "younger": 0, "adult": 1, "mature": 2, "older": 3, "": 1}


def assign_ages(voices: list["VoiceInfo"], overrides: dict[str, str] | None = None) -> list["VoiceInfo"]:
    """Estimate a perceived-age band per voice from measured pitch, per
    presentation group: the higher third sounds younger, the lower third
    mature. ``overrides`` fixes voices whose pitch misleads (e.g. an elderly
    but high, jolly voice). Returns voices sorted younger -> older in each group."""
    from dataclasses import replace
    overrides = overrides or {}
    out = []
    for gender in ("female", "male", "neutral"):
        group = sorted((v for v in voices if v.gender == gender), key=lambda v: -v.pitch_hz)
        n = len(group)
        for rank, v in enumerate(group):
            band = "adult" if n < 3 else ("younger" if rank < n / 3 else
                                          "adult" if rank < 2 * n / 3 else "mature")
            out.append(replace(v, age=overrides.get(v.id, band)))
    out.sort(key=lambda v: (("female", "male", "neutral").index(v.gender) if v.gender in
                            ("female", "male", "neutral") else 3, AGE_ORDER.get(v.age, 1), -v.pitch_hz))
    return out


class EngineError(Exception):
    """Synthesis or model-loading failure with a user-presentable message."""


class EngineUnavailable(EngineError):
    """The engine cannot run on this machine (missing models, OS, packages)."""


@dataclass(frozen=True)
class VoiceInfo:
    id: str
    name: str
    gender: str  # 'female' | 'male' | 'neutral'
    language: str = "en-US"
    engine_id: str = ""
    description: str = ""
    pitch_hz: float = 0.0  # measured median pitch of the voice
    age: str = ""  # estimated perceived age: 'younger' | 'adult' | 'mature' | 'older'
    intonation_st: float = 0.0  # measured pitch movement (semitones s.d.) - how animated it sounds

    @property
    def liveliness(self) -> str:
        if not self.intonation_st:
            return ""
        return "lively" if self.intonation_st >= 4.5 else (
            "expressive" if self.intonation_st >= 3.6 else "calm")

    @property
    def label(self) -> str:
        g = {"female": "F", "male": "M", "neutral": "N"}.get(self.gender, "?")
        return f"{self.name} ({g}, {self.language})"


@dataclass(frozen=True)
class EngineCapabilities:
    word_timing: bool = False
    native_pitch: bool = False
    pitch: bool = False
    speed: bool = True
    emotion_styles: bool = False  # true expressive styles (none of the bundled engines)
    notes: str = ""


@dataclass
class SynthesisResult:
    samples: np.ndarray  # float32 mono in [-1, 1]
    sample_rate: int
    char_timings: list[tuple[int, int, float, float]] | None = None
    token_timings: list[tuple[str, float, float]] | None = None

    @property
    def duration(self) -> float:
        return len(self.samples) / float(self.sample_rate) if self.sample_rate else 0.0


@dataclass
class SynthesisParams:
    voice_id: str
    speed: float = 1.0
    pitch: float = 1.0
    gain: float = 1.0
    extra: dict = field(default_factory=dict)


class SpeechEngine(ABC):
    id: str = "base"
    name: str = "Base engine"
    version: str = "0"
    license: str = ""
    capabilities = EngineCapabilities()

    @abstractmethod
    def availability(self) -> tuple[bool, str]:
        """(available, human readable reason if not)."""

    @abstractmethod
    def list_voices(self) -> list[VoiceInfo]:
        ...

    def load(self) -> None:
        """Load models into memory (called lazily from the worker thread)."""

    def unload(self) -> None:
        """Release models and memory."""

    @property
    def loaded(self) -> bool:
        return True

    @abstractmethod
    def synthesize(self, text: str, params: SynthesisParams) -> SynthesisResult:
        ...

    def default_voice(self, gender: str = "any") -> str:
        voices = self.list_voices()
        for v in voices:
            if gender in ("any", v.gender):
                return v.id
        if not voices:
            raise EngineUnavailable(f"{self.name} has no voices installed.")
        return voices[0].id

    def voice_info(self, voice_id: str) -> VoiceInfo | None:
        return next((v for v in self.list_voices() if v.id == voice_id), None)

    def device_description(self) -> str:
        return "CPU"
