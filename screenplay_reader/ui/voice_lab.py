"""Voice Lab: hear the same sentence in different voices, then apply a voice
to one character, the narrator or everyone."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDoubleSpinBox, QHBoxLayout,
                               QHeaderView, QLabel, QPlainTextEdit, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout)

from ..screenplay_parser.models import NARRATOR


class VoiceLab(QDialog):
    preview = Signal(str, str, float, float)  # text, voice id, speed, pitch
    stop_preview = Signal()
    apply_voice = Signal(str, str)  # speaker (or '*' for all characters), voice id

    def __init__(self, engine, characters: list[str], sample: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Voice Lab — {engine.name}")
        self.resize(640, 560)
        self.engine = engine
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Sentence to compare:"))
        self.text = QPlainTextEdit(sample or "I thought you were gone. Where have you been?")
        self.text.setMaximumHeight(70)
        lay.addWidget(self.text)
        row = QHBoxLayout()
        self.speed = QDoubleSpinBox()
        self.speed.setRange(0.5, 2.0)
        self.speed.setSingleStep(0.05)
        self.speed.setValue(1.0)
        self.speed.setSuffix("×")
        self.pitch = QDoubleSpinBox()
        self.pitch.setRange(0.8, 1.25)
        self.pitch.setSingleStep(0.02)
        self.pitch.setValue(1.0)
        self.pitch.setSuffix("×")
        self.gender = QComboBox()
        self.gender.addItems(["all", "female", "male", "neutral"])
        row.addWidget(QLabel("Speed"))
        row.addWidget(self.speed)
        row.addWidget(QLabel("Pitch"))
        row.addWidget(self.pitch)
        row.addStretch(1)
        row.addWidget(QLabel("Show"))
        row.addWidget(self.gender)
        lay.addLayout(row)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Voice", "Presentation", "Language", "Notes"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        lay.addWidget(self.table, 1)
        hint = QLabel("Double-click a voice to hear it. Select several and press Compare to hear "
                      "them one after another.", objectName="muted")
        lay.addWidget(hint)

        row = QHBoxLayout()
        self.play_btn = QPushButton("Play selected")
        self.play_btn.setObjectName("primary")
        self.compare_btn = QPushButton("Compare selected")
        self.stop_btn = QPushButton("Stop")
        row.addWidget(self.play_btn)
        row.addWidget(self.compare_btn)
        row.addWidget(self.stop_btn)
        row.addStretch(1)
        lay.addLayout(row)

        row = QHBoxLayout()
        self.target = QComboBox()
        self.target.addItem("Narrator", NARRATOR)
        for c in characters:
            self.target.addItem(c.title(), c)
        self.apply_btn = QPushButton("Apply to")
        self.apply_all_btn = QPushButton("Apply to all characters")
        row.addWidget(self.apply_btn)
        row.addWidget(self.target, 1)
        row.addWidget(self.apply_all_btn)
        lay.addLayout(row)
        self.status = QLabel("", objectName="muted")
        lay.addWidget(self.status)

        self._queue: list[str] = []
        self._fill()
        self.gender.currentTextChanged.connect(lambda _t: self._fill())
        self.table.cellDoubleClicked.connect(lambda r, _c: self._play([self._voice_at(r)]))
        self.play_btn.clicked.connect(lambda: self._play(self._selected()[:1]))
        self.compare_btn.clicked.connect(lambda: self._play(self._selected()))
        self.stop_btn.clicked.connect(self._stop)
        self.apply_btn.clicked.connect(self._apply)
        self.apply_all_btn.clicked.connect(lambda: self._selected() and
                                           self.apply_voice.emit("*", self._selected()[0]))

    def _fill(self) -> None:
        g = self.gender.currentText()
        voices = [v for v in self.engine.list_voices() if g == "all" or v.gender == g]
        self.table.setRowCount(len(voices))
        self._voices = voices
        for r, v in enumerate(voices):
            for c, val in enumerate([v.name, v.gender, v.language, v.description]):
                it = QTableWidgetItem(val)
                it.setData(Qt.UserRole, v.id)
                self.table.setItem(r, c, it)

    def _voice_at(self, r: int) -> str:
        return self._voices[r].id

    def _selected(self) -> list[str]:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self._voices[r].id for r in rows]

    def _play(self, ids: list[str]) -> None:
        ids = [i for i in ids if i]
        if not ids:
            self.status.setText("Select a voice first.")
            return
        self._queue = ids[1:]
        self._emit(ids[0])

    def _emit(self, vid: str) -> None:
        info = self.engine.voice_info(vid)
        self.status.setText(f"Playing: {info.label if info else vid}")
        self.preview.emit(self.text.toPlainText().strip(), vid, self.speed.value(), self.pitch.value())

    def on_preview_finished(self) -> None:
        if self._queue:
            self._emit(self._queue.pop(0))
        else:
            self.status.setText("")

    def _stop(self) -> None:
        self._queue = []
        self.stop_preview.emit()
        self.status.setText("")

    def _apply(self) -> None:
        sel = self._selected()
        if not sel:
            self.status.setText("Select a voice first.")
            return
        self.apply_voice.emit(self.target.currentData(), sel[0])
        self.status.setText(f"Applied to {self.target.currentText()} (from the next sentence).")

    def closeEvent(self, e) -> None:
        self._stop()
        super().closeEvent(e)
