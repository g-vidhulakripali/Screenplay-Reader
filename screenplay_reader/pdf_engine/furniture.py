"""Detection of page furniture: page numbers, running headers/footers,
continuation markers, revision asterisks and margin scene numbers.

The result is a mapping ``line.index -> reason``. Nothing is deleted here; the
parser marks these lines as *not read* and the Script Inspector still shows
them so the user can override a wrong decision.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict

from .models import PageText

TOP_ZONE = 0.09
BOTTOM_ZONE = 0.91
WIDE_TOP_ZONE = 0.13
WIDE_BOTTOM_ZONE = 0.87

PAGE_NUMBER_RE = re.compile(
    r"^(?:page\s*)?[\(\-–\s]*\d{1,4}[a-z]?\.?[\)\-–\s]*(?:(?:of|/)\s*\d{1,4})?$",
    re.IGNORECASE)
CONTINUATION_RE = re.compile(
    r"^\(?\s*(?:MORE|CONTINUED|CONT'D|CONT’D)\s*\)?\s*:?\s*(?:\(\d+\))?$", re.IGNORECASE)
CONTINUED_HEAD_RE = re.compile(r"^(?:\d+[A-Z]?\s+)?CONTINUED:?\s*(?:\(\d+\))?(?:\s+\d+[A-Z]?)?$")
SCENE_NUMBER_RE = re.compile(r"^\d{1,4}[A-Z]{0,2}\.?$")


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\d+", "#", text.lower())).strip()


def detect_furniture(pages: list[PageText]) -> dict[int, str]:
    removed: dict[int, str] = {}
    n_pages = len(pages)

    # --- repeated running headers / footers -------------------------------
    occurrences: dict[str, set[int]] = defaultdict(set)
    for p in pages:
        for ln in p.lines:
            rel_top, rel_bottom = ln.y0 / p.height, ln.y1 / p.height
            if rel_bottom <= WIDE_TOP_ZONE or rel_top >= WIDE_BOTTOM_ZONE:
                occurrences[_normalise(ln.text)].add(p.page)
    threshold = max(2, int(0.3 * n_pages + 0.999))
    repeated = {k for k, v in occurrences.items() if len(v) >= threshold and k.strip("# .")}

    for p in pages:
        if not p.lines:
            continue
        first, last = p.lines[0], p.lines[-1]
        rows = Counter(round(ln.y_center / 3.0) for ln in p.lines)
        for ln in p.lines:
            text = ln.text.strip()
            rel_top, rel_bottom = ln.y0 / p.height, ln.y1 / p.height
            in_zone = rel_bottom <= TOP_ZONE or rel_top >= BOTTOM_ZONE
            in_wide_zone = rel_bottom <= WIDE_TOP_ZONE or rel_top >= WIDE_BOTTOM_ZONE
            reason = None
            if PAGE_NUMBER_RE.match(text) and (in_zone or ln is first or ln is last):
                reason = "page number"
            elif in_wide_zone and _normalise(text) in repeated:
                reason = "repeated header/footer"
            elif CONTINUATION_RE.match(text) or CONTINUED_HEAD_RE.match(text):
                reason = "continuation marker"
            elif not any(ch.isalnum() for ch in text) and len(text) <= 3:
                reason = "formatting artefact"
            elif SCENE_NUMBER_RE.match(text) and rows[round(ln.y_center / 3.0)] > 1:
                reason = "scene number"
            elif SCENE_NUMBER_RE.match(text) and in_wide_zone:
                reason = "page number"
            if reason:
                removed[ln.index] = reason
    return removed
