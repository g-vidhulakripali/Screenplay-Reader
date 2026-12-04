"""Online Microsoft Edge voices: voice catalogue handling offline, plus one live
synthesis test that skips itself when there is no internet connection."""
import json
import os

import pytest

from screenplay_reader.speech_engine.edge_engine import CHILD_VOICES, EdgeEngine
from screenplay_reader.speech_engine.registry import EngineRegistry
from screenplay_reader.ui.cast_table import sorted_by_age

FAKE = [
    {"ShortName": "en-US-GuyNeural", "Gender": "Male", "Locale": "en-US",
     "VoiceTag": {"VoicePersonalities": ["Passion"]}},
    {"ShortName": "en-US-AnaNeural", "Gender": "Female", "Locale": "en-US",
     "VoiceTag": {"VoicePersonalities": ["Cute"]}},
    {"ShortName": "en-GB-SoniaNeural", "Gender": "Female", "Locale": "en-GB",
     "VoiceTag": {"VoicePersonalities": ["Friendly", "Positive"]}},
    {"ShortName": "fr-FR-DeniseNeural", "Gender": "Female", "Locale": "fr-FR", "VoiceTag": {}},
]


@pytest.fixture
def cached_catalogue(tmp_path, monkeypatch):
    monkeypatch.setenv("SCREENPLAY_READER_DATA", str(tmp_path))
    (tmp_path / "edge_voices.json").write_text(json.dumps(FAKE), encoding="utf-8")


def test_catalogue_from_cache_without_network(cached_catalogue):
    eng = EdgeEngine()
    assert eng.availability() == (True, "")  # no network call at start-up
    vs = eng.list_voices()
    assert {v.id for v in vs} == {"en-US-GuyNeural", "en-US-AnaNeural", "en-GB-SoniaNeural"}
    ana = eng.voice_info("en-US-AnaNeural")
    assert ana.age == "child" and "en-US-AnaNeural" in CHILD_VOICES
    females = sorted_by_age(v for v in vs if v.gender == "female")
    assert females[0].id == "en-US-AnaNeural"  # children first, then adults
    assert eng.voice_info("en-US-GuyNeural").liveliness == "lively"


def test_registered_and_preferred_narrator(cached_catalogue):
    from screenplay_reader.character_manager import CharacterManager
    eng = EngineRegistry().get("edge")
    assert eng.id == "edge" and eng.capabilities.word_timing
    assert CharacterManager().lively_narrator(eng) == "en-US-GuyNeural"


def test_live_synthesis_with_word_timing(tmp_path, monkeypatch):
    if os.environ.get("SR_SKIP_ONLINE"):
        pytest.skip("online tests disabled")
    monkeypatch.setenv("SCREENPLAY_READER_DATA", str(tmp_path))
    from screenplay_reader.speech_engine.base import EngineError, SynthesisParams
    from screenplay_reader.synchronisation import (align_words, build_request_text,
                                                   timing_quality, token_char_ranges)
    eng = EdgeEngine()
    says = ["I", "have", "kept", "this", "light", "burning", "for", "thirty", "years."]
    text, ranges = build_request_text(says)
    try:
        res = eng.synthesize(text, SynthesisParams("en-US-GuyNeural", 1.1, 0.95))
    except EngineError as exc:
        pytest.skip(f"online service not reachable: {exc}")
    timings = align_words(ranges, token_char_ranges(text, res.token_timings), res.duration)
    assert res.sample_rate >= 16000 and 1.0 < res.duration < 8.0
    assert timing_quality(timings) == 1.0
