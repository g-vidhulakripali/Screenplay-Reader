"""Playback controller: play/pause/resume/replay/navigation, word sync, and
live voice / engine switching without losing position or duplicating text."""
import pytest

from screenplay_reader.app.controller import ReadingController, State
from screenplay_reader.character_manager import CharacterManager
from screenplay_reader.screenplay_parser.models import NARRATOR
from screenplay_reader.speech_engine.registry import EngineRegistry
from screenplay_reader.speech_engine.service import GenerationService
from screenplay_reader.storage import AppSettings, AudioCache
from tests.conftest import wait_until
from tests.fakes import FakeEngine, FakePlayer


@pytest.fixture
def env(qapp, db, tmp_path, script):
    fa, fb = FakeEngine("fake"), FakeEngine("fake2", ms_per_char=12)
    reg = EngineRegistry(extra={"fake": fa, "fake2": fb})
    cache = AudioCache(db, tmp_path / "cache")
    svc = GenerationService(reg, cache)
    settings = AppSettings()
    settings.engine_id = "fake"
    settings.sentence_gap_ms = 0
    cm = CharacterManager()
    cm.ensure_characters({n: c.pronoun_hint for n, c in script.characters.items()})
    cm.assign_voices(fa, list(script.characters))
    player = FakePlayer()
    ctl = ReadingController(svc, reg, cm, settings, player, FakePlayer())
    words, segs = [], []
    ctl.word_changed.connect(lambda i, w: words.append((i, w)))
    ctl.segment_changed.connect(lambda i: segs.append(i))
    ctl.set_script(script)
    yield dict(ctl=ctl, player=player, svc=svc, fa=fa, fb=fb, cm=cm, settings=settings, words=words,
               segs=segs, app=qapp, script=script, cache=cache)
    svc.shutdown()


def play_until_playing(e, index=None):
    ctl = e["ctl"]
    assert wait_until(e["app"], lambda: ctl.state == State.PLAYING and
                      (index is None or ctl.index == index)), ctl.state


def test_play_generates_then_plays_with_word_sync(env):
    ctl, player = env["ctl"], env["player"]
    ctl.play()
    assert ctl.state in (State.BUFFERING, State.PLAYING)
    play_until_playing(env, 0)
    audio = ctl.current_audio
    assert audio and audio.timings and all(t.source == "engine" for t in audio.timings)
    seg = env["script"].segments[0]
    spoken = [i for i, sw in enumerate(seg.words) if sw.say]
    seen = []
    for t in audio.timings:  # walk the clock through every word
        player.pos = t.start_ms + 1
        ctl._on_tick()
        seen.append(ctl.current_word)
    assert seen == spoken  # each spoken word highlighted in order, silent words skipped


def test_pause_resume_and_replay(env):
    ctl, player = env["ctl"], env["player"]
    ctl.play()
    play_until_playing(env, 0)
    player.pos = 120
    ctl.pause()
    assert ctl.state == State.PAUSED and not player.playing
    files = list(player.played)
    ctl.play()  # resume, not restart
    assert ctl.state == State.PLAYING and player.playing and player.played == files
    assert player.pos == 120
    ctl.repeat()
    play_until_playing(env, 0)
    assert player.played[-1] == files[-1] and len(player.played) == len(files) + 1


def test_sequential_playback_without_gaps_or_duplicates(env):
    ctl, player = env["ctl"], env["player"]
    ctl.play()
    played_indices = []
    for k in range(6):
        play_until_playing(env, k)
        played_indices.append(ctl.index)
        player.finish()
    assert played_indices == list(range(6))


def test_navigation(env):
    ctl = env["ctl"]
    ctl.next()
    ctl.next()
    assert ctl.index == 2 and ctl.state != State.PLAYING
    ctl.previous()
    assert ctl.index == 1
    ctl.jump_to(10, autoplay=True)
    play_until_playing(env, 10)
    ctl.next()
    play_until_playing(env, 11)
    ctl.stop()
    assert ctl.state == State.STOPPED and ctl.index == 11


def test_voice_change_applies_from_next_sentence(env):
    ctl, player, cm, fa = env["ctl"], env["player"], env["cm"], env["fa"]
    segs = env["script"].segments
    i = next(k for k, s in enumerate(segs) if s.speaker == "ELI" and segs[k + 1].speaker == "ELI")
    ctl.jump_to(i, autoplay=True)
    play_until_playing(env, i)
    current_file = player.played[-1]
    old_voice = ctl.current_audio.voice_id
    new_voice = next(v.id for v in fa.list_voices() if v.id != old_voice and v.gender == "male")
    cm.set_voice("ELI", "fake", new_voice)
    ctl.invalidate()
    # current sentence keeps playing, position and index unchanged
    assert ctl.state == State.PLAYING and ctl.index == i and player.played[-1] == current_file
    player.finish()
    play_until_playing(env, i + 1)
    assert ctl.current_audio.voice_id == new_voice
    assert ctl.index == i + 1  # no restart, no skipped or repeated sentence


def test_engine_switch_during_playback(env):
    ctl, player, cm, settings = env["ctl"], env["player"], env["cm"], env["settings"]
    reg = ctl.registry
    ctl.jump_to(3, autoplay=True)
    play_until_playing(env, 3)
    assert ctl.current_audio.engine_id == "fake"
    # lookahead for the old engine is cached/queued at this point
    wait_until(env["app"], lambda: 4 in ctl._ready)
    settings.engine_id = "fake2"
    cm.assign_voices(reg.get("fake2"), list(env["script"].characters))
    ctl.invalidate()
    assert ctl.state == State.PLAYING and ctl.index == 3
    player.finish()
    play_until_playing(env, 4)
    a = ctl.current_audio
    assert a.engine_id == "fake2" and a.voice_id.startswith("fake2_")
    assert a.timings, "word timing recalculated for the new engine"
    # nothing from the old engine is ever served for the new settings
    for idx, sa in ctl._ready.items():
        assert sa.engine_id == "fake2" or (idx == 3), (idx, sa.engine_id)
    assert env["fa"].unload_count >= 1  # only one engine resident


def test_cache_reuse_and_speed_change(env):
    ctl, fa = env["ctl"], env["fa"]
    ctl.play()
    play_until_playing(env, 0)
    n_calls = len(fa.calls)
    ctl.stop()
    ctl.jump_to(0, autoplay=True)
    play_until_playing(env, 0)
    assert len(fa.calls) >= n_calls  # lookahead may add calls...
    first_texts = [c for c in fa.calls if c[0] == env["script"].segments[0].speak_text]
    assert len(first_texts) == 1  # ...but sentence 0 was never regenerated
    env["settings"].playback_speed = 1.5
    ctl.invalidate()
    ctl.jump_to(0, autoplay=True)
    play_until_playing(env, 0)
    first_texts = [c for c in fa.calls if c[0] == env["script"].segments[0].speak_text]
    assert len(first_texts) == 2  # new speed -> new audio, old cache not reused


def test_end_of_script(env):
    ctl, player = env["ctl"], env["player"]
    finished = []
    ctl.finished.connect(lambda: finished.append(True))
    last = len(env["script"].segments) - 1
    ctl.jump_to(last, autoplay=True)
    play_until_playing(env, last)
    player.finish()
    assert wait_until(env["app"], lambda: finished)
    assert ctl.state == State.STOPPED


def test_engine_without_timing_falls_back_to_sentence_level(qapp, db, tmp_path, script):
    eng = FakeEngine("notime", timing=False)
    reg = EngineRegistry(extra={"notime": eng})
    svc = GenerationService(reg, AudioCache(db, tmp_path / "c2"))
    s = AppSettings()
    s.engine_id = "notime"
    player = FakePlayer()
    ctl = ReadingController(svc, reg, CharacterManager(), s, player)
    words = []
    ctl.word_changed.connect(lambda i, w: words.append(w))
    ctl.set_script(script)
    ctl.play()
    assert wait_until(qapp, lambda: ctl.state == State.PLAYING)
    assert ctl.current_audio.timings == []
    player.pos = 500
    ctl._on_tick()
    assert all(w == -1 for w in words)  # never fakes a word position
    svc.shutdown()


def test_generation_failure_is_reported_not_crashing(qapp, db, tmp_path, script):
    class Broken(FakeEngine):
        def synthesize(self, text, params):
            raise RuntimeError("boom")
    reg = EngineRegistry(extra={"broken": Broken("broken")})
    svc = GenerationService(reg, AudioCache(db, tmp_path / "c3"))
    s = AppSettings()
    s.engine_id = "broken"
    ctl = ReadingController(svc, reg, CharacterManager(), s, FakePlayer())
    msgs = []
    ctl.message.connect(lambda lvl, m: msgs.append((lvl, m)))
    ctl.set_script(script)
    ctl.play()
    assert wait_until(qapp, lambda: ctl.state == State.PAUSED)
    assert any(lvl == "error" for lvl, _ in msgs)
    assert "boom" in msgs[-1][1]
    svc.shutdown()


def test_narrator_default_emotion_applies_to_action(env):
    from screenplay_reader.emotion_engine import Emotion
    ctl, cm = env["ctl"], env["cm"]
    seg = next(i for i, s in enumerate(env["script"].segments) if s.speaker == NARRATOR)
    assert ctl.resolve_emotion(env["script"].segments[seg])[0] == Emotion.NEUTRAL
    cm.profile(NARRATOR).default_emotion = Emotion.SUSPENSEFUL.value
    emo, src = ctl.resolve_emotion(env["script"].segments[seg])
    assert emo == Emotion.SUSPENSEFUL and src.value == "character default"
    job = ctl.build_job(seg, 0)
    # narration keeps its energy: coloured, but not dragged, muffled or trailing off
    assert job.speed >= 0.95 and job.gain >= 0.85 and not job.says[-1].endswith("...")
    # dialogue with the same emotion still slows and trails off
    d = next(i for i, s in enumerate(env["script"].segments)
             if s.kind == "dialogue" and s.display_text.endswith("."))
    dseg = env["script"].segments[d]
    dseg.user_emotion = Emotion.SUSPENSEFUL
    try:
        dj = ctl.build_job(d, 0)
    finally:
        dseg.user_emotion = None  # the script fixture is shared across tests
        cm.profile(NARRATOR).default_emotion = Emotion.NEUTRAL.value
    assert dj.says[-1].endswith("...") and dj.speed < job.speed


def test_lively_narrator_choice(env):
    from screenplay_reader.speech_engine.kokoro_engine import KokoroEngine
    eng = KokoroEngine()
    if not eng.list_voices():
        pytest.skip("Kokoro voices not installed")
    cm = env["cm"]
    vid = cm.lively_narrator(eng)
    info = eng.voice_info(vid)
    heart = eng.voice_info("af_heart")
    assert info.liveliness == "lively" and info.intonation_st > heart.intonation_st


def test_sound_effects_are_overlaid_at_play_time(env):
    from screenplay_reader.sound_design import SoundDesigner
    ctl, player, script = env["ctl"], env["player"], env["script"]
    designer = SoundDesigner(env["settings"])
    designer.set_script(script, ctl.resolve_emotion)
    ctl.sfx_provider = designer.overlays
    i = next(s.index for s in script.segments if s.speak_text == "Boom!")
    ctl.jump_to(i, autoplay=True)
    play_until_playing(env, i)
    (fx, sr, at, gain), = player.overlays[-1]
    assert len(fx) > sr and at >= 0  # boom placed at the spoken word
    ctl.jump_to(i + 2, autoplay=True)  # a sentence without a sound cue
    play_until_playing(env, i + 2)
    assert player.overlays[-1] is None


def test_emphasis_and_dramatic_delivery_in_jobs(env):
    ctl, settings, script = env["ctl"], env["settings"], env["script"]
    i = next(s.index for s in script.segments if s.display_text == "Then we have to go NOW.")
    settings.expressiveness = "dramatic"
    job = ctl.build_job(i, 0)
    assert job.emphasis == (2, 5) and job.emphasis_db > 4 and job.emphasis_pause_ms > 0
    settings.word_emphasis = False
    assert ctl.build_job(i, 0).emphasis == ()
    settings.word_emphasis = True
    # short punchy action line is slowed down under dramatic delivery
    boom = next(s.index for s in script.segments if s.speak_text == "Boom!")
    settings.expressiveness = "normal"
    normal = ctl.build_job(boom, 0)
    settings.expressiveness = "dramatic"
    dramatic = ctl.build_job(boom, 0)
    assert dramatic.speed != normal.speed and dramatic.key != normal.key


def test_dramatic_pauses(env):
    ctl, settings, segs = env["ctl"], env["settings"], env["script"].segments
    settings.sentence_gap_ms = 100
    settings.expressiveness = "dramatic"
    same = next(i for i in range(len(segs) - 1) if segs[i].speaker == segs[i + 1].speaker
                and segs[i].kind == "dialogue" and segs[i].scene_index == segs[i + 1].scene_index
                and not segs[i].display_text.endswith(("!", "?")))
    change = next(i for i in range(len(segs) - 1) if segs[i].speaker != segs[i + 1].speaker
                  and segs[i].scene_index == segs[i + 1].scene_index and segs[i + 1].kind != "scene"
                  and not segs[i].display_text.endswith(("!", "?")))
    scene = next(i for i in range(len(segs) - 1) if segs[i + 1].kind == "scene")
    assert ctl.gap_after(same) == 100
    assert 100 < ctl.gap_after(change) < ctl.gap_after(scene)
    settings.expressiveness = "subtle"
    assert ctl.gap_after(scene) < 500


def test_narrator_has_own_voice(env):
    cm, fa = env["cm"], env["fa"]
    narr = cm.voice_for(NARRATOR, fa)
    assert narr not in {cm.voice_for(n, fa) for n in env["script"].characters}


def test_each_character_keeps_one_voice_and_pitch(env):
    """Emotions must never make a character sound like someone else: same voice
    id in every sentence and pitch kept within a small band (Kokoro shifts pitch
    by resampling, which also changes timbre)."""
    from screenplay_reader.emotion_engine import Emotion
    from screenplay_reader.speech_engine.base import EngineCapabilities
    ctl, settings, script = env["ctl"], env["settings"], env["script"]
    fa = env["fa"]
    fa.capabilities = EngineCapabilities(word_timing=True, pitch=True, native_pitch=False)
    settings.expressiveness = "dramatic"
    strong = [Emotion.EXCITED, Emotion.SAD, Emotion.FEARFUL, Emotion.HAPPY, Emotion.SHOUTING]
    touched = []
    try:
        for k, seg in enumerate(script.segments):  # give neighbouring sentences clashing emotions
            if seg.kind == "dialogue":
                seg.user_emotion = strong[k % len(strong)]
                touched.append(seg)
        by_speaker: dict[str, list] = {}
        for i, seg in enumerate(script.segments):
            by_speaker.setdefault(seg.speaker, []).append(ctl.build_job(i, 0))
        for speaker, jobs in by_speaker.items():
            assert len({j.voice_id for j in jobs}) == 1, speaker
            pitches = [j.pitch for j in jobs]
            assert max(pitches) / min(pitches) <= 1.025 / 0.975 + 1e-9, (speaker, min(pitches), max(pitches))
    finally:
        for seg in touched:
            seg.user_emotion = None
        del fa.capabilities  # back to the class default
