"""Emotion vocabulary, screenplay-direction interpretation and lightweight
rule-based inference.

Priority order used by the parser/controller:
1. user override for a sentence (stored per document)
2. explicit screenplay instruction (cue extension or parenthetical)
3. character default emotion (character settings)
4. contextual inference (optional, rule based, low confidence)
5. neutral
"""
from __future__ import annotations

import re
from enum import Enum


class Emotion(str, Enum):
    NEUTRAL = "neutral"
    HAPPY = "happy"
    SAD = "sad"
    ANGRY = "angry"
    EXCITED = "excited"
    FEARFUL = "fearful"
    WHISPERING = "whispering"
    SHOUTING = "shouting"
    CALM = "calm"
    SARCASTIC = "sarcastic"
    SUSPENSEFUL = "suspenseful"

    @property
    def label(self) -> str:
        return self.value.capitalize()


class EmotionSource(str, Enum):
    NONE = "none"
    EXPLICIT = "explicit"  # from the screenplay itself
    CHARACTER = "character default"
    INFERRED = "inferred"
    USER = "user override"


# Order matters: more specific cues first.
_DIRECTION_LEXICON: list[tuple[Emotion, tuple[str, ...]]] = [
    (Emotion.WHISPERING, ("whisper", "sotto voce", "under (?:his|her|their) breath", "hushed",
                          "barely audible", "murmur", "mutter", "quietly", "low voice", "under breath")),
    (Emotion.SHOUTING, ("shout", "yell", "scream", "bellow", "roar", "screech", "hollering",
                        "at the top of", "calling out", "calls out", "loudly", "louder", "into the wind",
                        "hollers", "barks", "bellows")),
    (Emotion.SARCASTIC, ("sarcas", "dryly", "dry", "deadpan", "wry", "ironic", "mock", "snark",
                         "sardonic", "facetious")),
    (Emotion.SUSPENSEFUL, ("suspense", "tense", "tension", "ominous", "menac", "foreboding",
                           "dread", "eerie", "mysterious", "warily", "wary", "cautious",
                           "guarded", "deliberate", "measured", "hesitant", "hesitat",
                           "careful", "sinister", "intense", "low and slow")),
    (Emotion.ANGRY, ("angr", "furious", "fury", "rage", "seeth", "snap", "snarl", "irritat",
                     "annoy", "bitter", "hostile", "through (?:clenched )?teeth", "livid", "heated",
                     "cold(?:ly)?", "venom", "stern", "firmly", "defensive", "accus",
                     "impatien", "exasperat", "frustrat", "indignant", "scowl", "glar")),
    (Emotion.FEARFUL, ("fear", "afraid", "scared", "terrif", "panic", "nervous", "trembl", "shak",
                       "frighten", "anxious", "horrif", "uneasy", "worried", "alarm", "pleading", "begging",
                       "desperate", "embarrass", "stammer", "stutter", "hesitantly", "flustered")),
    (Emotion.SAD, ("sad", "tear", "cry", "crying", "sob", "weep", "grie", "mournful", "choked",
                   "heartbroken", "somber", "sombre", "forlorn", "quiet sorrow", "devastat", "tired",
                   "exhausted", "weary", "defeated", "resigned", "regret", "apologetic")),
    (Emotion.EXCITED, ("excit", "thrill", "eager", "breathless", "giddy", "elated", "enthusias",
                       "ecstatic", "rapid", "can't contain", "surprised", "shocked",
                       "stunned", "amazed", "urgent", "hurried", "frantic", "astonish", "in awe")),
    (Emotion.HAPPY, ("happ", "laugh", "smil", "grin", "cheer", "joy", "delight", "beam", "warm",
                     "amused", "chuckl", "giggl", "playful", "fond", "relieved", "teasing", "flirt", "proud",
                     "cheerful", "grateful", "excited")),
    (Emotion.CALM, ("calm", "gentl", "soft", "evenly", "soothing", "steady", "patient", "kind",
                    "reassur", "tender", "matter-of-fact", "flat", "quieter", "quiet",
                    "serious", "thoughtful", "measured tone", "softer")),
]
_DIRECTION_PATTERNS = [(emo, re.compile(r"\b(?:" + "|".join(words) + r")", re.IGNORECASE))
                       for emo, words in _DIRECTION_LEXICON]

# Cue extensions that are *not* emotions.
TECHNICAL_EXTENSIONS = {
    "V.O.", "VO", "O.S.", "OS", "O.C.", "OC", "CONT'D", "CONT’D", "CONTD", "CONT", "CONTINUING",
    "OFF", "OFF SCREEN", "ON PHONE", "INTO PHONE", "ON SCREEN", "PRE-LAP", "PRELAP", "FILTERED",
    "ON RADIO", "OVER RADIO", "SUBTITLED", "IN ENGLISH", "ON TV", "ON TAPE", "RECORDED", "SINGING",
}


def emotion_from_direction(text: str | None) -> Emotion | None:
    """Map a screenplay direction such as ``(whispering)`` or ``ANGRILY`` to an emotion."""
    if not text:
        return None
    cleaned = text.strip().strip("()").strip()
    if not cleaned or cleaned.upper().replace(" ", "") in {e.replace(" ", "") for e in TECHNICAL_EXTENSIONS}:
        return None
    for emo, pattern in _DIRECTION_PATTERNS:
        if pattern.search(cleaned):
            return emo
    return None


# --------------------------------------------------------------- inference
_INFER_LEXICON: dict[Emotion, tuple[str, ...]] = {
    Emotion.ANGRY: ("hate", "damn", "how dare", "shut up", "get out", "liar", "you lied", "idiot",
                    "stupid", "furious", "enough", "never again", "sick of"),
    Emotion.FEARFUL: ("afraid", "scared", "help me", "please don't", "oh god", "oh no", "run",
                      "someone's there", "what was that", "hide", "don't hurt"),
    Emotion.SAD: ("sorry", "miss you", "missed you", "gone", "died", "dead", "lost", "goodbye",
                  "alone", "cry", "it's over", "forgive me", "funeral"),
    Emotion.HAPPY: ("love", "wonderful", "great", "thank you", "thanks", "beautiful", "glad",
                    "happy", "haha", "amazing", "perfect", "congratulations"),
    Emotion.EXCITED: ("we did it", "can't believe", "look at this", "yes!", "finally", "incredible",
                      "let's go", "come on!"),
    Emotion.CALM: ("it's okay", "it's alright", "breathe", "relax", "take your time", "easy",
                   "don't worry", "it's fine"),
    Emotion.SUSPENSEFUL: ("don't move", "stay still", "be quiet", "shh", "did you hear",
                          "something's wrong", "not alone", "it's coming", "who's there",
                          "behind you", "don't make a sound", "don't look", "it's here"),
}


_ACTION_LEXICON: dict[Emotion, tuple[str, ...]] = {
    Emotion.SUSPENSEFUL: ("creak", "creaks", "creaking", "shadow", "shadows", "darkness", "silence",
                          "silent", "slowly", "footsteps", "eerie", "flicker", "flickers",
                          "flickering", "lurks", "lurking", "fog", "mist", "empty", "creeps",
                          "creeping", "freezes", "holds her breath", "holds his breath",
                          "holds their breath", "nothing moves", "watches", "listens", "waits",
                          "something moves", "a figure", "pitch black", "dimly"),
    Emotion.FEARFUL: ("screams", "scream", "terror", "terrified", "blood", "bloody", "trembling",
                      "trembles", "panic", "panics", "flees", "cowers", "horror", "horrified",
                      "gasps"),
    Emotion.ANGRY: ("punches", "shoves", "storms out", "glares", "rage", "furious", "hurls",
                    "smashes his", "smashes her", "kicks", "fist", "fists", "seethes", "snarls",
                    "glares", "clenches"),
    Emotion.EXCITED: ("explodes", "explosion", "races", "sprints", "chases", "chase", "crashes",
                      "smashes", "leaps", "opens fire", "gunfire", "chaos", "boom", "bang",
                      "bursts", "charges", "dives", "slams", "speeds", "skids", "fires", "erupts"),
    Emotion.SAD: ("tears", "weeps", "weeping", "cries", "crying", "grave", "funeral", "mourns",
                  "sobs", "sobbing", "grief", "coffin", "alone"),
    Emotion.HAPPY: ("laughs", "laughing", "smiles", "grins", "hugs", "embrace", "celebrate",
                    "cheers", "dances", "beaming"),
    Emotion.CALM: ("sunlight", "sunrise", "sunset", "gentle", "gently", "peaceful", "quiet morning",
                   "breeze", "serene", "softly"),
}


def infer_narration_emotion(sentence: str) -> tuple[Emotion, float]:
    """Mood of an action line from story vocabulary ("The floorboards creak"
    -> suspense, "The car explodes" -> intense/excited). Conservative: needs
    at least one clear cue and returns NEUTRAL otherwise."""
    lower = sentence.lower()
    # "tears at / tears open" means ripping, not crying
    lower = re.sub(r"\btears (at|open|off|through|apart|into|away|across|down|up|out)\b", "rips", lower)
    scores = {emo: sum(1 for w in words
                       if re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", lower))
              for emo, words in _ACTION_LEXICON.items()}
    best = max(scores, key=scores.get)
    if scores[best] == 0:
        return Emotion.NEUTRAL, 0.0
    return best, min(0.6, 0.3 + 0.15 * scores[best])


def infer_emotion(sentence: str) -> tuple[Emotion, float]:
    """Very light contextual inference. Returns ``(emotion, confidence)``.

    This is intentionally conservative: it only fires on clear lexical cues
    and punctuation, otherwise it returns NEUTRAL. Confidence is <= 0.6 so
    explicit instructions and user overrides always win.
    """
    text = sentence.strip()
    if not text:
        return Emotion.NEUTRAL, 0.0
    lower = text.lower()
    letters = [c for c in text if c.isalpha()]
    caps_ratio = sum(c.isupper() for c in letters) / max(1, len(letters))
    exclaims = text.count("!")
    if exclaims >= 2 or (exclaims >= 1 and caps_ratio > 0.6 and len(letters) > 3):
        return Emotion.SHOUTING, 0.55
    scores = {emo: sum(1 for w in words
                       if re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", lower))
              for emo, words in _INFER_LEXICON.items()}
    best = max(scores, key=scores.get)
    if scores[best] == 0:
        if exclaims:
            return Emotion.EXCITED, 0.35
        if text.rstrip("\"'”").endswith(("...", "…")):
            return Emotion.SUSPENSEFUL, 0.3  # trailing off
        return Emotion.NEUTRAL, 0.0
    return best, min(0.6, 0.3 + 0.15 * scores[best])
