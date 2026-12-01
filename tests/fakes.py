"""Deterministic test doubles for the speech engine and audio player."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QObject, Signal

from screenplay_reader.speech_engine.base import (EngineCapabilities, SpeechEngine,
                                                  SynthesisParams, SynthesisResult, VoiceInfo)


class FakeEngine(SpeechEngine):
    """Generates a quiet tone whose length is proportional to the text, with
    exact per-word char timings. Records every synthesis call."""

    capabilities = EngineCapabilities(word_timing=True, pitch=True, native_pitch=True)

    def __init__(self, engine_id: str = "fake", ms_per_char: int = 10, timing: bool = True):
        self.id = engine_id
        self.name = f"Fake engine {engine_id}"
        self.version = "1"
        self.ms_per_char = ms_per_char
        self.timing = timing
        self.calls: list[tuple[str, str]] = []
        self._loaded = False
        self.load_count = 0
        self.unload_count = 0

    def availability(self):
        return True, ""

    def list_voices(self):
        return [VoiceInfo(f"{self.id}_f1", "F1", "female", "en-US", self.id),
                VoiceInfo(f"{self.id}_m1", "M1", "male", "en-US", self.id),
                VoiceInfo(f"{self.id}_n1", "N1", "neutral", "en-US", self.id),
                VoiceInfo(f"{self.id}_f2", "F2", "female", "en-US", self.id),
                VoiceInfo(f"{self.id}_m2", "M2", "male", "en-US", self.id),
                VoiceInfo(f"{self.id}_m3", "M3", "male", "en-US", self.id)]

    @property
    def loaded(self):
        return self._loaded

    def load(self):
        self._loaded = True
        self.load_count += 1

    def unload(self):
        self._loaded = False
        self.unload_count += 1

    def synthesize(self, text: str, params: SynthesisParams) -> SynthesisResult:
        self.load()
        self.calls.append((text, params.voice_id))
        sr = 16000
        sec_per_char = self.ms_per_char / 1000.0 / max(0.1, params.speed)
        dur = max(0.05, len(text) * sec_per_char)
        t = np.arange(int(dur * sr)) / sr
        samples = (0.1 * np.sin(2 * np.pi * 220 * params.pitch * t)).astype(np.float32)
        timings = []
        pos = 0
        for word in text.split(" "):
            start = text.index(word, pos)
            end = start + len(word)
            timings.append((start, end, start * sec_per_char, end * sec_per_char))
            pos = end
        return SynthesisResult(samples, sr, timings if self.timing else None, None)


class FakePlayer(QObject):
    finished = Signal()
    error = Signal(str)

    def __init__(self):
        super().__init__()
        self.played: list[str] = []
        self.pos = 0
        self.playing = False
        self.paused_count = 0
        self.vol = 1.0
        self.overlays: list = []

    def play_file(self, path, start_ms=0, overlays=None):
        self.played.append(path)
        self.overlays.append(overlays)
        self.pos = start_ms
        self.playing = True

    def pause(self):
        self.playing = False
        self.paused_count += 1

    def resume(self):
        self.playing = True

    def stop(self):
        self.playing = False

    def position(self):
        return self.pos

    def set_volume(self, v):
        self.vol = v

    def is_playing(self):
        return self.playing

    def finish(self):
        self.playing = False
        self.finished.emit()
