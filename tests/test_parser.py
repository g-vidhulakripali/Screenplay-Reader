"""Screenplay interpretation: characters, dialogue, actions, technical filtering."""
from screenplay_reader.emotion_engine import Emotion
from screenplay_reader.screenplay_parser import (BlockType, ParseOptions, ParseOverrides,
                                                 ScreenplayParser)
from screenplay_reader.screenplay_parser.models import NARRATOR
from tests.synthetic_screenplay import (EXPECTED_CHARACTERS, EXPECTED_DIALOGUE_SENTENCES,
                                        NEVER_READ)


def dialogue(script):
    return [(s.speaker, s.display_text) for s in script.segments if s.kind == "dialogue"]


def test_character_detection(script):
    assert set(script.characters) == EXPECTED_CHARACTERS
    assert script.characters["ELI"].line_count == 4
    assert script.characters["JUNE"].line_count == 1


def test_dialogue_extraction_in_order(script):
    assert dialogue(script) == EXPECTED_DIALOGUE_SENTENCES


def test_action_extraction(script):
    narr = [s.speak_text for s in script.segments if s.kind == "narration"]
    assert all(s.speaker == NARRATOR for s in script.segments if s.kind != "dialogue")
    assert "Rain hammers the windows." in narr
    assert "Maya (30s), soaked and shivering, pushes the heavy door shut behind her." in narr
    assert "Maya grabs the radio handset." in narr
    assert "For a long moment, neither of them speaks." in narr
    # "CLOSE ON the lantern." -> shot prefix silenced, story subject kept
    assert "The lantern." in narr


def test_technical_directions_filtered(script):
    spoken = " ".join(s.speak_text for s in script.segments)
    for token in NEVER_READ:
        assert token not in spoken, token
    types = {b.text: b.type for b in script.blocks}
    assert types["FADE IN:"] == BlockType.TRANSITION
    assert types["CUT TO:"] == BlockType.TRANSITION
    assert types["FADE OUT."] == BlockType.TRANSITION
    assert types["ANGLE ON THE WINDOW"] == BlockType.CAMERA
    assert types["INSERT - THE SHIP'S RADAR SCREEN"] == BlockType.CAMERA
    # the camera-move sentence is dropped, the story sentence after it is kept
    narr = [s.speak_text for s in script.segments]
    assert "Outside, a ship's horn sounds in the distance." in narr
    assert not any("rain-streaked" in t for t in narr)


def test_page_numbers_and_headers_not_read(script):
    for s in script.segments:
        for sw in s.words:
            if sw.say:
                assert sw.word.text not in {"2.", "3.", "4.", "5.", "(MORE)"}
    furniture = [b for b in script.blocks if b.type == BlockType.FURNITURE]
    assert len(furniture) >= 12  # visible in the inspector, never silently discarded


def test_scene_headings(script):
    assert [s.heading for s in script.scenes] == ["INT. LIGHTHOUSE - NIGHT",
                                                  "EXT. LIGHTHOUSE GALLERY - CONTINUOUS"]
    scene_segs = [s for s in script.segments if s.kind == "scene"]
    # INT./EXT. are silent by default; location and time are read
    assert [s.speak_text for s in scene_segs] == ["Lighthouse. Night.",
                                                  "Lighthouse Gallery. Continuous."]
    assert not any(sw.say for s in scene_segs for sw in s.words if sw.word.text in ("INT.", "EXT."))
    with_prefix = ScreenplayParser(ParseOptions(read_scene_prefix=True)).parse_pages(_pages(script))
    assert [s.speak_text for s in with_prefix.segments if s.kind == "scene"] == [
        "Interior. Lighthouse. Night.", "Exterior. Lighthouse Gallery. Continuous."]
    no_headings = ScreenplayParser(ParseOptions(read_scene_headings=False)).parse_pages(
        _pages(script))
    assert not [s for s in no_headings.segments if s.kind == "scene"]
    assert len(no_headings.scenes) == 2  # still tracked for the timeline


def _pages(script):
    # Re-extract pages from the words referenced by the script blocks.
    from screenplay_reader.pdf_engine.models import PageText
    pages = {}
    for b in script.blocks:
        for ln in b.lines:
            pages.setdefault(ln.page, []).append(ln)
    return [PageText(page=p, width=612, height=792, lines=sorted(ls, key=lambda l: l.index))
            for p, ls in sorted(pages.items())]


def test_title_page_not_read(script):
    assert all(b.type == BlockType.TITLE for b in script.blocks if b.page == 0)
    assert all(s.page > 0 for s in script.segments)


def test_explicit_emotions(script):
    by_text = {s.display_text: s for s in script.segments}
    assert by_text["It's me."].explicit_emotion == Emotion.WHISPERING
    assert by_text["Where have you been?"].explicit_emotion == Emotion.ANGRY  # cue (ANGRILY)
    assert by_text["We cannot see the shore."].explicit_emotion == Emotion.FEARFUL
    assert by_text["I fixed the backup generator!"].explicit_emotion == Emotion.EXCITED
    assert by_text["Then go."].explicit_emotion == Emotion.CALM
    assert by_text["We see you!"].explicit_emotion == Emotion.HAPPY  # (laughing, relieved)
    assert by_text["Oh, sure."].explicit_emotion == Emotion.SARCASTIC
    assert by_text["Every single storm."].explicit_emotion == Emotion.SAD
    who = by_text["Who's there?"]
    assert who.explicit_emotion is None  # (O.S.) is technical, not an emotion
    emo, src = by_text["It's me."].resolve_emotion()
    assert emo == Emotion.WHISPERING and src.value == "explicit"


def test_dialogue_continues_across_page_break(script):
    seg = next(s for s in script.segments if s.display_text.startswith("Their radio died"))
    assert seg.speaker == "MAYA"
    pages = {sw.word.page for sw in seg.words}
    assert pages == {2, 3}  # one sentence, two pages; (MORE)/(CONT'D) not included


def test_sentence_split_respects_abbreviations(script):
    assert ("ELI", "Mr. Hale built this tower in 1890, and it has never gone dark.") in dialogue(script)


def test_pronoun_hints(script):
    assert script.characters["MAYA"].pronoun_hint == "female"
    assert script.characters["ELI"].pronoun_hint == "male"
    assert script.characters["JUNE"].pronoun_hint == "neutral"
    assert script.characters["DR. OKAFOR"].pronoun_hint == "any"


def test_flush_left_layout_fallback(flush_left_pdf):
    """No indentation at all: the text-based rules still find the structure."""
    s = ScreenplayParser().parse_pdf(flush_left_pdf)
    assert set(s.characters) == EXPECTED_CHARACTERS
    assert dialogue(s) == EXPECTED_DIALOGUE_SENTENCES


def test_overrides_and_merge(sample_pdf, script):
    action = next(b for b in script.blocks if b.text.startswith("Maya grabs"))
    ov = ParseOverrides(block_types={action.id: BlockType.IGNORED.value}, renames={"JUNE": "JUNO"})
    s2 = ScreenplayParser(overrides=ov).parse_pdf(sample_pdf)
    assert "Maya grabs the radio handset." not in [x.speak_text for x in s2.segments]
    assert "JUNO" in s2.characters and "JUNE" not in s2.characters
    assert "JUNE" in s2.characters["JUNO"].aliases
    # turn an action into dialogue for a named character
    ov = ParseOverrides(block_types={action.id: BlockType.DIALOGUE.value},
                        block_characters={action.id: "Eli"})
    s3 = ScreenplayParser(overrides=ov).parse_pdf(sample_pdf)
    seg = next(x for x in s3.segments if x.display_text == "Maya grabs the radio handset.")
    assert seg.kind == "dialogue" and seg.speaker == "ELI"


def test_segment_emotion_override(sample_pdf, script):
    seg = next(s for s in script.segments if s.display_text == "Gone?")
    ov = ParseOverrides(segment_emotions={seg.key: Emotion.SHOUTING.value})
    s2 = ScreenplayParser(overrides=ov).parse_pdf(sample_pdf)
    seg2 = next(s for s in s2.segments if s.key == seg.key)
    emo, src = seg2.resolve_emotion()
    assert emo == Emotion.SHOUTING and src.value == "user override"


def test_every_spoken_word_maps_to_pdf_coordinates(script):
    for s in script.segments:
        assert s.words
        for sw in s.words:
            w = sw.word
            assert w.page >= 0 and w.x1 > w.x0 and w.y1 > w.y0


def test_segment_keys_unique_and_stable(sample_pdf, script):
    keys = [s.key for s in script.segments]
    assert len(keys) == len(set(keys))
    again = ScreenplayParser().parse_pdf(sample_pdf)
    assert keys == [s.key for s in again.segments]
