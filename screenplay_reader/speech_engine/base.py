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
