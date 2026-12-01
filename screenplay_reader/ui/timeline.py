"""Bottom panel: page, scene, position slider and generation status."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QSlider, QVBoxLayout


class TimelinePanel(QFrame):
    seek_requested = Signal(int)  # segment index

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("bottom")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 6, 12, 8)
        lay.setSpacing(4)
        top = QHBoxLayout()
        self.page = QLabel("Page — / —")
        self.scene = QLabel("Scene —")
        self.scene.setObjectName("muted")
        self.position = QLabel("Sentence — / —")
        self.position.setObjectName("muted")
        top.addWidget(self.page)
        top.addSpacing(16)
        top.addWidget(self.scene, 1)
        top.addWidget(self.position)
        lay.addLayout(top)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.setToolTip("Drag to jump to another sentence")
        lay.addWidget(self.slider)
        bottom = QHBoxLayout()
        self.ready = QProgressBar()
        self.ready.setMaximumWidth(160)
        self.ready.setRange(0, 1)
        self.ready.setValue(0)
        self.ready_label = QLabel("Audio ready: —")
        self.ready_label.setObjectName("muted")
        self.busy = QProgressBar()
        self.busy.setMaximumWidth(80)
        self.busy.setRange(0, 0)
        self.busy.setVisible(False)
        self.status = QLabel("Ready")
        self.status.setObjectName("muted")
        bottom.addWidget(self.ready_label)
        bottom.addWidget(self.ready)
        bottom.addSpacing(16)
        bottom.addWidget(self.busy)
        bottom.addWidget(self.status, 1)
        lay.addLayout(bottom)
        self.slider.sliderReleased.connect(lambda: self.seek_requested.emit(self.slider.value()))
        self.slider.valueChanged.connect(self._preview_pos)
        self._total = 0

    def _preview_pos(self, v: int) -> None:
        if self.slider.isSliderDown():
            self.position.setText(f"Sentence {v + 1} / {self._total}")

    def set_total(self, n: int) -> None:
        self._total = n
        self.slider.setRange(0, max(0, n - 1))
        self.position.setText(f"Sentence — / {n}")

    def set_position(self, i: int, page: int, page_count: int, scene: str) -> None:
        if not self.slider.isSliderDown():
            self.slider.blockSignals(True)
            self.slider.setValue(i)
            self.slider.blockSignals(False)
        self.position.setText(f"Sentence {i + 1} / {self._total}")
        self.page.setText(f"Page {page + 1} / {page_count}")
        self.scene.setText(f"Scene: {scene}")

    def set_page(self, page: int, page_count: int) -> None:
        self.page.setText(f"Page {page + 1} / {page_count}")

    def set_ready(self, ready: int, total: int) -> None:
        self.ready.setRange(0, max(1, total))
        self.ready.setValue(ready)
        self.ready_label.setText(f"Audio ready: {ready}/{total}")

    def set_busy(self, busy: bool) -> None:
        self.busy.setVisible(busy)

    def set_status(self, text: str) -> None:
        self.status.setText(text)
