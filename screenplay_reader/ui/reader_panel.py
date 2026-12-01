"""Reader tab. A fixed layout, top to bottom:

1. "Now reading" (speaker, emotion, current sentence with the spoken word),
2. the cast list - every character and their voice; the speaker is
   highlighted, but the list itself never changes while reading.

Play controls, speed and volume live in the bottom transport bar.
"""
from __future__ import annotations

import html

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

from ..emotion_engine import Emotion, delivery_for
from .cast_table import CastChangesBar, CastTable


class ReaderPanel(QWidget):
    emotion_override = Signal(object)  # Emotion or None (= automatic)
    edit_cast_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(10)

        # --- 1. now reading ------------------------------------------------
        card = QFrame(objectName="card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 10, 14, 12)
        cl.setSpacing(4)
        top = QHBoxLayout()
        self.kind_label = QLabel("NOT PLAYING", objectName="muted")
        top.addWidget(self.kind_label)
        top.addStretch(1)
        top.addWidget(QLabel("Emotion", objectName="muted"))
        self.emotion = QComboBox()
        self.emotion.addItem("Automatic", None)
        for e in Emotion:
            self.emotion.addItem(e.label, e.value)  # Qt returns plain strings; convert on emit
        self.emotion.setToolTip("Override the delivery for this sentence only.")
        top.addWidget(self.emotion)
        cl.addLayout(top)
        self.speaker_label = QLabel("—", objectName="speaker")
        self.voice_label = QLabel("Voice: —", objectName="muted")
        self.emotion_label = QLabel("Emotion: —", objectName="muted")
        self.emotion_label.setWordWrap(True)
        self.sync_label = QLabel("", objectName="muted")
        self.sound_label = QLabel("", objectName="muted")
        self.sound_label.setWordWrap(True)
        self.sound_label.setToolTip("Sound effects (and background, if enabled) for this sentence")
        self.sentence_label = QLabel("", objectName="sentence")
        self.sentence_label.setWordWrap(True)
        self.sentence_label.setTextFormat(Qt.RichText)
        self.sentence_label.setFixedHeight(84)
        self.sentence_label.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.emotion_note = QLabel("", objectName="muted")
        self.emotion_note.setWordWrap(True)
        for w in (self.speaker_label, self.voice_label, self.emotion_label, self.sync_label,
                  self.sound_label, self.sentence_label, self.emotion_note):
            cl.addWidget(w)
        lay.addWidget(card)

        # --- 2. fixed cast list ----------------------------------------------
        head = QHBoxLayout()
        title = QLabel("Cast")
        title.setStyleSheet("font-weight: 600;")
        head.addWidget(title)
        head.addWidget(QLabel("voices stay fixed while reading; the speaker is highlighted",
                              objectName="muted"))
        head.addStretch(1)
        edit = QPushButton("Edit cast && voices…")
        edit.clicked.connect(self.edit_cast_requested)
        head.addWidget(edit)
        lay.addLayout(head)
        self.cast = CastTable(compact=True)
        lay.addWidget(self.cast, 1)
        self.cast_changes = CastChangesBar(self.cast)
        lay.addWidget(self.cast_changes)

        self._suppress = False
        self.emotion.activated.connect(self._on_emotion)

    # ------------------------------------------------------------- events
    def _on_emotion(self, _index: int) -> None:
        if self._suppress:
            return
        data = self.emotion.currentData()
        self.emotion_override.emit(Emotion(data) if data else None)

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
                parts.append(f"<span style='background:#f0a63a;color:#1a1205'>{t}</span>")
            elif sp and emph and i in emph:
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
