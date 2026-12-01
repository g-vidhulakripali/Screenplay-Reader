"""The cast list: every character with their voice, in one stable table.

Used in three places with the same behaviour:
* the Cast & Voices screen shown when a screenplay is opened,
* the Characters tab (full columns),
* the Reader tab (compact; highlights who is speaking, never rebuilds while reading).
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QStandardItemModel
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDoubleSpinBox, QHBoxLayout,
                               QHeaderView, QLabel, QPushButton, QStyle, QTableWidget,
                               QTableWidgetItem, QToolButton, QWidget)

from ..character_manager import PRESENTATIONS, CharacterManager
from ..emotion_engine import Emotion
from ..screenplay_parser.models import NARRATOR
from ..speech_engine.base import AGE_ORDER

_GROUPS = (("female", "Female voices"), ("male", "Male voices"), ("neutral", "Gender-neutral voices"))
_HILITE = QColor("#3b3222")


_AGE_LABEL = {"younger": "younger", "adult": "adult", "mature": "mature", "older": "older"}


def voice_label(v) -> str:
    lang = {"en-US": "US", "en-GB": "UK"}.get(v.language, v.language)
    parts = [v.name, _AGE_LABEL.get(getattr(v, "age", ""), ""), lang,
             getattr(v, "liveliness", "")]
    return "  ·  ".join(p for p in parts if p)


def sorted_by_age(voices):
    """Younger-sounding first, then by descending pitch (estimated from measurement)."""
    return sorted(voices, key=lambda v: (AGE_ORDER.get(getattr(v, "age", ""), 1),
                                         -getattr(v, "pitch_hz", 0.0), v.name))


def fill_voice_combo(combo: QComboBox, voices, selected: str | None) -> None:
    """Voices grouped female / male / neutral, each sorted younger -> older,
    with non-selectable group headers."""
    combo.blockSignals(True)
    combo.clear()
    combo.setToolTip("Grouped by presentation and sorted from younger- to older-sounding "
                     "(estimated from measured pitch). 'lively' / 'expressive' / 'calm' is the "
                     "measured amount of intonation - lively voices keep narration awake.")
    model = combo.model()
    for gender, title in _GROUPS:
        group = sorted_by_age(v for v in voices if v.gender == gender)
        if not group:
            continue
        combo.addItem(f"— {title}  (younger → older) —")
        if isinstance(model, QStandardItemModel):
            item = model.item(combo.count() - 1)
            item.setEnabled(False)
            item.setForeground(QColor("#9aa3b2"))
        for v in group:
            combo.addItem(voice_label(v), v.id)
    idx = combo.findData(selected)
    combo.setCurrentIndex(idx if idx >= 0 else 1)
    combo.blockSignals(False)


class NoWheelCombo(QComboBox):
    """Ignores the mouse wheel unless it has been clicked (focused), so
    scrolling the cast list never changes a voice by accident."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.setFocusPolicy(Qt.StrongFocus)

    def wheelEvent(self, e):
        if self.hasFocus() and self.view().isVisible():
            super().wheelEvent(e)
        else:
            e.ignore()


class NoWheelSpin(QDoubleSpinBox):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.setFocusPolicy(Qt.StrongFocus)

    def wheelEvent(self, e):
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()


class CastTable(QTableWidget):
    """Voice changes are *pending* until ``save()``; ``reset()`` restores the
    saved voices. Picking a voice asks for a sample to be played."""

    voice_changed = Signal(str, str)  # speaker, voice id - emitted on save()
    voice_tried = Signal(str, str)  # speaker, voice id - play a sample now
    pending_changed = Signal(int)  # number of unsaved voice changes
    profile_changed = Signal(str)  # speaker (speed / pitch / presentation / emotion)
    preview_requested = Signal(str)  # speaker

    def __init__(self, compact: bool = False, parent=None):
        super().__init__(parent)
        self.compact = compact
        cols = (["Character", "Voice", ""] if compact else
                ["Character", "Lines", "Voice", "Presentation", "Speed", "Pitch", "Default emotion", ""])
        self.setColumnCount(len(cols))
        self.setHorizontalHeaderLabels(cols)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(36)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.NoFocus)
        h = self.horizontalHeader()
        h.setStretchLastSection(False)
        self._col = {name: i for i, name in enumerate(cols)}
        self._col["Preview"] = len(cols) - 1
        fixed = {"Lines": 52, "Presentation": 110, "Speed": 84, "Pitch": 84,
                 "Default emotion": 130, "Preview": 40}
        for name, i in self._col.items():
            if name in fixed:
                h.setSectionResizeMode(i, QHeaderView.Fixed)
                self.setColumnWidth(i, fixed[name])
        h.setSectionResizeMode(self._col["Character"], QHeaderView.Interactive)
        self.setColumnWidth(self._col["Character"], 150 if compact else 190)
        h.setSectionResizeMode(self._col["Voice"], QHeaderView.Stretch)
        self.names: list[str] = []
        self.saved: dict[str, str] = {}  # speaker -> saved voice id
        self.pending: dict[str, str] = {}  # speaker -> chosen but unsaved voice id
        self._manager: CharacterManager | None = None
        self._engine = None
        self._current: str | None = None

    # ---------------------------------------------------------------- build
    def populate(self, manager: CharacterManager, line_counts: dict[str, int], engine) -> None:
        self._manager, self._engine = manager, engine
        voices = engine.list_voices() if engine else []
        names = [NARRATOR] + sorted((n for n in manager.profiles if n in line_counts),
                                    key=lambda n: (-line_counts.get(n, 0), n))
        self.names = names
        self.saved = {n: manager.profile(n).voices.get(engine.id, "") for n in names} if engine else {}
        self.pending = {}
        self.setRowCount(len(names))
        for r, name in enumerate(names):
            prof = manager.profile(name)
            label = "Narrator" if name == NARRATOR else name.title()
            item = QTableWidgetItem(label)
            item.setToolTip("Reads action lines and scene headings." if name == NARRATOR else
                            f"{line_counts.get(name, 0)} speeches")
            if name == NARRATOR:
                f = item.font()
                f.setItalic(True)
                item.setFont(f)
            self.setItem(r, self._col["Character"], item)

            vc = NoWheelCombo()
            vc.setMinimumWidth(190)
            fill_voice_combo(vc, voices, prof.voices.get(engine.id) if engine else None)
            vc.currentIndexChanged.connect(lambda _i, n=name, c=vc: self._on_voice(n, c))
            self.setCellWidget(r, self._col["Voice"], vc)

            pv = QToolButton()
            pv.setIcon(self.style().standardIcon(QStyle.SP_MediaVolume))
            pv.setToolTip(f"Hear {label}'s voice")
            pv.clicked.connect(lambda _c=False, n=name, c=vc: self.voice_tried.emit(n, c.currentData()))
            self.setCellWidget(r, self._col["Preview"], pv)

            if self.compact:
                continue
            lines = QTableWidgetItem("" if name == NARRATOR else str(line_counts.get(name, 0)))
            lines.setTextAlignment(Qt.AlignCenter)
            self.setItem(r, self._col["Lines"], lines)

            pres = NoWheelCombo()
            pres.addItems(PRESENTATIONS)
            pres.setCurrentText(prof.presentation)
            pres.setToolTip("Used when voices are auto-assigned. 'any' never assumes a gender.")
            pres.currentTextChanged.connect(lambda t, n=name: self._on_presentation(n, t))
            self.setCellWidget(r, self._col["Presentation"], pres)

            for col, attr, lo, hi, step in (("Speed", "speed", 0.5, 2.0, 0.05),
                                            ("Pitch", "pitch", 0.8, 1.25, 0.02)):
                sp = NoWheelSpin()
                sp.setRange(lo, hi)
                sp.setSingleStep(step)
                sp.setValue(getattr(prof, attr))
                sp.setSuffix("×")
                sp.editingFinished.connect(lambda n=name, a=attr, w=sp: self._set(n, a, w.value()))
                self.setCellWidget(r, self._col[col], sp)

            em = NoWheelCombo()
            for e in Emotion:
                em.addItem(e.label, e.value)
            em.setCurrentIndex(max(0, em.findData(prof.default_emotion)))
            em.activated.connect(lambda _i, n=name, c=em: self._set(n, "default_emotion", c.currentData()))
            self.setCellWidget(r, self._col["Default emotion"], em)
        self.highlight(self._current)
        self.pending_changed.emit(0)

    def selected_speaker(self) -> str | None:
        r = self.currentRow()
        return self.names[r] if 0 <= r < len(self.names) else None

    def highlight(self, speaker: str | None) -> None:
        """Mark who is speaking without rebuilding or scrolling the layout."""
        self._current = speaker
        for r, name in enumerate(self.names):
            it = self.item(r, self._col["Character"])
            if it is None:
                continue
            on = name == speaker
            it.setBackground(_HILITE if on else QColor(0, 0, 0, 0))
            f = it.font()
            f.setBold(on)
            it.setFont(f)
            if on and self.compact:
                self.scrollToItem(it, QAbstractItemView.EnsureVisible)

    # -------------------------------------------------------------- events
    def _on_voice(self, name: str, combo: QComboBox) -> None:
        vid = combo.currentData()
        if not vid or self._engine is None:
            return
        if vid == self.saved.get(name):
            self.pending.pop(name, None)
        else:
            self.pending[name] = vid
        self._mark(name)
        self.pending_changed.emit(len(self.pending))
        self.voice_tried.emit(name, vid)  # let the user hear it right away

    def _mark(self, name: str) -> None:
        r = self.names.index(name)
        it = self.item(r, self._col["Character"])
        combo = self.cellWidget(r, self._col["Voice"])
        label = "Narrator" if name == NARRATOR else name.title()
        if name in self.pending:
            old = self._engine.voice_info(self.saved.get(name, "")) if self._engine else None
            it.setText(f"{label}  ●")
            it.setToolTip(f"Unsaved change - was: {old.name if old else 'none'}. "
                          "Press Save to keep it or Reset to go back.")
            combo.setStyleSheet("QComboBox { border: 1px solid #f0a63a; }")
        else:
            it.setText(label)
            it.setToolTip("Reads action lines and scene headings." if name == NARRATOR else "")
            combo.setStyleSheet("")

    def save(self) -> None:
        """Apply every pending voice change."""
        changes, self.pending = dict(self.pending), {}
        for name, vid in changes.items():
            self.saved[name] = vid
            self._mark(name)
            self.voice_changed.emit(name, vid)
        self.pending_changed.emit(0)

    def reset(self) -> None:
        """Go back to the saved voices."""
        changes, self.pending = dict(self.pending), {}
        for name in changes:
            combo = self.cellWidget(self.names.index(name), self._col["Voice"])
            combo.blockSignals(True)
            idx = combo.findData(self.saved.get(name))
            if idx >= 0:
                combo.setCurrentIndex(idx)
            combo.blockSignals(False)
            self._mark(name)
        self.pending_changed.emit(0)

    def _set(self, name: str, attr: str, value) -> None:
        prof = self._manager.profile(name)
        if getattr(prof, attr) != value:
            setattr(prof, attr, value)
            self.profile_changed.emit(name)

    def _on_presentation(self, name: str, text: str) -> None:
        prof = self._manager.profile(name)
        prof.presentation = text
        prof.presentation_source = "user"
        eng = self._engine
        if eng is not None and text != "any":
            info = eng.voice_info(prof.voices.get(eng.id, ""))
            if info is None or info.gender != text:
                used = {p.voices.get(eng.id) for p in self._manager.profiles.values()}
                used.add(self._manager.narrator.voices.get(eng.id))
                pool = [v for v in eng.list_voices() if v.gender == text]
                pick = next((v.id for v in pool if v.id not in used), pool[0].id if pool else None)
                if pick:
                    combo = self.cellWidget(self.names.index(name), self._col["Voice"])
                    idx = combo.findData(pick)
                    if idx >= 0:
                        combo.setCurrentIndex(idx)  # emits voice_changed
        self.profile_changed.emit(name)

    def set_voice_in_row(self, speaker: str, voice_id: str) -> None:
        """A voice was saved elsewhere: adopt it as this table's saved value."""
        if speaker in self.names:
            self.saved[speaker] = voice_id
            if speaker in self.pending:
                return  # keep this table's own unsaved choice visible
            combo = self.cellWidget(self.names.index(speaker), self._col["Voice"])
            combo.blockSignals(True)
            idx = combo.findData(voice_id)
            if idx >= 0:
                combo.setCurrentIndex(idx)
            combo.blockSignals(False)


class CastChangesBar(QWidget):
    """'Unsaved voice changes' strip with Reset and Save, shown only when needed."""

    def __init__(self, table: CastTable, parent=None):
        super().__init__(parent)
        self.table = table
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 2, 0, 2)
        self.label = QLabel("")
        self.label.setStyleSheet("color: #ffd28a;")
        self.reset_btn = QPushButton("Reset")
        self.reset_btn.setToolTip("Go back to the saved voices")
        self.save_btn = QPushButton("Save voices")
        self.save_btn.setObjectName("primary")
        row.addWidget(self.label, 1)
        row.addWidget(self.reset_btn)
        row.addWidget(self.save_btn)
        self.reset_btn.clicked.connect(table.reset)
        self.save_btn.clicked.connect(table.save)
        table.pending_changed.connect(self._update)
        self._update(0)

    def _update(self, n: int) -> None:
        self.setVisible(n > 0)
        self.label.setText(f"● {n} unsaved voice change{'s' if n != 1 else ''} - "
                           "you heard a sample; Save to keep or Reset to go back.")
