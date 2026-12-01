"""Acceptance test through the real main window: open -> parse -> voices ->
play -> sentence + word highlighting -> pause/resume/replay -> engine switch
-> close -> reopen and resume. Runs with all network access blocked."""
import os
import socket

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


def _make_window(engine_id, tmp_path):
    from screenplay_reader.speech_engine.registry import EngineRegistry
    from screenplay_reader.speech_engine.service import GenerationService
    from screenplay_reader.storage import AppSettings, AudioCache, Database
    from screenplay_reader.ui.main_window import MainWindow
    db = Database(tmp_path / "e2e.sqlite3")
    settings = AppSettings.load(db)
    settings.engine_id = engine_id
    settings.sentence_gap_ms = 0
    settings.volume = 0.05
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
