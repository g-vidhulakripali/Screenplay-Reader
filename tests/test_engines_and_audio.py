"""Real engines (skipped when unavailable) and real Qt audio playback."""
import os
import time

import numpy as np
import pytest

from screenplay_reader.speech_engine.base import SynthesisParams
from screenplay_reader.storage import write_wav
from screenplay_reader.synchronisation import align_words, build_request_text, timing_quality, token_char_ranges
from tests.conftest import wait_until

SAYS = ["Mr.", "Hale", "built", "this", "tower", "in", "1890,", "and", "it", "never", "went", "dark."]


def _engine(name):
    if name == "kokoro":
        from screenplay_reader.speech_engine.kokoro_engine import KokoroEngine
        eng = KokoroEngine()
    else:
        from screenplay_reader.speech_engine.sapi_engine import SapiEngine
        eng = SapiEngine()
    ok, why = eng.availability()
    if not ok:
        pytest.skip(why)
    return eng


@pytest.fixture(scope="module", params=["sapi", "kokoro"])
def engine(request):
    eng = _engine(request.param)
    yield eng
    eng.unload()


def _align(eng, says, **kw):
    text, ranges = build_request_text(says)
    voice = kw.pop("voice", None) or eng.list_voices()[0].id
    res = eng.synthesize(text, SynthesisParams(voice, **kw))
    ct = res.char_timings if res.char_timings is not None else token_char_ranges(text, res.token_timings)
    return res, align_words(ranges, ct, res.duration)


def test_real_engine_audio_and_word_timing(engine):
    res, timings = _align(engine, SAYS)
    assert res.sample_rate > 8000 and 1.5 < res.duration < 10
    assert np.max(np.abs(res.samples)) > 0.05  # not silence
    assert timing_quality(timings) == 1.0, [(t.word_index, t.source) for t in timings]
    assert [t.word_index for t in timings] == list(range(len(SAYS)))
    starts = [t.start_ms for t in timings]
    assert starts == sorted(starts)
    assert timings[-1].end_ms <= res.duration * 1000 + 50
    # word boundaries are spread over the utterance, not bunched (real timing)
    assert timings[len(SAYS) // 2].start_ms > 0.25 * res.duration * 1000


def test_engine_voices_cover_presentations(engine):
    genders = {v.gender for v in engine.list_voices()}
    assert {"female", "male"} <= genders
    if engine.id == "kokoro":
        assert "neutral" in genders  # blended voices


def test_speed_and_pitch(engine):
    voice = engine.list_voices()[0].id
    base, _ = _align(engine, SAYS[:6], voice=voice)
    fast, _ = _align(engine, SAYS[:6], voice=voice, speed=1.5)
    assert fast.duration < base.duration * 0.85
    high, t_high = _align(engine, SAYS[:6], voice=voice, pitch=1.15)
    assert abs(high.duration - base.duration) < 0.25 * base.duration  # pitch keeps duration
    assert timing_quality(t_high) == 1.0


def test_qt_audio_player_plays_pauses_and_finishes(qapp, tmp_path):
    from screenplay_reader.audio_player import AudioPlayer
    path = tmp_path / "tone.wav"
    sr = 22050
    t = np.arange(int(1.2 * sr)) / sr
    write_wav(path, (0.05 * np.sin(2 * np.pi * 330 * t)).astype(np.float32), sr)
    player = AudioPlayer()
    player.set_volume(0.05)
    done = []
    errors = []
    player.finished.connect(lambda: done.append(True))
    player.error.connect(lambda m: errors.append(m))
    player.play_file(str(path))
    if not wait_until(qapp, lambda: player.position() > 200 or errors, 8):
        pytest.skip("no audio output device available")
    if errors:
        pytest.skip(f"audio backend error: {errors[0]}")
    player.pause()
    wait_until(qapp, lambda: False, 0.2)
    p1 = player.position()
    wait_until(qapp, lambda: False, 0.4)
    assert abs(player.position() - p1) < 60  # position frozen while paused
    player.resume()
    assert wait_until(qapp, lambda: done, 8)
    player.release()
