"""Content-addressed cache of generated sentence audio + word timings.

The cache key covers *everything* that affects the audio: engine id and
version, voice, speed, pitch, gain and the exact text with per-word spoken
forms. Audio produced with a different engine/voice/setting therefore can
never be served for the current settings.
"""
from __future__ import annotations

import hashlib
import json
import os
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .database import Database

CACHE_FORMAT_VERSION = 3  # bump whenever post-processing changes the audio


def cache_key(engine_id: str, engine_version: str, voice_id: str, speed: float, pitch: float,
              gain: float, says: list[str], extra: dict | None = None) -> str:
    """``extra`` carries any further audio-affecting options (e.g. emphasis)."""
    payload = json.dumps({
        "v": CACHE_FORMAT_VERSION, "engine": engine_id, "engine_version": engine_version,
        "voice": voice_id, "speed": round(speed, 3), "pitch": round(pitch, 3),
        "gain": round(gain, 3), "says": says, "extra": extra or {},
    }, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class CachedAudio:
    key: str
    file: str
    duration_ms: int
    timings: list  # [[word_index, start_ms, end_ms, source], ...]


def write_wav(path: str | Path, samples: np.ndarray, sample_rate: int) -> int:
    pcm = np.clip(samples, -1.0, 1.0)
    pcm = (pcm * 32767.0).astype("<i2")
    tmp = str(path) + ".tmp"
    with wave.open(tmp, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    os.replace(tmp, path)
    return os.path.getsize(path)


class AudioCache:
    def __init__(self, db: Database, directory: str | Path, limit_mb: int = 1024):
        self.db = db
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.limit_bytes = limit_mb * 1024 * 1024

    def get(self, key: str) -> CachedAudio | None:
        row = self.db.cache_get(key)
        if row is None:
            return None
        if not os.path.isfile(row["file"]):
            self.db.cache_delete(key)
            return None
        return CachedAudio(key, row["file"], row["duration_ms"], row["timings"])

    def put(self, key: str, engine_id: str, voice_id: str, samples: np.ndarray, sample_rate: int,
            timings: list) -> CachedAudio:
        path = self.dir / f"{key[:2]}" / f"{key}.wav"
        path.parent.mkdir(parents=True, exist_ok=True)
        size = write_wav(path, samples, sample_rate)
        duration_ms = int(round(1000 * len(samples) / max(1, sample_rate)))
        self.db.cache_put(key, str(path), engine_id, voice_id, duration_ms, size, timings)
        self.enforce_limit()
        return CachedAudio(key, str(path), duration_ms, timings)

    def enforce_limit(self) -> None:
        total = self.db.cache_total_bytes()
        while total > self.limit_bytes:
            victims = self.db.cache_oldest(50)
            if not victims:
                break
            for key, file, size in victims:
                try:
                    os.remove(file)
                except OSError:
                    pass
                self.db.cache_delete(key)
                total -= size
                if total <= self.limit_bytes * 0.9:
                    return

    def usage(self) -> tuple[int, int]:
        return self.db.cache_total_bytes(), self.db.cache_count()

    def clear(self) -> None:
        for f in self.db.cache_clear():
            try:
                os.remove(f)
            except OSError:
                pass
