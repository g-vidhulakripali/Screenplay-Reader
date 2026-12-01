"""Voice assignment, cache keys, cache eviction and persistence."""
import numpy as np

from screenplay_reader.character_manager import CharacterManager
from screenplay_reader.screenplay_parser.models import NARRATOR
from screenplay_reader.storage import AppSettings, AudioCache, cache_key
from tests.fakes import FakeEngine


def test_distinct_voices_respecting_presentation():
    eng = FakeEngine()
    cm = CharacterManager()
    cm.ensure_characters({"MAYA": "female", "ELI": "male", "JUNE": "neutral", "DR. OKAFOR": "any"})
    cm.assign_voices(eng, ["ELI", "MAYA", "DR. OKAFOR", "JUNE"])
    voices = {n: cm.voice_for(n, eng) for n in ["ELI", "MAYA", "DR. OKAFOR", "JUNE"]}
    voices[NARRATOR] = cm.voice_for(NARRATOR, eng)
    assert len(set(voices.values())) == 5, voices
    info = {v.id: v.gender for v in eng.list_voices()}
    assert info[voices["MAYA"]] == "female"
    assert info[voices["ELI"]] == "male"
    assert info[voices["JUNE"]] == "neutral"


def test_voices_are_kept_per_engine_and_serialised():
    a, b = FakeEngine("a"), FakeEngine("b")
    cm = CharacterManager()
    cm.ensure_characters({"MAYA": "female"})
    cm.set_voice("MAYA", "a", "a_f2")
    cm.assign_voices(b, ["MAYA"])
    assert cm.voice_for("MAYA", a) == "a_f2"
    assert cm.voice_for("MAYA", b).startswith("b_f")
    cm.profile("MAYA").speed = 1.2
    cm2 = CharacterManager()
    cm2.load_dict(cm.to_dict())
    assert cm2.voice_for("MAYA", a) == "a_f2"
    assert cm2.profile("MAYA").speed == 1.2
    cm2.rename("MAYA", "MAYA ROSE")
    assert cm2.voice_for("MAYA ROSE", a) == "a_f2"


def test_cache_key_covers_all_settings():
    base = dict(engine_id="kokoro", engine_version="1", voice_id="af_heart", speed=1.0, pitch=1.0,
                gain=1.0, says=["Hello", "there."])
    k = cache_key(**base)
    for field, value in [("engine_id", "sapi"), ("engine_version", "2"), ("voice_id", "am_adam"),
                         ("speed", 1.1), ("pitch", 1.05), ("gain", 0.5), ("says", ["Hello", "there!"])]:
        assert cache_key(**{**base, field: value}) != k, field
    assert cache_key(**base) == k


def test_audio_cache_roundtrip_and_eviction(db, tmp_path):
    cache = AudioCache(db, tmp_path / "c", limit_mb=1)
    samples = np.zeros(24000, dtype=np.float32)  # 1 s -> ~48 KB
    first = cache.put("k0", "e", "v", samples, 24000, [[0, 0, 100, "engine"]])
    got = cache.get("k0")
    assert got.file == first.file and got.duration_ms == 1000 and got.timings == [[0, 0, 100, "engine"]]
    for i in range(1, 40):
        cache.put(f"k{i}", "e", "v", samples, 24000, [])
    used, n = cache.usage()
    assert used <= 1024 * 1024 and n < 40
    assert cache.get("k0") is None  # least recently used went first
    cache.clear()
    assert cache.usage() == (0, 0)


def test_settings_and_document_state_persist(db):
    s = AppSettings()
    s.engine_id = "sapi"
    s.playback_speed = 1.3
    s.read_scene_headings = False
    s.save(db)
    s2 = AppSettings.load(db)
    assert (s2.engine_id, s2.playback_speed, s2.read_scene_headings) == ("sapi", 1.3, False)
    db.save_document("abc", "C:/x.pdf", "X", last_segment=7, overrides={"renames": {"A": "B"}})
    db.save_document("abc", "C:/x.pdf", last_segment=9)
    d = db.get_document("abc")
    assert d["last_segment"] == 9 and d["overrides"]["renames"] == {"A": "B"}
    assert db.recent_documents()[0][0] == "C:/x.pdf"
