"""Line classification: turns positioned PDF lines into screenplay blocks.

The classifier combines two independent kinds of evidence so it copes with
format variations instead of relying on one rigid template:

* **layout** – indentation relative to the learned action margin, paragraph
  breaks learned from the document's own line pitch, right alignment;
* **text** – scene-heading prefixes, transition/camera vocabulary, all-caps
  character cues followed by speech, parentheses.

When the PDF has no usable indentation (e.g. everything flush-left), the text
rules alone are used and confidences are lowered so the Script Inspector can
flag the result for review.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from ..pdf_engine.models import Line, PageText
from .models import Block, BlockType
from .patterns import (CAMERA_LINE_RE, CUE_EXTENSION_RE, NAME_CHARS_RE, SCENE_HEADING_RE,
                       TRANSITION_RE)


@dataclass
class Layout:
    margin: float  # x of the action margin
    has_indent: bool  # whether indentation carries meaning in this PDF
    pitch: float  # single-spaced line pitch
    cue_offset: float | None  # median indentation of accepted character cues
    right_edge: float


def _upper_ratio(text: str) -> float:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    return sum(c.isupper() for c in letters) / len(letters)


def split_cue(text: str) -> tuple[str, list[str]]:
    """``"JOHN (V.O.) (CONT'D)"`` -> ``("JOHN", ["V.O.", "CONT'D"])``."""
    extensions = [m.strip() for m in CUE_EXTENSION_RE.findall(text)]
    name = CUE_EXTENSION_RE.sub(" ", text)
    name = re.sub(r"\s+(?:CONT'D|CONT’D|CONTD|CONT\.)\s*$", "", name.strip())
    name = re.sub(r"\s+", " ", name).strip(" :-–")
    return name, extensions


def looks_like_cue_text(text: str) -> bool:
    name, _ = split_cue(text)
    if not name or len(name) > 38 or len(name.split()) > 5:
        return False
    if not any(c.isalpha() for c in name) or _upper_ratio(name) < 1.0:
        return False
    if not NAME_CHARS_RE.match(name):
        return False
    if name.endswith((":", "!", "?", ",")) or (name.endswith(".") and not name.endswith(".O.")
                                                and not re.search(r"\b(?:MR|MRS|MS|DR|ST|JR|SR)\.$", name)):
        return False
    if SCENE_HEADING_RE.match(text) or TRANSITION_RE.match(text) or CAMERA_LINE_RE.match(name):
        return False
    return True


def is_scene_heading(text: str) -> bool:
    return bool(SCENE_HEADING_RE.match(text)) and _upper_ratio(text) > 0.6


def is_transition(text: str, line: Line, layout: Layout) -> bool:
    if _upper_ratio(text) < 0.9:
        return False
    stripped = text.strip()
    if TRANSITION_RE.match(stripped):
        return True
    right_aligned = layout.right_edge - line.x1 < 30 and line.x0 > layout.margin + 200
    return right_aligned and stripped.endswith(":")


def learn_layout(pages: list[PageText], furniture: dict[int, str]) -> Layout:
    body = [ln for p in pages for ln in p.lines if ln.index not in furniture]
    if not body:
        return Layout(margin=72.0, has_indent=False, pitch=12.0, cue_offset=None, right_edge=540.0)

    xs = Counter(round(ln.x0 / 6.0) * 6.0 for ln in body)
    min_count = max(2, int(0.05 * len(body)))
    margin = min((x for x, c in xs.items() if c >= min_count), default=min(xs))
    margin = min((ln.x0 for ln in body if abs(ln.x0 - margin) <= 6), default=margin)
    indented = sum(1 for ln in body if ln.x0 > margin + 25)
    has_indent = indented >= 0.12 * len(body) and len(body) >= 8

    diffs: Counter = Counter()
    for p in pages:
        lines = [ln for ln in p.lines if ln.index not in furniture]
        for a, b in zip(lines, lines[1:]):
            d = b.y_center - a.y_center
            if d > 3:
                diffs[round(d)] += 1
    if diffs:
        top = max(diffs.values())
        pitch = float(min(d for d, c in diffs.items() if c >= max(2, 0.1 * top)))
    else:
        pitch = 1.15 * sorted(ln.height for ln in body)[len(body) // 2]

    right_edge = max(ln.x1 for ln in body)
    return Layout(margin=margin, has_indent=has_indent, pitch=pitch, cue_offset=None,
                  right_edge=right_edge)


def classify(pages: list[PageText], furniture: dict[int, str]) -> list[Block]:
    layout = learn_layout(pages, furniture)
    stream: list[Line] = [ln for p in pages for ln in p.lines]

    def is_new_para(prev: Line | None, ln: Line) -> bool:
        if prev is None or prev.page != ln.page:
            return True
        return (ln.y_center - prev.y_center) > 1.5 * layout.pitch

    body = [ln for ln in stream if ln.index not in furniture]

    # ---- pass 1: candidate character cues ---------------------------------
    candidates: dict[int, float] = {}
    for i, ln in enumerate(body):
        nxt = body[i + 1] if i + 1 < len(body) else None
        if nxt is None or is_new_para(ln, nxt):
            continue
        if not looks_like_cue_text(ln.text):
            continue
        if is_scene_heading(nxt.text):
            continue
        offset = ln.x0 - layout.margin
        if layout.has_indent:
            # speech must be indented and the cue further right than it
            if offset < 40 or nxt.x0 - layout.margin < 20:
                continue
        candidates[ln.index] = offset
    if candidates:
        offs = sorted(candidates.values())
        layout.cue_offset = offs[len(offs) // 2]
    accepted = set()
    for idx, off in candidates.items():
        if layout.has_indent and layout.cue_offset is not None and off < layout.cue_offset - 40:
            continue
        accepted.add(idx)

    # ---- title page --------------------------------------------------------
    title_page = False
    if len(pages) > 1 and pages[0].lines:
        first_body = [ln for ln in pages[0].lines if ln.index not in furniture]
        has_story = any(is_scene_heading(ln.text) or ln.index in accepted
                        or TRANSITION_RE.match(ln.text.strip()) for ln in first_body)
        title_page = not has_story and len(first_body) <= 30

    # ---- pass 2: state machine --------------------------------------------
    blocks: list[Block] = []
    cur: Block | None = None
    in_speech = False
    paren_open = False
    speaker: str | None = None
    prev_body: Line | None = None

    def start(btype: BlockType, ln: Line, conf: float, note: str = "", **kw) -> Block:
        nonlocal cur
        cur = Block(id=f"p{ln.page}_l{ln.index}", type=btype, lines=[ln], confidence=conf,
                    note=note, **kw)
        blocks.append(cur)
        return cur

    for ln in stream:
        text = ln.text.strip()
        if ln.index in furniture:
            blocks.append(Block(id=f"p{ln.page}_l{ln.index}", type=BlockType.FURNITURE, lines=[ln],
                                confidence=0.9, note=furniture[ln.index]))
            continue  # furniture neither breaks nor joins paragraphs
        new_para = is_new_para(prev_body, ln)
        prev_body = ln
        if new_para:
            in_speech = False
            paren_open = False
            cur = None
        offset = ln.x0 - layout.margin

        if title_page and ln.page == 0:
            if cur is not None and cur.type == BlockType.TITLE:
                cur.lines.append(ln)
            else:
                start(BlockType.TITLE, ln, 0.8, "first page has no scenes or dialogue")
            continue

        if in_speech:
            if paren_open or text.startswith("("):
                if cur is not None and cur.type == BlockType.PARENTHETICAL and paren_open:
                    cur.lines.append(ln)
                else:
                    start(BlockType.PARENTHETICAL, ln, 0.9, character=speaker)
                paren_open = text.count("(") > text.count(")") if not paren_open else ")" not in text
                continue
            if layout.has_indent and offset < 15:
                # speech ended without a blank line – unusual, flag it
                in_speech = False
                start(BlockType.ACTION, ln, 0.55, "line at action margin directly after dialogue")
                continue
            if cur is not None and cur.type == BlockType.DIALOGUE:
                cur.lines.append(ln)
            else:
                conf = 0.92 if layout.has_indent else 0.75
                start(BlockType.DIALOGUE, ln, conf, character=speaker)
            continue

        if is_scene_heading(text):
            start(BlockType.SCENE_HEADING, ln, 0.95)
            continue
        if is_transition(text, ln, layout):
            start(BlockType.TRANSITION, ln, 0.9, "technical transition – not read")
            continue
        if ln.index in accepted:
            name, exts = split_cue(text)
            conf = 0.93 if layout.has_indent else 0.65
            start(BlockType.CHARACTER, ln, conf, character=name,
                  extension=" ".join(f"({e})" for e in exts) or None)
            speaker = name
            in_speech = True
            paren_open = False
            continue
        if _upper_ratio(text) >= 0.95 and CAMERA_LINE_RE.match(text):
            if cur is not None and cur.type == BlockType.CAMERA:
                cur.lines.append(ln)
            else:
                start(BlockType.CAMERA, ln, 0.85, "camera direction – not read")
            continue
        if cur is not None and cur.type == BlockType.ACTION:
            cur.lines.append(ln)
            continue
        conf, note = 0.9, ""
        if layout.has_indent and offset > 40:
            conf, note = 0.6, "indented text that is not dialogue"
        elif looks_like_cue_text(text):
            conf, note = 0.6, "all-caps line not followed by dialogue"
        start(BlockType.ACTION, ln, conf, note)
    return blocks
