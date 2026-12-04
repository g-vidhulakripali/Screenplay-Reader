"""Gender and age read from how the screenplay describes each character, and
voices matched to them."""
from screenplay_reader.character_manager import CharacterManager
from screenplay_reader.screenplay_parser.casting import band_for_age, infer_casting
from screenplay_reader.speech_engine.base import SpeechEngine, VoiceInfo, EngineCapabilities


def cast(texts, names):
    return infer_casting(texts, names)


def test_reverend_in_his_fifties_is_a_mature_man():
    c = cast(["REVEREND HALE (50s) climbs into the pulpit. He opens his bible."],
             ["REVEREND HALE"])["REVEREND HALE"]
    assert (c.gender, c.age_band) == ("male", "mature")
    assert "50s" in c.note


def test_young_boy_is_a_male_child():
    c = cast(["TIMMY, a young boy, kicks a ball against the wall."], ["TIMMY"])["TIMMY"]
    assert (c.gender, c.age_band) == ("male", "child")


def test_numbers_decades_and_words():
    c = cast(["SAVANNAH HUTCHINGSON, 14, a brown-haired forest goblin, sits beside her older "
              "brother, CHARLES, 17, who pilots a spoonful of food toward his mouth."],
             ["SAVANNAH HUTCHINGSON", "CHARLES"])
    assert (c["SAVANNAH HUTCHINGSON"].gender, c["SAVANNAH HUTCHINGSON"].age_band) == ("female", "younger")
    assert (c["CHARLES"].gender, c["CHARLES"].age_years) == ("male", 17)
    w = cast(["WINSTON, an elderly green humanoid in a formal suit, enters. He sits."],
             ["WINSTON"])["WINSTON"]
    assert (w.gender, w.age_band) == ("male", "older")
    s = cast(["SARAH LINZEL, twenties, stands beside him. She waits."], ["SARAH LINZEL"])
    assert s["SARAH LINZEL"].age_years == 25 and s["SARAH LINZEL"].gender == "female"
    assert [band_for_age(a) for a in (8, 16, 35, 50, 70)] == \
        ["child", "younger", "adult", "mature", "older"]


def test_object_her_belongs_to_someone_else():
    c = cast(["ANTONIO RICARDO, 40s, a desert goblin with a scar across his left eye, holds the "
              "eagle by her talons.",
              "Antonio growls and grabs her by the neck.",  # object 'her': not counted
              "Antonio forces her head to the ceiling; he looks up with her."],
             ["ANTONIO RICARDO"])["ANTONIO RICARDO"]
    assert (c.gender, c.age_band) == ("male", "mature")


def test_name_words_and_relations():
    c = cast(["An UNKNOWN FEMALE lands on the rooftop.",
              "SHIRLEY THE DRAGON QUEEN emerges.", "The OLD MAN coughs."],
             ["UNKNOWN FEMALE", "SHIRLEY THE DRAGON QUEEN", "OLD MAN"])
    assert c["UNKNOWN FEMALE"].gender == "female"
    assert c["SHIRLEY THE DRAGON QUEEN"].gender == "female"
    assert (c["OLD MAN"].gender, c["OLD MAN"].age_band) == ("male", "older")


def test_flashback_age_is_not_the_characters_age():
    c = cast(["A YOUNGER JUSTIN ADAMS, a human boy, runs through a field toward his mother.",
              "JUSTIN ADAMS, 24, walks down the street. He stops."],
             ["JUSTIN ADAMS"])["JUSTIN ADAMS"]
    assert (c.gender, c.age_years) == ("male", 24)


def test_singular_they_beats_a_first_name():
    c = cast(["JUNE (20s), Eli's apprentice, bursts in, a toolbox in their hands. "
              "They set it down."], ["JUNE", "ELI"])["JUNE"]
    assert c.gender == "neutral"


def test_undescribed_characters_stay_unknown():
    c = cast(["GRUNT TWO, a Martian, enters the room."], ["GRUNT TWO"])["GRUNT TWO"]
    assert c.gender == "any" and c.note.startswith("not described")


# ------------------------------------------------------------------ matching
class AgedEngine(SpeechEngine):
    id, name, version = "aged", "Aged", "1"
    capabilities = EngineCapabilities()

    def list_voices(self):
        V = lambda i, g, a: VoiceInfo(i, i, g, "en-US", self.id, age=a)  # noqa: E731
        return [V("f_young", "female", "younger"), V("f_adult", "female", "adult"),
                V("f_mature", "female", "mature"), V("m_young", "male", "younger"),
                V("m_adult", "male", "adult"), V("m_mature", "male", "mature"),
                V("m_old", "male", "older"), V("girl", "female", "child")]

    def availability(self):
        return True, ""

    def synthesize(self, text, params):
        raise NotImplementedError


def test_voices_match_gender_and_age():
    eng = AgedEngine()
    cm = CharacterManager()
    cm.ensure_characters({
        "REVEREND HALE": {"presentation": "male", "age": "mature"},
        "TIMMY": {"presentation": "male", "age": "child"},
        "GRANDPA JOE": {"presentation": "male", "age": "older"},
        "SARAH": {"presentation": "female", "age": "younger"},
        "MAE": {"presentation": "female", "age": "child"},
    })
    cm.assign_voices(eng, ["REVEREND HALE", "TIMMY", "GRANDPA JOE", "SARAH", "MAE"],
                     only_missing=False)
    v = {n: cm.profile(n).voices["aged"] for n in cm.profiles}
    assert v["REVEREND HALE"] == "m_mature"
    assert v["GRANDPA JOE"] == "m_old"
    assert v["TIMMY"] == "m_young"  # youngest male voice; never a girl's voice
    assert v["SARAH"] == "f_young"  # an adult woman never gets the child voice
    assert v["MAE"] == "girl"
    info = {x.id: x for x in eng.list_voices()}
    for n in ("REVEREND HALE", "TIMMY", "GRANDPA JOE"):
        assert info[v[n]].gender == "male"


def test_men_never_get_female_voices_even_when_male_voices_run_out():
    eng = AgedEngine()
    cm = CharacterManager()
    men = [f"MAN {i}" for i in range(8)]
    cm.ensure_characters({n: "male" for n in men})
    cm.assign_voices(eng, men, only_missing=False)
    genders = {x.id: x.gender for x in eng.list_voices()}
    assert all(genders[cm.profile(n).voices["aged"]] == "male" for n in men)


def test_wrong_old_voices_are_fixed_but_user_choices_kept():
    eng = AgedEngine()
    cm = CharacterManager()
    cm.load_dict({"characters": {
        # saved by an older version: random voice, no source recorded
        "ELI": {"voices": {"aged": "f_adult"}},
        # the user picked this on purpose
        "MAYA": {"voices": {"aged": "m_adult"}, "voice_sources": {"aged": "user"}},
    }})
    cm.ensure_characters({"ELI": {"presentation": "male", "age": "older"},
                          "MAYA": {"presentation": "female", "age": "adult"}})
    cm.assign_voices(eng, ["ELI", "MAYA"], only_missing=True)
    assert cm.profile("ELI").voices["aged"] == "m_old"
    assert cm.profile("MAYA").voices["aged"] == "m_adult"


def test_user_set_gender_and_age_survive_reparse():
    cm = CharacterManager()
    cm.ensure_characters({"GRUNT TWO": {"presentation": "any"}})
    p = cm.profile("GRUNT TWO")
    p.presentation, p.presentation_source = "female", "user"
    p.age, p.age_source = "older", "user"
    cm.ensure_characters({"GRUNT TWO": {"presentation": "male", "age": "younger"}})
    assert (p.presentation, p.age) == ("female", "older")
