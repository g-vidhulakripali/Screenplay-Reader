"""Background audio generation.

A single worker thread owns all synthesis so that:
* the UI thread never blocks,
* only one speech model is resident at a time (switching engines unloads the
  previous one),
* jobs are served by priority (the sentence about to play first, then the
  look-ahead, then optional whole-script pre-generation).

Results are cached (see storage.audio_cache) together with word timings that
are already aligned to the sentence's PDF words.
"""
from __future__ import annotations

import itertools
import logging
import threading
import time
from dataclasses import dataclass, field

import numpy as np
from PySide6.QtCore import QObject, Signal

from ..storage.audio_cache import AudioCache, CachedAudio, cache_key
from ..synchronisation import align_words, build_request_text, token_char_ranges
from .base import EngineError, SynthesisParams
from .postprocess import emphasize_words, finalise
from .registry import EngineRegistry

log = logging.getLogger(__name__)

PRIORITY_NOW = 0
PRIORITY_PREVIEW = 1
PRIORITY_LOOKAHEAD = 10
PRIORITY_BACKGROUND = 100


@dataclass
class SynthesisJob:
    engine_id: str
    engine_version: str
    voice_id: str
    says: list[str]
    speed: float = 1.0
    pitch: float = 1.0
    gain: float = 1.0
    tag: object = None  # ('segment', index) | ('preview', token)
    priority: int = PRIORITY_LOOKAHEAD
    emphasis: tuple[int, ...] = ()  # indices into ``says`` to stress
    emphasis_db: float = 0.0  # extra loudness on emphasised words
    emphasis_pause_ms: int = 0  # short pause before an emphasised word
    key: str = field(default="")
    seq: int = 0

    def __post_init__(self):
        if not self.key:
            extra = ({"emph": list(self.emphasis), "db": self.emphasis_db,
                      "pause": self.emphasis_pause_ms} if self.emphasis else None)
            self.key = cache_key(self.engine_id, self.engine_version, self.voice_id, self.speed,
                                 self.pitch, self.gain, self.says, extra)


class GenerationService(QObject):
    job_ready = Signal(object, object)  # SynthesisJob, CachedAudio
    job_failed = Signal(object, str)  # SynthesisJob, message
    status_changed = Signal(str)
    busy_changed = Signal(bool)

    def __init__(self, registry: EngineRegistry, cache: AudioCache):
        super().__init__()
        self.registry = registry
        self.cache = cache
        self._cond = threading.Condition()
        self._jobs: dict[str, SynthesisJob] = {}
        self._seq = itertools.count()
        self._stop = False
        self._preload: str | None = None
        self._current_engine: str | None = None
        self.current_job: SynthesisJob | None = None
        self.stats = {"generated": 0, "cache_hits": 0, "failed": 0, "last_rtf": 0.0}
        self._thread = threading.Thread(target=self._run, name="tts-worker", daemon=True)
        self._thread.start()

    # ------------------------------------------------------------- public API
    def lookup(self, job: SynthesisJob) -> CachedAudio | None:
        hit = self.cache.get(job.key)
        if hit:
            self.stats["cache_hits"] += 1
        return hit

    def submit(self, job: SynthesisJob) -> CachedAudio | None:
        """Return cached audio immediately, or queue the job and return None."""
        hit = self.lookup(job)
        if hit:
            return hit
        with self._cond:
            existing = self._jobs.get(job.key)
            if existing is not None:
                existing.priority = min(existing.priority, job.priority)
                if job.priority <= existing.priority:
                    existing.tag = job.tag
            elif self.current_job is not None and self.current_job.key == job.key:
                self.current_job.tag = job.tag
            else:
                job.seq = next(self._seq)
                self._jobs[job.key] = job
            self._cond.notify()
        return None

    def cancel(self, predicate) -> None:
        with self._cond:
            for k in [k for k, j in self._jobs.items() if predicate(j)]:
                del self._jobs[k]

    def clear(self) -> None:
        with self._cond:
            self._jobs.clear()

    def pending(self) -> int:
        with self._cond:
            return len(self._jobs)

    def preload(self, engine_id: str) -> None:
        with self._cond:
            self._preload = engine_id
            self._cond.notify()

    def shutdown(self) -> None:
        with self._cond:
            self._stop = True
            self._jobs.clear()
            self._cond.notify_all()
        self._thread.join(timeout=5)
        for eng in self.registry.loaded_engines():
            try:
                eng.unload()
            except Exception:
                pass

    @property
    def active_engine(self) -> str | None:
        return self._current_engine

    # ----------------------------------------------------------------- worker
    def _activate(self, engine_id: str):
        engine = self.registry.get(engine_id)
        if self._current_engine and self._current_engine != engine_id:
            try:
                old = self.registry.get(self._current_engine)
                self.status_changed.emit(f"Unloading {old.name}")
                old.unload()
            except Exception:
                pass
        self._current_engine = engine_id
        if not engine.loaded:
            self.status_changed.emit(f"Loading {engine.name} (first use can take a while)...")
            t = time.time()
            engine.load()
            self.status_changed.emit(f"{engine.name} ready in {time.time() - t:.1f}s "
                                     f"on {engine.device_description()}")
        return engine

    def _run(self) -> None:
        while True:
            with self._cond:
                while not self._stop and not self._jobs and not self._preload:
                    self._cond.wait()
                if self._stop:
                    return
                if self._preload and not self._jobs:
                    preload, self._preload = self._preload, None
                    job = None
                else:
                    preload = None
                    job = min(self._jobs.values(), key=lambda j: (j.priority, j.seq))
                    del self._jobs[job.key]
                    self.current_job = job
            if preload:
                try:
                    self.busy_changed.emit(True)
                    self._activate(preload)
                except Exception as exc:
                    self.status_changed.emit(f"Could not load speech engine: {exc}")
                finally:
                    self.busy_changed.emit(False)
                continue
            self.busy_changed.emit(True)
            try:
                result = self._generate(job)
                self.job_ready.emit(job, result)
            except Exception as exc:  # report, never crash the worker
                log.exception("synthesis failed")
                self.stats["failed"] += 1
                msg = str(exc) if isinstance(exc, EngineError) else f"Speech generation failed: {exc}"
                self.job_failed.emit(job, msg)
            finally:
                with self._cond:
                    self.current_job = None
                    idle = not self._jobs
                if idle:
                    self.busy_changed.emit(False)

    def _generate(self, job: SynthesisJob) -> CachedAudio:
        hit = self.cache.get(job.key)
        if hit:
            self.stats["cache_hits"] += 1
            return hit
        engine = self._activate(job.engine_id)
        text, ranges = build_request_text(job.says)
        emph_ranges = [ranges[i] for i in job.emphasis if 0 <= i < len(ranges) and ranges[i]]
        t0 = time.time()
        res = engine.synthesize(text, SynthesisParams(job.voice_id, job.speed, job.pitch, job.gain,
                                                      extra={"emphasis": emph_ranges}))
        elapsed = time.time() - t0
        samples = finalise(res.samples, job.gain)
        if res.char_timings is not None:
            char_timings = res.char_timings
        elif res.token_timings is not None:
            char_timings = token_char_ranges(text, res.token_timings)
        else:
            char_timings = []
        if char_timings:
            aligned = align_words(ranges, char_timings, res.duration)
            if job.emphasis:
                samples = emphasize_words(samples, res.sample_rate, aligned, set(job.emphasis),
                                          job.emphasis_db, job.emphasis_pause_ms)
            timings = [[t.word_index, t.start_ms, t.end_ms, t.source] for t in aligned]
        else:
            timings = []  # engine without timing -> sentence-level highlight only
        self.stats["generated"] += 1
        self.stats["last_rtf"] = elapsed / max(0.05, res.duration)
        return self.cache.put(job.key, job.engine_id, job.voice_id, samples, res.sample_rate, timings)
