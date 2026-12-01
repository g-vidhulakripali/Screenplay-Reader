"""Characters tab: per-character voice configuration, preview and correction."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDoubleSpinBox, QHBoxLayout,
                               QHeaderView, QLabel, QPushButton, QStyle, QTableWidget,
                               QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from ..character_manager import PRESENTATIONS, CharacterManager
from ..emotion_engine import Emotion
from ..screenplay_parser.models import NARRATOR

COLS = ["Character", "Lines", "Presentation", "Voice", "Speed", "Pitch", "Default emotion", ""]


class CharactersPanel(QWidget):
    changed = Signal(str)  # speaker whose profile changed
    preview_requested = Signal(str)  # speaker
    rename_requested = Signal(str)  # speaker
    voice_lab_requested = Signal()
    reassign_requested = Signal()
    apply_all_requested = Signal(str)  # speaker whose voice to copy

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        info = QLabel("Each character has its own voice. Changes apply from the next sentence "
                      "without restarting playback. Presentation filters the voice list; "
                      "'any' never assumes a gender.", objectName="muted")
        info.setWordWrap(True)
        lay.addWidget(info)
        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        h = self.table.horizontalHeader()
        for c in range(len(COLS)):
            h.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.Stretch)
        h.setMinimumSectionSize(36)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.rename_btn = QPushButton("Rename/merge…")
        self.rename_btn.setToolTip("Fix an incorrectly detected name or merge two characters.")
        self.apply_all_btn = QPushButton("Voice → all")
        self.apply_all_btn.setToolTip("Use the selected character's voice for every character.")
        self.reassign_btn = QPushButton("Auto-assign")
        self.reassign_btn.setToolTip("Give every character a distinct voice automatically.")
        self.lab_btn = QPushButton("Voice Lab…")
        self.lab_btn.setObjectName("primary")
        for b in (self.rename_btn, self.apply_all_btn, self.reassign_btn):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.lab_btn)
        lay.addLayout(row)
        self.rename_btn.clicked.connect(lambda: self._selected() and
                                        self.rename_requested.emit(self._selected()))
        self.apply_all_btn.clicked.connect(lambda: self._selected() and
                                           self.apply_all_requested.emit(self._selected()))
        self.reassign_btn.clicked.connect(self.reassign_requested)
        self.lab_btn.clicked.connect(self.voice_lab_requested)
        self._names: list[str] = []
        self._building = False

    def _selected(self) -> str | None:
        r = self.table.currentRow()
        return self._names[r] if 0 <= r < len(self._names) else None

    def populate(self, manager: CharacterManager, line_counts: dict[str, int], engine,
                 hints: dict[str, str]) -> None:
        self._building = True
        voices = engine.list_voices() if engine else []
        names = [NARRATOR] + sorted(manager.profiles, key=lambda n: (-line_counts.get(n, 0), n))
        names = [n for n in names if n == NARRATOR or n in line_counts]
        self._names = names
        self.table.setRowCount(len(names))
        for r, name in enumerate(names):
            prof = manager.profile(name)
            label = "Narrator" if name == NARRATOR else name.title()
            item = QTableWidgetItem(label)
            item.setFlags(item.flags() & ~Qt.ItemIsEditable)
            if name == NARRATOR:
                item.setToolTip("Reads action lines and scene headings.")
            if name != NARRATOR and prof.presentation_source == "script pronouns":
                item.setToolTip(f"Presentation suggested from pronouns in the script ({hints.get(name)}).")
            self.table.setItem(r, 0, item)
            lines = QTableWidgetItem("" if name == NARRATOR else str(line_counts.get(name, 0)))
            lines.setFlags(lines.flags() & ~Qt.ItemIsEditable)
            lines.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(r, 1, lines)

            pres = QComboBox()
            pres.addItems(PRESENTATIONS)
            pres.setCurrentText(prof.presentation)
            pres.currentTextChanged.connect(lambda t, n=name: self._on_presentation(n, t, manager, engine))
            self.table.setCellWidget(r, 2, pres)

            vc = QComboBox()
            self._fill_voices(vc, voices, prof.presentation, prof.voices.get(engine.id) if engine else None)
            vc.activated.connect(lambda _i, n=name, c=vc: self._on_voice(n, c.currentData(), manager, engine))
            self.table.setCellWidget(r, 3, vc)

            sp = QDoubleSpinBox()
            sp.setRange(0.5, 2.0)
            sp.setSingleStep(0.05)
            sp.setValue(prof.speed)
            sp.setSuffix("×")
            sp.editingFinished.connect(lambda n=name, w=sp: self._set_attr(n, "speed", w.value(), manager))
            self.table.setCellWidget(r, 4, sp)

            pt = QDoubleSpinBox()
            pt.setRange(0.8, 1.25)
            pt.setSingleStep(0.02)
            pt.setValue(prof.pitch)
            pt.setSuffix("×")
            pt.setToolTip("Native in Windows SAPI; Kokoro uses a resampling pitch shift.")
            pt.editingFinished.connect(lambda n=name, w=pt: self._set_attr(n, "pitch", w.value(), manager))
            self.table.setCellWidget(r, 5, pt)

            em = QComboBox()
            for e in Emotion:
                em.addItem(e.label, e.value)
            em.setCurrentIndex(max(0, em.findData(prof.default_emotion)))
            em.setEnabled(name != NARRATOR or True)
            em.activated.connect(lambda _i, n=name, c=em: self._set_attr(n, "default_emotion",
                                                                         c.currentData(), manager))
            self.table.setCellWidget(r, 6, em)

            pv = QToolButton()
            pv.setIcon(self.style().standardIcon(QStyle.SP_MediaVolume))
            pv.setToolTip("Preview this voice")
            pv.clicked.connect(lambda _c=False, n=name: self.preview_requested.emit(n))
            self.table.setCellWidget(r, 7, pv)
        self._building = False

    @staticmethod
    def _fill_voices(combo: QComboBox, voices, presentation: str, selected: str | None) -> None:
        combo.clear()
        pool = [v for v in voices if presentation in ("any", v.gender)]
        others = [v for v in voices if v not in pool]
        for v in pool:
            combo.addItem(v.label, v.id)
        if others:
            combo.insertSeparator(combo.count())
            for v in others:
                combo.addItem(v.label, v.id)
        idx = combo.findData(selected)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _on_presentation(self, name, text, manager, engine) -> None:
        if self._building:
            return
        prof = manager.profile(name)
        prof.presentation = text
        prof.presentation_source = "user"
        r = self._names.index(name)
        combo: QComboBox = self.table.cellWidget(r, 3)
        current = prof.voices.get(engine.id) if engine else None
        info = engine.voice_info(current) if engine and current else None
        if engine and (info is None or text not in ("any", info.gender)):
            pool = [v for v in engine.list_voices() if v.gender == text] if text != "any" else []
            used = {p.voices.get(engine.id) for p in manager.profiles.values()} | {
                manager.narrator.voices.get(engine.id)}
            pick = next((v.id for v in pool if v.id not in used), pool[0].id if pool else current)
            if pick:
                prof.voices[engine.id] = pick
        self._fill_voices(combo, engine.list_voices() if engine else [], text,
                          prof.voices.get(engine.id) if engine else None)
        self.changed.emit(name)

    def _on_voice(self, name, voice_id, manager, engine) -> None:
        if self._building or not engine or not voice_id:
            return
        manager.set_voice(name, engine.id, voice_id)
        self.changed.emit(name)

    def _set_attr(self, name, attr, value, manager) -> None:
        if self._building:
            return
        prof = manager.profile(name)
        if getattr(prof, attr) != value:
            setattr(prof, attr, value)
            self.changed.emit(name)
