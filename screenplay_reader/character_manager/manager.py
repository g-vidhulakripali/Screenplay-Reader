"""Per-character voice profiles and automatic voice assignment.

A profile stores one voice *per engine*, so switching engines keeps every
character's choice for each engine. Presentation can be female, male,
neutral or 'any' – the app never requires a binary choice.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from ..emotion_engine import Emotion
from ..screenplay_parser.models import NARRATOR
from ..speech_engine.base import SpeechEngine, VoiceInfo

PRESENTATIONS = ["any", "female", "male", "neutral"]


@dataclass
class VoiceProfile:
    voices: dict[str, str] = field(default_factory=dict)  # engine id -> voice id
    speed: float = 1.0
    pitch: float = 1.0
    presentation: str = "any"
    default_emotion: str = Emotion.NEUTRAL.value
    presentation_source: str = "default"  # 'default' | 'script pronouns' | 'user'

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "VoiceProfile":
        p = cls()
        for k, v in (d or {}).items():
            if hasattr(p, k):
                setattr(p, k, v)
        p.voices = dict(p.voices or {})
        return p

    @property
    def emotion(self) -> Emotion:
        try:
            return Emotion(self.default_emotion)
        except ValueError:
            return Emotion.NEUTRAL


class CharacterManager:
    def __init__(self):
        self.profiles: dict[str, VoiceProfile] = {}
        self.narrator = VoiceProfile(presentation="any")

    # ---------------------------------------------------------- persistence
    def to_dict(self) -> dict:
        return {"narrator": self.narrator.to_dict(),
                "characters": {k: v.to_dict() for k, v in self.profiles.items()}}

    def load_dict(self, data: dict | None) -> None:
        data = data or {}
        if "narrator" in data:
            self.narrator = VoiceProfile.from_dict(data["narrator"])
        for name, d in (data.get("characters") or {}).items():
            self.profiles[name] = VoiceProfile.from_dict(d)

    # ----------------------------------------------------------- characters
    def profile(self, speaker: str) -> VoiceProfile:
        if speaker == NARRATOR:
            return self.narrator
        if speaker not in self.profiles:
            self.profiles[speaker] = VoiceProfile()
        return self.profiles[speaker]

    def ensure_characters(self, hints: dict[str, str]) -> None:
        """Create profiles for detected characters. ``hints``: name -> pronoun hint."""
        for name, hint in hints.items():
            if name not in self.profiles:
                p = VoiceProfile(presentation=hint if hint in PRESENTATIONS else "any")
                p.presentation_source = "script pronouns" if hint != "any" else "default"
                self.profiles[name] = p

    def rename(self, old: str, new: str) -> None:
        if old in self.profiles and new not in self.profiles:
            self.profiles[new] = self.profiles.pop(old)
        else:
            self.profiles.pop(old, None)

    # ------------------------------------------------------- voice assignment
    @staticmethod
    def _pick(voices: list[VoiceInfo], presentation: str, used: set[str]) -> str | None:
        pool = [v for v in voices if presentation in ("any", v.gender)] or voices
        for v in pool:
            if v.id not in used:
                return v.id
        return pool[0].id if pool else None

    def assign_voices(self, engine: SpeechEngine, order: list[str] | None = None,
                      only_missing: bool = True) -> None:
        """Give every character (and the narrator) a distinct voice for ``engine``."""
        voices = engine.list_voices()
        if not voices:
            return
        valid = {v.id for v in voices}
        used: set[str] = set()
        if not (only_missing and self.narrator.voices.get(engine.id) in valid):
            vid = self.lively_narrator(engine) or self._pick(voices, self.narrator.presentation, used)
            if vid:
                self.narrator.voices[engine.id] = vid
        used.add(self.narrator.voices.get(engine.id, ""))
        names = order or list(self.profiles)
        # Characters with a specific presentation choose first so an 'any'
        # character never takes the only matching voice someone else needs.
        names = sorted(names, key=lambda n: self.profiles[n].presentation == "any")
        if only_missing:
            for n in names:
                v = self.profiles[n].voices.get(engine.id)
                if v in valid:
                    used.add(v)
        for n in names:
            p = self.profiles[n]
            if only_missing and p.voices.get(engine.id) in valid:
                continue
            vid = self._pick(voices, p.presentation, used)
            if vid:
                p.voices[engine.id] = vid
                used.add(vid)

    def lively_narrator(self, engine: SpeechEngine) -> str | None:
        """The most animated clean voice for narration (flat narration is what
        makes long action passages sleepy). Respects a non-'any' presentation."""
        voices = {v.id: v for v in engine.list_voices()}
        pres = self.narrator.presentation
        for vid in getattr(engine, "preferred_narrators", ()):
            v = voices.get(vid)
            if v and pres in ("any", v.gender):
                return vid
        ranked = sorted((v for v in voices.values() if pres in ("any", v.gender)),
                        key=lambda v: -v.intonation_st)
        return ranked[0].id if ranked and ranked[0].intonation_st else None

    def voice_for(self, speaker: str, engine: SpeechEngine) -> str:
        p = self.profile(speaker)
        valid = {v.id for v in engine.list_voices()}
        vid = p.voices.get(engine.id)
        if vid not in valid:
            if speaker == NARRATOR:
                self.assign_voices(engine)
            else:
                used = {pp.voices.get(engine.id) for pp in self.profiles.values()}
                used.add(self.narrator.voices.get(engine.id))
                vid = self._pick(engine.list_voices(), p.presentation, used)
                if vid:
                    p.voices[engine.id] = vid
            vid = p.voices.get(engine.id) or engine.default_voice(p.presentation)
        return vid

    def set_voice(self, speaker: str, engine_id: str, voice_id: str) -> None:
        self.profile(speaker).voices[engine_id] = voice_id

    def apply_voice_to_all(self, engine_id: str, voice_id: str, include_narrator: bool = False) -> None:
        for p in self.profiles.values():
            p.voices[engine_id] = voice_id
        if include_narrator:
            self.narrator.voices[engine_id] = voice_id
