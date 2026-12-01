"""SoundDesigner: turns a parsed screenplay into sound effects and beds.

It is an optional layer between the reading controller and the audio: the
controller asks it for effect overlays when a sentence starts, and it follows
the controller's position/state to run the background beds. The screenplay
parser and the speech engines know nothing about it.
"""
from __future__ import annotations

import logging

import numpy as np
from PySide6.QtCore import QObject, Signal

from ..screenplay_parser.models import Script, Segment
from .ambience import ScenePlan, make_bed, plan_scene
from .cues import SoundCue, find_cues
from .sfx import SfxLibrary
from .synth import SR

log = logging.getLogger(__name__)

SFX_LEAD_MS = 40  # start the effect a hair before the word so they land together


class SoundDesigner(QObject):
    plan_changed = Signal(str)  # human-readable description of the current scene's sound

    def __init__(self, settings, bed_player=None, library: SfxLibrary | None = None):
        super().__init__()
        self.settings = settings
        self.library = library or SfxLibrary()
        self.bed = bed_player
        self.script: Script | None = None
        self.plans: dict[int, ScenePlan] = {}
        self.cues: dict[int, list[SoundCue]] = {}
        self._scene = -1
        self._resolve = None  # callable(segment) -> Emotion, set by the app

    # ------------------------------------------------------------ analysis
    def set_script(self, script: Script, resolve_emotion=None) -> None:
        self.script = script
        self._resolve = resolve_emotion
        self._scene = -1
        self.cues = {s.index: find_cues(s) for s in script.segments}
        self.replan()

    def replan(self) -> None:
        if not self.script:
            return
        by_scene: dict[int, list[Segment]] = {}
        for s in self.script.segments:
            by_scene.setdefault(s.scene_index, []).append(s)
        self.plans = {}
        for sc in self.script.scenes:
            segs = by_scene.get(sc.index, [])
            narration = [s.speak_text for s in segs if s.kind == "narration"]
            emotions = []
            for s in segs:
                if self._resolve:
                    emotions.append(self._resolve(s)[0])
                else:
                    emotions.append(s.explicit_emotion or s.inferred_emotion)
            self.plans[sc.index] = plan_scene(sc.heading, narration, [e for e in emotions if e])

    def plan_for(self, seg_index: int) -> ScenePlan | None:
        if not self.script or not (0 <= seg_index < len(self.script.segments)):
            return None
        return self.plans.get(self.script.segments[seg_index].scene_index)

    def describe(self, seg_index: int) -> str:
        parts = []
        plan = self.plan_for(seg_index)
        s = self.settings
        if plan and (s.ambience_enabled or s.music_enabled):
            parts.append(plan.label if s.ambience_enabled and s.music_enabled else
                         plan.label.split(" · ")[0 if s.ambience_enabled else 1])
        cues = self.cues.get(seg_index) or []
        if cues and s.sfx_enabled:
            parts.append("effect: " + ", ".join(c.effect for c in cues))
        return " · ".join(parts)

    # ---------------------------------------------------------- sound effects
    def overlays(self, seg_index: int, timings) -> list[tuple[np.ndarray, int, int, float]]:
        """(samples, sample_rate, start_ms, gain) for the sentence about to play."""
        if not self.settings.sfx_enabled:
            return []
        out = []
        starts = {t.word_index: t.start_ms for t in (timings or [])}
        for cue in self.cues.get(seg_index) or []:
            x = self.library.get(cue.effect)
            if x is None:
                continue
            at = max(0, starts.get(cue.word_index, 0) - SFX_LEAD_MS)
            out.append((x, SR, at, float(self.settings.sfx_volume)))
        return out

    # --------------------------------------------------------- beds (ambience)
    def on_segment(self, seg_index: int) -> None:
        if not self.script or self.bed is None:
            return
        sc = self.script.segments[seg_index].scene_index if 0 <= seg_index < len(
            self.script.segments) else -1
        if sc != self._scene:
            self._scene = sc
            self._apply_plan()
        self.plan_changed.emit(self.describe(seg_index))

    def _apply_plan(self) -> None:
        if self.bed is None:
            return
        plan = self.plans.get(self._scene)
        wanted = {}
        s = self.settings
        if plan and s.ambience_enabled and s.ambience_volume > 0:
            wanted[f"amb:{plan.ambience}"] = (make_bed("ambience", plan.ambience), s.ambience_volume)
        if plan and s.music_enabled and s.music_volume > 0:
            wanted[f"mus:{plan.music}"] = (make_bed("music", plan.music), s.music_volume)
        self.bed.set_layers(wanted)

    def on_state(self, state: str) -> None:
        if self.bed is None:
            return
        if state in ("playing", "buffering"):
            if self.settings.ambience_enabled or self.settings.music_enabled:
                self._apply_plan()
                self.bed.play()
        else:
            self.bed.fade_out()

    def apply_settings(self) -> None:
        self.replan()
        self._apply_plan()
        if self.bed is not None and not (self.settings.ambience_enabled or self.settings.music_enabled):
            self.bed.fade_out()

    def shutdown(self) -> None:
        if self.bed is not None:
            self.bed.stop()
