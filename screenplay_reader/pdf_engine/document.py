"""PDF loading, rendering and word extraction (PyMuPDF).

A :class:`PdfDocument` is *not* thread-safe (PyMuPDF documents are not), so
the UI and background workers each open their own instance of the same file.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
from pathlib import Path

try:  # PyMuPDF >= 1.24 exposes the ``pymupdf`` name; older builds only ``fitz``.
    import pymupdf as fitz
except ImportError:  # pragma: no cover
    import fitz  # type: ignore

from .models import Line, PageText, Word

log = logging.getLogger(__name__)


class PdfError(Exception):
    """Base class for user-facing PDF problems."""


class InvalidPdfError(PdfError):
    pass


class EncryptedPdfError(PdfError):
    pass


class ScannedPdfError(PdfError):
    """Raised when a PDF has no text layer and OCR is unavailable."""


def file_fingerprint(path: str | os.PathLike) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def find_tessdata() -> str | None:
    """Locate a Tesseract ``tessdata`` folder for optional offline OCR."""
    candidates = []
    if os.environ.get("TESSDATA_PREFIX"):
        candidates.append(Path(os.environ["TESSDATA_PREFIX"]))
    exe = shutil.which("tesseract")
    if exe:
        candidates.append(Path(exe).parent / "tessdata")
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                 os.environ.get("LOCALAPPDATA", "")):
        if base:
            candidates.append(Path(base) / "Tesseract-OCR" / "tessdata")
            candidates.append(Path(base) / "Programs" / "Tesseract-OCR" / "tessdata")
    for c in candidates:
        if c.is_dir() and any(c.glob("eng.traineddata")):
            return str(c)
    return None


class PdfDocument:
    def __init__(self, path: str | os.PathLike, password: str | None = None):
        self.path = str(path)
        if not os.path.isfile(self.path):
            raise InvalidPdfError(f"File not found: {self.path}")
        try:
            self._doc = fitz.open(self.path)
        except Exception as exc:  # PyMuPDF raises several types for bad files
            raise InvalidPdfError(f"This file could not be opened as a PDF ({exc}).") from exc
        if not self._doc.is_pdf:
            self._doc.close()
            raise InvalidPdfError("The selected file is not a PDF document.")
        if self._doc.needs_pass:
            if not password or not self._doc.authenticate(password):
                self._doc.close()
                raise EncryptedPdfError(
                    "This PDF is password-protected. Enter the password to open it.")
        if self._doc.page_count == 0:
            self._doc.close()
            raise InvalidPdfError("The PDF contains no pages.")
        self.password = password
        self._fingerprint: str | None = None

    # ------------------------------------------------------------------ basics
    def close(self) -> None:
        try:
            self._doc.close()
        except Exception:  # pragma: no cover
            pass

    @property
    def page_count(self) -> int:
        return self._doc.page_count

    @property
    def fingerprint(self) -> str:
        if self._fingerprint is None:
            self._fingerprint = file_fingerprint(self.path)
        return self._fingerprint

    def page_size(self, index: int) -> tuple[float, float]:
        r = self._doc[index].rect
        return (r.width, r.height)

    def render(self, index: int, zoom: float):
        """Render a page to an RGB ``fitz.Pixmap`` at the given zoom."""
        page = self._doc[index]
        return page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)

    # ------------------------------------------------------------- analysis
    def text_word_count(self, index: int) -> int:
        return len(self._doc[index].get_text("words"))

    def looks_scanned(self, sample: int = 6) -> bool:
        """True when sampled pages have images but (almost) no text layer."""
        n = self.page_count
        idxs = sorted({int(i * n / sample) for i in range(min(sample, n))})
        no_text = 0
        for i in idxs:
            page = self._doc[i]
            if len(page.get_text("words")) < 5 and page.get_images(full=False):
                no_text += 1
        return no_text >= max(1, len(idxs) // 2 + 1)

    # ------------------------------------------------------------ extraction
    def extract_page(self, index: int, ocr: bool = False, tessdata: str | None = None) -> PageText:
        page = self._doc[index]
        width, height = page.rect.width, page.rect.height
        textpage = None
        if ocr:
            tessdata = tessdata or find_tessdata()
            if not tessdata:
                raise ScannedPdfError(
                    "This page has no text layer and Tesseract OCR is not installed. "
                    "Install Tesseract (see README) to read scanned screenplays.")
            textpage = page.get_textpage_ocr(language="eng", dpi=300, full=True, tessdata=tessdata)
        raw = page.get_text("words", textpage=textpage)
        lines = build_lines(index, raw, width, height)
        if not ocr:
            try:
                apply_word_styles(page, [w for ln in lines for w in ln.words])
            except Exception:  # styling is a nice-to-have; never break extraction
                log.debug("style detection failed on page %d", index, exc_info=True)
        return PageText(page=index, width=width, height=height, lines=lines, ocr_used=ocr)


def apply_word_styles(page, words: list[Word]) -> None:
    """Mark words that are italic, bold or underlined (screenplay emphasis).

    Italic/bold come from the font of the text span containing the word;
    underlines are thin horizontal vector lines drawn just below a word."""
    spans = []
    for block in page.get_text("dict").get("blocks", []):
        for line in block.get("lines", []):
            for s in line.get("spans", []):
                font = s.get("font", "").lower()
                flags = s.get("flags", 0)
                style = ""
                if flags & 2 or "italic" in font or "oblique" in font:
                    style += "i"
                if flags & 16 or "bold" in font:
                    style += "b"
                if style:
                    spans.append((fitz.Rect(s["bbox"]), style))
    rules = []
    for d in page.get_drawings():
        for item in d.get("items", []):
            if item[0] == "l":
                p1, p2 = item[1], item[2]
                if abs(p1.y - p2.y) < 1.0 and abs(p2.x - p1.x) > 3:
                    rules.append((min(p1.x, p2.x), max(p1.x, p2.x), (p1.y + p2.y) / 2))
            elif item[0] == "re":
                r = item[1]
                if r.height < 2.5 and r.width > 3:
                    rules.append((r.x0, r.x1, (r.y0 + r.y1) / 2))
    for w in words:
        cx, cy = (w.x0 + w.x1) / 2, (w.y0 + w.y1) / 2
        style = ""
        for rect, st in spans:
            if rect.x0 <= cx <= rect.x1 and rect.y0 <= cy <= rect.y1:
                style = st
                break
        width = max(1.0, w.x1 - w.x0)
        for x0, x1, y in rules:
            if w.y1 - 4 <= y <= w.y1 + 4 and (min(x1, w.x1) - max(x0, w.x0)) >= 0.6 * width:
                style += "u"
                break
        w.style = style


_MARGIN_NUMBER_RE = re.compile(r"^\d{1,4}[A-Z]{0,2}\.?$")


def build_lines(page_index: int, raw_words, width: float, height: float) -> list[Line]:
    """Group PyMuPDF word tuples into visual lines sorted in reading order."""
    groups: dict[tuple[int, int], list[Word]] = {}
    for x0, y0, x1, y1, text, block, line, _wno in raw_words:
        text = text.strip()
        if not text:
            continue
        # Ignore anything printed outside the visible page area.
        if x1 < 0 or y1 < 0 or x0 > width or y0 > height:
            continue
        groups.setdefault((block, line), []).append(
            Word(text=text, page=page_index, x0=x0, y0=y0, x1=x1, y1=y1))
    lines = [Line(page=page_index, words=sorted(ws, key=lambda w: w.x0)) for ws in groups.values()]
    lines.sort(key=lambda ln: (ln.y_center, ln.x0))

    # Merge fragments that sit on the same baseline and are close together
    # (e.g. "JOHN" and "(V.O.)" emitted as separate PDF text runs).
    merged: list[Line] = []
    for ln in lines:
        target = None
        is_number = _MARGIN_NUMBER_RE.match(ln.text) is not None
        for prev in ([] if is_number else reversed(merged[-4:])):
            if _MARGIN_NUMBER_RE.match(prev.text):
                continue  # keep margin scene numbers separate
            same_row = abs(prev.y_center - ln.y_center) < 0.45 * min(prev.height, ln.height)
            if not same_row:
                continue
            char_w = max(3.0, (prev.x1 - prev.x0) / max(1, len(prev.text)))
            gap = ln.x0 - prev.x1
            if -char_w < gap < 4.5 * char_w:
                target = prev
                break
        if target is not None:
            target.words.extend(ln.words)
            target.words.sort(key=lambda w: w.x0)
        else:
            merged.append(ln)
    merged.sort(key=lambda ln: (round(ln.y_center / 3.0), ln.x0))
    return merged
