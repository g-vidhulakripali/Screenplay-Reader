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
    apply_voice = Signal(str, str, float, float)  # speaker ('*' = all), voice id, speed, pitch

    def __init__(self, engine, characters: list[str], sample: str, parent=None,
                 current=None, initial: str | None = None):
        """``current(speaker) -> (voice id, speed, pitch)`` is what that
        character uses now; picking them as the target loads those values."""
        super().__init__(parent)
        self.setWindowTitle(f"Voice Lab — {engine.name}")
        self.resize(660, 600)
        self.engine = engine
        self._current = current
        lay = QVBoxLayout(self)

        row = QHBoxLayout()
        self.target = QComboBox()
        self.target.addItem("Narrator", NARRATOR)
        for c in characters:
            self.target.addItem(c.title(), c)
        row.addWidget(QLabel("<b>Character:</b>"))
        row.addWidget(self.target, 1)
        lay.addLayout(row)
        lay.addWidget(QLabel("Pick the character first - their current voice, speed and pitch are "
                             "loaded below. To keep the same voice and just make it deeper, lower "
                             "Pitch and press Apply.", objectName="muted", wordWrap=True))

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
        self.pitch.setToolTip("Below 1.00 = deeper, above = brighter. 0.90 is clearly lower.")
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
        self.apply_btn = QPushButton("Apply to character")
        self.apply_btn.setObjectName("primary")
        self.apply_btn.setToolTip("Gives the character chosen at the top the highlighted voice "
                                  "AND the speed and pitch set above. Saved immediately.")
        self.apply_all_btn = QPushButton("Apply voice to all characters")
        row.addWidget(self.apply_btn)
        row.addStretch(1)
        row.addWidget(self.apply_all_btn)
        lay.addLayout(row)
        self.status = QLabel("", objectName="muted")
        self.status.setStyleSheet("color: #ffd28a;")
        lay.addWidget(self.status)

        self._queue: list[str] = []
        self._fill()
        self.gender.currentTextChanged.connect(lambda _t: self._fill())
        self.target.currentIndexChanged.connect(lambda _i: self._load_target())
        idx = self.target.findData(initial) if initial else -1
        if idx >= 0:
            self.target.setCurrentIndex(idx)  # loads via the signal
        else:
            self._load_target()
        self.table.cellDoubleClicked.connect(lambda r, _c: self._play([self._voice_at(r)]))
        self.play_btn.clicked.connect(lambda: self._play(self._selected()[:1]))
        self.compare_btn.clicked.connect(lambda: self._play(self._selected()))
        self.stop_btn.clicked.connect(self._stop)
        self.apply_btn.clicked.connect(self._apply)
        self.apply_all_btn.clicked.connect(lambda: self._selected() and
                                           self.apply_voice.emit("*", self._selected()[0],
                                                                 self.speed.value(), self.pitch.value()))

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
        if hasattr(self, "target"):
            self._select_voice(self._target_voice())

    def _target_voice(self) -> str:
        if self._current is None:
            return ""
        return self._current(self.target.currentData())[0] or ""

    def _load_target(self) -> None:
        """Show the chosen character's current voice (highlighted), speed and pitch."""
        if self._current is None:
            return
        vid, speed, pitch = self._current(self.target.currentData())
        self.speed.setValue(float(speed))
        self.pitch.setValue(float(pitch))
        self._select_voice(vid)
        info = self.engine.voice_info(vid) if vid else None
        self.status.setText(f"{self.target.currentText()} now: {info.name if info else 'no voice'}, "
                            f"speed {speed:.2f}×, pitch {pitch:.2f}×")

    def _select_voice(self, vid: str) -> None:
        """Highlight (and bold) the character's current voice."""
        self.table.clearSelection()
        for r, v in enumerate(self._voices):
            mine = v.id == vid
            for c in range(self.table.columnCount()):
                it = self.table.item(r, c)
                f = it.font()
                f.setBold(mine)
                it.setFont(f)
            if mine:
                self.table.selectRow(r)
                self.table.scrollToItem(self.table.item(r, 0))

    def _voice_at(self, r: int) -> str:
        return self._voices[r].id

    def _selected(self) -> list[str]:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self._voices[r].id for r in rows]

    def _play(self, ids: list[str]) -> None:
        ids = [i for i in ids if i] or [v for v in [self._target_voice()] if v]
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
        vid = sel[0] if sel else self._target_voice()  # nothing highlighted: keep their voice
        if not vid:
            self.status.setText("Select a voice first.")
            return
        self.apply_voice.emit(self.target.currentData(), vid, self.speed.value(), self.pitch.value())
        info = self.engine.voice_info(vid)
        self.status.setText(f"Saved for {self.target.currentText()}: {info.name if info else vid}, "
                            f"speed {self.speed.value():.2f}× and pitch {self.pitch.value():.2f}× "
                            "(from the next sentence).")

    def closeEvent(self, e) -> None:
        self._stop()
        super().closeEvent(e)
