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
AGES = ["any", "child", "younger", "adult", "mature", "older"]
_AGE_RANK = {"child": 0, "younger": 1, "adult": 2, "mature": 3, "older": 4}


def _age_rank(age: str | None) -> int | None:
    return _AGE_RANK.get(age or "")


def voice_cost(v: VoiceInfo, presentation: str, age: str, rank: int, uses: int = 0) -> float:
    """How badly ``v`` fits a character (lower is better).

    Gender presentation is a hard requirement (a mismatch is only chosen when
    the engine has no matching voice at all), then closeness in age, then
    whether another character already has the voice, then voice quality
    (engines list their best voices first)."""
    cost = 0.0
    if presentation in ("male", "female"):
        if v.gender != presentation:
            cost += 1000
    elif presentation == "neutral":
        if v.gender != "neutral":
            cost += 30
    elif v.gender == "neutral":
        cost += 6  # unknown characters get a real voice before a blended one
    want = _age_rank(age)
    have = _age_rank(getattr(v, "age", "")) if getattr(v, "age", "") else 2
    if getattr(v, "age", "") == "child" and want != 0:
        cost += 60  # a child's voice only for a child
    if want is not None:
        cost += 10 * abs(want - have)
    else:
        cost += 2 * abs(2 - have)  # no age given: lean towards an adult voice
    cost += 40 * uses
    cost += 0.25 * rank
    return cost


@dataclass
class VoiceProfile:
    voices: dict[str, str] = field(default_factory=dict)  # engine id -> voice id
    speed: float = 1.0
    pitch: float = 1.0
    presentation: str = "any"
    default_emotion: str = Emotion.NEUTRAL.value
    presentation_source: str = "default"  # 'default' | 'script' | 'user'
    age: str = ""  # '' (unknown) | 'child' | 'younger' | 'adult' | 'mature' | 'older'
    age_source: str = "default"  # 'default' | 'script' | 'user'
    casting_note: str = ""  # why the app thinks so, from the script
    casting_sure: bool = False
    voice_sources: dict[str, str] = field(default_factory=dict)  # engine id -> 'auto' | 'user'

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "VoiceProfile":
        p = cls()
        for k, v in (d or {}).items():
            if hasattr(p, k):
                setattr(p, k, v)
        p.voices = dict(p.voices or {})
        p.voice_sources = dict(p.voice_sources or {})
        if p.presentation_source == "script pronouns":
            p.presentation_source = "script"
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

    def ensure_characters(self, hints: dict) -> None:
        """Create / update profiles from what the script says about each
        character. ``hints``: name -> presentation string, or a dict with
        'presentation', 'age', 'note', 'sure'. Anything the user set by hand
        is never overwritten."""
        for name, hint in hints.items():
            if not isinstance(hint, dict):
                hint = {"presentation": hint}
            pres = hint.get("presentation", "any")
            pres = pres if pres in PRESENTATIONS else "any"
            p = self.profiles.get(name)
            if p is None:
                p = self.profiles[name] = VoiceProfile()
            if p.presentation_source != "user":
                p.presentation = pres
                p.presentation_source = "script" if pres != "any" else "default"
            if p.age_source != "user":
                p.age = hint.get("age", "") or ""
                p.age_source = "script" if p.age else "default"
            p.casting_note = hint.get("note", "") or ""
            p.casting_sure = bool(hint.get("sure", False))

    def rename(self, old: str, new: str) -> None:
        if old in self.profiles and new not in self.profiles:
            self.profiles[new] = self.profiles.pop(old)
        else:
            self.profiles.pop(old, None)

    # ------------------------------------------------------- voice assignment
    def fits(self, profile: VoiceProfile, v: VoiceInfo | None, strict_age: bool) -> bool:
        """Is ``v`` an acceptable voice for this character as described?"""
        if v is None:
            return False
        if profile.presentation in ("male", "female") and v.gender != profile.presentation:
            return False
        want, have = _age_rank(profile.age), _age_rank(getattr(v, "age", "") or "adult")
        if strict_age and want is not None and have is not None and abs(want - have) >= 2:
            return False
        return True

    @staticmethod
    def best_voice(engine_voices: list[VoiceInfo], profile: VoiceProfile,
                   uses: dict[str, int] | None = None) -> str | None:
        """The voice that best matches the character's gender and age,
        preferring voices nobody else uses yet."""
        uses = uses or {}
        best, best_cost = None, float("inf")
        for rank, v in enumerate(engine_voices):
            c = voice_cost(v, profile.presentation, profile.age, rank, uses.get(v.id, 0))
            if c < best_cost:
                best, best_cost = v.id, c
        return best

    @staticmethod
    def _pick(voices: list[VoiceInfo], presentation: str, used: set[str]) -> str | None:
        return CharacterManager.best_voice(voices, VoiceProfile(presentation=presentation),
                                           {u: 1 for u in used if u})

    def assign_voices(self, engine: SpeechEngine, order: list[str] | None = None,
                      only_missing: bool = True) -> None:
        """Give the narrator and every character a voice for ``engine`` that
        matches how the script describes them (gender, then age), keeping
        voices distinct where the engine has enough.

        ``only_missing``: keep voices the user chose, and automatic voices
        that still fit; replace voices that are missing or contradict the
        character (a woman with a male voice, a boy with an elderly voice).
        Otherwise (Auto-assign) everything is chosen afresh."""
        voices = engine.list_voices()
        if not voices:
            return
        by_id = {v.id: v for v in voices}
        uses: dict[str, int] = {}
        if not (only_missing and self.narrator.voices.get(engine.id) in by_id):
            vid = self.lively_narrator(engine) or self.best_voice(voices, self.narrator)
            if vid:
                self.narrator.voices[engine.id] = vid
                self.narrator.voice_sources[engine.id] = "auto"
        nv = self.narrator.voices.get(engine.id, "")
        uses[nv] = uses.get(nv, 0) + 1
        names = [n for n in (order or list(self.profiles)) if n in self.profiles]
        names += [n for n in self.profiles if n not in names]
        # described characters choose first (in script order of importance), so
        # an undescribed one never takes the only voice that fits someone else
        names.sort(key=lambda n: (self.profiles[n].presentation == "any", ))
        todo = []
        for n in names:
            p = self.profiles[n]
            cur = p.voices.get(engine.id)
            src = p.voice_sources.get(engine.id, "")
            keep = only_missing and cur in by_id and (
                src == "user" or self.fits(p, by_id.get(cur), strict_age=src == "auto"))
            if keep:
                uses[cur] = uses.get(cur, 0) + 1
            else:
                todo.append(n)
        for n in todo:
            p = self.profiles[n]
            vid = self.best_voice(voices, p, uses)
            if vid:
                p.voices[engine.id] = vid
                p.voice_sources[engine.id] = "auto"
                uses[vid] = uses.get(vid, 0) + 1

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
                uses: dict[str, int] = {}
                for pp in list(self.profiles.values()) + [self.narrator]:
                    u = pp.voices.get(engine.id)
                    if u:
                        uses[u] = uses.get(u, 0) + 1
                vid = self.best_voice(engine.list_voices(), p, uses)
                if vid:
                    p.voices[engine.id] = vid
                    p.voice_sources[engine.id] = "auto"
            vid = p.voices.get(engine.id) or engine.default_voice(p.presentation)
        return vid

    def set_voice(self, speaker: str, engine_id: str, voice_id: str, source: str = "user") -> None:
        p = self.profile(speaker)
        p.voices[engine_id] = voice_id
        p.voice_sources[engine_id] = source

    def apply_voice_to_all(self, engine_id: str, voice_id: str, include_narrator: bool = False) -> None:
        for p in self.profiles.values():
            p.voices[engine_id] = voice_id
            p.voice_sources[engine_id] = "user"
        if include_narrator:
            self.narrator.voices[engine_id] = voice_id
            self.narrator.voice_sources[engine_id] = "user"
