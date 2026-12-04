"""The cast list: every character with their voice, in one stable table.

Used in three places with the same behaviour:
* the Cast & Voices screen shown when a screenplay is opened,
* the Characters tab (full columns),
* the Reader tab (compact; highlights who is speaking, never rebuilds while reading).
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QStandardItemModel
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDoubleSpinBox, QHBoxLayout,
                               QHeaderView, QLabel, QPushButton, QStyle, QTableWidget,
                               QTableWidgetItem, QToolButton, QWidget)

from ..character_manager import AGES, PRESENTATIONS, CharacterManager
from ..emotion_engine import Emotion
from ..screenplay_parser.models import NARRATOR
from ..speech_engine.base import AGE_ORDER

_GROUPS = (("female", "Female voices"), ("male", "Male voices"), ("neutral", "Gender-neutral voices"))
_HILITE = QColor("#3b3222")


_AGE_LABEL = {"child": "child", "younger": "younger", "adult": "adult", "mature": "mature", "older": "older"}


def voice_label(v) -> str:
    lang = {"en-US": "US", "en-GB": "UK"}.get(v.language, v.language)
    parts = [v.name, _AGE_LABEL.get(getattr(v, "age", ""), ""), lang,
             getattr(v, "liveliness", "")]
    return "  ·  ".join(p for p in parts if p)


def sorted_by_age(voices):
    """Younger-sounding first, then by descending pitch (estimated from measurement)."""
    return sorted(voices, key=lambda v: (AGE_ORDER.get(getattr(v, "age", ""), 1),
                                         -getattr(v, "pitch_hz", 0.0), v.name))


def fill_voice_combo(combo: QComboBox, voices, selected: str | None) -> None:
    """Voices grouped female / male / neutral, each sorted younger -> older,
    with non-selectable group headers."""
    combo.blockSignals(True)
    combo.clear()
    combo.setToolTip("Grouped by presentation and sorted from younger- to older-sounding "
                     "(estimated from measured pitch). 'lively' / 'expressive' / 'calm' is the "
                     "measured amount of intonation - lively voices keep narration awake.")
    model = combo.model()
    for gender, title in _GROUPS:
        group = sorted_by_age(v for v in voices if v.gender == gender)
        if not group:
            continue
        combo.addItem(f"— {title}  (younger → older) —")
        if isinstance(model, QStandardItemModel):
            item = model.item(combo.count() - 1)
            item.setEnabled(False)
            item.setForeground(QColor("#9aa3b2"))
        for v in group:
            combo.addItem(voice_label(v), v.id)
    idx = combo.findData(selected)
    combo.setCurrentIndex(idx if idx >= 0 else 1)
    combo.blockSignals(False)


class NoWheelCombo(QComboBox):
    """Ignores the mouse wheel unless it has been clicked (focused), so
    scrolling the cast list never changes a voice by accident."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.setFocusPolicy(Qt.StrongFocus)

    def wheelEvent(self, e):
        if self.hasFocus() and self.view().isVisible():
            super().wheelEvent(e)
        else:
            e.ignore()


class NoWheelSpin(QDoubleSpinBox):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.setFocusPolicy(Qt.StrongFocus)

    def wheelEvent(self, e):
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()


class CastTable(QTableWidget):
    """Voice changes are *pending* until ``save()``; ``reset()`` restores the
    saved voices. Picking a voice asks for a sample to be played."""

    voice_changed = Signal(str, str)  # speaker, voice id - emitted on save()
    voice_tried = Signal(str, str)  # speaker, voice id - play a sample now
    pending_changed = Signal(int)  # number of unsaved voice changes
    profile_changed = Signal(str)  # speaker (speed / pitch / presentation / emotion)
    preview_requested = Signal(str)  # speaker

    def __init__(self, compact: bool = False, parent=None):
        super().__init__(parent)
        self.compact = compact
        cols = (["Character", "Voice", "Pitch", ""] if compact else
                ["Character", "Lines", "Voice", "Presentation", "Age", "Speed", "Pitch", "Default emotion",
                 ""])
        self.setColumnCount(len(cols))
        self.setHorizontalHeaderLabels(cols)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(36)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff if compact else Qt.ScrollBarAsNeeded)
        self.setFocusPolicy(Qt.NoFocus)
        h = self.horizontalHeader()
        h.setStretchLastSection(False)
        self._col = {name: i for i, name in enumerate(cols)}
        self._col["Preview"] = len(cols) - 1
        fixed = {"Lines": 52, "Presentation": 100, "Age": 92, "Speed": 84, "Pitch": 70 if compact else 84,
                 "Default emotion": 130, "Preview": 40}
        for name, i in self._col.items():
            if name in fixed:
                h.setSectionResizeMode(i, QHeaderView.Fixed)
                self.setColumnWidth(i, fixed[name])
        h.setSectionResizeMode(self._col["Character"], QHeaderView.Interactive)
        self.setColumnWidth(self._col["Character"], 120 if compact else 190)
        if compact:
            h.setSectionResizeMode(self._col["Voice"], QHeaderView.Stretch)
        else:  # fills the space, but never narrower than a readable voice name
            h.setSectionResizeMode(self._col["Voice"], QHeaderView.Fixed)
        self.names: list[str] = []
        self.saved: dict[str, str] = {}  # speaker -> saved voice id
        self.pending: dict[str, str] = {}  # speaker -> chosen but unsaved voice id
        self.saved_tune: dict[str, dict[str, float]] = {}  # speaker -> {"speed": .., "pitch": ..}
        self.pending_tune: dict[str, dict[str, float]] = {}  # speaker -> unsaved speed / pitch
        self._manager: CharacterManager | None = None
        self._engine = None
        self._current: str | None = None
        # a short pause after the last click on Speed / Pitch, then play a sample
        self._sample_for: str | None = None
        self._sample_timer = QTimer(self)
        self._sample_timer.setSingleShot(True)
        self._sample_timer.setInterval(450)
        self._sample_timer.timeout.connect(self._play_tuned_sample)

    # ---------------------------------------------------------------- build
    def populate(self, manager: CharacterManager, line_counts: dict[str, int], engine) -> None:
        self._manager, self._engine = manager, engine
        voices = engine.list_voices() if engine else []
        names = [NARRATOR] + sorted((n for n in manager.profiles if n in line_counts),
                                    key=lambda n: (-line_counts.get(n, 0), n))
        self.names = names
        self.saved = {n: manager.profile(n).voices.get(engine.id, "") for n in names} if engine else {}
        self.pending = {}
        self.saved_tune = {n: {"speed": float(manager.profile(n).speed),
                               "pitch": float(manager.profile(n).pitch)} for n in names}
        self.pending_tune = {}
        self.setRowCount(len(names))
        for r, name in enumerate(names):
            prof = manager.profile(name)
            label = self._label(name)
            item = QTableWidgetItem(label)
            item.setToolTip(self._who(name, line_counts.get(name, 0)))
            if name == NARRATOR:
                f = item.font()
                f.setItalic(True)
                item.setFont(f)
            self.setItem(r, self._col["Character"], item)

            vc = NoWheelCombo()
            vc.setMinimumWidth(140 if self.compact else 190)
            fill_voice_combo(vc, voices, prof.voices.get(engine.id) if engine else None)
            vc.currentIndexChanged.connect(lambda _i, n=name, c=vc: self._on_voice(n, c))
            self.setCellWidget(r, self._col["Voice"], vc)

            pv = QToolButton()
            pv.setIcon(self.style().standardIcon(QStyle.SP_MediaVolume))
            pv.setToolTip(f"Hear {label}'s voice")
            pv.clicked.connect(lambda _c=False, n=name, c=vc: self.voice_tried.emit(n, c.currentData()))
            self.setCellWidget(r, self._col["Preview"], pv)

            tunes = ((("Pitch", "pitch", 0.8, 1.25, 0.02),) if self.compact else
                     (("Speed", "speed", 0.5, 2.0, 0.05), ("Pitch", "pitch", 0.8, 1.25, 0.02)))
            for col, attr, lo, hi, step in tunes:
                sp = NoWheelSpin()
                sp.setRange(lo, hi)
                sp.setSingleStep(step)
                sp.setDecimals(2)
                sp.setValue(getattr(prof, attr))
                sp.setSuffix("×")
                sp.setKeyboardTracking(False)  # typing "0.9" is one change, not three
                sp.setToolTip("Lower = deeper voice, higher = brighter. Same voice, just tuned. "
                              "Plays a sample; press Save to keep it." if attr == "pitch" else
                              "This character's own pace. Plays a sample; press Save to keep it.")
                sp.valueChanged.connect(lambda v, n=name, a=attr: self._on_tune(n, a, v))
                self.setCellWidget(r, self._col[col], sp)

            if self.compact:
                continue
            lines = QTableWidgetItem("" if name == NARRATOR else str(line_counts.get(name, 0)))
            lines.setTextAlignment(Qt.AlignCenter)
            self.setItem(r, self._col["Lines"], lines)

            pres = NoWheelCombo()
            pres.addItems(PRESENTATIONS)
            pres.setCurrentText(prof.presentation)
            pres.setToolTip("Detected from the script (pronouns, 'a human boy', 'QUEEN'...). "
                            "Change it and a matching voice is picked and played.")
            pres.currentTextChanged.connect(lambda t, n=name: self._on_presentation(n, t))
            self.setCellWidget(r, self._col["Presentation"], pres)

            age = NoWheelCombo()
            age.addItems(AGES)
            age.setCurrentText(prof.age or "any")
            age.setToolTip("Detected from the script ('40s', '14', 'elderly', 'a young boy'...). "
                           "Change it and a voice of that age is picked and played.")
            age.currentTextChanged.connect(lambda t, n=name: self._on_age(n, t))
            self.setCellWidget(r, self._col["Age"], age)

            em = NoWheelCombo()
            for e in Emotion:
                em.addItem(e.label, e.value)
            em.setCurrentIndex(max(0, em.findData(prof.default_emotion)))
            em.activated.connect(lambda _i, n=name, c=em: self._set(n, "default_emotion", c.currentData()))
            self.setCellWidget(r, self._col["Default emotion"], em)
        self.highlight(self._current)
        self.pending_changed.emit(0)

    VOICE_MIN = 260

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        if not self.compact:
            others = sum(self.columnWidth(i) for i in range(self.columnCount())
                         if i != self._col["Voice"])
            self.setColumnWidth(self._col["Voice"],
                                max(self.VOICE_MIN, self.viewport().width() - others))

    def selected_speaker(self) -> str | None:
        r = self.currentRow()
        return self.names[r] if 0 <= r < len(self.names) else None

    def highlight(self, speaker: str | None) -> None:
        """Mark who is speaking without rebuilding or scrolling the layout."""
        self._current = speaker
        for r, name in enumerate(self.names):
            it = self.item(r, self._col["Character"])
            if it is None:
                continue
            on = name == speaker
            it.setBackground(_HILITE if on else QColor(0, 0, 0, 0))
            f = it.font()
            f.setBold(on)
            it.setFont(f)
            if on and self.compact:
                self.scrollToItem(it, QAbstractItemView.EnsureVisible)

    # -------------------------------------------------------------- events
    def _on_voice(self, name: str, combo: QComboBox) -> None:
        vid = combo.currentData()
        if not vid or self._engine is None:
            return
        if vid == self.saved.get(name):
            self.pending.pop(name, None)
        else:
            self.pending[name] = vid
        self._mark(name)
        self.pending_changed.emit(self.pending_count())
        self.voice_tried.emit(name, vid)  # let the user hear it right away

    def _on_tune(self, name: str, attr: str, value: float) -> None:
        """Speed / pitch changed: pending until Save, and play a sample."""
        value = round(float(value), 3)
        saved = self.saved_tune.get(name, {}).get(attr, 1.0)
        tune = self.pending_tune.setdefault(name, {})
        if abs(value - saved) < 1e-6:
            tune.pop(attr, None)
        else:
            tune[attr] = value
        if not tune:
            self.pending_tune.pop(name, None)
        self._mark(name)
        self.pending_changed.emit(self.pending_count())
        self._sample_for = name
        self._sample_timer.start()

    def _play_tuned_sample(self) -> None:
        name = self._sample_for
        if name in self.names:
            combo = self.cellWidget(self.names.index(name), self._col["Voice"])
            if combo is not None and combo.currentData():
                self.voice_tried.emit(name, combo.currentData())

    def tune_for(self, name: str) -> tuple[float, float]:
        """(speed, pitch) as currently shown for ``name`` - unsaved values included."""
        t = {**self.saved_tune.get(name, {}), **self.pending_tune.get(name, {})}
        if not t and self._manager is not None:
            prof = self._manager.profile(name)
            return float(prof.speed), float(prof.pitch)
        return float(t.get("speed", 1.0)), float(t.get("pitch", 1.0))

    def pending_count(self) -> int:
        """Characters with any unsaved change (voice, speed or pitch)."""
        return len(set(self.pending) | set(self.pending_tune))

    def _spin(self, name: str, attr: str):
        col = self._col.get(attr.title())
        return self.cellWidget(self.names.index(name), col) if col is not None else None

    def _mark(self, name: str) -> None:
        r = self.names.index(name)
        it = self.item(r, self._col["Character"])
        combo = self.cellWidget(r, self._col["Voice"])
        label = self._label(name)
        tune = self.pending_tune.get(name, {})
        for attr in ("speed", "pitch"):
            sp = self._spin(name, attr)
            if sp is not None:
                sp.setStyleSheet("QDoubleSpinBox { border: 1px solid #f0a63a; }" if attr in tune else "")
        if name in self.pending or tune:
            was = []
            if name in self.pending:
                old = self._engine.voice_info(self.saved.get(name, "")) if self._engine else None
                was.append(f"voice {old.name if old else 'none'}")
            for attr in ("speed", "pitch"):
                if attr in tune:
                    was.append(f"{attr} {self.saved_tune.get(name, {}).get(attr, 1.0):.2f}×")
            it.setText(f"{label}  ●")
            it.setToolTip(f"Unsaved change - was: {', '.join(was)}. "
                          "Press Save to keep it or Reset to go back.")
        else:
            it.setText(label)
            it.setToolTip(self._who(name))
        combo.setStyleSheet("QComboBox { border: 1px solid #f0a63a; }" if name in self.pending else "")

    def save(self) -> None:
        """Apply every pending voice, speed and pitch change."""
        changes, self.pending = dict(self.pending), {}
        tunes, self.pending_tune = dict(self.pending_tune), {}
        for name, tune in tunes.items():
            prof = self._manager.profile(name) if self._manager is not None else None
            for attr, value in tune.items():
                self.saved_tune.setdefault(name, {})[attr] = value
                if prof is not None:
                    setattr(prof, attr, value)
        for name in set(changes) | set(tunes):
            self._mark(name)
        for name, vid in changes.items():
            self.saved[name] = vid
            self.voice_changed.emit(name, vid)
        for name in tunes:
            self.profile_changed.emit(name)
        self.pending_changed.emit(0)

    def reset(self) -> None:
        """Go back to the saved voices, speeds and pitches."""
        changes, self.pending = dict(self.pending), {}
        tunes, self.pending_tune = dict(self.pending_tune), {}
        self._sample_timer.stop()
        for name in changes:
            combo = self.cellWidget(self.names.index(name), self._col["Voice"])
            combo.blockSignals(True)
            idx = combo.findData(self.saved.get(name))
            if idx >= 0:
                combo.setCurrentIndex(idx)
            combo.blockSignals(False)
        for name, tune in tunes.items():
            for attr in tune:
                self._show_tune(name, attr, self.saved_tune.get(name, {}).get(attr, 1.0))
        for name in set(changes) | set(tunes):
            self._mark(name)
        self.pending_changed.emit(0)

    def _show_tune(self, name: str, attr: str, value: float) -> None:
        sp = self._spin(name, attr)
        if sp is not None:
            sp.blockSignals(True)
            sp.setValue(value)
            sp.blockSignals(False)

    def sync_tune(self, speaker: str) -> None:
        """Speed / pitch were saved elsewhere: show them here too (no rebuild)."""
        if speaker not in self.names or self._manager is None:
            return
        prof = self._manager.profile(speaker)
        self.saved_tune[speaker] = {"speed": float(prof.speed), "pitch": float(prof.pitch)}
        if speaker in self.pending_tune:
            return  # keep this table's own unsaved values visible
        for attr in ("speed", "pitch"):
            self._show_tune(speaker, attr, getattr(prof, attr))

    def _set(self, name: str, attr: str, value) -> None:
        prof = self._manager.profile(name)
        if getattr(prof, attr) != value:
            setattr(prof, attr, value)
            self.profile_changed.emit(name)

    def _label(self, name: str) -> str:
        if name == NARRATOR:
            return "Narrator"
        prof = self._manager.profile(name) if self._manager is not None else None
        unsure = prof is not None and prof.presentation == "any" and prof.presentation_source != "user"
        return name.title() + ("  ?" if unsure else "")

    def _who(self, name: str, lines: int | None = None) -> str:
        """Tooltip: what the script says about this character and why this voice."""
        if name == NARRATOR:
            return "Reads action lines and scene headings."
        prof = self._manager.profile(name) if self._manager is not None else None
        parts = [f"{lines} speeches"] if lines else []
        if prof is not None:
            if prof.presentation == "any" and prof.presentation_source != "user":
                parts.append("? The script never says whether this character is a man or a "
                             "woman - please check the voice.")
            if prof.casting_note:
                parts.append("From the script: " + prof.casting_note)
            if "user" in (prof.presentation_source, prof.age_source):
                parts.append("Set by you: " + ", ".join(
                    x for x in (prof.presentation if prof.presentation_source == "user" else "",
                                prof.age if prof.age_source == "user" else "") if x))
        return "\n".join(parts)

    def _recast(self, name: str) -> None:
        """Gender or age changed: pick the best matching voice (pending + sample)."""
        eng, mgr = self._engine, self._manager
        if eng is None or mgr is None:
            return
        prof = mgr.profile(name)
        info = eng.voice_info(prof.voices.get(eng.id, ""))
        if mgr.fits(prof, info, strict_age=True):
            return  # the current voice already fits
        uses: dict[str, int] = {}
        for other in [mgr.narrator] + [p for n, p in mgr.profiles.items() if n != name]:
            u = other.voices.get(eng.id)
            if u:
                uses[u] = uses.get(u, 0) + 1
        pick = mgr.best_voice(eng.list_voices(), prof, uses)
        if pick:
            combo = self.cellWidget(self.names.index(name), self._col["Voice"])
            idx = combo.findData(pick)
            if idx >= 0:
                combo.setCurrentIndex(idx)  # pending change + plays a sample

    def _on_presentation(self, name: str, text: str) -> None:
        prof = self._manager.profile(name)
        prof.presentation = text
        prof.presentation_source = "user"
        self._recast(name)
        self._mark(name)
        self.profile_changed.emit(name)

    def _on_age(self, name: str, text: str) -> None:
        prof = self._manager.profile(name)
        prof.age = "" if text == "any" else text
        prof.age_source = "user"
        self._recast(name)
        self._mark(name)
        self.profile_changed.emit(name)

    def set_voice_in_row(self, speaker: str, voice_id: str) -> None:
        """A voice was saved elsewhere: adopt it as this table's saved value."""
        if speaker in self.names:
            self.saved[speaker] = voice_id
            if speaker in self.pending:
                return  # keep this table's own unsaved choice visible
            combo = self.cellWidget(self.names.index(speaker), self._col["Voice"])
            combo.blockSignals(True)
            idx = combo.findData(voice_id)
            if idx >= 0:
                combo.setCurrentIndex(idx)
            combo.blockSignals(False)


class CastChangesBar(QWidget):
    """'Unsaved voice changes' strip with Reset and Save, shown only when needed."""

    def __init__(self, table: CastTable, parent=None):
        super().__init__(parent)
        self.table = table
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 2, 0, 2)
        self.label = QLabel("")
        self.label.setStyleSheet("color: #ffd28a;")
        self.label.setWordWrap(True)
        self.reset_btn = QPushButton("Reset")
        self.reset_btn.setToolTip("Go back to the saved voices, speeds and pitches")
        self.save_btn = QPushButton("Save changes")
        self.save_btn.setObjectName("primary")
        row.addWidget(self.label, 1)
        row.addWidget(self.reset_btn)
        row.addWidget(self.save_btn)
        self.reset_btn.clicked.connect(table.reset)
        self.save_btn.clicked.connect(table.save)
        table.pending_changed.connect(self._update)
        self._update(0)

    def _update(self, n: int) -> None:
        self.setVisible(n > 0)
        self.label.setText(f"● {n} character{'s' if n != 1 else ''} with unsaved voice / pitch "
                           "changes - you heard a sample; Save to keep or Reset to go back.")
