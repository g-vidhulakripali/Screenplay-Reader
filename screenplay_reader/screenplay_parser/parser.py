"""Screenplay parsing pipeline.

    PDF -> pages of positioned lines -> furniture removal -> line classification
        -> user overrides -> speakers/scenes/characters -> sentence segments

The parser depends only on :mod:`pdf_engine` and :mod:`emotion_engine`; it has
no knowledge of speech synthesis.
"""
from __future__ import annotations

import logging
import re
from typing import Callable

from ..emotion_engine import Emotion
from ..pdf_engine.document import PdfDocument, ScannedPdfError, find_tessdata
from ..pdf_engine.furniture import detect_furniture
from ..pdf_engine.models import PageText
from .classifier import classify, split_cue
from .casting import infer_casting
from .models import (BlockType, CharacterInfo, ParseOptions, ParseOverrides, Scene, Script)
from .segmenter import build_segments

log = logging.getLogger(__name__)

ProgressFn = Callable[[int, int, str], None]


def extract_pages(pdf: PdfDocument, progress: ProgressFn | None = None,
                  ocr: str = "auto") -> tuple[list[PageText], bool, list[str]]:
    """Extract all pages. ``ocr`` is 'auto', 'always' or 'never'."""
    warnings: list[str] = []
    use_ocr = False
    if ocr == "always":
        use_ocr = True
    elif ocr == "auto" and pdf.looks_scanned():
        if find_tessdata():
            use_ocr = True
            warnings.append("This looks like a scanned PDF; offline OCR (Tesseract) was used. "
                            "Check the Script Inspector for recognition errors.")
        else:
            raise ScannedPdfError(
                "This PDF appears to be scanned (it has no text layer). Install the free "
                "Tesseract OCR engine to read it offline - see README 'Scanned PDFs'.")
    pages: list[PageText] = []
    gidx_line = 0
    gidx_word = 0
    total = pdf.page_count
    for i in range(total):
        page = pdf.extract_page(i, ocr=use_ocr)
        for ln in page.lines:
            ln.index = gidx_line
            for w in ln.words:
                w.line_id = gidx_line
                w.index = gidx_word
                gidx_word += 1
            gidx_line += 1
        pages.append(page)
        if progress:
            progress(i + 1, total, "Reading pages")
    if gidx_word == 0:
        warnings.append("No text could be extracted from this PDF.")
    return pages, use_ocr, warnings


def normalise_name(name: str) -> str:
    return re.sub(r"\s+", " ", name.replace("’", "'")).strip().upper()


class ScreenplayParser:
    def __init__(self, options: ParseOptions | None = None, overrides: ParseOverrides | None = None):
        self.options = options or ParseOptions()
        self.overrides = overrides or ParseOverrides()

    def parse_pages(self, pages: list[PageText], ocr_used: bool = False,
                    warnings: list[str] | None = None) -> Script:
        furniture = detect_furniture(pages)
        blocks = classify(pages, furniture)
        ov = self.overrides

        # -- user overrides -------------------------------------------------
        for b in blocks:
            if b.id in ov.block_types:
                try:
                    b.type = BlockType(ov.block_types[b.id])
                    b.overridden = True
                    b.confidence = 1.0
                except ValueError:
                    pass
            if b.type == BlockType.CHARACTER and b.overridden and not b.character:
                b.character, exts = split_cue(b.text)
                b.extension = " ".join(f"({e})" for e in exts) or None

        # -- speakers, scenes, renames ------------------------------------
        scenes: list[Scene] = []
        speaker: str | None = None
        for b in blocks:
            if b.type == BlockType.SCENE_HEADING:
                scenes.append(Scene(index=len(scenes), heading=b.text, page=b.page))
                speaker = None
            if b.type == BlockType.CHARACTER and b.character:
                b.character = normalise_name(b.character)
                b.character = ov.renames.get(b.character, b.character)
                speaker = b.character
            elif b.type in (BlockType.DIALOGUE, BlockType.PARENTHETICAL):
                name = ov.block_characters.get(b.id)
                if name:
                    b.character = normalise_name(name)
                    b.overridden = True
                elif b.character:
                    b.character = ov.renames.get(normalise_name(b.character), normalise_name(b.character))
                else:
                    b.character = speaker
            if b.type == BlockType.DIALOGUE and b.character:
                speaker = b.character
            if b.type in (BlockType.DIALOGUE, BlockType.PARENTHETICAL, BlockType.CHARACTER) \
                    and b.character:
                b.character = ov.renames.get(b.character, b.character)
            b.scene_index = max(0, len(scenes) - 1) if scenes else 0
        if not scenes:
            scenes.append(Scene(index=0, heading="(no scene headings found)", page=0))
        # Blocks before the first heading belong to a synthetic opening scene.
        first_heading = next((i for i, b in enumerate(blocks)
                              if b.type == BlockType.SCENE_HEADING), None)
        if first_heading is not None and any(
                b.type in (BlockType.ACTION, BlockType.DIALOGUE) for b in blocks[:first_heading]):
            scenes.insert(0, Scene(index=0, heading="Opening", page=blocks[0].page))
            for s in scenes[1:]:
                s.index += 1
            seen_heading = False
            for b in blocks:
                if b.type == BlockType.SCENE_HEADING:
                    seen_heading = True
                b.scene_index = (b.scene_index + 1) if seen_heading else 0

        # -- characters -----------------------------------------------------
        characters: dict[str, CharacterInfo] = {}
        for b in blocks:
            if b.type == BlockType.DIALOGUE and b.character:
                info = characters.setdefault(b.character, CharacterInfo(name=b.character,
                                                                        first_page=b.page))
                info.line_count += 1
            if b.type == BlockType.CHARACTER and b.character:
                info = characters.setdefault(b.character, CharacterInfo(name=b.character,
                                                                        first_page=b.page))
        for old, new in ov.renames.items():
            if new in characters:
                characters[new].aliases.add(old)
        _pronoun_hints(blocks, characters)

        names = set(characters) | {n for c in characters.values() for n in c.aliases}
        name_tokens = {tok for n in names for tok in n.split()} | names
        segments = build_segments(blocks, self.options, name_tokens)
        for seg in segments:
            if seg.key in ov.segment_emotions:
                try:
                    seg.user_emotion = Emotion(ov.segment_emotions[seg.key])
                except ValueError:
                    pass
        for sc in scenes:
            sc.first_segment = next((s.index for s in segments if s.scene_index == sc.index), -1)

        warnings = list(warnings or [])
        if not segments:
            warnings.append("No readable dialogue or action was found. Open the Script Inspector "
                            "to correct the classification.")
        uncertain = sum(1 for b in blocks if b.confidence < 0.7 and b.type != BlockType.FURNITURE)
        if uncertain:
            warnings.append(f"{uncertain} block(s) were classified with low confidence; "
                            "review them in the Script Inspector.")
        return Script(page_count=len(pages), blocks=blocks, segments=segments, scenes=scenes,
                      characters=characters, warnings=warnings, ocr_used=ocr_used)

    def parse_pdf(self, path: str, password: str | None = None,
                  progress: ProgressFn | None = None, ocr: str = "auto") -> Script:
        pdf = PdfDocument(path, password)
        try:
            pages, ocr_used, warnings = extract_pages(pdf, progress, ocr)
        finally:
            pdf.close()
        return self.parse_pages(pages, ocr_used, warnings)


def _pronoun_hints(blocks, characters: dict[str, CharacterInfo]) -> None:
    """Suggest (never force) each character's gender presentation and age from
    how the script describes them (see ``casting.py``). The user always makes
    the final choice in the cast list."""
    texts = [b.text for b in blocks if b.type == BlockType.ACTION]
    for name, c in infer_casting(texts, list(characters)).items():
        info = characters[name]
        info.pronoun_hint = c.gender
        info.age_years, info.age_band = c.age_years, c.age_band
        info.casting_note, info.casting_sure = c.note, c.sure
