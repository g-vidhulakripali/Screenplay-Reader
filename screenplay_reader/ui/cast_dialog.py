"""Cast & Voices: set every character's voice before the reading starts."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton,
                               QVBoxLayout)

from .cast_table import CastChangesBar, CastTable


class CastDialog(QDialog):
    start_requested = Signal()
    auto_assign_requested = Signal()
    voice_lab_requested = Signal()
    lively_narrator_requested = Signal()

    def __init__(self, title: str, show_on_open: bool, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Cast & Voices — {title}")
        self.resize(1000, 640)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)
        head = QLabel("Cast & Voices")
        head.setStyleSheet("font-size: 17pt; font-weight: 700;")
        lay.addWidget(head)
        info = QLabel("Voices were matched to how the script describes each character - "
                      "gender from pronouns and words like 'boy' or 'QUEEN', age from '(40s)', "
                      "'14', 'elderly'. Hover a name to see why. A '?' means the script never "
                      "says - please check those. "
                      "Press the speaker button to hear a line in that voice. Voices are "
                      "grouped as female, male and gender-neutral. Picking a voice plays a "
                      "sample of that character's line straight away; press Save changes to keep "
                      "your choices or Reset to go back. You can change them later from the "
                      "Reader or Characters tab.",
                      objectName="muted")
        info.setWordWrap(True)
        lay.addWidget(info)
        self.table = CastTable(compact=False)
        lay.addWidget(self.table, 1)
        self.changes = CastChangesBar(self.table)
        lay.addWidget(self.changes)
        row = QHBoxLayout()
        auto = QPushButton("Auto-assign distinct voices")
        lab = QPushButton("Compare voices (Voice Lab)…")
        lively = QPushButton("Lively narrator")
        lively.setToolTip("Give the narrator the most animated clear voice - flat narration is "
                          "what makes long action passages sleepy.")
        self.show_again = QCheckBox("Show this screen when I open a screenplay")
        self.show_again.setChecked(show_on_open)
        start = QPushButton("Start reading")
        start.setObjectName("primary")
        start.setMinimumHeight(36)
        close = QPushButton("Close")
        row.addWidget(auto)
        row.addWidget(lab)
        row.addWidget(lively)
        row.addSpacing(12)
        row.addWidget(self.show_again)
        row.addStretch(1)
        row.addWidget(close)
        row.addWidget(start)
        lay.addLayout(row)
        auto.clicked.connect(self.auto_assign_requested)
        lab.clicked.connect(self.voice_lab_requested)
        lively.clicked.connect(self.lively_narrator_requested)
        close.clicked.connect(self._close)
        start.clicked.connect(self._start)

    def _start(self) -> None:
        self.table.save()  # starting means "use these voices"
        self.accept()
        self.start_requested.emit()

    def _close(self) -> None:
        if self.table.pending_count():
            answer = QMessageBox.question(
                self, "Unsaved voice changes",
                f"Save the voice / pitch changes for {self.table.pending_count()} character(s) "
                "before closing?",
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
            if answer == QMessageBox.Cancel:
                return
            if answer == QMessageBox.Save:
                self.table.save()
            else:
                self.table.reset()
        self.accept()

    def reject(self) -> None:  # Esc / window close button
        self._close()
