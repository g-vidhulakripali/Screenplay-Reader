"""Continuous-scroll PDF viewer with sentence and word highlight overlays.

Pages are rendered lazily by PyMuPDF only when visible and kept in a small
LRU cache, so large screenplays do not consume memory for off-screen pages.
"""
from __future__ import annotations

from collections import OrderedDict

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QScrollArea, QWidget

from ..pdf_engine.document import PdfDocument
from .theme import KIND_COLORS

PAGE_GAP = 18
MARGIN = 18
CACHE_PAGES = 8


class PdfCanvas(QWidget):
    clicked = Signal(int, float, float)  # page, x (pt), y (pt)
    read_from = Signal(int)  # global word index ("Read from here")
    copied = Signal(int)  # number of characters copied
    zoom_changed = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.doc: PdfDocument | None = None
        self.zoom = 1.25
        self.sizes: list[tuple[float, float]] = []
        self.offsets: list[float] = []
        self._cache: OrderedDict[tuple[int, float], QPixmap] = OrderedDict()
        self.sentence_rects: list[tuple[int, tuple]] = []
        self.word_rect: tuple[int, tuple] | None = None
        self.block_rects: list[tuple[int, tuple]] = []
        # text selection (drag to select, Ctrl+C / right-click to copy)
        self._words: list = []  # all words sorted by global index
        self._by_page: dict[int, list] = {}
        self._pos: dict[int, int] = {}
        self._sel: tuple[int, int] | None = None  # (first, last) positions in self._words
        self._anchor: int | None = None
        self._press = None
        self._dragging = False
        self.kind = "dialogue"
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_OpaquePaintEvent, False)

    # ----------------------------------------------------------- document
    def set_document(self, doc: PdfDocument | None) -> None:
        self.doc = doc
        self._cache.clear()
        self.sentence_rects, self.word_rect, self.block_rects = [], None, []
        self.sizes = [doc.page_size(i) for i in range(doc.page_count)] if doc else []
        self._relayout()

    def set_zoom(self, zoom: float) -> None:
        zoom = max(0.4, min(4.0, zoom))
        if abs(zoom - self.zoom) < 1e-3:
            return
        self.zoom = zoom
        self._cache.clear()
        self._relayout()
        self.zoom_changed.emit(zoom)

    def _relayout(self) -> None:
        self.offsets = []
        y = MARGIN
        width = 0.0
        for w, h in self.sizes:
            self.offsets.append(y)
            y += h * self.zoom + PAGE_GAP
            width = max(width, w * self.zoom)
        self.setFixedSize(int(width + 2 * MARGIN), int(y + MARGIN) if self.sizes else 200)
        self.update()

    def page_origin(self, i: int) -> QPointF:
        w, _ = self.sizes[i]
        x = (self.width() - w * self.zoom) / 2
        return QPointF(x, self.offsets[i])

    def map_rect(self, page: int, rect: tuple) -> QRectF:
        o = self.page_origin(page)
        x0, y0, x1, y1 = rect
        z = self.zoom
        return QRectF(o.x() + x0 * z, o.y() + y0 * z, (x1 - x0) * z, (y1 - y0) * z)

    def page_at(self, y: float) -> int:
        for i in range(len(self.offsets) - 1, -1, -1):
            if y >= self.offsets[i] - PAGE_GAP / 2:
                return i
        return 0

    # ------------------------------------------------------------ highlights
    def set_highlights(self, sentence: list[tuple[int, tuple]], word: tuple[int, tuple] | None,
                       kind: str = "dialogue") -> None:
        self.sentence_rects, self.word_rect, self.kind = sentence, word, kind
        self.update()

    def set_block_highlight(self, rects: list[tuple[int, tuple]]) -> None:
        self.block_rects = rects
        self.update()

    # ----------------------------------------------------------------- paint
    def _pixmap(self, i: int) -> QPixmap:
        dpr = self.devicePixelRatioF()
        key = (i, round(self.zoom * dpr, 3))
        pm = self._cache.get(key)
        if pm is not None:
            self._cache.move_to_end(key)
            return pm
        pix = self.doc.render(i, self.zoom * dpr)
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(dpr)
        self._cache[key] = pm
        while len(self._cache) > CACHE_PAGES:
            self._cache.popitem(last=False)
        return pm

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.fillRect(event.rect(), QColor("#101216"))
        if not self.doc:
            p.setPen(QColor("#9aa3b2"))
            p.drawText(self.rect(), Qt.AlignCenter, "Open a screenplay PDF to begin (Ctrl+O)")
            return
        p.setRenderHint(QPainter.Antialiasing, True)
        visible = event.rect()
        for i, (w, h) in enumerate(self.sizes):
            o = self.page_origin(i)
            prect = QRectF(o.x(), o.y(), w * self.zoom, h * self.zoom)
            if not prect.intersects(QRectF(visible)):
                continue
            p.fillRect(prect.translated(3, 4), QColor(0, 0, 0, 90))
            try:
                p.drawPixmap(prect.topLeft(), self._pixmap(i))
            except Exception:
                p.fillRect(prect, QColor("white"))
            self._paint_overlays(p, i)

    def _paint_overlays(self, p: QPainter, page: int) -> None:
        base = KIND_COLORS.get(self.kind, KIND_COLORS["dialogue"])
        if self._sel is not None:  # text selection
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(60, 130, 255, 90))
            for r in self._selection_line_rects(page):
                p.drawRect(self.map_rect(page, r).adjusted(-1, -1, 1, 1))
        for pg, r in self.block_rects:
            if pg == page:
                p.setPen(QPen(QColor(90, 169, 255, 220), 2, Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(self.map_rect(pg, r).adjusted(-4, -3, 4, 3), 3, 3)
        p.setPen(Qt.NoPen)
        fill = QColor(base)
        fill.setAlpha(55)
        p.setBrush(fill)
        for pg, r in self.sentence_rects:
            if pg == page:
                p.drawRoundedRect(self.map_rect(pg, r).adjusted(-2, -1, 2, 1), 2, 2)
        if self.word_rect and self.word_rect[0] == page:
            wr = self.map_rect(*self.word_rect).adjusted(-2, -1, 2, 1)
            fill = QColor(base)
            fill.setAlpha(175)
            p.setBrush(fill)
            p.drawRoundedRect(wr, 3, 3)
            p.setPen(QPen(base.darker(140), 1.5))
            p.setBrush(Qt.NoBrush)
            p.drawLine(wr.bottomLeft() + QPointF(1, 1), wr.bottomRight() + QPointF(-1, 1))

    # ------------------------------------------------------------- selection
    def set_words(self, words: list) -> None:
        """All words of the document (needed for selecting and copying text)."""
        self._words = sorted(words, key=lambda w: w.index)
        self._pos = {id(w): k for k, w in enumerate(self._words)}
        self._by_page = {}
        for w in self._words:
            self._by_page.setdefault(w.page, []).append(w)
        self.clear_selection()

    def clear_selection(self) -> None:
        if self._sel is not None:
            self._sel = None
            self.update()

    def has_selection(self) -> bool:
        return self._sel is not None

    def selected_words(self) -> list:
        if self._sel is None:
            return []
        a, b = self._sel
        return self._words[a:b + 1]

    @staticmethod
    def words_to_text(words: list) -> str:
        """Join words, breaking lines where the PDF does (blank line between paragraphs)."""
        out, prev = [], None
        for w in words:
            if prev is not None:
                if w.line_id != prev.line_id:
                    gap = w.y0 - prev.y1
                    new_page = w.page != prev.page
                    out.append("\n\n" if (new_page or gap > 0.8 * (prev.y1 - prev.y0)) else "\n")
                else:
                    out.append(" ")
            out.append(w.text)
            prev = w
        return "".join(out)

    def selected_text(self) -> str:
        return self.words_to_text(self.selected_words())

    def copy_selection(self) -> bool:
        text = self.selected_text()
        if not text:
            return False
        QGuiApplication.clipboard().setText(text)
        self.copied.emit(len(text))
        return True

    def select_page(self, page: int) -> None:
        ws = self._by_page.get(page) or []
        if ws:
            self._sel = (self._pos[id(ws[0])], self._pos[id(ws[-1])])
            self.update()

    def _selection_line_rects(self, page: int) -> list[tuple]:
        lines: dict[int, list] = {}
        for w in self.selected_words():
            if w.page == page:
                lines.setdefault(w.line_id, []).append(w)
        return [(min(w.x0 for w in ws), min(w.y0 for w in ws), max(w.x1 for w in ws),
                 max(w.y1 for w in ws)) for ws in lines.values()]

    def _to_page(self, pos) -> tuple[int, float, float] | None:
        if not self.sizes:
            return None
        i = self.page_at(pos.y())
        o = self.page_origin(i)
        return i, (pos.x() - o.x()) / self.zoom, (pos.y() - o.y()) / self.zoom

    def word_near(self, page: int, x: float, y: float, exact: bool = False):
        """Word under the point, or (unless ``exact``) the nearest word on that page."""
        best, best_d = None, None
        for w in self._by_page.get(page, ()):
            if w.x0 - 2 <= x <= w.x1 + 2 and w.y0 - 2 <= y <= w.y1 + 2:
                return w
            if not exact:
                dy = 0 if w.y0 <= y <= w.y1 else min(abs(y - w.y0), abs(y - w.y1))
                dx = 0 if w.x0 <= x <= w.x1 else min(abs(x - w.x0), abs(x - w.x1))
                d = dy * 4 + dx  # prefer the same line
                if best_d is None or d < best_d:
                    best, best_d = w, d
        return best

    # ----------------------------------------------------------------- mouse
    def mousePressEvent(self, event) -> None:
        if not self.doc or event.button() != Qt.LeftButton:
            return super().mousePressEvent(event)
        self._press = event.position()
        self._dragging = False
        loc = self._to_page(self._press)
        w = self.word_near(*loc) if loc and self._words else None
        self._anchor = self._pos.get(id(w)) if w is not None else None

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        loc = self._to_page(pos)
        over = loc is not None and self.word_near(*loc, exact=True) is not None
        self.setCursor(Qt.IBeamCursor if over else Qt.ArrowCursor)
        if not (event.buttons() & Qt.LeftButton) or self._press is None or self._anchor is None:
            return super().mouseMoveEvent(event)
        if not self._dragging and (pos - self._press).manhattanLength() < 5:
            return
        self._dragging = True
        w = self.word_near(*loc) if loc else None
        if w is not None:
            k = self._pos[id(w)]
            self._sel = (min(self._anchor, k), max(self._anchor, k))
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.LeftButton or self._press is None:
            return super().mouseReleaseEvent(event)
        dragged, self._dragging = self._dragging, False
        self._press = None
        if dragged:
            return  # a selection was made; keep it
        self.clear_selection()
        loc = self._to_page(event.position())
        if loc is not None:
            i, x, y = loc
            w, h = self.sizes[i]
            if 0 <= x <= w and 0 <= y <= h:
                self.clicked.emit(i, x, y)

    def mouseDoubleClickEvent(self, event) -> None:
        loc = self._to_page(event.position())
        w = self.word_near(*loc, exact=True) if loc and self._words else None
        if w is not None:  # select the whole line
            line = [x for x in self._by_page.get(w.page, ()) if x.line_id == w.line_id]
            self._sel = (self._pos[id(line[0])], self._pos[id(line[-1])])
            self.update()

    def contextMenuEvent(self, event) -> None:
        if not self.doc:
            return
        loc = self._to_page(QPointF(event.pos()))
        page = loc[0] if loc else 0
        w = self.word_near(*loc, exact=True) if loc and self._words else None
        menu = QMenu(self)
        a_copy = menu.addAction("Copy\tCtrl+C")
        a_copy.setEnabled(self.has_selection())
        a_page = menu.addAction(f"Copy all text on page {page + 1}")
        a_all = menu.addAction(f"Select all on page {page + 1}")
        menu.addSeparator()
        a_read = menu.addAction("Read from here")
        a_read.setEnabled(w is not None)
        chosen = menu.exec(event.globalPos())
        if chosen is a_copy:
            self.copy_selection()
        elif chosen is a_page:
            text = self.words_to_text(self._by_page.get(page, []))
            if text:
                QGuiApplication.clipboard().setText(text)
                self.copied.emit(len(text))
        elif chosen is a_all:
            self.select_page(page)
        elif chosen is a_read and w is not None:
            self.read_from.emit(w.index)


class PdfView(QScrollArea):
    page_changed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.canvas = PdfCanvas()
        self.setWidget(self.canvas)
        self.setAlignment(Qt.AlignHCenter)
        self.setWidgetResizable(False)
        self.setStyleSheet("QScrollArea { background: #101216; }")
        self.verticalScrollBar().valueChanged.connect(self._emit_page)
        self._last_page = -1

    def set_document(self, doc: PdfDocument | None) -> None:
        self.canvas.set_document(doc)
        self.verticalScrollBar().setValue(0)
        self._emit_page()

    def current_page(self) -> int:
        if not self.canvas.sizes:
            return 0
        return self.canvas.page_at(self.verticalScrollBar().value() + self.viewport().height() / 3)

    def go_to_page(self, i: int) -> None:
        if 0 <= i < len(self.canvas.offsets):
            self.verticalScrollBar().setValue(int(self.canvas.offsets[i] - MARGIN / 2))

    def ensure_visible(self, page: int, rect: tuple, margin: int = 140) -> None:
        if not self.canvas.sizes:
            return
        r = self.canvas.map_rect(page, rect)
        vy = self.verticalScrollBar().value()
        vh = self.viewport().height()
        if r.top() < vy + 60 or r.bottom() > vy + vh - 60:
            target = int(r.center().y() - vh * 0.38)
            self.verticalScrollBar().setValue(max(0, target))
        hx = self.horizontalScrollBar().value()
        vw = self.viewport().width()
        if r.left() < hx or r.right() > hx + vw:
            self.horizontalScrollBar().setValue(int(r.center().x() - vw / 2))

    def set_zoom(self, zoom: float) -> None:
        # keep the same relative position while zooming
        sb = self.verticalScrollBar()
        rel = sb.value() / max(1, self.canvas.height())
        self.canvas.set_zoom(zoom)
        sb.setValue(int(rel * self.canvas.height()))

    def fit_width(self) -> None:
        if not self.canvas.sizes:
            return
        w = max(s[0] for s in self.canvas.sizes)
        self.set_zoom((self.viewport().width() - 2 * MARGIN - 4) / w)

    def _emit_page(self) -> None:
        p = self.current_page()
        if p != self._last_page:
            self._last_page = p
            self.page_changed.emit(p)
