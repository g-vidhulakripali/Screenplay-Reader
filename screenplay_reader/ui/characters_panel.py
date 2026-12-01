"""Characters tab: the full cast list plus naming tools."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..character_manager import CharacterManager
from .cast_table import CastChangesBar, CastTable


class CharactersPanel(QWidget):
    changed = Signal(str)  # speaker whose profile changed
    voice_changed = Signal(str, str)  # speaker, voice id
    preview_requested = Signal(str)
    rename_requested = Signal(str)
    voice_lab_requested = Signal()
    reassign_requested = Signal()
    apply_all_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        info = QLabel("Every character's voice. Changes apply from the next sentence without "
                      "restarting. 'Presentation' only guides auto-assignment; 'any' never "
                      "assumes a gender.", objectName="muted")
        info.setWordWrap(True)
        lay.addWidget(info)
        self.table = CastTable(compact=False)
        lay.addWidget(self.table, 1)
        self.changes = CastChangesBar(self.table)
        lay.addWidget(self.changes)
        row = QHBoxLayout()
        self.rename_btn = QPushButton("Rename / merge…")
        self.rename_btn.setToolTip("Fix a wrongly detected name or merge two characters.")
        self.apply_all_btn = QPushButton("Use selected voice for all")
        self.reassign_btn = QPushButton("Auto-assign")
        self.lab_btn = QPushButton("Voice Lab…")
        self.lab_btn.setObjectName("primary")
        for b in (self.rename_btn, self.apply_all_btn, self.reassign_btn):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.lab_btn)
        lay.addLayout(row)
        self.table.voice_changed.connect(self.voice_changed)
        self.table.profile_changed.connect(self.changed)
        self.table.preview_requested.connect(self.preview_requested)
        self.rename_btn.clicked.connect(lambda: self._sel(self.rename_requested))
        self.apply_all_btn.clicked.connect(lambda: self._sel(self.apply_all_requested))
        self.reassign_btn.clicked.connect(self.reassign_requested)
        self.lab_btn.clicked.connect(self.voice_lab_requested)

    def _sel(self, signal) -> None:
        name = self.table.selected_speaker()
        if name:
            signal.emit(name)

    def populate(self, manager: CharacterManager, line_counts: dict[str, int], engine,
                 hints: dict[str, str] | None = None) -> None:
        self.table.populate(manager, line_counts, engine)
