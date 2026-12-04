"""Screenplay structure produced by the parser.

Every spoken word keeps a reference to its source :class:`Word`, so the PDF
page number and coordinates are always available for highlighting.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from ..emotion_engine import Emotion, EmotionSource
from ..pdf_engine.models import Line, Word

NARRATOR = "__NARRATOR__"


class BlockType(str, Enum):
    TITLE = "title page"
    SCENE_HEADING = "scene heading"
    ACTION = "action"
    CHARACTER = "character"
    PARENTHETICAL = "parenthetical"
    DIALOGUE = "dialogue"
    TRANSITION = "transition"
    CAMERA = "camera direction"
    FURNITURE = "page furniture"  # page numbers, headers, footers, (MORE) …
    IGNORED = "ignored"  # user chose "do not read"

    @property
    def label(self) -> str:
        return self.value.capitalize()


#: block types that may be (partly) spoken
READABLE_TYPES = {BlockType.SCENE_HEADING, BlockType.ACTION, BlockType.DIALOGUE,
                  BlockType.PARENTHETICAL}
#: types a user may assign in the Script Inspector
USER_ASSIGNABLE_TYPES = [BlockType.ACTION, BlockType.DIALOGUE, BlockType.SCENE_HEADING,
                         BlockType.PARENTHETICAL, BlockType.CHARACTER, BlockType.TRANSITION,
                         BlockType.CAMERA, BlockType.IGNORED]


@dataclass(eq=False)
class Block:
    id: str
    type: BlockType
    lines: list[Line]
    confidence: float = 0.9
    character: str | None = None  # for CHARACTER / DIALOGUE / PARENTHETICAL
    extension: str | None = None  # e.g. "V.O." or "ANGRILY" for cues
    note: str = ""  # why the block was classified this way
    scene_index: int = -1
    overridden: bool = False

    @property
    def text(self) -> str:
        return " ".join(ln.text for ln in self.lines)

    @property
    def page(self) -> int:
        return self.lines[0].page if self.lines else 0

    @property
    def words(self) -> list[Word]:
        return [w for ln in self.lines for w in ln.words]


@dataclass(eq=False)
class SpokenWord:
    word: Word
    say: str  # text sent to the TTS engine ("" = displayed but not spoken)
    emphasis: bool = False  # stressed when spoken (underline/italic/bold/CAPS in the script)


@dataclass(eq=False)
class Segment:
    """One playable sentence."""

    index: int
    key: str  # stable id, e.g. "p3_l120#s1"
    kind: str  # 'dialogue' | 'narration' | 'scene' | 'parenthetical'
    speaker: str  # character name or NARRATOR
    words: list[SpokenWord]
    block_id: str
    scene_index: int
    explicit_emotion: Emotion | None = None  # from the screenplay itself
    explicit_direction: str = ""  # the instruction text it came from
    inferred_emotion: Emotion | None = None  # optional rule-based inference
    inferred_note: str = ""  # e.g. the action line an emotion was taken from
    user_emotion: Emotion | None = None  # user override

    def resolve_emotion(self, character_default: Emotion | None = None,
                        use_inferred: bool = True) -> tuple[Emotion, EmotionSource]:
        if self.user_emotion is not None:
            return self.user_emotion, EmotionSource.USER
        if self.explicit_emotion is not None:
            return self.explicit_emotion, EmotionSource.EXPLICIT
        if character_default is not None and character_default != Emotion.NEUTRAL:
            return character_default, EmotionSource.CHARACTER
        if use_inferred and self.inferred_emotion is not None:
            return self.inferred_emotion, EmotionSource.INFERRED
        return Emotion.NEUTRAL, EmotionSource.NONE

    @property
    def page(self) -> int:
        return self.words[0].word.page if self.words else 0

    @property
    def display_text(self) -> str:
        return " ".join(sw.word.text for sw in self.words)

    @property
    def speak_text(self) -> str:
        return " ".join(sw.say for sw in self.words if sw.say)


@dataclass
class Scene:
    index: int
    heading: str
    page: int
    first_segment: int = -1


@dataclass
class CharacterInfo:
    name: str
    line_count: int = 0
    first_page: int = 0
    aliases: set[str] = field(default_factory=set)
    pronoun_hint: str = "any"  # 'female' | 'male' | 'neutral' | 'any'
    age_years: float | None = None  # from the script's description, if any
    age_band: str = ""  # 'child' | 'younger' | 'adult' | 'mature' | 'older' | ''
    casting_note: str = ""  # why: e.g. 'male (“his” in “40s, a desert goblin…”); mature ~45'
    casting_sure: bool = False

    @property
    def casting_hint(self) -> dict:
        return {"presentation": self.pronoun_hint, "age": self.age_band,
                "note": self.casting_note, "sure": self.casting_sure}


@dataclass
class Script:
    page_count: int
    blocks: list[Block]
    segments: list[Segment]
    scenes: list[Scene]
    characters: dict[str, CharacterInfo]
    warnings: list[str] = field(default_factory=list)
    ocr_used: bool = False

    def block_by_id(self, block_id: str) -> Block | None:
        for b in self.blocks:
            if b.id == block_id:
                return b
        return None

    def scene_for_segment(self, seg_index: int) -> Scene | None:
        if not self.segments or not self.scenes:
            return None
        sc = self.segments[seg_index].scene_index
        return self.scenes[sc] if 0 <= sc < len(self.scenes) else None


@dataclass
class ParseOptions:
    read_scene_headings: bool = True
    read_scene_prefix: bool = False  # say "Interior/Exterior" for INT./EXT.
    read_parentheticals: bool = False
    read_title_page: bool = False
    infer_emotions: bool = True


@dataclass
class ParseOverrides:
    """User corrections, persisted per document (see storage)."""

    block_types: dict[str, str] = field(default_factory=dict)  # block id -> BlockType value
    block_characters: dict[str, str] = field(default_factory=dict)  # block id -> name
    renames: dict[str, str] = field(default_factory=dict)  # detected name -> canonical
    segment_emotions: dict[str, str] = field(default_factory=dict)  # segment key -> Emotion

    def to_dict(self) -> dict:
        return {"block_types": self.block_types, "block_characters": self.block_characters,
                "renames": self.renames, "segment_emotions": self.segment_emotions}

    @classmethod
    def from_dict(cls, data: dict | None) -> "ParseOverrides":
        data = data or {}
        return cls(block_types=dict(data.get("block_types", {})),
                   block_characters=dict(data.get("block_characters", {})),
                   renames=dict(data.get("renames", {})),
                   segment_emotions=dict(data.get("segment_emotions", {})))
