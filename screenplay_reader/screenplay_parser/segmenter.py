"""Blocks -> playable sentences (segments) with per-word spoken forms.

Each :class:`SpokenWord` pairs the original PDF word (for highlighting) with
the string actually sent to the TTS engine. Words that are displayed but not
read (scene numbers, inline "(beat)", stripped camera prefixes) get ``say=""``
so they are never highlighted as spoken.
"""
from __future__ import annotations

import re

from ..emotion_engine import (Emotion, emotion_from_direction, infer_emotion,
                              infer_narration_emotion)
from ..pdf_engine.models import Word
from .models import NARRATOR, Block, BlockType, ParseOptions, Segment, SpokenWord
from .patterns import (ABBREVIATIONS, ACRONYMS, CAMERA_LINE_RE, CAMERA_MOVE_RE,
                       CAMERA_PREFIX_RE, SENTENCE_END_RE)

_DASHES = {"-", "--", "---", "–", "—", "––", "——"}
_QUOTE_MAP = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"'})
MAX_SENTENCE_WORDS = 40


def _alnum(s: str) -> bool:
    return any(c.isalnum() for c in s)


def speakable(text: str, names: set[str]) -> str:
    """Spoken form of a single displayed word."""
    t = text.translate(_QUOTE_MAP)
    if t in _DASHES:
        return ","
    t = t.replace("&", "and")
    t = re.sub(r"(?<=\w)(?:--|—|–)(?=\w)", ", ", t)
    t = re.sub(r"(?:--|—|–)$", ",", t)
    t = re.sub(r"^(?:--|—|–)", "", t)
    core = re.sub(r"'[sS]$", "", re.sub(r"[^A-Za-z']", "", t))  # ignore a possessive 's
    if len(core) >= 2 and core.isupper():
        bare = core.replace("'", "")
        name_hit = bare in names or any(bare == n.replace(" ", "") for n in names)
        is_acronym = bare in ACRONYMS or (len(bare) <= 3 and not re.search(r"[AEIOUY]", bare))
        if name_hit or not is_acronym:
            t = re.sub(r"[A-Za-z][A-Za-z']*", lambda m: m.group(0).capitalize(), t)
    return t


_PREFIX_SAYS = {"INT./EXT": "Interior, exterior.", "INT/EXT": "Interior, exterior.",
                "I/E": "Interior, exterior.", "EXT./INT": "Exterior, interior.",
                "EXT/INT": "Exterior, interior.", "INT": "Interior.", "EXT": "Exterior.",
                "EST": "Establishing.", "INTERIOR": "Interior.", "EXTERIOR": "Exterior."}


def scene_heading_says(words: list[Word], read_prefix: bool = False) -> list[str]:
    """Spoken forms for a scene heading. The INT./EXT. prefix is silent unless
    ``read_prefix``; location and time of day are always read."""
    says: list[str] = []
    n = len(words)
    in_prefix = True
    for i, w in enumerate(words):
        t = w.text.translate(_QUOTE_MAP)
        up = t.upper().rstrip(".:")
        if (i == 0 or i == n - 1) and re.fullmatch(r"\d+[A-Z]{0,2}\.?", t):
            says.append("")  # production scene number
        elif in_prefix and (up in _PREFIX_SAYS or up in {"/", ""}):
            says.append(_PREFIX_SAYS.get(up, "") if read_prefix else "")
        elif t in _DASHES:
            in_prefix = False
            says.append("")
            for j in range(len(says) - 2, -1, -1):
                if says[j]:
                    if not says[j].endswith((".", ",")):
                        says[j] += "."
                    break
        else:
            in_prefix = False
            says.append(t.capitalize() if t.isupper() else t)
    for j in range(len(says) - 1, -1, -1):
        if says[j]:
            if not says[j].endswith((".", "!", "?")):
                says[j] = says[j].rstrip(",") + "."
            break
    return says


def ends_sentence(words: list[SpokenWord], i: int) -> bool:
    t = words[i].word.text.translate(_QUOTE_MAP)
    if not SENTENCE_END_RE.search(t):
        return False
    low = t.lower().strip("\"')(")
    if low in ABBREVIATIONS or re.fullmatch(r"[A-Z]\.", t) or re.fullmatch(r"(?:[A-Z]\.){2,}", t):
        return False
    if t.endswith(("...", "…")) and i + 1 < len(words):
        nxt = words[i + 1].word.text.lstrip("\"'(")
        if nxt[:1].islower():
            return False
    return True


def split_sentences(words: list[SpokenWord]) -> list[list[SpokenWord]]:
    out: list[list[SpokenWord]] = []
    cur: list[SpokenWord] = []
    for i, sw in enumerate(words):
        cur.append(sw)
        if ends_sentence(words, i):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    # Very long sentences are split at clause punctuation to keep latency low.
    final: list[list[SpokenWord]] = []
    for s in out:
        while len(s) > MAX_SENTENCE_WORDS:
            cut = None
            for j in range(len(s) // 2, len(s) - 5):
                if s[j].word.text.endswith((";", ":", ",")):
                    cut = j + 1
                    break
            if cut is None:
                for j in range(len(s) // 2, 5, -1):
                    if s[j].word.text.endswith((";", ":", ",")):
                        cut = j + 1
                        break
            if cut is None:
                break
            final.append(s[:cut])
            s = s[cut:]
        final.append(s)
    return final


def is_complete(sentence: list[SpokenWord]) -> bool:
    return bool(sentence) and ends_sentence(sentence, len(sentence) - 1)


def strip_camera_prefix(sentence: list[SpokenWord]) -> list[SpokenWord] | None:
    """Silence camera language at the start of an action sentence.

    Returns the sentence (with prefix words silenced) or ``None`` if nothing
    story-relevant remains (pure technical direction)."""
    text = " ".join(sw.word.text for sw in sentence)
    if CAMERA_MOVE_RE.search(text):
        return None
    letters = [c for c in text if c.isalpha()]
    if letters and all(c.isupper() for c in letters) and CAMERA_LINE_RE.match(text):
        m = CAMERA_PREFIX_RE.match(text)
        if not m or not _alnum(text[m.end():]):
            return None
    m = CAMERA_PREFIX_RE.match(text)
    if not m:
        return sentence
    cut = m.end()
    pos = 0
    first_kept = None
    for i, sw in enumerate(sentence):
        end = pos + len(sw.word.text)
        if end <= cut:
            sw.say = ""
        elif first_kept is None:
            first_kept = i
        pos = end + 1
    remaining = [sw for sw in sentence if sw.say and _alnum(sw.say)]
    if len(remaining) < 2:
        return None
    if first_kept is not None and sentence[first_kept].say:
        s = sentence[first_kept].say
        sentence[first_kept].say = s[:1].upper() + s[1:]
    return sentence


def mark_emphasis(words: list[SpokenWord], names: set[str]) -> None:
    """Flag words the writer emphasised: underlined, italic or bold text, and
    ALL-CAPS words inside otherwise normal-case text ("I said NO."). Character
    names and acronyms are not emphasis. If most of a block is styled (e.g. a
    bold scene), styling carries no emphasis."""
    spoken = [sw for sw in words if sw.say and _alnum(sw.say)]
    if not spoken:
        return
    styled = sum(1 for sw in spoken if sw.word.style)
    style_counts = styled <= 0.6 * len(spoken)
    alpha = [re.sub(r"[^A-Za-z]", "", sw.word.text) for sw in spoken]
    alpha = [a for a in alpha if len(a) >= 2]
    caps_share = sum(a.isupper() for a in alpha) / max(1, len(alpha))
    for sw in spoken:
        core = re.sub(r"'[sS]$", "", re.sub(r"[^A-Za-z']", "", sw.word.text))
        bare = core.replace("'", "")
        if style_counts and sw.word.style:
            sw.emphasis = True
        elif (len(bare) >= 2 and bare.isupper() and caps_share < 0.5 and bare not in names
              and bare not in ACRONYMS):
            sw.emphasis = True


def _silence_inline_parentheticals(words: list[SpokenWord]) -> str | None:
    """Silence ``(beat)``-style asides inside dialogue; return the last direction text."""
    depth = 0
    direction: list[str] = []
    last = None
    for sw in words:
        t = sw.word.text
        opens, closes = t.count("("), t.count(")")
        if depth > 0 or opens:
            sw.say = ""
            direction.append(t)
        depth += opens - closes
        if depth <= 0 and direction:
            last = " ".join(direction)
            direction = []
            depth = 0
    return last


_NAME_SKIP = {"DR", "DR.", "MR", "MR.", "MRS", "MRS.", "MS", "MS.", "THE", "OLD", "YOUNG", "MISS"}


def action_context(action_text: str, speaker: str,
                   names: set[str] | None = None) -> tuple[Emotion, str] | None:
    """Emotion for a speech from the action line just before it, when that
    line is about the speaker: "Antonio slams his fist on the table." makes
    ANTONIO's next lines angry. Uses the action vocabulary and -ly adverbs
    ("he says nervously"); sentences about someone else are ignored."""
    if not action_text or not speaker:
        return None
    tokens = [t for t in re.split(r"\s+", speaker) if t.upper() not in _NAME_SKIP and len(t) >= 3]
    if not tokens:
        return None
    sentences = re.split(r"(?<=[.!?])\s+", action_text)
    for sent in reversed(sentences):  # the sentence nearest to the speech first
        if not any(re.search(r"\b" + re.escape(t) + r"\b", sent, re.IGNORECASE) for t in tokens):
            continue
        emo, _conf = infer_narration_emotion(sent)
        if emo == Emotion.NEUTRAL:
            adverbs = " ".join(w for w in re.findall(r"[A-Za-z]+ly\b", sent))
            emo = emotion_from_direction(adverbs) or Emotion.NEUTRAL
        if emo != Emotion.NEUTRAL:
            return emo, sent.strip()
    # Otherwise carry the atmosphere of the moment just before the speech
    # ("Earth EXPLODES in fire." -> the next line is spoken intensely).
    others = {n for n in (names or set()) if len(n) >= 3 and n not in _NAME_SKIP
              and n.upper() not in {t.upper() for t in tokens}}
    for sent in reversed(sentences[-2:]):
        if any(re.search(r"\b" + re.escape(n) + r"\b", sent, re.IGNORECASE) for n in others):
            continue  # that moment belongs to another character ("Justin SCREAMS.")
        emo, _conf = infer_narration_emotion(sent)
        if emo == Emotion.NEUTRAL:
            adverbs = " ".join(re.findall(r"[A-Za-z]+ly\b", sent))
            emo = emotion_from_direction(adverbs) or Emotion.NEUTRAL
        if emo in _CARRIED_MOODS:
            return emo, sent.strip()
    return None


_CARRIED_MOODS = {Emotion.SUSPENSEFUL, Emotion.FEARFUL, Emotion.EXCITED, Emotion.SAD, Emotion.ANGRY}


def build_segments(blocks: list[Block], options: ParseOptions, names: set[str]) -> list[Segment]:
    segments: list[Segment] = []
    carry: dict | None = None  # unfinished sentence waiting for the next page
    speech_emotion: Emotion | None = None
    speech_direction = ""
    last_action = ""  # most recent action text in this scene
    speech_context: tuple[Emotion, str] | None = None  # emotion implied by that action
    speeches_since_action = 0

    def emit(kind: str, speaker: str, sentence: list[SpokenWord], block: Block, n: int,
             explicit: Emotion | None = None, direction: str = "") -> None:
        if not any(sw.say and _alnum(sw.say) for sw in sentence):
            return
        seg = Segment(index=len(segments), key=f"{block.id}#s{n}", kind=kind, speaker=speaker,
                      words=sentence, block_id=block.id, scene_index=block.scene_index,
                      explicit_emotion=explicit, explicit_direction=direction)
        if options.infer_emotions and explicit is None and kind in ("dialogue", "narration"):
            infer = infer_emotion if kind == "dialogue" else infer_narration_emotion
            emo, conf = infer(seg.speak_text)
            if kind == "dialogue" and speech_context is not None and conf < 0.45:
                # what the action says about the speaker beats a weak guess from the words
                seg.inferred_emotion, seg.inferred_note = speech_context[0], speech_context[1]
            elif emo != Emotion.NEUTRAL and conf > 0:
                seg.inferred_emotion = emo
        segments.append(seg)

    def flush_carry() -> None:
        nonlocal carry
        if carry:
            emit(carry["kind"], carry["speaker"], carry["words"], carry["block"], carry["n"],
                 carry.get("explicit"), carry.get("direction", ""))
        carry = None

    for block in blocks:
        bt = block.type
        if bt == BlockType.FURNITURE:
            continue
        if bt == BlockType.TITLE:
            if not options.read_title_page:
                continue
            bt = BlockType.ACTION
        if bt == BlockType.CHARACTER:
            exts = (block.extension or "")
            emo = None
            for ext in re.findall(r"\(([^)]*)\)", exts):
                emo = emotion_from_direction(ext) or emo
            speech_emotion = emo
            speech_direction = exts if emo else ""
            speeches_since_action += 1
            if speeches_since_action > 3:  # the moment has passed
                last_action = ""
            speech_context = action_context(last_action, block.character or "", names)
            # Same speaker continuing after a page break keeps the carry.
            if carry and not (carry["kind"] == "dialogue" and carry["speaker"] == block.character
                              and block.page > carry["block"].page):
                flush_carry()
            continue
        if bt == BlockType.PARENTHETICAL:
            emo = emotion_from_direction(block.text)
            if emo is not None:
                speech_emotion = emo
                speech_direction = block.text
            if options.read_parentheticals:
                flush_carry()
                words = [SpokenWord(w, speakable(w.text, names).strip("()")) for w in block.words]
                emit("parenthetical", NARRATOR, words, block, 0)
            continue
        if bt not in (BlockType.SCENE_HEADING, BlockType.ACTION, BlockType.DIALOGUE):
            if bt not in (BlockType.TRANSITION, BlockType.CAMERA, BlockType.IGNORED):
                flush_carry()
            continue
        if bt == BlockType.SCENE_HEADING:
            flush_carry()
            speech_emotion = None
            last_action, speech_context = "", None
            if options.read_scene_headings:
                says = scene_heading_says(block.words, options.read_scene_prefix)
                emit("scene", NARRATOR, [SpokenWord(w, s) for w, s in zip(block.words, says)], block, 0)
            continue

        kind = "dialogue" if bt == BlockType.DIALOGUE else "narration"
        speaker = (block.character or "UNKNOWN") if kind == "dialogue" else NARRATOR
        words = [SpokenWord(w, speakable(w.text, names)) for w in block.words]
        if kind == "dialogue":
            inline = _silence_inline_parentheticals(words)
        mark_emphasis(words, names)
        if kind == "dialogue":
            inline_emo = emotion_from_direction(inline) if inline else None
            if inline_emo:
                speech_emotion, speech_direction = inline_emo, inline
        else:
            speech_emotion = None
            last_action = block.text
            speeches_since_action = 0
        explicit = speech_emotion if kind == "dialogue" else None
        direction = speech_direction if explicit else ""

        if carry and carry["kind"] == kind and carry["speaker"] == speaker and \
                block.page > carry["block"].page:
            words = carry["words"] + words
            first_block, n0 = carry["block"], carry["n"]
            carry = None
        else:
            flush_carry()
            first_block, n0 = block, 0

        sentences = split_sentences(words)
        for k, sent in enumerate(sentences):
            owner = first_block if k == 0 else block
            n = n0 if k == 0 else k
            if kind == "narration":
                sent = strip_camera_prefix(sent)
                if sent is None:
                    continue
            if k == len(sentences) - 1 and not is_complete(sent):
                carry = {"kind": kind, "speaker": speaker, "words": sent, "block": owner, "n": n,
                         "explicit": explicit, "direction": direction}
                continue
            emit(kind, speaker, sent, owner, n, explicit, direction)
    flush_carry()
    for i, s in enumerate(segments):
        s.index = i
    return segments
