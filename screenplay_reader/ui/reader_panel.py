"""Reader tab: now-playing information, transport and live audio controls."""
from __future__ import annotations

import html

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QSlider,
                               QStyle, QToolButton, QVBoxLayout, QWidget)

from ..emotion_engine import Emotion, delivery_for


def _tool(icon, tip: str, text: str = "") -> QToolButton:
    b = QToolButton()
    b.setIcon(icon)
    b.setToolTip(tip)
    if text:
        b.setText(text)
        b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    b.setMinimumHeight(36)
    return b


class ReaderPanel(QWidget):
    play_clicked = Signal()
    stop_clicked = Signal()
    prev_clicked = Signal()
    next_clicked = Signal()
    repeat_clicked = Signal()
    speed_changed = Signal(float)
    volume_changed = Signal(float)
    speaker_voice_changed = Signal(str)  # voice id for the current speaker
    narrator_voice_changed = Signal(str)
    emotion_override = Signal(object)  # Emotion or None (= automatic)

    def __init__(self, parent=None):
        super().__init__(parent)
        st = self.style()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(10)

        # --- now playing card ------------------------------------------------
        card = QFrame(objectName="card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 12, 14, 12)
        self.kind_label = QLabel("NOT PLAYING", objectName="muted")
        self.speaker_label = QLabel("—", objectName="speaker")
        self.voice_label = QLabel("Voice: —", objectName="muted")
        self.emotion_label = QLabel("Emotion: —", objectName="muted")
        self.emotion_label.setWordWrap(True)
        self.sync_label = QLabel("", objectName="muted")
        self.sound_label = QLabel("", objectName="muted")
        self.sound_label.setWordWrap(True)
        self.sound_label.setToolTip("Scene ambience, mood score and sound effects for this sentence")
        self.sentence_label = QLabel("", objectName="sentence")
        self.sentence_label.setWordWrap(True)
        self.sentence_label.setTextFormat(Qt.RichText)
        self.sentence_label.setMinimumHeight(70)
        self.sentence_label.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        for w in (self.kind_label, self.speaker_label, self.voice_label, self.emotion_label,
                  self.sync_label, self.sound_label, self.sentence_label):
            cl.addWidget(w)
        lay.addWidget(card)

        # --- transport -------------------------------------------------------
        row = QHBoxLayout()
        self.prev_btn = _tool(st.standardIcon(QStyle.SP_MediaSkipBackward), "Previous sentence (Left)")
        self.repeat_btn = _tool(st.standardIcon(QStyle.SP_BrowserReload), "Repeat sentence (R)")
        self.play_btn = _tool(st.standardIcon(QStyle.SP_MediaPlay), "Play / pause (Space)", "Play")
        self.play_btn.setObjectName("primary")
        self.play_btn.setMinimumWidth(110)
        self.stop_btn = _tool(st.standardIcon(QStyle.SP_MediaStop), "Stop")
        self.next_btn = _tool(st.standardIcon(QStyle.SP_MediaSkipForward), "Next sentence (Right)")
        row.addStretch(1)
        for b in (self.prev_btn, self.repeat_btn, self.play_btn, self.stop_btn, self.next_btn):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.prev_btn.clicked.connect(self.prev_clicked)
        self.next_btn.clicked.connect(self.next_clicked)
        self.play_btn.clicked.connect(self.play_clicked)
        self.stop_btn.clicked.connect(self.stop_clicked)
        self.repeat_btn.clicked.connect(self.repeat_clicked)

        # --- live audio controls -------------------------------------------
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        self.speed = QSlider(Qt.Horizontal)
        self.speed.setRange(50, 200)
        self.speed.setValue(100)
        self.speed_val = QLabel("1.00×")
        self.speed.setToolTip("Speaking rate (engine-native, applies from the next sentence)")
        self.speed.valueChanged.connect(lambda v: self.speed_val.setText(f"{v / 100:.2f}×"))
        self.speed.sliderReleased.connect(lambda: self.speed_changed.emit(self.speed.value() / 100))
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(90)
        self.volume_val = QLabel("90%")
        self.volume.valueChanged.connect(self._on_volume)
        grid.addWidget(QLabel("Speed"), 0, 0)
        grid.addWidget(self.speed, 0, 1)
        grid.addWidget(self.speed_val, 0, 2)
        grid.addWidget(QLabel("Volume"), 1, 0)
        grid.addWidget(self.volume, 1, 1)
        grid.addWidget(self.volume_val, 1, 2)

        self.speaker_voice = QComboBox()
        self.speaker_voice.setToolTip("Change the voice of the character now speaking. "
                                      "Applies from the next sentence; playback continues.")
        self.speaker_voice_title = QLabel("Speaker voice")
        self.narrator_voice = QComboBox()
        self.narrator_voice.setToolTip("Voice used for action lines and scene headings.")
        self.emotion = QComboBox()
        self.emotion.addItem("Automatic", None)
        for e in Emotion:
            self.emotion.addItem(e.label, e.value)  # Qt returns plain strings; convert on emit
        self.emotion.setToolTip("Override the delivery for the current sentence.")
        grid.addWidget(self.speaker_voice_title, 2, 0)
        grid.addWidget(self.speaker_voice, 2, 1, 1, 2)
        grid.addWidget(QLabel("Narrator voice"), 3, 0)
        grid.addWidget(self.narrator_voice, 3, 1, 1, 2)
        grid.addWidget(QLabel("Sentence emotion"), 4, 0)
        grid.addWidget(self.emotion, 4, 1, 1, 2)
        lay.addLayout(grid)
        self.emotion_note = QLabel("", objectName="muted")
        self.emotion_note.setWordWrap(True)
        lay.addWidget(self.emotion_note)
        lay.addStretch(1)

        self._suppress = False
        self.speaker_voice.activated.connect(
            lambda _i: self._suppress or self.speaker_voice_changed.emit(self.speaker_voice.currentData()))
        self.narrator_voice.activated.connect(
            lambda _i: self._suppress or self.narrator_voice_changed.emit(self.narrator_voice.currentData()))
        self.emotion.activated.connect(self._on_emotion)

    def _on_emotion(self, _index: int) -> None:
        if self._suppress:
            return
        data = self.emotion.currentData()
        self.emotion_override.emit(Emotion(data) if data else None)

    def _on_volume(self, v: int) -> None:
        self.volume_val.setText(f"{v}%")
        self.volume_changed.emit(v / 100)

    # ------------------------------------------------------------- updates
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

    def set_voice_lists(self, voices, speaker_voice: str | None, narrator_voice: str | None,
                        speaker_name: str | None) -> None:
        self._suppress = True
        for combo, sel in ((self.speaker_voice, speaker_voice), (self.narrator_voice, narrator_voice)):
            combo.clear()
            for v in voices:
                combo.addItem(v.label, v.id)
            idx = combo.findData(sel)
            if idx >= 0:
                combo.setCurrentIndex(idx)
        self.speaker_voice_title.setText(f"{speaker_name.title()} voice" if speaker_name else "Speaker voice")
        self.speaker_voice.setEnabled(bool(speaker_name))
        self._suppress = False

    def set_emotion_choice(self, user_emotion: Emotion | None) -> None:
        self._suppress = True
        idx = self.emotion.findData(Emotion(user_emotion).value) if user_emotion else 0
        self.emotion.setCurrentIndex(max(0, idx))
        self._suppress = False

    def show_segment(self, kind: str, speaker: str, voice: str, emotion: Emotion, source: str,
                     direction: str, words: list[str], spoken: list[bool], current: int,
                     sync: str, emph: set[int] | None = None) -> None:
        self.kind_label.setText({"dialogue": "DIALOGUE", "narration": "NARRATOR · ACTION",
                                 "scene": "NARRATOR · SCENE HEADING",
                                 "parenthetical": "NARRATOR · DIRECTION"}.get(kind, kind.upper()))
        self.speaker_label.setText(speaker)
        self.voice_label.setText(f"Voice: {voice}")
        src = f" — {source}" if source and source != "none" else ""
        extra = f" {html.escape(direction)}" if direction else ""
        self.emotion_label.setText(f"Emotion: {emotion.label}{src}{extra}")
        style = delivery_for(emotion)
        support = {"native": "", "approximate": "Approximated: ", "unsupported": "Not supported: "}
        self.emotion_note.setText("" if emotion == Emotion.NEUTRAL else
                                  f"{support.get(style.support, '')}{style.note}")
        self.sync_label.setText(sync)
        parts = []
        for i, (w, sp) in enumerate(zip(words, spoken)):
            t = html.escape(w)
            if i == current:
                parts.append(f"<span style='background:#f0a63a;color:#1a1205;border-radius:3px'>{t}</span>")
            elif sp is True and emph and i in emph:
                parts.append(f"<b><u>{t}</u></b>")
            elif not sp:
                parts.append(f"<span style='color:#6b7280'>{t}</span>")
            else:
                parts.append(t)
        self.sentence_label.setText(" ".join(parts))

    def clear(self) -> None:
        self.kind_label.setText("NOT PLAYING")
        self.speaker_label.setText("—")
        self.voice_label.setText("Voice: —")
        self.emotion_label.setText("Emotion: —")
        self.sync_label.setText("")
        self.sound_label.setText("")
        self.sentence_label.setText("")
        self.emotion_note.setText("")
