"""Main window: PDF on the left, reading controls on the right, timeline below."""
from __future__ import annotations

import bisect
import logging
import os
from pathlib import Path

from PySide6.QtCore import QByteArray, QThread, QTimer, Qt, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMainWindow, QMessageBox, QSpinBox, QSplitter, QTabWidget,
                               QToolBar, QToolButton, QVBoxLayout, QWidget)

from .. import APP_NAME, __version__
from ..app.controller import ReadingController, State
from ..audio_player import AudioPlayer
from ..character_manager import CharacterManager
from ..emotion_engine import Emotion
from ..pdf_engine.document import EncryptedPdfError, PdfDocument, PdfError
from ..screenplay_parser import ParseOptions, ParseOverrides, ScreenplayParser, extract_pages
from ..screenplay_parser.models import NARRATOR, BlockType, Script
from ..speech_engine.registry import EngineRegistry
from ..speech_engine.service import GenerationService
from ..storage import AppSettings, AudioCache, Database
from ..synchronisation import timing_quality
from .characters_panel import CharactersPanel
from .inspector_panel import InspectorPanel
from .pdf_view import PdfView
from .performance_panel import PerformancePanel
from .reader_panel import ReaderPanel
from .settings_panel import SettingsPanel
from .timeline import TimelinePanel
from .voice_lab import VoiceLab
from .cast_dialog import CastDialog
from .transport_bar import TransportBar
from ..sound_design import SoundDesigner
from ..sound_design.bed_player import BedPlayer

log = logging.getLogger(__name__)


class ExtractThread(QThread):
    progress = Signal(int, int)
    done = Signal(object, bool, list)
    failed = Signal(str)

    def __init__(self, path: str, password: str | None, ocr_mode: str):
        super().__init__()
        self.path, self.password, self.ocr_mode = path, password, ocr_mode

    def run(self) -> None:
        try:
            pdf = PdfDocument(self.path, self.password)
            try:
                pages, ocr, warnings = extract_pages(
                    pdf, lambda a, b, _m: self.progress.emit(a, b), self.ocr_mode)
            finally:
                pdf.close()
            self.done.emit(pages, ocr, warnings)
        except PdfError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # pragma: no cover - defensive
            log.exception("extraction failed")
            self.failed.emit(f"Unexpected error while reading the PDF: {exc}")


class MainWindow(QMainWindow):
    def __init__(self, db: Database, settings: AppSettings, registry: EngineRegistry,
                 cache: AudioCache, service: GenerationService):
        super().__init__()
        self.db, self.settings, self.registry = db, settings, registry
        self.cache, self.service = cache, service
        self.setWindowTitle(APP_NAME)
        self.resize(1440, 900)
        self.player = AudioPlayer(self)
        self.preview_player = AudioPlayer(self)
        self.characters = CharacterManager()
        self.controller = ReadingController(service, registry, self.characters, settings,
                                            self.player, self.preview_player)
        # Sound design: effects at the spoken word + scene ambience/score beds.
        self.designer = SoundDesigner(settings, BedPlayer(self))
        self.controller.sfx_provider = self.designer.overlays
        self.pdf: PdfDocument | None = None
        self.pages = []
        self.script: Script | None = None
        self.path: str | None = None
        self.password: str | None = None
        self.fingerprint: str | None = None
        self.overrides = ParseOverrides()
        self._seg_first_words: list[int] = []
        self._word_to_seg: dict[int, int] = {}
        self._words_by_page: dict[int, list] = {}
        self._extract: ExtractThread | None = None
        self._voice_lab: VoiceLab | None = None
        self._cast_dialog: CastDialog | None = None
        self._pending_start: int | None = None

        self._build_ui()
        self._build_menus()
        self._connect()
        self._init_engine()
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(1500)
        self._save_timer.timeout.connect(self._save_position)
        if settings.window_geometry:
            try:
                self.restoreGeometry(QByteArray.fromBase64(settings.window_geometry.encode()))
            except Exception:
                pass

    # ================================================================== UI
    def _build_ui(self) -> None:
        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(4)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(0)
        tb = QToolBar()
        tb.setMovable(False)
        self.open_btn = QToolButton(text="Open PDF…")
        self.open_btn.setObjectName("primary")
        tb.addWidget(self.open_btn)
        tb.addSeparator()
        self.page_spin = QSpinBox()
        self.page_spin.setRange(1, 1)
        self.page_spin.setPrefix("Page ")
        self.page_count_label = QLabel(" / 0 ")
        tb.addWidget(self.page_spin)
        tb.addWidget(self.page_count_label)
        tb.addSeparator()
        self.zoom_out_btn = QToolButton(text="−")
        self.zoom_label = QLabel(" 125% ")
        self.zoom_in_btn = QToolButton(text="+")
        self.fit_btn = QToolButton(text="Fit width")
        self.follow_btn = QToolButton(text="Follow playback")
        self.follow_btn.setCheckable(True)
        self.follow_btn.setChecked(self.settings.follow_playback)
        for w in (self.zoom_out_btn, self.zoom_label, self.zoom_in_btn, self.fit_btn):
            tb.addWidget(w)
        tb.addSeparator()
        tb.addWidget(self.follow_btn)
        ll.addWidget(tb)
        self.pdf_view = PdfView()
        self.pdf_view.canvas.zoom = self.settings.zoom
        ll.addWidget(self.pdf_view, 1)
        split.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(6, 6, 6, 6)
        self.banner = QLabel("", objectName="banner")
        self.banner.setWordWrap(True)
        self.banner.setVisible(False)
        self.banner.setTextInteractionFlags(Qt.TextSelectableByMouse)
        rl.addWidget(self.banner)
        self.tabs = QTabWidget()
        self.reader = ReaderPanel()
        self.chars_panel = CharactersPanel()
        self.inspector = InspectorPanel()
        self.settings_panel = SettingsPanel(self.settings)
        self.perf = PerformancePanel(self._perf_stats)
        self.tabs.addTab(self.reader, "Reader")
        self.tabs.addTab(self.chars_panel, "Characters")
        self.tabs.addTab(self.inspector, "Script Inspector")
        self.tabs.addTab(self.settings_panel, "Settings")
        self.tabs.addTab(self.perf, "Performance")
        rl.addWidget(self.tabs, 1)
        split.addWidget(right)
        self._right = right
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setCollapsible(0, False)
        split.setCollapsible(1, False)
        right.setMinimumWidth(400)
        self._split = split
        self._sized = False
        outer.addWidget(split, 1)
        self.transport = TransportBar()
        outer.addWidget(self.transport)
        self.timeline = TimelinePanel()
        outer.addWidget(self.timeline)
        self.setCentralWidget(central)
        self._banner_timer = QTimer(self)
        self._banner_timer.setSingleShot(True)
        self._banner_timer.timeout.connect(lambda: self.banner.setVisible(False))

    def _build_menus(self) -> None:
        mb = self.menuBar()
        m = mb.addMenu("&File")
        self.act_open = QAction("&Open screenplay…", self, shortcut=QKeySequence.Open)
        m.addAction(self.act_open)
        self.recent_menu = m.addMenu("Open &recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        m.addSeparator()
        act_quit = QAction("E&xit", self, shortcut=QKeySequence("Ctrl+Q"))
        act_quit.triggered.connect(self.close)
        m.addAction(act_quit)

        m = mb.addMenu("&Edit")
        self.act_copy = QAction("Copy selected text", self, shortcut=QKeySequence.Copy)
        self.act_copy.triggered.connect(self._copy_selection)
        self.act_unselect = QAction("Clear selection", self, shortcut=QKeySequence(Qt.Key_Escape))
        self.act_unselect.triggered.connect(self.pdf_view.canvas.clear_selection)
        for a in (self.act_copy, self.act_unselect):
            m.addAction(a)
            self.addAction(a)

        m = mb.addMenu("&Playback")
        self.act_play = QAction("Play / Pause", self, shortcut=QKeySequence(Qt.Key_Space))
        self.act_stop = QAction("Stop", self, shortcut=QKeySequence("Ctrl+."))
        self.act_prev = QAction("Previous sentence", self, shortcut=QKeySequence(Qt.Key_Left))
        self.act_next = QAction("Next sentence", self, shortcut=QKeySequence(Qt.Key_Right))
        self.act_repeat = QAction("Repeat sentence", self, shortcut=QKeySequence(Qt.Key_R))
        for a in (self.act_play, self.act_stop, self.act_prev, self.act_next, self.act_repeat):
            a.setShortcutContext(Qt.WindowShortcut)
            m.addAction(a)
            self.addAction(a)

        m = mb.addMenu("&View")
        a_in = QAction("Zoom in", self, shortcut=QKeySequence.ZoomIn)
        a_out = QAction("Zoom out", self, shortcut=QKeySequence.ZoomOut)
        a_fit = QAction("Fit width", self, shortcut=QKeySequence("Ctrl+0"))
        a_in.triggered.connect(lambda: self._zoom(1.15))
        a_out.triggered.connect(lambda: self._zoom(1 / 1.15))
        a_fit.triggered.connect(self._fit)
        self.act_panel = QAction("Show side panel", self, shortcut=QKeySequence("Ctrl+B"))
        self.act_panel.setCheckable(True)
        self.act_panel.setChecked(True)
        self.act_panel.toggled.connect(lambda on: self.transport.set_panel_visible(on))
        m.addSeparator()
        m.addAction(self.act_panel)
        self.addAction(self.act_panel)
        for a in (a_in, a_out, a_fit):
            m.addAction(a)

        m = mb.addMenu("&Tools")
        a_lab = QAction("Voice Lab…", self, shortcut=QKeySequence("Ctrl+L"))
        a_lab.triggered.connect(self.open_voice_lab)
        a_insp = QAction("Script Inspector", self, shortcut=QKeySequence("Ctrl+I"))
        a_insp.triggered.connect(lambda: self.tabs.setCurrentWidget(self.inspector))
        a_perf = QAction("Performance", self)
        a_perf.triggered.connect(lambda: self.tabs.setCurrentWidget(self.perf))
        for a in (a_lab, a_insp, a_perf):
            m.addAction(a)

        m = mb.addMenu("&Help")
        a_keys = QAction("Keyboard shortcuts", self, shortcut=QKeySequence(Qt.Key_F1))
        a_keys.triggered.connect(self.show_shortcuts)
        m.addAction(a_keys)
        self.addAction(a_keys)
        a_about = QAction("About / licences", self)
        a_about.triggered.connect(self._about)
        m.addAction(a_about)

    def _connect(self) -> None:
        c = self.controller
        self.open_btn.clicked.connect(lambda: self.open_file())
        self.act_open.triggered.connect(lambda: self.open_file())
        self.act_play.triggered.connect(c.toggle)
        self.act_stop.triggered.connect(c.stop)
        self.act_prev.triggered.connect(c.previous)
        self.act_next.triggered.connect(c.next)
        self.act_repeat.triggered.connect(c.repeat)
        r = self.reader
        t = self.transport
        t.play_clicked.connect(c.toggle)
        t.stop_clicked.connect(c.stop)
        t.prev_clicked.connect(c.previous)
        t.next_clicked.connect(c.next)
        t.repeat_clicked.connect(c.repeat)
        t.speed_changed.connect(self._on_speed)
        t.volume_changed.connect(self._on_volume)
        t.panel_toggled.connect(self._set_panel_visible)
        r.edit_cast_requested.connect(self.open_cast_dialog)
        self._wire_cast_table(r.cast)
        r.emotion_override.connect(self._on_emotion_override)
        t.speed.setValue(int(round(self.settings.playback_speed * 100)))
        t.volume.setValue(int(round(self.settings.volume * 100)))
        t.set_panel_visible(self.settings.show_side_panel)

        c.segment_changed.connect(self._on_segment_changed)
        c.word_changed.connect(self._on_word_changed)
        c.state_changed.connect(self._on_state)
        c.audio_ready.connect(self._on_audio_ready)
        c.progress_changed.connect(self.timeline.set_ready)
        c.message.connect(self.show_message)
        c.finished.connect(lambda: self.show_message("info", "End of screenplay."))
        self.service.status_changed.connect(self.timeline.set_status)
        self.service.busy_changed.connect(self.timeline.set_busy)
        self.preview_player.finished.connect(self._on_preview_finished)
        self.player.recovered.connect(lambda m: self.show_message("info", m))
        c.segment_changed.connect(self.designer.on_segment)
        c.state_changed.connect(self.designer.on_state)
        self.designer.plan_changed.connect(self.reader.sound_label.setText)

        self.pdf_view.canvas.clicked.connect(self._on_pdf_click)
        self.pdf_view.canvas.read_from.connect(self._read_from_word)
        self.pdf_view.canvas.copied.connect(
            lambda n: self.show_message("info", f"Copied {n} characters to the clipboard.", 3000))
        self.pdf_view.page_changed.connect(self._on_view_page)
        self.page_spin.valueChanged.connect(lambda v: self.pdf_view.go_to_page(v - 1))
        self.zoom_in_btn.clicked.connect(lambda: self._zoom(1.15))
        self.zoom_out_btn.clicked.connect(lambda: self._zoom(1 / 1.15))
        self.fit_btn.clicked.connect(self._fit)
        self.follow_btn.toggled.connect(self._on_follow)
        self.timeline.seek_requested.connect(lambda i: c.jump_to(i))

        cp = self.chars_panel
        cp.changed.connect(self._on_cast_profile)
        cp.voice_changed.connect(self._on_cast_voice)
        cp.preview_requested.connect(self._preview_character)
        cp.table.voice_tried.connect(self._try_voice)
        cp.rename_requested.connect(self._rename_character)
        cp.voice_lab_requested.connect(self.open_voice_lab)
        cp.reassign_requested.connect(self._reassign)
        cp.apply_all_requested.connect(self._apply_voice_to_all)

        ip = self.inspector
        ip.block_selected.connect(self._show_block)
        ip.type_changed.connect(self._on_block_type)
        ip.character_change_requested.connect(self._on_block_character)
        ip.reset_requested.connect(self._reset_corrections)

        sp = self.settings_panel
        sp.engine_changed.connect(self.switch_engine)
        sp.reading_rules_changed.connect(lambda: self.reparse(save=False))
        sp.delivery_changed.connect(self._on_delivery_changed)
        sp.resources_changed.connect(self._on_resources_changed)
        sp.clear_cache_requested.connect(self._clear_cache)
        sp.sound_changed.connect(self._on_sound_changed)
        self.perf.release_model_requested.connect(self._release_model)

    # ============================================================= engines
    def _engine_notes(self) -> dict[str, str]:
        notes = {}
        for eid in self.registry.ids():
            try:
                notes[eid] = self.registry.get(eid).capabilities.notes
            except Exception:
                notes[eid] = ""
        return notes

    def _init_engine(self) -> None:
        engines = self.registry.describe()
        eid = self.registry.first_available(self.settings.engine_id)
        if eid is None:
            reasons = "\n".join(f"• {name}: {why}" for _e, name, ok, why in engines if not ok)
            self.show_message("error", "No speech engine is available, so audio cannot be "
                                       f"generated.\n{reasons}")
        elif eid != self.settings.engine_id:
            why = next((w for e, _n, ok, w in engines if e == self.settings.engine_id), "")
            self.show_message("warning", f"Preferred engine unavailable ({why}). Using "
                                         f"{self.registry.get(eid).name} instead.")
            self.settings.engine_id = eid
        self.settings_panel.set_engines(engines, self._engine_notes())

    @property
    def engine(self):
        try:
            return self.registry.get(self.settings.engine_id)
        except Exception:
            return None

    def switch_engine(self, eid: str) -> None:
        """Change engine without restarting: the current sentence finishes, the
        rest is generated by the new engine and playback resumes automatically."""
        if eid == self.settings.engine_id:
            return
        engine = self.registry.get(eid)
        if eid == "edge" and not self.settings.online_voices_consent:
            answer = QMessageBox.question(
                self, "Use online voices?",
                "Microsoft Edge voices are free and need no account, but they work ONLINE:\n\n"
                "• the text of each sentence is sent to Microsoft's read-aloud service,\n"
                "• an internet connection is needed while new sentences are generated,\n"
                "• it is an unofficial use of Edge's Read Aloud, so it may stop working.\n\n"
                "Kokoro remains available for fully offline, private reading.\n\n"
                "Send screenplay text to Microsoft to use these voices?")
            if answer != QMessageBox.Yes:
                self.settings_panel.select_engine(self.settings.engine_id)
                return
            self.settings.online_voices_consent = True
        if eid == "edge" and not engine.list_voices():
            self.show_message("error", "Could not reach Microsoft's online voice service to get "
                                       "its voice list. Check your internet connection.")
            self.settings_panel.select_engine(self.settings.engine_id)
            return
        ok, why = engine.availability()
        if not ok:
            self.show_message("error", why)
            self.settings_panel.select_engine(self.settings.engine_id)
            return
        self.settings.engine_id = eid
        self.settings.save(self.db)
        self.characters.assign_voices(engine, self._character_order(), only_missing=True)
        self._save_characters()
        self.service.preload(eid)
        self.controller.invalidate()
        self._refresh_character_views()
        self.show_message("info", f"Switched to {engine.name}. The current sentence finishes, "
                                  "then reading continues with the new engine.")

    # ============================================================ documents
    def open_file(self, path: str | None = None) -> None:
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "Open screenplay PDF",
                                                  self.settings.last_dir or str(Path.home()),
                                                  "PDF files (*.pdf);;All files (*)")
            if not path:
                return
        self.settings.last_dir = str(Path(path).parent)
        password = None
        while True:
            try:
                doc = PdfDocument(path, password)
                break
            except EncryptedPdfError:
                pw, ok = QInputDialog.getText(self, "Password required",
                                              f"{Path(path).name} is password-protected.\nPassword:",
                                              QLineEdit.Password)
                if not ok:
                    return
                password = pw
            except PdfError as exc:
                QMessageBox.warning(self, "Cannot open PDF", str(exc))
                return
        self._close_document()
        self.pdf, self.path, self.password = doc, path, password
        try:
            self.fingerprint = doc.fingerprint
        except OSError as exc:
            QMessageBox.warning(self, "Cannot open PDF", str(exc))
            return
        self.setWindowTitle(f"{Path(path).name} — {APP_NAME}")
        self.pdf_view.canvas.zoom = self.settings.zoom
        self.pdf_view.set_document(doc)
        self.page_spin.setRange(1, doc.page_count)
        self.page_count_label.setText(f" / {doc.page_count} ")
        self.zoom_label.setText(f" {int(self.pdf_view.canvas.zoom * 100)}% ")
        self.timeline.set_status("Reading screenplay structure…")
        self.timeline.set_busy(True)
        if self.engine is not None and self.engine.availability()[0]:
            self.service.preload(self.engine.id)  # warm the model while parsing
        self._extract = ExtractThread(path, password, self.settings.ocr_mode)
        self._extract.progress.connect(lambda a, b: self.timeline.set_status(f"Reading page {a} of {b}…"))
        self._extract.done.connect(self._on_pages)
        self._extract.failed.connect(self._on_extract_failed)
        self._extract.start()

    def _close_document(self) -> None:
        if self.script and self.fingerprint:
            self._save_position()
        self.controller.stop()
        self.controller.script = None
        self.service.clear()
        self.script = None
        self.pages = []
        if self.pdf:
            self.pdf_view.set_document(None)
            self.pdf.close()
            self.pdf = None
        self.reader.clear()

    def _on_extract_failed(self, message: str) -> None:
        self.timeline.set_busy(False)
        self.timeline.set_status("Could not read the screenplay.")
        self.show_message("error", message)

    def _on_pages(self, pages, ocr_used: bool, warnings: list) -> None:
        self.timeline.set_busy(False)
        self.pages = pages
        self._ocr_used = ocr_used
        self._warnings = warnings
        stored = self.db.get_document(self.fingerprint) or {}
        self.overrides = ParseOverrides.from_dict(stored.get("overrides"))
        self.characters.profiles.clear()
        saved_chars = stored.get("characters")
        if saved_chars:
            self.characters.load_dict(saved_chars)
        elif self.settings.narrator:
            self.characters.load_dict({"narrator": self.settings.narrator})
        start = stored.get("last_segment", 0)
        self.reparse(start_index=start, save=False, first=True)
        self.db.save_document(self.fingerprint, self.path, Path(self.path).stem)
        if start and self.script and start < len(self.script.segments):
            self.show_message("info", f"Resuming where you left off (page "
                                      f"{self.script.segments[start].page + 1}).")

    def _options(self) -> ParseOptions:
        s = self.settings
        return ParseOptions(read_scene_headings=s.read_scene_headings,
                            read_scene_prefix=s.read_scene_prefix,
                            read_parentheticals=s.read_parentheticals,
                            read_title_page=s.read_title_page, infer_emotions=s.infer_emotions)

    def reparse(self, start_index: int | None = None, save: bool = True, first: bool = False) -> None:
        if not self.pages:
            return
        old = self.controller.current_segment
        anchor = old.words[0].word.index if old and old.words else None
        script = ScreenplayParser(self._options(), self.overrides).parse_pages(
            self.pages, getattr(self, "_ocr_used", False), getattr(self, "_warnings", []))
        self.script = script
        self._index_words(script)
        if start_index is None:
            start_index = 0
            if anchor is not None and self._seg_first_words:
                start_index = max(0, bisect.bisect_right(self._seg_first_words, anchor) - 1)
        hints = {n: c.casting_hint for n, c in script.characters.items()}
        self.characters.ensure_characters(hints)
        if self.engine is not None and self.engine.availability()[0]:
            self.characters.assign_voices(self.engine, self._character_order(), only_missing=True)
        if save or first:
            self._save_characters()
        if save:
            self.db.save_document(self.fingerprint, self.path, overrides=self.overrides.to_dict())
        was_playing = self.controller.state in (State.PLAYING, State.BUFFERING)
        self.designer.set_script(script, self.controller.resolve_emotion)
        self.controller.set_script(script, start_index)
        self.timeline.set_total(len(script.segments))
        self.inspector.populate(script)
        self._refresh_character_views()
        if script.segments:
            self._on_segment_changed(self.controller.index)
        if first and self.settings.show_cast_on_open and script.characters:
            QTimer.singleShot(0, self.open_cast_dialog)
        if first:
            msgs = list(script.warnings)
            summary = (f"Found {len(script.characters)} characters, {len(script.scenes)} scenes and "
                       f"{len(script.segments)} sentences to read.")
            self.show_message("warning" if msgs else "info", " ".join([summary] + msgs),
                              timeout=12000)
        if was_playing:
            self.controller.play()

    def _index_words(self, script: Script) -> None:
        self._word_to_seg = {}
        self._seg_first_words = []
        for s in script.segments:
            for sw in s.words:
                self._word_to_seg.setdefault(sw.word.index, s.index)
            self._seg_first_words.append(s.words[0].word.index if s.words else 0)
        self._words_by_page = {}
        for p in self.pages:
            self._words_by_page[p.page] = [w for ln in p.lines for w in ln.words]
        self.pdf_view.canvas.set_words([w for ws in self._words_by_page.values() for w in ws])

    def _character_order(self) -> list[str]:
        if not self.script:
            return list(self.characters.profiles)
        return sorted(self.script.characters, key=lambda n: -self.script.characters[n].line_count)

    # ============================================================ playback UI
    def _on_state(self, state: str) -> None:
        self.transport.set_playing(state == State.PLAYING, state == State.BUFFERING)
        if state == State.BUFFERING:
            self.timeline.set_status("Generating audio for this sentence…")

    def _segment_rects(self, seg) -> list[tuple[int, tuple]]:
        lines: dict[int, list] = {}
        for sw in seg.words:
            if sw.say:
                lines.setdefault(sw.word.line_id, []).append(sw.word)
        rects = []
        for ws in lines.values():
            rects.append((ws[0].page, (min(w.x0 for w in ws), min(w.y0 for w in ws),
                                       max(w.x1 for w in ws), max(w.y1 for w in ws))))
        return rects

    def _on_segment_changed(self, i: int) -> None:
        seg = self.controller.current_segment
        if seg is None or not self.script:
            return
        rects = self._segment_rects(seg)
        self.pdf_view.canvas.set_highlights(rects, None, seg.kind)
        if self.settings.follow_playback and rects:
            self.pdf_view.ensure_visible(*rects[0])
        scene = self.script.scene_for_segment(i)
        self.timeline.set_position(i, seg.page, self.script.page_count, scene.heading if scene else "—")
        self._update_reader(-1)
        self._save_timer.start()

    def _on_word_changed(self, i: int, w: int) -> None:
        seg = self.controller.current_segment
        if seg is None or i != self.controller.index:
            return
        word = None
        if self.settings.word_highlight and 0 <= w < len(seg.words):
            sw = seg.words[w].word
            word = (sw.page, sw.rect)
            if self.settings.follow_playback:
                self.pdf_view.ensure_visible(sw.page, sw.rect)
        self.pdf_view.canvas.set_highlights(self._segment_rects(seg), word, seg.kind)
        self._update_reader(w if self.settings.word_highlight else -1)

    def _on_audio_ready(self, i: int) -> None:
        if i == self.controller.index:
            self._update_reader(self.controller.current_word)

    def _update_reader(self, w: int) -> None:
        seg = self.controller.current_segment
        engine = self.engine
        if seg is None:
            return
        speaker = "Narrator" if seg.speaker == NARRATOR else seg.speaker.title()
        audio = self.controller.current_audio if (self.controller.current_audio and
                                                  self.controller.index == seg.index) else None
        audio = audio or self.controller._ready.get(seg.index)
        if audio is not None:
            info = self.registry.get(audio.engine_id).voice_info(audio.voice_id)
            voice = f"{info.label if info else audio.voice_id} · {self.registry.get(audio.engine_id).name}"
        elif engine is not None:
            vid = self.characters.voice_for(seg.speaker, engine)
            info = engine.voice_info(vid)
            voice = f"{info.label if info else vid} · {engine.name} (pending)"
        else:
            voice = "no engine"
        emotion, source = self.controller.resolve_emotion(seg)
        if audio is None:
            sync = "Audio not generated yet."
        elif not audio.timings:
            sync = "Sentence-level highlighting only: this engine gives no word timing."
        elif not self.settings.word_highlight:
            sync = "Word highlighting is turned off."
        else:
            q = timing_quality(audio.timings)
            sync = (f"Word sync: engine timestamps for {q:.0%} of words"
                    + ("" if q >= 0.999 else " (rest interpolated)"))
        self.reader.show_segment(seg.kind, speaker, voice, emotion, source.value,
                                 (seg.explicit_direction if source.value == "explicit" else
                                  f"(from the action: “{seg.inferred_note[:70]}”)"
                                  if source.value == "inferred" and seg.inferred_note else ""),
                                 [sw.word.text for sw in seg.words], [bool(sw.say) for sw in seg.words],
                                 w, sync, {k for k, sw in enumerate(seg.words) if sw.emphasis}
                                 if self.settings.word_emphasis else None)
        self.reader.sound_label.setText(self.designer.describe(seg.index))
        self.reader.cast.highlight(seg.speaker)
        self.reader.set_emotion_choice(seg.user_emotion)

    def _on_pdf_click(self, page: int, x: float, y: float) -> None:
        if not self.script:
            return
        words = self._words_by_page.get(page, [])
        hit = None
        for w in words:
            if w.x0 - 2 <= x <= w.x1 + 2 and w.y0 - 2 <= y <= w.y1 + 2:
                hit = w
                break
        if hit is None:
            return
        seg = self._word_to_seg.get(hit.index)
        if seg is None:
            seg = max(0, bisect.bisect_right(self._seg_first_words, hit.index) - 1)
            if seg + 1 < len(self._seg_first_words) and self._seg_first_words[seg] < hit.index:
                seg += 1
            block = next((b for b in self.script.blocks if any(w is hit for ln in b.lines
                                                                for w in ln.words)), None)
            if block is not None:
                self.show_message("info", f"That text is a {block.type.label.lower()} and is not "
                                          "read aloud. Jumping to the next readable sentence.")
        self.controller.jump_to(seg)

    def _copy_selection(self) -> None:
        if not self.pdf_view.canvas.copy_selection():
            self.show_message("info", "Drag across the text in the PDF to select it, then press "
                                      "Ctrl+C (or right-click > Copy).", 5000)

    def _read_from_word(self, word_index: int) -> None:
        if not self.script or not self._seg_first_words:
            return
        seg = self._word_to_seg.get(word_index)
        if seg is None:
            seg = min(len(self._seg_first_words) - 1,
                      bisect.bisect_left(self._seg_first_words, word_index))
        self.controller.jump_to(seg, autoplay=True)

    def _on_view_page(self, page: int) -> None:
        self.page_spin.blockSignals(True)
        self.page_spin.setValue(page + 1)
        self.page_spin.blockSignals(False)

    def _zoom(self, factor: float) -> None:
        self.pdf_view.set_zoom(self.pdf_view.canvas.zoom * factor)
        self.settings.zoom = self.pdf_view.canvas.zoom
        self.zoom_label.setText(f" {int(self.settings.zoom * 100)}% ")

    def _fit(self) -> None:
        self.pdf_view.fit_width()
        self.settings.zoom = self.pdf_view.canvas.zoom
        self.zoom_label.setText(f" {int(self.settings.zoom * 100)}% ")

    def _set_panel_visible(self, visible: bool) -> None:
        """Hide/show the right-hand panel; the PDF takes the freed space."""
        self._right.setVisible(visible)
        self.settings.show_side_panel = visible
        if self.act_panel.isChecked() != visible:
            self.act_panel.setChecked(visible)
        if visible and self._sized:
            w = max(800, self._split.width())
            self._split.setSizes([int(w * 0.58), int(w * 0.42)])

    def _on_follow(self, on: bool) -> None:
        self.settings.follow_playback = on
        self.settings_panel.follow.setChecked(on)

    # ========================================================= live changes
    def _on_speed(self, v: float) -> None:
        self.settings.playback_speed = v
        self.controller.invalidate()

    def _on_volume(self, v: float) -> None:
        self.settings.volume = v
        self.controller.set_volume(v)

    # ------------------------------------------------------------- cast lists
    def _cast_tables(self) -> list:
        tables = [self.chars_panel.table, self.reader.cast]
        if self._cast_dialog is not None:
            tables.append(self._cast_dialog.table)
        return tables

    def _wire_cast_table(self, table) -> None:
        table.voice_changed.connect(self._on_cast_voice)
        table.profile_changed.connect(self._on_cast_profile)
        table.preview_requested.connect(self._preview_character)
        table.voice_tried.connect(self._try_voice)

    def _on_cast_voice(self, speaker: str, vid: str) -> None:
        """A voice was picked in one cast list: store it and mirror it in the
        others without rebuilding them (the sender widget stays alive)."""
        if not self.engine or not vid:
            return
        self.characters.set_voice(speaker, self.engine.id, vid)
        for t in self._cast_tables():
            t.set_voice_in_row(speaker, vid)
        self._save_characters()
        self.controller.invalidate()
        self._update_reader(self.controller.current_word)

    def _on_cast_profile(self, speaker: str) -> None:
        self._save_characters()
        self.controller.invalidate()
        for t in self._cast_tables():  # show the saved speed / pitch in every cast list
            t.sync_tune(speaker)

    def _set_voice(self, speaker: str, vid: str) -> None:
        self._on_cast_voice(speaker, vid)

    def make_narrator_lively(self) -> None:
        if self.engine is None:
            return
        vid = self.characters.lively_narrator(self.engine)
        if vid:
            self._on_cast_voice(NARRATOR, vid)
            info = self.engine.voice_info(vid)
            self.show_message("info", f"Narrator voice set to {info.name if info else vid} "
                                      "(one of the most animated voices).")

    def open_cast_dialog(self) -> None:
        if not self.script or self.engine is None:
            return
        if self._cast_dialog is not None:
            self._cast_dialog.raise_()
            return
        dlg = CastDialog(Path(self.path).stem if self.path else "screenplay",
                         self.settings.show_cast_on_open, self)
        self._cast_dialog = dlg
        self._wire_cast_table(dlg.table)
        counts = {n: c.line_count for n, c in self.script.characters.items()}
        dlg.table.populate(self.characters, counts, self.engine)
        dlg.start_requested.connect(self.controller.play)
        dlg.auto_assign_requested.connect(self._reassign)
        dlg.voice_lab_requested.connect(self.open_voice_lab)
        dlg.lively_narrator_requested.connect(self.make_narrator_lively)

        def done(_r):
            self.settings.show_cast_on_open = dlg.show_again.isChecked()
            self.settings.save(self.db)
            self._cast_dialog = None
            dlg.deleteLater()
        dlg.finished.connect(done)
        dlg.open()

    def _on_character_changed(self, speaker: str) -> None:
        self._save_characters()
        self.controller.invalidate()
        self._refresh_character_views()

    def _on_emotion_override(self, emotion: Emotion | str | None) -> None:
        seg = self.controller.current_segment
        if seg is None:
            return
        emotion = Emotion(emotion) if emotion else None
        seg.user_emotion = emotion
        if emotion is None:
            self.overrides.segment_emotions.pop(seg.key, None)
        else:
            self.overrides.segment_emotions[seg.key] = emotion.value
        self.db.save_document(self.fingerprint, self.path, overrides=self.overrides.to_dict())
        self.controller.invalidate()
        self._update_reader(self.controller.current_word)
        if self.controller.state == State.PLAYING:
            self.show_message("info", "Emotion saved. It applies the next time this sentence is "
                                      "played (press R to hear it now).")

    def _refresh_character_views(self) -> None:
        if not self.script:
            return
        counts = {n: c.line_count for n, c in self.script.characters.items()}
        for t in self._cast_tables():
            t.populate(self.characters, counts, self.engine)
        self._update_reader(self.controller.current_word)

    def _save_characters(self) -> None:
        if self.fingerprint:
            self.db.save_document(self.fingerprint, self.path or "", characters=self.characters.to_dict())
        self.settings.narrator = self.characters.narrator.to_dict()

    def _preview_character(self, speaker: str) -> None:
        if not self.engine:
            return
        seg = next((s for s in (self.script.segments if self.script else []) if s.speaker == speaker), None)
        says = [sw.say for sw in seg.words] if seg else "This is how I sound.".split()
        prof = self.characters.profile(speaker)
        self.controller.preview(says, self.engine.id, self.characters.voice_for(speaker, self.engine),
                                prof.speed, prof.pitch)

    def _sample_says(self, speaker: str) -> list[str]:
        """A real line from the script for this speaker (narrator: an action line)."""
        segs = self.script.segments if self.script else []
        cand = [s for s in segs if s.speaker == speaker and len([w for w in s.words if w.say]) >= 4]
        seg = cand[0] if cand else next((s for s in segs if s.speaker == speaker), None)
        return [sw.say for sw in seg.words] if seg else "This is how I sound.".split()

    def _try_voice(self, speaker: str, vid: str) -> None:
        """Play a sample as soon as a voice is picked (before it is saved)."""
        if not self.engine or not vid:
            return
        prof = self.characters.profile(speaker)
        speed, pitch = prof.speed, prof.pitch
        src = self.sender()
        if src is not None and hasattr(src, "tune_for"):
            speed, pitch = src.tune_for(speaker)  # the unsaved speed / pitch being tried
        self.controller.stop_preview()
        self.controller.preview(self._sample_says(speaker), self.engine.id, vid, speed, pitch)

    def _rename_character(self, speaker: str) -> None:
        if speaker == NARRATOR or not self.script:
            return
        names = sorted(self.script.characters)
        new, ok = QInputDialog.getItem(self, "Rename or merge character",
                                       f"New name for {speaker.title()} (choose an existing name "
                                       "to merge):", names, names.index(speaker), True)
        new = (new or "").strip().upper()
        if not ok or not new or new == speaker:
            return
        for k, v in list(self.overrides.renames.items()):
            if v == speaker:
                self.overrides.renames[k] = new
        self.overrides.renames[speaker] = new
        self.characters.rename(speaker, new)
        self.reparse()

    def _reassign(self) -> None:
        if not self.engine:
            return
        self.characters.assign_voices(self.engine, self._character_order(), only_missing=False)
        self._on_character_changed("*")

    def _apply_voice_to_all(self, speaker: str) -> None:
        if not self.engine:
            return
        vid = self.characters.voice_for(speaker, self.engine)
        self.characters.apply_voice_to_all(self.engine.id, vid)
        self._on_character_changed("*")

    # =========================================================== voice lab
    def open_voice_lab(self) -> None:
        if not self.engine:
            self.show_message("error", "No speech engine is available.")
            return
        seg = self.controller.current_segment
        sample = seg.speak_text if seg else ""
        names = self._character_order()

        def current(speaker: str):
            prof = self.characters.profile(speaker)
            return self.characters.voice_for(speaker, self.engine), prof.speed, prof.pitch

        initial = self.chars_panel.table.selected_speaker() or (seg.speaker if seg else None)
        lab = VoiceLab(self.engine, names, sample, self, current=current, initial=initial)
        lab.preview.connect(lambda text, vid, sp, pt: self.controller.preview(
            text.split(), self.engine.id, vid, sp, pt))
        lab.stop_preview.connect(self.controller.stop_preview)
        lab.apply_voice.connect(self._lab_apply)
        self._voice_lab = lab
        lab.finished.connect(lambda _r: setattr(self, "_voice_lab", None))
        lab.show()

    def _lab_apply(self, speaker: str, vid: str, speed: float = 1.0, pitch: float = 1.0) -> None:
        """Voice Lab 'Apply': the voice AND the speed/pitch tried in the lab."""
        if not self.engine:
            return
        targets = list(self.characters.profiles) if speaker == "*" else [speaker]
        for name in targets:
            prof = self.characters.profile(name)
            if vid:  # empty = keep the character's own voice, change only speed / pitch
                self.characters.set_voice(name, self.engine.id, vid)
            prof.speed, prof.pitch = float(speed), float(pitch)
        self._on_character_changed(speaker)  # saves, regenerates from the next sentence, refreshes lists

    def _on_preview_finished(self) -> None:
        if self._voice_lab is not None:
            self._voice_lab.on_preview_finished()

    # ============================================================ inspector
    def _show_block(self, block_id: str) -> None:
        if not self.script:
            return
        b = self.script.block_by_id(block_id)
        if not b:
            return
        rects = [(ln.page, (ln.x0, ln.y0, ln.x1, ln.y1)) for ln in b.lines]
        self.pdf_view.canvas.set_block_highlight(rects)
        if rects:
            self.pdf_view.ensure_visible(*rects[0])

    def _on_block_type(self, block_id: str, type_value: str) -> None:
        self.overrides.block_types[block_id] = type_value
        if type_value in (BlockType.DIALOGUE.value, BlockType.PARENTHETICAL.value) and \
                block_id not in self.overrides.block_characters:
            b = self.script.block_by_id(block_id) if self.script else None
            if b is not None and not b.character:
                self._on_block_character(block_id, reparse=False)
        self.reparse()
        self.inspector.select_block(block_id)

    def _on_block_character(self, block_id: str, reparse: bool = True) -> None:
        names = sorted(self.script.characters) if self.script else []
        name, ok = QInputDialog.getItem(self, "Set speaker", "Who speaks this block?", names, 0, True)
        if ok and name.strip():
            self.overrides.block_characters[block_id] = name.strip().upper()
            if reparse:
                self.reparse()

    def _reset_corrections(self) -> None:
        if QMessageBox.question(self, "Reset corrections",
                                "Remove all your classification and character corrections for "
                                "this screenplay?") != QMessageBox.Yes:
            return
        self.overrides = ParseOverrides()
        self.reparse()

    # ============================================================= settings
    def _on_delivery_changed(self) -> None:
        if self.pages:
            self.reparse(save=False)  # inferred emotions depend on the setting
        self.controller.invalidate()
        self.designer.replan()

    def _on_sound_changed(self) -> None:
        self.designer.library.clear()  # pick up newly added user WAVs
        self.designer.apply_settings()
        if self.controller.state in (State.PLAYING, State.BUFFERING):
            self.designer.on_state(State.PLAYING)
        seg = self.controller.current_segment
        if seg is not None:
            self.reader.sound_label.setText(self.designer.describe(seg.index))

    def _on_resources_changed(self) -> None:
        self.cache.limit_bytes = self.settings.cache_limit_mb * 1024 * 1024
        if self.settings.low_resource_mode and self.settings.engine_id != "sapi":
            if self.registry.get("sapi").availability()[0]:
                self.settings_panel.select_engine("sapi")
                self.switch_engine("sapi")
        self.controller.invalidate()

    def _clear_cache(self) -> None:
        used, n = self.cache.usage()
        if QMessageBox.question(self, "Clear audio cache",
                                f"Delete {n} cached sentences ({used / 2**20:.0f} MB)? They will be "
                                "regenerated when needed.") != QMessageBox.Yes:
            return
        self.controller.stop()
        self.cache.clear()
        self.controller.invalidate()
        self.show_message("info", "Audio cache cleared.")

    def _release_model(self) -> None:
        self.controller.pause()
        self.service.clear()
        for e in self.registry.loaded_engines():
            e.unload()
        self.show_message("info", "Speech model released from memory; it reloads when needed.")

    def _perf_stats(self) -> dict:
        e = self.engine
        model = "none"
        if e is not None:
            state = "loaded" if e.loaded else "not loaded (loads on demand)"
            model = f"{e.name} — {state}"
            if e.loaded:
                model += f" on {e.device_description()}"
        st = self.service.stats
        gen = (f"{self.service.pending()} queued · {st['generated']} generated · "
               f"{st['cache_hits']} cache hits · {st['failed']} failed")
        if st["last_rtf"]:
            gen += f" · last real-time factor {st['last_rtf']:.2f} (lower is faster)"
        used, n = self.cache.usage()
        cache = f"{used / 2**20:.1f} MB in {n} sentences (limit {self.settings.cache_limit_mb} MB)"
        return {"model": model, "generation": gen, "cache": cache}

    # ================================================================ misc
    def show_message(self, level: str, text: str, timeout: int = 8000) -> None:
        self.banner.setObjectName("error" if level == "error" else "banner")
        self.banner.style().unpolish(self.banner)
        self.banner.style().polish(self.banner)
        self.banner.setText(text)
        self.banner.setVisible(True)
        if level == "error":
            log.warning("UI error: %s", text)
            self._banner_timer.stop()
        else:
            self._banner_timer.start(timeout)

    def _save_position(self) -> None:
        if self.fingerprint and self.script:
            self.db.save_document(self.fingerprint, self.path or "", last_segment=self.controller.index)

    def _fill_recent(self) -> None:
        self.recent_menu.clear()
        for path, title in self.db.recent_documents():
            act = self.recent_menu.addAction(f"{title}  —  {path}")
            act.setEnabled(os.path.isfile(path))
            act.triggered.connect(lambda _c=False, p=path: self.open_file(p))
        if not self.recent_menu.actions():
            self.recent_menu.addAction("(none)").setEnabled(False)

    SHORTCUTS = [
        ("Space", "Play / pause"), ("→  /  ←", "Next / previous sentence"),
        ("R", "Repeat the current sentence"), ("Ctrl + .", "Stop"),
        ("Ctrl + O", "Open a screenplay"), ("Ctrl + C", "Copy the text selected in the PDF"),
        ("Esc", "Clear the PDF text selection"), ("Ctrl + B", "Show / hide the right-hand panel"),
        ("Ctrl + L", "Voice Lab (compare voices)"), ("Ctrl + I", "Script Inspector"),
        ("Ctrl + +  /  Ctrl + −", "Zoom in / out"), ("Ctrl + 0", "Fit page width"),
        ("F1", "This list"), ("Ctrl + Q", "Quit"),
        ("Mouse: click a word", "Jump to that sentence"),
        ("Mouse: drag over text", "Select text to copy (double-click selects a line)"),
        ("Mouse: right-click", "Copy, copy page text, read from here"),
    ]

    def show_shortcuts(self) -> None:
        rows = "".join(f"<tr><td style='padding:3px 18px 3px 0'><b>{k}</b></td><td>{v}</td></tr>"
                       for k, v in self.SHORTCUTS)
        box = QMessageBox(self)
        box.setWindowTitle("Keyboard shortcuts")
        box.setTextFormat(Qt.RichText)
        box.setText(f"<table>{rows}</table>")
        box.exec()

    def _about(self) -> None:
        QMessageBox.about(self, f"About {APP_NAME}", (
            f"<b>{APP_NAME}</b> {__version__}<br>Offline screenplay reader with character voices "
            "and word-synchronised PDF highlighting.<br><br>"
            "<b>Licences</b><br>"
            "Kokoro-82M model &amp; voices: Apache-2.0 (hexgrad)<br>"
            "misaki G2P: Apache-2.0 · spaCy en_core_web_sm: MIT · espeak-ng (OOV fallback): GPL-3.0<br>"
            "PySide6 / Qt: LGPL-3.0 · PyMuPDF / MuPDF: AGPL-3.0 (or commercial)<br>"
            "PyTorch: BSD-3-Clause · Windows SAPI voices: part of Windows<br><br>"
            "See LICENSES.md for redistribution notes. All processing happens on this computer."))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._sized:
            self._sized = True
            w = max(800, self._split.width())
            self._split.setSizes([int(w * 0.58), int(w * 0.42)])

    def closeEvent(self, event) -> None:
        try:
            self._save_position()
            self.settings.window_geometry = bytes(self.saveGeometry().toBase64()).decode()
            self.settings.narrator = self.characters.narrator.to_dict()
            self.settings.save(self.db)
            self.controller.stop()
            self.player.release()
            self.preview_player.release()
            self.designer.shutdown()
        finally:
            super().closeEvent(event)
