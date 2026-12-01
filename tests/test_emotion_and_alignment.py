"""Emotion interpretation and word-timing alignment."""
import pytest

from screenplay_reader.emotion_engine import (DELIVERY, Emotion, apply_final_punctuation,
                                              delivery_for, emotion_from_direction, infer_emotion)
from screenplay_reader.screenplay_parser.segmenter import speakable
from screenplay_reader.synchronisation import (align_words, build_request_text, timing_quality,
                                               token_char_ranges, word_at)


@pytest.mark.parametrize("text,expected", [
    ("(whispering)", Emotion.WHISPERING), ("ANGRILY", Emotion.ANGRY), ("(shouting)", Emotion.SHOUTING),
    ("(yelling over the wind)", Emotion.SHOUTING), ("(through clenched teeth)", Emotion.ANGRY),
    ("(sarcastic)", Emotion.SARCASTIC), ("(dryly)", Emotion.SARCASTIC), ("(sadly)", Emotion.SAD),
    ("(tearful)", Emotion.SAD), ("(terrified)", Emotion.FEARFUL), ("(excited)", Emotion.EXCITED),
    ("(laughing)", Emotion.HAPPY), ("(calmly)", Emotion.CALM), ("(gently)", Emotion.CALM),
    ("(tense)", Emotion.SUSPENSEFUL), ("(low, menacing)", Emotion.SUSPENSEFUL),
    ("(warily)", Emotion.SUSPENSEFUL), ("(ominous)", Emotion.SUSPENSEFUL),
    ("(V.O.)", None), ("(O.S.)", None), ("(CONT'D)", None), ("(into phone)", None), ("(beat)", None),
])
def test_direction_mapping(text, expected):
    assert emotion_from_direction(text) == expected


def test_inference_is_conservative():
    assert infer_emotion("Pass the salt.") == (Emotion.NEUTRAL, 0.0)
    emo, conf = infer_emotion("GET OUT OF MY HOUSE!")
    assert emo == Emotion.SHOUTING and conf <= 0.6
    emo, conf = infer_emotion("I'm so sorry, she's gone.")
    assert emo == Emotion.SAD and 0 < conf <= 0.6
    assert infer_emotion("Don't move. Did you hear that?")[0] == Emotion.SUSPENSEFUL
    assert infer_emotion("The door was open when I got here...")[0] == Emotion.SUSPENSEFUL
    assert infer_emotion("Listen, I'm running late.")[0] == Emotion.NEUTRAL


def test_delivery_is_documented_honestly():
    for emo in Emotion:
        style = delivery_for(emo)
        assert style.note, emo
    assert DELIVERY[Emotion.SARCASTIC].support == "unsupported"
    assert "cannot" in DELIVERY[Emotion.WHISPERING].note


def test_final_punctuation():
    says = ["Get", "out", "now.", ""]
    assert apply_final_punctuation(says, DELIVERY[Emotion.SHOUTING]) == ["Get", "out", "now!", ""]
    assert apply_final_punctuation(says, DELIVERY[Emotion.SAD]) == says
    assert apply_final_punctuation(["Wait..."], DELIVERY[Emotion.ANGRY]) == ["Wait..."]
    assert apply_final_punctuation(["The", "door", "opens."], DELIVERY[Emotion.SUSPENSEFUL]) == \
        ["The", "door", "opens..."]


def test_speakable_forms():
    names = {"MAYA", "BOB"}
    assert speakable("MAYA", names) == "Maya"
    assert speakable("BOB's", names) == "Bob's"
    assert speakable("FBI", names) == "FBI"
    assert speakable("TV", names) == "TV"
    assert speakable("BANG!", names) == "Bang!"
    assert speakable("--", names) == ","
    assert speakable("Wait--", names) == "Wait,"
    assert speakable("“Hello”", names) == '"Hello"'


def test_request_text_ranges():
    text, ranges = build_request_text(["Hello,", "", "Maya."])
    assert text == "Hello, Maya."
    assert ranges == [(0, 6), None, (7, 12)]


def test_token_alignment_with_punctuation_and_estimation():
    says = ["Mr.", "Hale", "built", "it", "in", "1890!"]
    text, ranges = build_request_text(says)
    tokens = [("Mr.", 0.1, 0.4), ("Hale", 0.4, 0.7), ("built", 0.7, 1.0),
              # "it" missing from the engine output -> must be estimated, not dropped
              ("in", 1.2, 1.3), ("1890", 1.3, 2.0), ("!", 2.0, 2.1)]
    ct = token_char_ranges(text, tokens)
    timings = align_words(ranges, ct, duration=2.2)
    assert [t.word_index for t in timings] == [0, 1, 2, 3, 4, 5]
    assert [t.source for t in timings] == ["engine", "engine", "engine", "estimated", "engine", "engine"]
    assert timings[3].start_ms >= timings[2].end_ms - 1 and timings[3].end_ms <= timings[4].start_ms + 1
    # the "!" token is a pause after the word, not part of it
    assert timings[5].start_ms == 1300 and timings[5].end_ms == 2000
    assert timing_quality(timings) == pytest.approx(5 / 6)
    starts = [t.start_ms for t in timings]
    assert starts == sorted(starts)
    assert word_at(timings, 0) is None
    assert word_at(timings, 450) == 1
    assert word_at(timings, 1250) == 4
    assert word_at(timings, 1500) == 5


def test_char_alignment_skips_silent_words():
    says = ["", "Hello", "", "there."]
    text, ranges = build_request_text(says)
    ct = [(0, 5, 0.0, 0.5), (6, 12, 0.5, 1.0)]
    timings = align_words(ranges, ct, 1.0)
    assert [t.word_index for t in timings] == [1, 3]
    assert all(t.source == "engine" for t in timings)
