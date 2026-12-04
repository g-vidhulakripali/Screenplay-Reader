"""Acceptance test through the real main window: open -> parse -> voices ->
play -> sentence + word highlighting -> pause/resume/replay -> engine switch
-> close -> reopen and resume. Runs with all network access blocked."""
import os
import socket

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton

import pytest

from screenplay_reader.app.controller import State
from screenplay_reader.screenplay_parser.models import NARRATOR
from tests.conftest import wait_until
from tests.synthetic_screenplay import EXPECTED_CHARACTERS


@pytest.fixture
def no_network(monkeypatch):
    real_connect = socket.socket.connect

    def guarded(self, address):
        host = address[0] if isinstance(address, tuple) else str(address)
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"Network access attempted: {address}")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded)
    monkeypatch.setattr(socket, "create_connection",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError(f"Network: {a}")))


def _make_window(engine_id, tmp_path, show_cast=False):
    from screenplay_reader.speech_engine.registry import EngineRegistry
    from screenplay_reader.speech_engine.service import GenerationService
    from screenplay_reader.storage import AppSettings, AudioCache, Database
    from screenplay_reader.ui.main_window import MainWindow
    db = Database(tmp_path / "e2e.sqlite3")
    settings = AppSettings.load(db)
    settings.engine_id = engine_id
    settings.sentence_gap_ms = 0
    settings.volume = 0.05
    settings.show_cast_on_open = show_cast
    reg = EngineRegistry()
    if not reg.get(engine_id).availability()[0]:
        pytest.skip(reg.get(engine_id).availability()[1])
    cache = AudioCache(db, tmp_path / "cache")
    svc = GenerationService(reg, cache)
    win = MainWindow(db, settings, reg, cache, svc)
    win.resize(1400, 900)
    win.show()
    return win, db, svc, settings


def _close(win, db, svc):
    win.close()
    svc.shutdown()
    db.close()


@pytest.mark.parametrize("engine_id", ["sapi", "kokoro"])
def test_full_reading_session(qapp, tmp_path, sample_pdf, no_network, engine_id):
    win, db, svc, settings = _make_window(engine_id, tmp_path)
    try:
        win.open_file(sample_pdf)
        assert wait_until(qapp, lambda: win.script is not None, 30)
        # 1-5: document shown, characters and actions identified, voices assigned
        assert win.pdf_view.canvas.doc is not None and win.pdf_view.canvas.doc.page_count == 5
        assert set(win.script.characters) == EXPECTED_CHARACTERS
        eng = win.engine
        voices = {n: win.characters.voice_for(n, eng) for n in EXPECTED_CHARACTERS}
        voices[NARRATOR] = win.characters.voice_for(NARRATOR, eng)
        assert len(set(voices.values())) >= min(5, len(eng.list_voices()))
        assert win.chars_panel.table.rowCount() == 5

        # 6-8: play, hear, see sentence + word highlight on the PDF
        ctl = win.controller
        words = []
        ctl.word_changed.connect(lambda i, w: words.append((i, w)))
        ctl.play()
        assert wait_until(qapp, lambda: ctl.state == State.PLAYING, 240), ctl.state
        assert wait_until(qapp, lambda: any(w >= 0 for _, w in words), 15)
        canvas = win.pdf_view.canvas
        seg = ctl.current_segment
        assert canvas.sentence_rects, "sentence highlight drawn"
        assert {p for p, _ in canvas.sentence_rects} == {sw.word.page for sw in seg.words if sw.say}
        assert wait_until(qapp, lambda: canvas.word_rect is not None, 10)
        i, w = ctl.index, ctl.current_word
        if w >= 0:
            word = ctl.current_segment.words[w].word
            assert canvas.word_rect == (word.page, word.rect)
        assert "Word sync: engine timestamps" in win.reader.sync_label.text()

        # 9: pause / resume / replay / navigate
        ctl.pause()
        assert ctl.state == State.PAUSED
        ctl.play()
        assert ctl.state == State.PLAYING
        idx = ctl.index
        ctl.repeat()
        assert wait_until(qapp, lambda: ctl.state == State.PLAYING and ctl.index == idx, 60)
        ctl.next()
        assert wait_until(qapp, lambda: ctl.state == State.PLAYING and ctl.index == idx + 1, 60)
        assert wait_until(qapp, lambda: ctl.index >= idx + 2, 90), "advances automatically"

        # live engine switch (Kokoro <-> SAPI) keeps the position
        other = "sapi" if engine_id == "kokoro" else "kokoro"
        if win.registry.get(other).availability()[0]:
            pos = ctl.index
            win.switch_engine(other)
            assert ctl.index == pos
            assert wait_until(qapp, lambda: ctl.index > pos and ctl.state == State.PLAYING and
                              ctl.current_audio is not None and
                              ctl.current_audio.engine_id == other, 240)
        ctl.pause()
        saved = ctl.index
    finally:
        _close(win, db, svc)

    # 10: reopen -> resumes where we stopped, still offline
    win, db, svc, settings = _make_window(settings.engine_id, tmp_path)
    try:
        win.open_file(sample_pdf)
        assert wait_until(qapp, lambda: win.script is not None, 30)
        assert win.controller.index == saved
        assert "Resuming" in win.banner.text()
    finally:
        _close(win, db, svc)


def test_click_on_pdf_jumps_to_sentence(qapp, tmp_path, sample_pdf):
    win, db, svc, _ = _make_window("sapi", tmp_path)
    try:
        win.open_file(sample_pdf)
        assert wait_until(qapp, lambda: win.script is not None, 30)
        target = next(s for s in win.script.segments if s.display_text == "We cannot see the shore.")
        w = target.words[1].word
        win._on_pdf_click(w.page, (w.x0 + w.x1) / 2, (w.y0 + w.y1) / 2)
        assert win.controller.index == target.index
        # clicking a camera direction jumps to the next readable sentence and explains why
        cam = next(b for b in win.script.blocks if b.text == "ANGLE ON THE WINDOW")
        cw = cam.lines[0].words[0]
        win._on_pdf_click(cw.page, cw.x0 + 1, cw.y0 + 1)
        assert "not read aloud" in win.banner.text()
        assert win.script.segments[win.controller.index].display_text.startswith("Outside")
    finally:
        _close(win, db, svc)


def test_rapid_navigation_does_not_freeze(qapp, tmp_path, sample_pdf):
    """Pressing Next/Previous quickly during real playback used to deadlock
    QMediaPlayer.stop(); the QAudioSink player must stay responsive."""
    import time
    win, db, svc, _ = _make_window("sapi", tmp_path)
    try:
        win.open_file(sample_pdf)
        assert wait_until(qapp, lambda: win.script is not None, 30)
        ctl = win.controller
        ctl.play()
        assert wait_until(qapp, lambda: ctl.state == State.PLAYING, 60)
        t0 = time.time()
        for k in range(30):
            (ctl.next if k % 3 else ctl.previous)()
            wait_until(qapp, lambda: False, 0.05)
            ctl.pause() if k % 7 == 0 else None
            ctl.play() if k % 7 == 0 else None
        assert time.time() - t0 < 20, "UI thread blocked"
        target = ctl.index
        assert wait_until(qapp, lambda: ctl.state == State.PLAYING and ctl.index == target, 60)
        assert wait_until(qapp, lambda: ctl.index > target, 60), "keeps reading afterwards"
    finally:
        _close(win, db, svc)


def test_cast_screen_and_fixed_reader_cast(qapp, tmp_path, sample_pdf):
    """Cast & Voices opens first; voices chosen there show up everywhere
    and the Reader's cast list stays fixed while reading."""
    win, db, svc, settings = _make_window("sapi", tmp_path, show_cast=True)
    try:
        win.open_file(sample_pdf)
        assert wait_until(qapp, lambda: win._cast_dialog is not None, 30)
        dlg = win._cast_dialog
        table = dlg.table
        assert table.names[0] == NARRATOR and set(table.names[1:]) == EXPECTED_CHARACTERS
        # pick a different voice for MAYA in the dialog: pending + sample, not yet applied
        row = table.names.index("MAYA")
        combo = table.cellWidget(row, table._col["Voice"])
        current = combo.currentData()
        tried = []
        table.voice_tried.connect(lambda n, v: tried.append((n, v)))
        target = next(combo.itemData(i) for i in range(combo.count())
                      if combo.itemData(i) and combo.itemData(i) != current)
        combo.setCurrentIndex(combo.findData(target))
        assert tried[-1] == ("MAYA", target)  # sample requested immediately
        assert win.characters.voice_for("MAYA", win.engine) == current  # not applied yet
        assert table.pending == {"MAYA": target} and dlg.changes.isVisibleTo(dlg)
        assert "●" in table.item(row, 0).text()  # row marked as changed
        table.reset()  # Reset -> back to the saved voice
        assert combo.currentData() == current and not table.pending
        combo.setCurrentIndex(combo.findData(target))
        table.save()  # Save -> applied everywhere
        assert win.characters.voice_for("MAYA", win.engine) == target
        assert table.cellWidget(row, table._col["Voice"]) is combo  # not rebuilt under the user
        rc = win.reader.cast
        assert rc.cellWidget(rc.names.index("MAYA"), rc._col["Voice"]).currentData() == target
        # the mouse wheel over an unfocused voice list scrolls, it never changes the voice
        from PySide6.QtCore import QPoint, QPointF, Qt as _Qt
        from PySide6.QtGui import QWheelEvent
        before = combo.currentIndex()
        ev = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, -120),
                         _Qt.NoButton, _Qt.NoModifier, _Qt.NoScrollPhase, False)
        combo.wheelEvent(ev)
        assert combo.currentIndex() == before and not table.pending
        # start reading from the dialog
        reader_combo = rc.cellWidget(0, rc._col["Voice"])
        dlg.findChild(type(dlg.show_again))  # dialog still alive
        next(b for b in dlg.findChildren(QPushButton) if b.text() == "Start reading").click()
        assert wait_until(qapp, lambda: win._cast_dialog is None and win.controller.state == State.PLAYING, 60)
        # cast list stays the same widgets while sentences change; speaker highlighted
        speakers = set()
        for _ in range(6):
            win.controller.next()
            wait_until(qapp, lambda: False, 0.1)
            seg = win.controller.current_segment
            speakers.add(seg.speaker)
            it = rc.item(rc.names.index(seg.speaker), 0)
            assert it.font().bold()
        assert rc.cellWidget(0, rc._col["Voice"]) is reader_combo
        assert rc.rowCount() == 5
    finally:
        _close(win, db, svc)
    win, db, svc, _ = _make_window("sapi", tmp_path, show_cast=True)
    try:
        win.open_file(sample_pdf)
        assert wait_until(qapp, lambda: win.script is not None, 30)
        assert win.characters.voice_for("MAYA", win.engine) == target  # saved with the screenplay
    finally:
        _close(win, db, svc)


def test_bottom_play_button_and_panel_toggle(qapp, tmp_path, sample_pdf):
    win, db, svc, settings = _make_window("sapi", tmp_path)
    try:
        win.open_file(sample_pdf)
        assert wait_until(qapp, lambda: win.script is not None, 30)
        win.transport.play_btn.click()  # play lives in the bottom bar
        assert wait_until(qapp, lambda: win.controller.state == State.PLAYING, 60)
        assert win.transport.play_btn.text() == "Pause"
        w_before = win.pdf_view.width()
        win.transport.panel_btn.click()  # hide the right panel
        wait_until(qapp, lambda: False, 0.2)
        assert not win._right.isVisible() and not settings.show_side_panel
        assert win.pdf_view.width() > w_before  # PDF takes the space
        assert win.transport.isVisible()  # controls still reachable
        win.act_panel.trigger()  # Ctrl+B brings it back
        assert win._right.isVisible() and win.transport.panel_btn.isChecked()
    finally:
        _close(win, db, svc)


def test_voice_lists_sorted_younger_to_older():
    from screenplay_reader.speech_engine.base import AGE_ORDER, VoiceInfo, assign_ages
    from screenplay_reader.ui.cast_table import sorted_by_age
    vs = [VoiceInfo(f"v{i}", f"V{i}", "male", pitch_hz=p) for i, p in enumerate([120, 170, 95, 140, 150, 110])]
    aged = assign_ages(vs, {"v1": "older"})  # a high but elderly voice
    order = [v.id for v in sorted_by_age(aged)]
    assert order[-1] == "v1" and order[0] == "v4"  # highest normal pitch first, override last
    ranks = [AGE_ORDER[v.age] for v in sorted_by_age(aged)]
    assert ranks == sorted(ranks)


def test_background_beds_off_by_default_and_migrated(tmp_path):
    from screenplay_reader.storage import AppSettings, Database
    assert not AppSettings().ambience_enabled and not AppSettings().music_enabled
    db = Database(tmp_path / "old.sqlite3")
    db.set_setting("app_settings", {"ambience_enabled": True, "music_enabled": True,
                                    "ambience_volume": 0.35, "sfx_enabled": True})
    s = AppSettings.load(db)  # settings saved by the previous version
    assert not s.ambience_enabled and not s.music_enabled and s.sfx_enabled
    assert s.ambience_volume < 0.2
    s.ambience_enabled = True
    s.save(db)
    assert AppSettings.load(db).ambience_enabled  # a later opt-in is respected
    db.close()


def test_sentence_emotion_menu(qapp, tmp_path, sample_pdf):
    """Pick every emotion from the Reader's menu exactly as a click does."""
    from screenplay_reader.emotion_engine import Emotion
    win, db, svc, _ = _make_window("sapi", tmp_path)
    try:
        win.open_file(sample_pdf)
        assert wait_until(qapp, lambda: win.script is not None, 30)
        combo = win.reader.emotion
        seg = win.controller.current_segment
        for emo in Emotion:
            combo.setCurrentIndex(combo.findText(emo.label))
            combo.activated.emit(combo.currentIndex())
            assert seg.user_emotion == emo
            assert win.overrides.segment_emotions[seg.key] == emo.value
            assert win.controller.resolve_emotion(seg) == (emo, seg.resolve_emotion()[1])
        combo.setCurrentIndex(0)  # "Automatic"
        combo.activated.emit(0)
        assert seg.user_emotion is None and seg.key not in win.overrides.segment_emotions
        combo.setCurrentIndex(combo.findText("Suspenseful"))
        combo.activated.emit(combo.currentIndex())
    finally:
        _close(win, db, svc)
    win, db, svc, _ = _make_window("sapi", tmp_path)
    try:
        win.open_file(sample_pdf)
        assert wait_until(qapp, lambda: win.script is not None, 30)
        seg = win.script.segments[win.controller.index]
        assert seg.user_emotion == Emotion.SUSPENSEFUL  # saved with the screenplay
        assert win.reader.emotion.currentText() == "Suspenseful"
    finally:
        _close(win, db, svc)


def test_inspector_correction_persists(qapp, tmp_path, sample_pdf):
    win, db, svc, _ = _make_window("sapi", tmp_path)
    try:
        win.open_file(sample_pdf)
        assert wait_until(qapp, lambda: win.script is not None, 30)
        block = next(b for b in win.script.blocks if b.text.startswith("Maya grabs"))
        win._on_block_type(block.id, "ignored")
        assert "Maya grabs the radio handset." not in [s.speak_text for s in win.script.segments]
    finally:
        _close(win, db, svc)
    win, db, svc, _ = _make_window("sapi", tmp_path)
    try:
        win.open_file(sample_pdf)
        assert wait_until(qapp, lambda: win.script is not None, 30)
        assert "Maya grabs the radio handset." not in [s.speak_text for s in win.script.segments]
        assert win.script.block_by_id(block.id).overridden
    finally:
        _close(win, db, svc)


def test_select_and_copy_text_from_pdf(qapp, tmp_path, sample_pdf):
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest
    win, db, svc, _ = _make_window("sapi", tmp_path)
    try:
        win.open_file(sample_pdf)
        assert wait_until(qapp, lambda: win.script is not None, 30)
        canvas = win.pdf_view.canvas
        seg = next(s for s in win.script.segments if s.display_text == "We cannot see the shore.")
        first, last = seg.words[0].word, seg.words[-1].word

        def pt(w):
            r = canvas.map_rect(w.page, w.rect)
            return QPoint(int(r.center().x()), int(r.center().y()))
        before = win.controller.index
        QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, pt(first))
        QTest.mouseMove(canvas, pt(last))
        QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, pt(last))
        # the PDF wraps this line after "We"; the copy keeps the page's line break
        assert " ".join(canvas.selected_text().split()) == "We cannot see the shore."
        assert win.controller.index == before  # dragging selects, it does not jump
        win.act_copy.trigger()  # Ctrl+C
        assert QGuiApplication.clipboard().text() == canvas.selected_text()
        assert "Copied 24 characters" in win.banner.text()
        win.act_unselect.trigger()  # Esc
        assert not canvas.has_selection()
        # selection across lines keeps the PDF's line breaks
        two = [w for w in canvas._words if w.text in ("Gone?",)][:1]
        if two:
            start = two[0]
            end = next(w for w in canvas._words if w.index > start.index and w.text == "years.")
            QTest.mousePress(canvas, Qt.LeftButton, Qt.NoModifier, pt(start))
            QTest.mouseMove(canvas, pt(end))
            QTest.mouseRelease(canvas, Qt.LeftButton, Qt.NoModifier, pt(end))
            assert "\n" in canvas.selected_text() and canvas.selected_text().endswith("years.")
        # a plain click still jumps to the sentence
        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, pt(first))
        assert win.controller.index == seg.index and not canvas.has_selection()
        # shortcuts are visible on screen
        assert "Space" in win.transport.keys_hint.text() and "F1" in win.transport.keys_hint.text()
    finally:
        _close(win, db, svc)


def test_voice_lab_applies_voice_speed_and_pitch(qapp, tmp_path, sample_pdf):
    win, db, svc, _ = _make_window("sapi", tmp_path)
    try:
        win.open_file(sample_pdf)
        assert wait_until(qapp, lambda: win.script is not None, 30)
        win.open_voice_lab()
        lab = win._voice_lab
        lab.target.setCurrentIndex(lab.target.findData("MAYA"))
        own = win.characters.voice_for("MAYA", win.engine)
        assert lab._selected() == [own]  # picking the character highlights their voice
        # same voice, only deeper: nothing else to choose
        lab.pitch.setValue(0.9)
        lab.table.clearSelection()
        lab.apply_btn.click()
        assert win.characters.voice_for("MAYA", win.engine) == own
        assert win.characters.profile("MAYA").pitch == 0.9
        t = win.chars_panel.table
        assert t.cellWidget(t.names.index("MAYA"), t._col["Pitch"]).value() == 0.9
        rc = win.reader.cast
        assert rc.cellWidget(rc.names.index("MAYA"), rc._col["Pitch"]).value() == 0.9
        lab.target.setCurrentIndex(0)
        lab.target.setCurrentIndex(lab.target.findData("MAYA"))
        assert lab.pitch.value() == 0.9  # re-opening the character shows what was saved

        lab.speed.setValue(1.2)
        lab.pitch.setValue(1.15)
        lab.table.selectRow(0)
        vid = lab._selected()[0]
        lab.apply_btn.click()
        prof = win.characters.profile("MAYA")
        assert win.characters.voice_for("MAYA", win.engine) == vid
        assert (prof.speed, prof.pitch) == (1.2, 1.15)
        seg = next(i for i, s in enumerate(win.script.segments) if s.speaker == "MAYA")
        job = win.controller.build_job(seg, 0)
        assert job.voice_id == vid and abs(job.pitch / 1.15 - 1) <= 0.07  # applied to the real reading
        t = win.chars_panel.table
        row = t.names.index("MAYA")
        assert t.cellWidget(row, t._col["Pitch"]).value() == 1.15  # visible in the cast list
        assert "pitch 1.15" in lab.status.text()
        lab.close()
    finally:
        _close(win, db, svc)


def test_cast_pitch_is_pending_until_saved(qapp, tmp_path, sample_pdf):
    """Pitch in the cast list: arrow clicks count, a sample plays at the new
    pitch, Save applies it to the reading and every list, Reset undoes it."""
    win, db, svc, _ = _make_window("sapi", tmp_path)
    try:
        win.open_file(sample_pdf)
        assert wait_until(qapp, lambda: win.script is not None, 30)
        t = win.chars_panel.table
        row = t.names.index("MAYA")
        spin = t.cellWidget(row, t._col["Pitch"])
        tried = []
        t.voice_tried.connect(lambda n, v: tried.append(n))
        spin.stepDown()  # an arrow click - no Enter needed
        spin.stepDown()
        assert abs(spin.value() - 0.96) < 1e-9
        assert win.characters.profile("MAYA").pitch == 1.0  # not applied yet
        assert t.pending_count() == 1 and "●" in t.item(row, 0).text()
        assert t.tune_for("MAYA") == (1.0, 0.96)
        assert wait_until(qapp, lambda: tried == ["MAYA"], 5)  # one sample after the clicks
        t.reset()
        assert spin.value() == 1.0 and t.pending_count() == 0
        spin.setValue(0.88)
        t.save()
        assert win.characters.profile("MAYA").pitch == 0.88 and t.pending_count() == 0
        rc = win.reader.cast
        assert rc.cellWidget(rc.names.index("MAYA"), rc._col["Pitch"]).value() == 0.88
        seg = next(i for i, s in enumerate(win.script.segments) if s.speaker == "MAYA")
        assert abs(win.controller.build_job(seg, 0).pitch / 0.88 - 1) <= 0.07
        saved = db.get_document(win.fingerprint)
        assert saved["characters"]["characters"]["MAYA"]["pitch"] == 0.88  # survives a restart
    finally:
        _close(win, db, svc)


def test_cast_list_shows_casting_and_recasts_on_gender_or_age(qapp, tmp_path, sample_pdf):
    win, db, svc, _ = _make_window("sapi", tmp_path)
    try:
        win.open_file(sample_pdf)
        assert wait_until(qapp, lambda: win.script is not None, 30)
        t = win.chars_panel.table
        genders = {v.id: v.gender for v in win.engine.list_voices()}
        # described characters got matching voices; the reason is on the name
        assert genders[win.characters.voice_for("ELI", win.engine)] == "male"
        assert genders[win.characters.voice_for("MAYA", win.engine)] == "female"
        eli = t.names.index("ELI")
        assert t.cellWidget(eli, t._col["Age"]).currentText() == "older"
        assert "60s" in t.item(eli, 0).toolTip()
        # never described -> flagged with '?'
        ok = t.names.index("DR. OKAFOR")
        assert t.item(ok, 0).text().endswith("?")
        # the user says Dr. Okafor is a woman: a female voice is picked and played
        tried = []
        t.voice_tried.connect(lambda n, v: tried.append((n, v)))
        t.cellWidget(ok, t._col["Presentation"]).setCurrentText("female")
        assert tried and genders[tried[-1][1]] == "female"
        assert not t.item(ok, 0).text().endswith("?")
        t.save()
        assert genders[win.characters.voice_for("DR. OKAFOR", win.engine)] == "female"
        assert win.characters.profile("DR. OKAFOR").presentation_source == "user"
    finally:
        _close(win, db, svc)
