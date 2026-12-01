"""Settings tab: speech engine, reading rules, emotion handling, resources."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QSlider, QSpinBox, QVBoxLayout, QWidget)

from ..storage.settings import AppSettings


class SettingsPanel(QWidget):
    engine_changed = Signal(str)
    reading_rules_changed = Signal()  # requires re-segmenting the script
    delivery_changed = Signal()  # affects generated audio
    resources_changed = Signal()
    clear_cache_requested = Signal()
    sound_changed = Signal()  # effects / ambience / score settings

    def __init__(self, settings: AppSettings, parent=None):
        super().__init__(parent)
        self.settings = settings
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(10, 10, 10, 10)

        # --- engine ----------------------------------------------------------
        g = QGroupBox("Speech engine")
        f = QFormLayout(g)
        self.engine = QComboBox()
        self.engine_info = QLabel("", objectName="muted")
        self.engine_info.setWordWrap(True)
        self.device = QComboBox()
        self.device.addItems(["auto", "cpu", "cuda"])
        self.device.setCurrentText(settings.device)
        self.device.setToolTip("Kokoro runs on the CPU by default; CUDA is used only when a "
                               "CUDA-enabled PyTorch is installed. Takes effect on restart.")
        f.addRow("Engine", self.engine)
        f.addRow("", self.engine_info)
        f.addRow("Device", self.device)
        lay.addWidget(g)

        # --- reading rules ------------------------------------------------------
        g = QGroupBox("What is read aloud")
        v = QVBoxLayout(g)
        self.read_headings = QCheckBox("Read scene headings (location and time, narrator)")
        self.read_prefix = QCheckBox("Also say INT. / EXT. (\"Interior\", \"Exterior\")")
        self.read_prefix.setStyleSheet("margin-left: 22px;")
        self.read_parens = QCheckBox("Read parenthetical directions (narrator)")
        self.read_title = QCheckBox("Read title page")
        for cb, attr in ((self.read_headings, "read_scene_headings"),
                         (self.read_prefix, "read_scene_prefix"),
                         (self.read_parens, "read_parentheticals"),
                         (self.read_title, "read_title_page")):
            cb.setChecked(getattr(settings, attr))
            cb.toggled.connect(lambda val, a=attr: self._set(a, val, self.reading_rules_changed))
            v.addWidget(cb)
        self.read_prefix.setEnabled(settings.read_scene_headings)
        self.read_headings.toggled.connect(self.read_prefix.setEnabled)
        note = QLabel("Never read: page numbers, headers/footers, (MORE)/(CONT'D), transitions "
                      "such as CUT TO:, and camera directions.", objectName="muted")
        note.setWordWrap(True)
        v.addWidget(note)
        lay.addWidget(g)

        # --- emotion ---------------------------------------------------------
        g = QGroupBox("Emotion")
        v = QVBoxLayout(g)
        self.infer = QCheckBox("Infer emotion when the script gives none (rule-based, local)")
        self.infer.setChecked(settings.infer_emotions)
        self.infer.toggled.connect(lambda val: self._set("infer_emotions", val, self.delivery_changed))
        self.delivery = QCheckBox("Apply emotional delivery (rate, pitch, loudness, intonation)")
        self.delivery.setChecked(settings.apply_emotion_delivery)
        self.delivery.toggled.connect(lambda val: self._set("apply_emotion_delivery", val,
                                                            self.delivery_changed))
        v.addWidget(self.infer)
        v.addWidget(self.delivery)
        row = QHBoxLayout()
        row.addWidget(QLabel("Expressiveness"))
        self.expressive = QComboBox()
        for key, label in (("subtle", "Subtle"), ("normal", "Normal"), ("dramatic", "Dramatic")):
            self.expressive.addItem(label, key)
        self.expressive.setCurrentIndex(max(0, self.expressive.findData(settings.expressiveness)))
        self.expressive.setToolTip("How strongly emotions, emphasis and dramatic pauses are "
                                   "performed. Applies from the next sentence.")
        self.expressive.currentIndexChanged.connect(
            lambda _i: self._set("expressiveness", self.expressive.currentData(), self.delivery_changed))
        row.addWidget(self.expressive, 1)
        v.addLayout(row)
        self.emphasis = QCheckBox("Stress emphasised words (underlined, italic, bold or CAPS)")
        self.emphasis.setChecked(settings.word_emphasis)
        self.emphasis.toggled.connect(lambda val: self._set("word_emphasis", val, self.delivery_changed))
        v.addWidget(self.emphasis)
        hon = QLabel("Neither bundled engine has a true emotion control. Emotions are approximated "
                     "with rate, pitch, loudness and punctuation-driven intonation; whispering and "
                     "sarcasm cannot be reproduced realistically. See docs/EMOTION.md.",
                     objectName="muted")
        hon.setWordWrap(True)
        v.addWidget(hon)
        lay.addWidget(g)

        # --- sound design ------------------------------------------------------
        g = QGroupBox("Sound design")
        f = QFormLayout(g)
        self._sound_rows = []
        for label, en_attr, vol_attr, tip in (
                ("Sound effects", "sfx_enabled", "sfx_volume",
                 "BOOM, KNOCK, THUNDER... in action lines play at the moment the word is spoken."),
                ("Background ambience (rain, sea…)", "ambience_enabled", "ambience_volume",
                 "Rain, sea, wind, city... chosen from each scene's heading and action."),
                ("Background mood music", "music_enabled", "music_volume",
                 "A quiet tonal bed (tension, sad, warm, action) following the scene's emotions.")):
            cb = QCheckBox(label)
            cb.setToolTip(tip)
            cb.setChecked(getattr(settings, en_attr))
            sl = QSlider(Qt.Horizontal)
            sl.setRange(0, 100)
            sl.setValue(int(round(getattr(settings, vol_attr) * 100)))
            sl.setToolTip(tip)
            cb.toggled.connect(lambda val, a=en_attr: self._set(a, val, self.sound_changed))
            sl.sliderReleased.connect(lambda s=sl, a=vol_attr: self._set(a, s.value() / 100,
                                                                         self.sound_changed))
            row = QHBoxLayout()
            row.addWidget(cb)
            row.addWidget(sl, 1)
            f.addRow(row)
            self._sound_rows.append((cb, sl))
        note = QLabel("All sounds are generated on this computer. To use your own recordings, put "
                      "WAV files named after an effect (boom.wav, knock.wav, thunder.wav...) in "
                      "%LOCALAPPDATA%\\ScreenplayReader\\sounds.", objectName="muted")
        note.setWordWrap(True)
        f.addRow(note)
        lay.addWidget(g)

        # --- playback ----------------------------------------------------------
        g = QGroupBox("Playback and highlighting")
        f = QFormLayout(g)
        self.word_hl = QCheckBox("Highlight the spoken word")
        self.word_hl.setChecked(settings.word_highlight)
        self.word_hl.toggled.connect(lambda val: self._set("word_highlight", val, None))
        self.follow = QCheckBox("Scroll the PDF to follow playback")
        self.follow.setChecked(settings.follow_playback)
        self.follow.toggled.connect(lambda val: self._set("follow_playback", val, None))
        self.gap = QSpinBox()
        self.gap.setRange(0, 1500)
        self.gap.setSingleStep(50)
        self.gap.setSuffix(" ms")
        self.gap.setValue(settings.sentence_gap_ms)
        self.gap.valueChanged.connect(lambda val: self._set("sentence_gap_ms", val, None))
        f.addRow(self.word_hl)
        f.addRow(self.follow)
        f.addRow("Pause between sentences", self.gap)
        lay.addWidget(g)

        # --- resources ---------------------------------------------------------
        g = QGroupBox("Performance")
        f = QFormLayout(g)
        self.low = QCheckBox("Low-resource mode")
        self.low.setToolTip("Disables emotion inference and pre-generation, generates one sentence "
                            "ahead and switches to the lightweight Windows engine.")
        self.low.setChecked(settings.low_resource_mode)
        self.low.toggled.connect(self._on_low)
        self.lookahead = QSpinBox()
        self.lookahead.setRange(1, 10)
        self.lookahead.setValue(settings.lookahead)
        self.lookahead.valueChanged.connect(lambda val: self._set("lookahead", val, self.resources_changed))
        self.pregen = QCheckBox("Pre-generate the whole screenplay in the background")
        self.pregen.setChecked(settings.pregenerate_all)
        self.pregen.toggled.connect(lambda val: self._set("pregenerate_all", val, self.resources_changed))
        self.cache_limit = QSpinBox()
        self.cache_limit.setRange(100, 20000)
        self.cache_limit.setSingleStep(100)
        self.cache_limit.setSuffix(" MB")
        self.cache_limit.setValue(settings.cache_limit_mb)
        self.cache_limit.valueChanged.connect(lambda val: self._set("cache_limit_mb", val,
                                                                    self.resources_changed))
        self.ocr = QComboBox()
        self.ocr.addItems(["auto", "never", "always"])
        self.ocr.setCurrentText(settings.ocr_mode)
        self.ocr.setToolTip("Offline OCR for scanned PDFs (requires Tesseract).")
        self.ocr.currentTextChanged.connect(lambda val: self._set("ocr_mode", val, None))
        clear = QPushButton("Clear audio cache")
        clear.clicked.connect(self.clear_cache_requested)
        f.addRow(self.low)
        f.addRow("Sentences generated ahead", self.lookahead)
        f.addRow(self.pregen)
        f.addRow("Audio cache limit", self.cache_limit)
        f.addRow("OCR for scanned PDFs", self.ocr)
        row = QHBoxLayout()
        row.addWidget(clear)
        row.addStretch(1)
        f.addRow(row)
        lay.addWidget(g)
        lay.addStretch(1)

        self._engines: list[tuple[str, str, bool, str]] = []
        self.engine.activated.connect(self._on_engine)
        self.device.currentTextChanged.connect(lambda val: self._set("device", val, None))

    def _set(self, attr, value, signal) -> None:
        if getattr(self.settings, attr) == value:
            return
        setattr(self.settings, attr, value)
        if signal is not None:
            signal.emit()

    def set_engines(self, engines: list[tuple[str, str, bool, str]], notes: dict[str, str]) -> None:
        self._engines = engines
        self._notes = notes
        self.engine.clear()
        for eid, name, ok, why in engines:
            self.engine.addItem(name + ("" if ok else "  (unavailable)"), eid)
            idx = self.engine.count() - 1
            self.engine.setItemData(idx, why or notes.get(eid, ""), 3)  # tooltip role
        idx = self.engine.findData(self.settings.engine_id)
        if idx >= 0:
            self.engine.setCurrentIndex(idx)
        self._show_engine_info(self.settings.engine_id)

    def _show_engine_info(self, eid: str) -> None:
        for e, name, ok, why in self._engines:
            if e == eid:
                self.engine_info.setText(why if not ok else self._notes.get(eid, ""))

    def _on_engine(self, _i: int) -> None:
        eid = self.engine.currentData()
        ok = next((e[2] for e in self._engines if e[0] == eid), False)
        self._show_engine_info(eid)
        if not ok:
            idx = self.engine.findData(self.settings.engine_id)
            self.engine.setCurrentIndex(max(0, idx))
            return
        if eid != self.settings.engine_id:
            self.engine_changed.emit(eid)

    def select_engine(self, eid: str) -> None:
        idx = self.engine.findData(eid)
        if idx >= 0:
            self.engine.setCurrentIndex(idx)
        self._show_engine_info(eid)

    def _on_low(self, val: bool) -> None:
        self.settings.low_resource_mode = val
        if val:
            self.infer.setChecked(False)
            self.pregen.setChecked(False)
        self.resources_changed.emit()
