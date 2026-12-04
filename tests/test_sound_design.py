"""Sound effects, scene ambience/score, word emphasis and dramatic delivery."""
import numpy as np
import pytest

from screenplay_reader.audio_player.player import mix_overlays
from screenplay_reader.emotion_engine import (DELIVERY, EXPRESSIVENESS, Emotion,
                                              infer_narration_emotion, scale_style)
from screenplay_reader.screenplay_parser.models import Segment, SpokenWord
from screenplay_reader.pdf_engine.models import Word
from screenplay_reader.sound_design import (GENERATORS, SfxLibrary, SoundDesigner, find_cues,
                                            make_bed, plan_scene)
from screenplay_reader.sound_design.bed_player import _Layer
from screenplay_reader.sound_design.synth import SR, seamless
from screenplay_reader.speech_engine.kokoro_engine import mark_stress
from screenplay_reader.speech_engine.postprocess import emphasize_words
from screenplay_reader.speech_engine.sapi_engine import _with_emph
from screenplay_reader.storage import AppSettings, write_wav
from screenplay_reader.synchronisation import WordTiming


def seg(text, kind="narration"):
    words = [SpokenWord(Word(t, 0, i * 10, 0, i * 10 + 8, 10), t) for i, t in enumerate(text.split())]
    return Segment(index=0, key="k", kind=kind, speaker="X", words=words, block_id="b", scene_index=0)


@pytest.mark.parametrize("text,expected", [
    ("BOOM!", ["boom"]),
    ("THUNDER rolls across the bay.", ["thunder"]),
    ("A KNOCK at the door.", ["knock"]),
    ("The car explodes in a fireball.", ["boom"]),
    ("Somewhere, a phone rings.", ["ring"]),
    ("Outside, a ship's horn sounds in the distance.", ["horn"]),
    ("The door SLAMS. BANG! BANG!", ["slam", "bang", "bang"]),  # repeated word plays per word
    ("DING DING.", ["ding", "ding"]),
    ("The bell rings.", ["ding"]),
    ("The doorbell rings.", ["doorbell"]),  # one doorbell, not two
    ("The phone rings.", ["ring"]),
    ("CLANG. The baton hits the floor.", ["clang"]),
    ("Steel CLASHES as Justin blocks.", ["clang"]),
    ("The beast ROARS.", ["roar"]),
    ("DING-DONG.", ["doorbell"]),
    ("She wears two silver rings.", []),  # ambiguous lower-case word: no effect
    ("He hears a boom in the distance.", ["boom"]),  # the sentence is about hearing it
    ("Footsteps on the stairs.", ["footsteps"]),
    # judged per sentence: mentioned is not the same as heard
    ("He splashes cold water on his face.", []),
    ("A body splashes into the river.", ["splash"]),
    ("She knocks on the door.", ["knock"]),
    ("He knocks over a cup.", []),
    ("The door slams.", ["slam"]),
    ("He slams on the brakes.", []),
    ("A loud knock at the door.", ["knock"]),
    ("His footsteps are quiet.", []),
    ("That rings true.", []),
    ("Their ideas clash with his plans.", []),
    ("The crowd roars with laughter.", []),
    ("He takes a shot of whiskey.", []),
    ("A deep boom echoes across the valley.", ["boom"]),
    ("At the center: a caged ANIMAL FIGHTING RING.", []),  # an arena, not a phone
    ("BACK IN THE RING —", []),
    ("RING! RING!", ["ring", "ring"]),
    ("Time SNAPS back.", []),  # figurative, even in capitals
    ("His eyes SNAP OPEN — glowing red.", []),
    ("Bones SNAP.", ["crack"]),
    ("Justin exhales, turns, and SMASHES Marcus in the temple.", ["thud"]),  # a body, not glass
    ("He SMASHES the window.", ["crash"]),
    ("The docks roar back to life.", []),
    # "SHOT(S)" only means gunfire when the sentence is about guns
    ("THEM SCREEN SHOTS.", []),
    ("He takes SCREEN SHOTS of the files.", []),
    ("A MUG SHOT of Antonio.", []),
    ("WIDE SHOT of the city.", []),
    ("TWO SHOT on Maya and Eli.", []),
    ("She downs three SHOTS of tequila.", []),
    ("The BOOM mic dips into frame.", []),
    ("It started with the BIG BANG.", []),
    ("SHOTS!", ["shots"]),
    ("Two SHOTS.", ["shots"]),
    ("SHOTS RING OUT.", ["shots"]),
    ("The guard fires two SHOTS.", ["shots"]),
    ("A SHOT echoes through the warehouse.", ["bang"]),
    ("He fires a warning SHOT.", ["bang"]),
])
def test_sound_cues(text, expected):
    assert [c.effect for c in find_cues(seg(text))] == expected


def test_no_sound_effects_in_dialogue():
    assert find_cues(seg("BOOM! I said BOOM!", kind="dialogue")) == []


def test_every_effect_synthesises_cleanly():
    lib = SfxLibrary(dirs=[])
    for name in GENERATORS:
        x = lib.get(name)
        assert x.dtype == np.float32 and 0.05 * SR < len(x) < 5 * SR, name
        assert 0.3 < np.max(np.abs(x)) <= 1.0, name
        assert lib.sources[name] == "synthesised"


def test_user_wav_overrides_synthetic(tmp_path):
    t = np.arange(SR // 2) / SR
    write_wav(tmp_path / "boom.wav", (0.5 * np.sin(2 * np.pi * 60 * t)).astype(np.float32), SR)
    lib = SfxLibrary(dirs=[tmp_path])
    x = lib.get("boom")
    assert lib.sources["boom"].endswith("boom.wav") and abs(len(x) - SR // 2) < 5
    assert lib.sources.get("knock") is None and lib.get("knock") is not None


def test_scene_plans_for_sample(script):
    d = SoundDesigner(AppSettings())
    d.set_script(script)
    p1, p2 = d.plans[0], d.plans[1]
    assert p1.ambience == "storm" and p1.music == "tension"  # rain + thunder, suspense/anger
    assert p2.ambience in ("wind", "sea")
    assert plan_scene("INT. KITCHEN - DAY", ["She makes tea."], []).ambience == "room"
    assert plan_scene("EXT. BEACH - DAY", ["Waves roll in."], [Emotion.HAPPY]).music == "warm"
    assert plan_scene("EXT. FOREST - NIGHT", ["Branches sway."], [Emotion.SUSPENSEFUL]).ambience == "night"


def test_overlays_start_at_the_spoken_word(script):
    d = SoundDesigner(AppSettings())
    d.set_script(script)
    i = next(s.index for s in script.segments if s.speak_text == "Boom!")
    timings = [WordTiming(0, 300, 700, "engine")]
    (fx, sr, at, gain), = d.overlays(i, timings)
    assert sr == SR and at == 260 and gain == pytest.approx(0.8)  # word start - 40 ms lead
    d.settings.sfx_enabled = False
    assert d.overlays(i, timings) == []
    assert "effect: boom" not in d.describe(i)


def test_mix_overlays_extends_for_tail_and_limits():
    speech = np.full(SR, 0.5, np.float32)  # 1 s
    fx = np.full(3 * SR, 0.8, np.float32)  # 3 s effect starting at 0.5 s
    out = mix_overlays(speech, SR, [(fx, SR, 500, 1.0)])
    assert len(out) == SR + int(1.5 * SR)  # tail capped at 1.5 s
    assert np.max(np.abs(out)) <= 1.0  # soft-limited, no clipping
    assert abs(out[-1]) < 0.05  # truncated tail fades out


def test_beds_are_seamless_stereo_loops():
    for kind, name in (("ambience", "rain"), ("ambience", "sea"), ("music", "tension")):
        b = make_bed(kind, name)
        assert b.shape[1] == 2 and len(b) > 10 * SR
        jump = np.abs(b[0] - b[-1]).max()
        typical = np.abs(np.diff(b, axis=0)).max()
        assert jump <= typical * 1.5  # no click at the loop point
    layer = _Layer("x", np.arange(10, dtype=np.float32).reshape(5, 2), 1.0)
    got = layer.take(7)
    assert got[:, 0].tolist() == [0, 2, 4, 6, 8, 0, 2]  # wraps around


def test_seamless_crossfade_length():
    x = np.random.default_rng(0).standard_normal((SR * 4, 2)).astype(np.float32)
    assert len(seamless(x, 1.0)) == SR * 3


# ------------------------------------------------------------- emphasis
def test_parser_marks_emphasis(script):
    s = next(x for x in script.segments if x.display_text == "Then we have to go NOW.")
    assert [sw.word.text for sw in s.words if sw.emphasis] == ["have", "NOW."]  # underline + CAPS
    assert next(sw for sw in s.words if sw.word.text == "have").word.style == "u"
    intro = next(x for x in script.segments if x.speak_text.startswith("Maya (30s)"))
    assert not any(sw.emphasis for sw in intro.words)  # character names are not emphasis


def test_kokoro_stress_markup_keeps_text():
    text = "Then we have to go Now."
    assert mark_stress(text, [(8, 12), (19, 23)]) == "Then we [have](+2) to go [Now](+2)."


def test_sapi_emph_maps_positions_back():
    body, mapping = _with_emph("go Now now", [(3, 6)])
    assert body == "go <emph>Now</emph> now"
    assert mapping[body.index("Now")] == 3 and mapping[body.rindex("now")] == 7
    assert mapping[body.index("<emph>")] == -1


def test_emphasize_words_shifts_timings():
    sr = 1000
    x = np.full(3000, 0.1, np.float32)
    t = [WordTiming(0, 0, 900, "engine"), WordTiming(1, 1000, 1800, "engine"),
         WordTiming(2, 2000, 2900, "engine")]
    y = emphasize_words(x, sr, t, {1}, 6.0, 100)
    assert len(y) == 3100
    assert [w.start_ms for w in t] == [0, 1100, 2100]  # pause inserted before word 1
    assert np.max(y[1150:1850]) > 0.19 and np.max(y[:900]) < 0.11  # only that word louder


# ------------------------------------------------------- dramatic delivery
def test_expressiveness_scales_delivery():
    base = DELIVERY[Emotion.SUSPENSEFUL]
    d = scale_style(base, "dramatic")
    s = scale_style(base, "subtle")
    assert d.speed < base.speed < s.speed < 1.0
    assert d.gain < base.gain < s.gain
    assert scale_style(base, "normal") is base
    assert EXPRESSIVENESS["dramatic"] > 1


@pytest.mark.parametrize("text,emotion", [
    ("The floorboards creak in the darkness.", Emotion.SUSPENSEFUL),
    ("The car explodes and chaos erupts.", Emotion.EXCITED),
    ("She weeps beside the grave.", Emotion.SAD),
    ("Wind tears at his coat.", Emotion.NEUTRAL),  # tearing, not crying
    ("He sits at the table.", Emotion.NEUTRAL),
])
def test_narration_mood(text, emotion):
    assert infer_narration_emotion(text)[0] == emotion


# ------------------------------------------- emotion from the surrounding action
from screenplay_reader.screenplay_parser.segmenter import action_context  # noqa: E402


@pytest.mark.parametrize("action,speaker,expected", [
    ("Antonio slams his fist on the table.", "ANTONIO RICARDO", Emotion.ANGRY),
    ("Sarah lowers the manifest and glares at Justin.", "SARAH LINZEL", Emotion.ANGRY),
    ("David shakes his head slowly.", "DAVID ZELLY", Emotion.SUSPENSEFUL),
    ("Below, Earth EXPLODES in fire and lava.", "SHIRLEY THE DRAGON QUEEN", Emotion.EXCITED),
    ("She answers nervously.", "MAYA", Emotion.FEARFUL),  # -ly adverb, mood carried
    ("Justin SCREAMS.", "SHIRLEY THE DRAGON QUEEN", None),  # another character's moment
    ("Sarah sits down at the desk.", "SARAH LINZEL", None),  # nothing emotional
])
def test_emotion_from_preceding_action(action, speaker, expected):
    names = {"JUSTIN", "JUSTIN ADAMS", "ADAMS", "SARAH", "SARAH LINZEL", "DAVID", "MAYA"}
    got = action_context(action, speaker, names)
    assert (got[0] if got else None) == expected


def test_new_direction_words():
    from screenplay_reader.emotion_engine import emotion_from_direction
    assert emotion_from_direction("(quieter)") == Emotion.CALM
    assert emotion_from_direction("(louder)") == Emotion.SHOUTING
    assert emotion_from_direction("(pleading)") == Emotion.FEARFUL
    assert emotion_from_direction("(tired)") == Emotion.SAD
    assert emotion_from_direction("(surprised)") == Emotion.EXCITED



@pytest.mark.parametrize("text,expected", [
    ("Shhh. Not now.", "[Shhh](/ʃːː/). Not now."),
    ("Sh! Zzzzz.", "[Sh](/ʃː/)! [Zzzzz](/zːː/)."),
    ("Grr, hmph, pfft.", "[Grr](/ɡɹːː/), [hmph](/hˈʌmf/), [pfft](/pfːt/)."),
    ("She shushes him. Shoo!", "She shushes him. Shoo!"),  # real words untouched
])
def test_spelled_out_sounds_get_real_pronunciation(text, expected):
    assert mark_stress(text, []) == expected


def test_sound_pronunciation_wins_over_emphasis():
    assert mark_stress("I said SHHH!", [(7, 12)]) == "I said [SHHH](/ʃːː/)!"


def test_no_control_characters_in_source():
    """Guards against regex word boundaries (\b) being written as backspace characters."""
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    bad = [str(p) for p in list((root / "screenplay_reader").rglob("*.py")) + list((root / "tests").rglob("*.py"))
           if "\x08" in p.read_text(encoding="utf-8")]
    assert bad == []
