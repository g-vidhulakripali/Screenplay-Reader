"""Bottom transport bar: play controls, speed, volume and the side-panel
toggle. It lives under the PDF so it is always reachable, even when the
right-hand panel is hidden."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSlider, QStyle, QToolButton, QVBoxLayout, QWidget


def _tool(icon, tip: str, text: str = "") -> QToolButton:
    b = QToolButton()
    b.setIcon(icon)
    b.setToolTip(tip)
    if text:
        b.setText(text)
        b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    b.setMinimumHeight(38)
    b.setMinimumWidth(44)
    return b


class TransportBar(QFrame):
    play_clicked = Signal()
    stop_clicked = Signal()
    prev_clicked = Signal()
    next_clicked = Signal()
    repeat_clicked = Signal()
    speed_changed = Signal(float)
    volume_changed = Signal(float)
    panel_toggled = Signal(bool)  # True = side panel visible

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("bottom")
        st = self.style()
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 8, 12, 4)
        row.setSpacing(8)

        self.speed = QSlider(Qt.Horizontal)
        self.speed.setRange(50, 200)
        self.speed.setValue(100)
        self.speed.setFixedWidth(130)
        self.speed.setToolTip("Reading speed for everyone (applies from the next sentence)")
        self.speed_val = QLabel("1.00×")
        self.speed_val.setMinimumWidth(44)
        self.speed.valueChanged.connect(lambda v: self.speed_val.setText(f"{v / 100:.2f}×"))
        self.speed.sliderReleased.connect(lambda: self.speed_changed.emit(self.speed.value() / 100))
        row.addWidget(QLabel("Speed"))
        row.addWidget(self.speed)
        row.addWidget(self.speed_val)
        row.addStretch(1)

        self.prev_btn = _tool(st.standardIcon(QStyle.SP_MediaSkipBackward), "Previous sentence  [←]")
        self.repeat_btn = _tool(st.standardIcon(QStyle.SP_BrowserReload), "Repeat sentence  [R]")
        self.play_btn = _tool(st.standardIcon(QStyle.SP_MediaPlay), "Play / pause  [Space]", "Play")
        self.play_btn.setObjectName("primary")
        self.play_btn.setMinimumWidth(130)
        self.stop_btn = _tool(st.standardIcon(QStyle.SP_MediaStop), "Stop  [Ctrl+.]")
        self.next_btn = _tool(st.standardIcon(QStyle.SP_MediaSkipForward), "Next sentence  [→]")
        center = QWidget()
        cv = QVBoxLayout(center)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(2)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        for b in (self.prev_btn, self.repeat_btn, self.play_btn, self.stop_btn, self.next_btn):
            buttons.addWidget(b)
        cv.addLayout(buttons)
        self.keys_hint = QLabel("Space play/pause  ·  ← → sentence  ·  R repeat  ·  Ctrl+. stop  ·  "
                                "Ctrl+C copy  ·  Ctrl+B panel  ·  F1 all shortcuts")
        self.keys_hint.setAlignment(Qt.AlignCenter)
        self.keys_hint.setStyleSheet("color: #9aa3b2; font-size: 8.5pt;")
        cv.addWidget(self.keys_hint)
        row.addWidget(center)
        row.addStretch(1)

        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(90)
        self.volume.setFixedWidth(110)
        self.volume_val = QLabel("90%")
        self.volume_val.setMinimumWidth(40)
        self.volume.valueChanged.connect(self._on_volume)
        row.addWidget(QLabel("Volume"))
        row.addWidget(self.volume)
        row.addWidget(self.volume_val)
        row.addSpacing(12)
        self.panel_btn = QToolButton()
        self.panel_btn.setCheckable(True)
        self.panel_btn.setChecked(True)
        self.panel_btn.setMinimumHeight(38)
        self.panel_btn.setToolTip("Show or hide the right-hand panel (Ctrl+B)")
        self.panel_btn.toggled.connect(self._on_panel)
        self._on_panel(True, emit=False)
        row.addWidget(self.panel_btn)

        self.prev_btn.clicked.connect(self.prev_clicked)
        self.next_btn.clicked.connect(self.next_clicked)
        self.play_btn.clicked.connect(self.play_clicked)
        self.stop_btn.clicked.connect(self.stop_clicked)
        self.repeat_btn.clicked.connect(self.repeat_clicked)

    def _on_volume(self, v: int) -> None:
        self.volume_val.setText(f"{v}%")
        self.volume_changed.emit(v / 100)

    def _on_panel(self, visible: bool, emit: bool = True) -> None:
        self.panel_btn.setText("Hide panel ▸" if visible else "◂ Show panel")
        if emit:
            self.panel_toggled.emit(visible)

    def set_panel_visible(self, visible: bool) -> None:
        self.panel_btn.setChecked(visible)

    def set_playing(self, playing: bool, buffering: bool = False) -> None:
        st = self.style()
        if buffering:
            self.play_btn.setText("Loading")
            self.play_btn.setIcon(st.standardIcon(QStyle.SP_MediaPause))
        elif playing:
            self.play_btn.setText("Pause")
            self.play_btn.setIcon(st.standardIcon(QStyle.SP_MediaPause))
        else:
            self.play_btn.setText("Play")
            self.play_btn.setIcon(st.standardIcon(QStyle.SP_MediaPlay))
