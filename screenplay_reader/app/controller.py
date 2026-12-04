"""Reading controller: playback state machine for a parsed screenplay.

Responsibilities
* decide which sentence plays and request its audio (with look-ahead),
* follow playback position and emit the current word for highlighting,
* apply voice / engine / speed changes from the next sentence without
  restarting or losing the reading position,
* never play audio whose cache key does not match the current settings.

It depends on interfaces only (generation service, player, character
manager), not on the UI, so it is unit-testable with fakes.
"""
from __future__ import annotations

import itertools
import zlib
import logging
from dataclasses import dataclass

from PySide6.QtCore import QObject, QTimer, Signal

from ..character_manager import CharacterManager
from ..emotion_engine import (DELIVERY, EMPHASIS_SHAPE, DeliveryStyle, Emotion, EmotionSource,
                              apply_final_punctuation, delivery_for, scale_style)
from ..screenplay_parser.models import Script, Segment
from ..speech_engine.registry import EngineRegistry
from ..speech_engine.service import (PRIORITY_BACKGROUND, PRIORITY_LOOKAHEAD, PRIORITY_NOW,
                                     PRIORITY_PREVIEW, GenerationService, SynthesisJob)
from ..storage.audio_cache import CachedAudio
from ..storage.settings import AppSettings
from ..synchronisation import WordTiming, word_at

log = logging.getLogger(__name__)

NARRATION_PACE = 1.08  # storytelling pace relative to the voice's natural rate
NARRATION_MIN_SPEED = 0.95  # emotions never slow narration below this
NARRATION_MIN_GAIN = 0.85  # ...or make it much quieter
# Max pitch change an emotion may apply (the character's own pitch setting is
# separate). Kokoro shifts pitch by resampling, which also moves the timbre.
PITCH_DRIFT_RESAMPLED = 0.025
PITCH_DRIFT_NATIVE = 0.06


class State:
    IDLE = "idle"
    PLAYING = "playing"
    PAUSED = "paused"
    BUFFERING = "buffering"
    STOPPED = "stopped"


@dataclass
class SegmentAudio:
    key: str
    audio: CachedAudio
    timings: list[WordTiming]
    engine_id: str
    voice_id: str
    emotion: Emotion
    emotion_source: EmotionSource


class ReadingController(QObject):
    segment_changed = Signal(int)
    word_changed = Signal(int, int)  # segment index, word index (-1 = none)
    state_changed = Signal(str)
    audio_ready = Signal(int)
    progress_changed = Signal(int, int)  # segments with audio ready, total
    message = Signal(str, str)  # level ('info'|'warning'|'error'), text
    finished = Signal()

    def __init__(self, service: GenerationService, registry: EngineRegistry,
                 characters: CharacterManager, settings: AppSettings, player,
                 preview_player=None):
        super().__init__()
        self.service = service
        self.registry = registry
        self.characters = characters
        self.settings = settings
        self.player = player
        self.preview_player = preview_player or player
        #: optional callable(segment_index, timings) -> effect overlays (sound design)
        self.sfx_provider = None
        self.script: Script | None = None
        self.index = 0
        self.state = State.IDLE
        self._expected: dict[int, str] = {}  # segment index -> cache key for current settings
        self._ready: dict[int, SegmentAudio] = {}
        self._current: SegmentAudio | None = None
        self._word = -1
        self._preview_tokens = itertools.count()
        self._pending_preview: int | None = None
        self._gap_timer = QTimer(self)
        self._gap_timer.setSingleShot(True)
        self._gap_timer.timeout.connect(self._advance)
        self._tick = QTimer(self)
        self._tick.setInterval(25)
        self._tick.timeout.connect(self._on_tick)
        service.job_ready.connect(self._on_job_ready)
        service.job_failed.connect(self._on_job_failed)
        player.finished.connect(self._on_player_finished)
        player.error.connect(lambda m: self._fail(m))
        if self.preview_player is not player:
            self.preview_player.error.connect(lambda m: self.message.emit("error", m))

    # ------------------------------------------------------------------ setup
    def set_script(self, script: Script, start_index: int = 0) -> None:
        self.stop()
        self.script = script
        self._expected.clear()
        self._ready.clear()
        self.service.clear()
        self.index = max(0, min(start_index, len(script.segments) - 1)) if script.segments else 0
        self._set_state(State.IDLE)
        if script.segments:
            self.segment_changed.emit(self.index)
            self._schedule_lookahead()
        self._emit_progress()

    @property
    def segments(self) -> list[Segment]:
        return self.script.segments if self.script else []

    @property
    def current_segment(self) -> Segment | None:
        segs = self.segments
        return segs[self.index] if 0 <= self.index < len(segs) else None

    @property
    def current_audio(self) -> SegmentAudio | None:
        return self._current

    # --------------------------------------------------------- job building
    def active_engine(self):
        return self.registry.get(self.settings.engine_id)

    def resolve_emotion(self, seg: Segment) -> tuple[Emotion, EmotionSource]:
        # The narrator's default emotion (Characters tab) applies to action and
        # scene headings, e.g. a suspenseful narrator for a thriller.
        default = self.characters.profile(seg.speaker).emotion
        return seg.resolve_emotion(default, self.settings.infer_emotions)

    def build_job(self, i: int, priority: int) -> SynthesisJob:
        seg = self.segments[i]
        engine = self.active_engine()
        profile = self.characters.profile(seg.speaker)
        voice = self.characters.voice_for(seg.speaker, engine)
        emotion, _src = self.resolve_emotion(seg)
        level = getattr(self.settings, "expressiveness", "normal")
        if self.settings.apply_emotion_delivery:
            style = scale_style(delivery_for(emotion), level)
        else:
            style = DELIVERY[Emotion.NEUTRAL]
        narration = seg.kind in ("narration", "scene")
        if narration:
            # Storytelling keeps its energy: an emotion may colour the narrator
            # (pitch, emphatic '!') but never drag it slower, quieter or into a
            # trailing '...' - that is what made long action passages sleepy.
            style = DeliveryStyle(speed=max(style.speed, NARRATION_MIN_SPEED), pitch=style.pitch,
                                  gain=max(style.gain, NARRATION_MIN_GAIN),
                                  final_punctuation=style.final_punctuation
                                  if style.final_punctuation == "!" else None,
                                  support=style.support, note=style.note)
        says = apply_final_punctuation([sw.say for sw in seg.words], style)
        speed, pitch = style.speed, style.pitch
        if narration:
            speed *= NARRATION_PACE
            if level != "subtle":
                # Per-sentence variety so a run of action lines doesn't sound
                # like a monotone list (deterministic, so cache keys are stable).
                h = zlib.crc32(seg.key.encode())
                spread = 0.06 if level == "dramatic" else 0.035
                pitch *= 1 + spread * (((h & 0xFF) / 255.0) - 0.5)
                speed *= 1 + 0.5 * spread * ((((h >> 8) & 0xFF) / 255.0) - 0.5)
                if sum(1 for sw in seg.words if sw.say) <= 2:  # "BOOM!", "Silence."
                    speed *= 0.95
        # Voice identity must stay the same in every sentence: emotions and
        # narration variety may only nudge pitch. With engines that shift pitch
        # by resampling (Kokoro) larger shifts also change the timbre, so a
        # character would suddenly sound like a different person.
        native = getattr(engine.capabilities, "native_pitch", False)
        limit = PITCH_DRIFT_NATIVE if native else PITCH_DRIFT_RESAMPLED
        pitch = min(1 + limit, max(1 - limit, pitch))
        emphasis: tuple[int, ...] = ()
        db, pause = 0.0, 0
        if getattr(self.settings, "word_emphasis", True):
            emphasis = tuple(k for k, sw in enumerate(seg.words) if sw.emphasis and sw.say)
            if emphasis:
                db, pause = EMPHASIS_SHAPE.get(level, EMPHASIS_SHAPE["normal"])
        return SynthesisJob(
            engine_id=engine.id, engine_version=engine.version, voice_id=voice, says=says,
            speed=profile.speed * speed * self.settings.playback_speed,
            pitch=profile.pitch * pitch, gain=style.gain,
            tag=("segment", i), priority=priority,
            emphasis=emphasis, emphasis_db=db, emphasis_pause_ms=pause)

    def request(self, i: int, priority: int) -> SegmentAudio | None:
        if not (0 <= i < len(self.segments)):
            return None
        try:
            job = self.build_job(i, priority)
        except Exception as exc:
            self._fail(f"Cannot prepare speech: {exc}")
            return None
        self._expected[i] = job.key
        ready = self._ready.get(i)
        if ready and ready.key == job.key:
            return ready
        hit = self.service.submit(job)
        if hit:
            return self._store(i, job, hit)
        return None

    def _store(self, i: int, job: SynthesisJob, audio: CachedAudio) -> SegmentAudio:
        timings = [WordTiming(int(a), int(b), int(c), str(d)) for a, b, c, d in audio.timings]
        emo, src = self.resolve_emotion(self.segments[i])
        sa = SegmentAudio(job.key, audio, timings, job.engine_id, job.voice_id, emo, src)
        self._ready[i] = sa
        self.audio_ready.emit(i)
        self._emit_progress()
        return sa

    def _schedule_lookahead(self) -> None:
        if not self.segments:
            return
        n = 1 if self.settings.low_resource_mode else max(1, self.settings.lookahead)
        for k in range(1, n + 1):
            self.request(self.index + k, PRIORITY_LOOKAHEAD + k)
        if self.settings.pregenerate_all and not self.settings.low_resource_mode:
            for j in range(self.index + n + 1, len(self.segments)):
                self.request(j, PRIORITY_BACKGROUND + j)

    def invalidate(self) -> None:
        """Settings/voices changed: drop queued work that no longer matches and
        re-request look-ahead. The sentence currently playing is not interrupted."""
        self._expected.clear()
        self.service.cancel(lambda j: isinstance(j.tag, tuple) and j.tag[0] == "segment")
        self._ready = {i: a for i, a in self._ready.items() if i == self.index and a is self._current}
        if self.script:
            if self.state == State.BUFFERING:
                self._start(self.index)
            elif self.state != State.PLAYING:
                self.request(self.index, PRIORITY_NOW)
            self._schedule_lookahead()
        self._emit_progress()

    # -------------------------------------------------------------- playback
    def play(self) -> None:
        if not self.segments:
            return
        if self.state == State.PAUSED and self._current is not None:
            self.player.resume()
            self._set_state(State.PLAYING)
            self._tick.start()
            return
        if self.state in (State.PLAYING, State.BUFFERING):
            return
        self._start(self.index)

    def pause(self) -> None:
        if self.state == State.PLAYING:
            self.player.pause()
            self._tick.stop()
            self._set_state(State.PAUSED)
        elif self.state == State.BUFFERING:
            self._set_state(State.PAUSED)
            self._current = None
        self._gap_timer.stop()

    def toggle(self) -> None:
        if self.state in (State.PLAYING, State.BUFFERING):
            self.pause()
        else:
            self.play()

    def stop(self) -> None:
        self._gap_timer.stop()
        self._tick.stop()
        self.player.stop()
        self._current = None
        if self.state != State.IDLE:
            self._set_state(State.STOPPED)
        self._set_word(-1)

    def jump_to(self, i: int, autoplay: bool | None = None) -> None:
        if not self.segments:
            return
        i = max(0, min(i, len(self.segments) - 1))
        was_active = self.state in (State.PLAYING, State.BUFFERING)
        play = was_active if autoplay is None else autoplay
        self._gap_timer.stop()
        self._tick.stop()
        self.player.stop()
        self._current = None
        self.index = i
        self._set_word(-1)
        self.segment_changed.emit(i)
        if play:
            self._start(i)
        else:
            self._set_state(State.STOPPED if self.state != State.IDLE else State.IDLE)
            self.request(i, PRIORITY_NOW)
            self._schedule_lookahead()

    def next(self) -> None:
        self.jump_to(self.index + 1)

    def previous(self) -> None:
        self.jump_to(self.index - 1)

    def repeat(self) -> None:
        self.jump_to(self.index, autoplay=True)

    def set_volume(self, v: float) -> None:
        self.player.set_volume(v)

    # ---------------------------------------------------------------- preview
    def preview(self, says: list[str], engine_id: str, voice_id: str, speed: float = 1.0,
                pitch: float = 1.0, gain: float = 1.0) -> None:
        """Play a short sample (voice lab). Pauses the reading first."""
        if self.state in (State.PLAYING, State.BUFFERING):
            self.pause()
        engine = self.registry.get(engine_id)
        token = next(self._preview_tokens)
        job = SynthesisJob(engine_id=engine.id, engine_version=engine.version, voice_id=voice_id,
                           says=says, speed=speed, pitch=pitch, gain=gain, tag=("preview", token),
                           priority=PRIORITY_PREVIEW)
        self._pending_preview = token
        hit = self.service.submit(job)
        if hit:
            self.preview_player.play_file(hit.file)
            self._pending_preview = None
        else:
            self.message.emit("info", "Generating preview...")

    def stop_preview(self) -> None:
        self._pending_preview = None
        if self.preview_player is not self.player:
            self.preview_player.stop()

    # -------------------------------------------------------------- internals
    def _start(self, i: int) -> None:
        self.index = i
        self.segment_changed.emit(i)
        audio = self.request(i, PRIORITY_NOW)
        self._schedule_lookahead()
        if audio is None:
            self._current = None
            self._set_state(State.BUFFERING)
            return
        self._play(audio)

    def _play(self, audio: SegmentAudio) -> None:
        self._current = audio
        self._set_word(-1)
        self.player.set_volume(self.settings.volume)
        overlays = None
        if self.sfx_provider is not None:
            try:
                overlays = self.sfx_provider(self.index, audio.timings) or None
            except Exception:  # sound design must never stop the reading
                log.exception("sound effects failed")
        if overlays:
            self.player.play_file(audio.audio.file, overlays=overlays)
        else:
            self.player.play_file(audio.audio.file)
        self._set_state(State.PLAYING)
        self._tick.start()
        self._on_tick()

    def _advance(self) -> None:
        if self.state != State.PLAYING:
            return
        if self.index + 1 >= len(self.segments):
            self._tick.stop()
            self._current = None
            self._set_word(-1)
            self._set_state(State.STOPPED)
            self.finished.emit()
            return
        self._start(self.index + 1)

    def gap_after(self, i: int) -> int:
        """Pause before the next sentence. Dramatic pacing: scene changes and
        speaker changes breathe longer than a speaker's consecutive sentences."""
        gap = max(0, int(self.settings.sentence_gap_ms))
        segs = self.segments
        if not (0 <= i < len(segs) - 1):
            return gap
        cur, nxt = segs[i], segs[i + 1]
        level = getattr(self.settings, "expressiveness", "normal")
        f = {"subtle": 0.5, "normal": 1.0, "dramatic": 1.2}.get(level, 1.0)
        extra = 0
        if cur.kind == "scene" or nxt.kind == "scene" or nxt.scene_index != cur.scene_index:
            extra += 320
        elif cur.speaker != nxt.speaker:
            extra += 100
        if cur.display_text.rstrip("\"'").endswith(("!", "...", "…", "?")):
            extra += 60
        return gap + int(extra * f)

    def _on_player_finished(self) -> None:
        if self.state != State.PLAYING:
            return
        self._tick.stop()
        self._set_word(-1)
        self._gap_timer.start(self.gap_after(self.index))

    def _on_tick(self) -> None:
        if self.state != State.PLAYING or self._current is None:
            return
        if not self._current.timings:
            return  # sentence-level highlighting only
        w = word_at(self._current.timings, self.player.position())
        self._set_word(-1 if w is None else w)

    def _on_job_ready(self, job: SynthesisJob, audio: CachedAudio) -> None:
        tag = job.tag
        if not isinstance(tag, tuple):
            return
        if tag[0] == "preview":
            if tag[1] == self._pending_preview:
                self._pending_preview = None
                self.preview_player.play_file(audio.file)
            return
        i = tag[1]
        if self._expected.get(i) != job.key:
            return  # stale: generated for settings that have since changed
        sa = self._store(i, job, audio)
        if i == self.index and self.state == State.BUFFERING:
            self._play(sa)

    def _on_job_failed(self, job: SynthesisJob, message: str) -> None:
        tag = job.tag
        if isinstance(tag, tuple) and tag[0] == "segment":
            if self._expected.get(tag[1]) != job.key:
                return
            if tag[1] == self.index and self.state == State.BUFFERING:
                self._fail(message)
                return
        self.message.emit("error", message)

    def _fail(self, message: str) -> None:
        self._tick.stop()
        self.player.stop()
        self._current = None
        self._set_state(State.PAUSED if self.script else State.IDLE)
        self.message.emit("error", message)

    def _set_state(self, s: str) -> None:
        if s != self.state:
            self.state = s
            self.state_changed.emit(s)

    def _set_word(self, w: int) -> None:
        if w != self._word:
            self._word = w
            self.word_changed.emit(self.index, w)

    def _emit_progress(self) -> None:
        ready = sum(1 for i, a in self._ready.items() if self._expected.get(i) == a.key)
        self.progress_changed.emit(ready, len(self.segments))

    @property
    def current_word(self) -> int:
        return self._word
