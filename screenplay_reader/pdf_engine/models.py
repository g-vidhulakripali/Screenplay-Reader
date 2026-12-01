"""Geometry-aware text primitives extracted from a PDF.

These types deliberately know nothing about screenplays or speech; they only
describe *where* text lives on a page so later stages can keep a mapping from
spoken words back to PDF coordinates.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(eq=False)
class Word:
    text: str
    page: int
    x0: float
    y0: float
    x1: float
    y1: float
    line_id: int = -1  # global index of the owning Line
    index: int = -1  # global word index within the document
    style: str = ""  # typographic emphasis: any of "i" (italic), "b" (bold), "u" (underlined)

    @property
    def rect(self) -> tuple[float, float, float, float]:
        return (self.x0, self.y0, self.x1, self.y1)

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"Word({self.text!r}, p{self.page}, {self.x0:.0f},{self.y0:.0f})"


@dataclass(eq=False)
class Line:
    page: int
    words: list[Word] = field(default_factory=list)
    index: int = -1  # global line index within the document

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def x0(self) -> float:
        return min(w.x0 for w in self.words)

    @property
    def x1(self) -> float:
        return max(w.x1 for w in self.words)

    @property
    def y0(self) -> float:
        return min(w.y0 for w in self.words)

    @property
    def y1(self) -> float:
        return max(w.y1 for w in self.words)

    @property
    def height(self) -> float:
        return max(1.0, self.y1 - self.y0)

    @property
    def y_center(self) -> float:
        return (self.y0 + self.y1) / 2.0

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"Line(p{self.page}, x={self.x0:.0f}, y={self.y0:.0f}, {self.text!r})"


@dataclass
class PageText:
    """All lines of one page plus page geometry."""

    page: int
    width: float
    height: float
    lines: list[Line] = field(default_factory=list)
    ocr_used: bool = False
