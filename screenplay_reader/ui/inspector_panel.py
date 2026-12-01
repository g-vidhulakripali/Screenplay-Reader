"""Script Inspector: every block the parser found – including text it decided
not to read – with confidence, so uncertain classifications can be corrected."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel,
                               QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..screenplay_parser.models import USER_ASSIGNABLE_TYPES, BlockType, Script

FILTERS = [("All blocks", None), ("Uncertain only", "uncertain"), ("Read aloud", "read"),
           ("Not read", "skipped"), ("Corrected by you", "overridden")]


class InspectorPanel(QWidget):
    block_selected = Signal(str)  # block id
    type_changed = Signal(str, str)  # block id, BlockType value
    character_change_requested = Signal(str)  # block id
    reset_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        top = QHBoxLayout()
        self.filter = QComboBox()
        for label, key in FILTERS:
            self.filter.addItem(label, key)
        self.summary = QLabel("", objectName="muted")
        top.addWidget(QLabel("Show"))
        top.addWidget(self.filter)
        top.addStretch(1)
        top.addWidget(self.summary)
        lay.addLayout(top)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Page", "Type", "Speaker", "Conf.", "Text / reason"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setWordWrap(False)
        h = self.table.horizontalHeader()
        for c in range(4):
            h.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(4, QHeaderView.Stretch)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.type_combo = QComboBox()
        for t in USER_ASSIGNABLE_TYPES:
            self.type_combo.addItem(t.label, t.value)
        self.apply_type = QPushButton("Set type")
        self.set_char = QPushButton("Set speaker…")
        self.reset = QPushButton("Reset corrections")
        row.addWidget(QLabel("Selected:"))
        row.addWidget(self.type_combo, 1)
        row.addWidget(self.apply_type)
        lay.addLayout(row)
        row2 = QHBoxLayout()
        row2.addWidget(self.set_char)
        row2.addStretch(1)
        row2.addWidget(self.reset)
        lay.addLayout(row2)
        hint = QLabel("Click a row to see the block in the PDF. Corrections are saved per "
                      "screenplay and re-applied when you reopen it.", objectName="muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.filter.currentIndexChanged.connect(lambda _i: self._refill())
        self.table.itemSelectionChanged.connect(self._on_select)
        self.apply_type.clicked.connect(self._on_apply_type)
        self.set_char.clicked.connect(lambda: self._current_id() and
                                      self.character_change_requested.emit(self._current_id()))
        self.reset.clicked.connect(self.reset_requested)
        self.script: Script | None = None
        self._ids: list[str] = []
        self._read_blocks: set[str] = set()

    def populate(self, script: Script) -> None:
        self.script = script
        line_to_block = {ln.index: b.id for b in script.blocks for ln in b.lines}
        self._read_blocks = {line_to_block.get(sw.word.line_id) for s in script.segments
                             for sw in s.words if sw.say}
        self._refill()

    def _refill(self) -> None:
        if not self.script:
            return
        key = self.filter.currentData()
        rows = []
        for b in self.script.blocks:
            read = b.id in self._read_blocks
            if key == "uncertain" and not (b.confidence < 0.7):
                continue
            if key == "read" and not read:
                continue
            if key == "skipped" and (read or b.type == BlockType.CHARACTER):
                continue
            if key == "overridden" and not b.overridden:
                continue
            rows.append(b)
        self.table.setRowCount(len(rows))
        self._ids = [b.id for b in rows]
        muted = QColor("#7c8494")
        warn = QColor("#ffd28a")
        for r, b in enumerate(rows):
            read = b.id in self._read_blocks
            text = b.text if len(b.text) < 160 else b.text[:157] + "…"
            if b.note:
                text = f"{text}    [{b.note}]"
            vals = [str(b.page + 1), b.type.label + (" ✎" if b.overridden else ""),
                    (b.character or "").title(), f"{b.confidence:.2f}", text]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if not read and b.type not in (BlockType.CHARACTER,):
                    it.setForeground(muted)
                if b.confidence < 0.7 and c == 3:
                    it.setForeground(warn)
                self.table.setItem(r, c, it)
        uncertain = sum(1 for b in self.script.blocks if b.confidence < 0.7)
        self.summary.setText(f"{len(self.script.blocks)} blocks · {len(self.script.segments)} "
                             f"sentences · {uncertain} uncertain")

    def _current_id(self) -> str | None:
        r = self.table.currentRow()
        return self._ids[r] if 0 <= r < len(self._ids) else None

    def _on_select(self) -> None:
        bid = self._current_id()
        if bid and self.script:
            b = self.script.block_by_id(bid)
            if b:
                idx = self.type_combo.findData(b.type.value)
                if idx >= 0:
                    self.type_combo.setCurrentIndex(idx)
            self.block_selected.emit(bid)

    def _on_apply_type(self) -> None:
        bid = self._current_id()
        if bid:
            self.type_changed.emit(bid, self.type_combo.currentData())

    def select_block(self, block_id: str) -> None:
        if block_id in self._ids:
            self.table.selectRow(self._ids.index(block_id))
