"""Finding sound cues in action lines - judged per sentence, not per word.

Screenplays conventionally capitalise sounds ("A KNOCK at the door.",
"BOOM!"). The detector therefore:

* always fires on ALL-CAPS sound words,
* fires on lower-case words only when they are unambiguous sound events
  ("explodes", "thunder", "footsteps") or have context
  ("the phone rings", "a horn sounds") - "she wears rings" stays silent,
* only looks at narration (action), never at dialogue.

Sentence gate: a lower-case sound word is not enough on its own. "He splashes
cold water on his face" is an everyday action, not a sound cue. Each
candidate is scored from the whole sentence (see ``sentence_score``) and only
plays when the sentence is *about* the sound: the writer capitalised it, it is
a big event (explosion, gunfire, thunder...), it opens the sentence
("Footsteps on the stairs."), it hits something resonant ("knocks on the
door"), the sentence stresses that it is heard ("a loud...", "echoes"), or
something falls into water. Small personal actions (face, hands, cups,
"gently", "softly") and idioms ("knocks over", "rings true") stay silent.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# word -> effect, fires in any case
UNAMBIGUOUS = {
    "explodes": "boom", "explode": "boom", "exploding": "boom", "explosion": "boom",
    "explosions": "boom", "detonates": "boom", "blast": "boom", "kaboom": "boom",
    "gunshot": "bang", "gunshots": "shots", "gunfire": "shots",
    "thunder": "thunder", "thunderclap": "thunder", "thunders": "thunder",
    "knocks": "knock", "knocking": "knock",
    "slams": "slam", "slammed": "slam",
    "creaks": "creak", "creaking": "creak", "creak": "creak",
    "shatters": "crash", "shattering": "crash", "shattered": "crash",
    "footsteps": "footsteps", "siren": "siren", "sirens": "siren",
    "heartbeat": "heartbeat", "honks": "horn", "honking": "horn",
    "splashes": "splash", "whooshes": "whoosh", "ticking": "tick",
    "dings": "ding", "doorbell": "doorbell", "clangs": "clang", "clanging": "clang",
    "clanks": "clang", "clanking": "clang",
}
# word -> effect, fires only when written in CAPS
CAPS_ONLY = {
    "boom": "boom", "bang": "bang", "bam": "bang", "blam": "bang", "pow": "bang",
    "crash": "crash", "smash": "crash",
    "horn": "horn", "pop": "click", "snap": "crack", "crack": "crack", "click": "click",
    "beep": "beep", "beeps": "beep", "thud": "thud", "thump": "thud", "wham": "thud",
    "splash": "splash", "whoosh": "whoosh", "swoosh": "whoosh", "tick": "tick",
    "buzz": "buzz", "buzzes": "buzz", "knock": "knock", "slam": "slam", "shot": "bang",
    "shots": "shots", "screech": "creak",
    "ding": "ding", "dings": "ding", "dong": "dong", "bong": "dong", "dingdong": "doorbell",
    "chime": "ding", "chimes": "ding", "clang": "clang", "clangs": "clang", "clank": "clang",
    "clanks": "clang", "clash": "clang", "clashes": "clang", "smashes": "crash",
    "smashing": "crash", "snaps": "crack", "stomp": "thud", "stomps": "thud", "roar": "roar",
    "roars": "roar", "growl": "roar", "growls": "roar", "hum": "hum", "hums": "hum",
    "whip": "crack", "collapses": "crash", "rumble": "thunder", "rumbles": "thunder",
    "vroom": "vroom", "zap": "zap", "bzzt": "buzz", "honk": "horn", "honks": "horn",
}
# word -> (effect, context words that must appear within 3 words before/after)
CONTEXTUAL = {
    "rings": ("ring", {"phone", "telephone", "cellphone", "landline"}),
    "ringing": ("ring", {"phone", "telephone", "cellphone", "landline"}),
    "horn": ("horn", {"sounds", "blares", "blasts", "honks", "blaring", "sounding"}),
    "shot": ("bang", {"rings", "fires", "fired", "echoes", "cracks"}),
    "crash": ("crash", {"loud", "glass", "deafening", "sudden"}),
    "bang": ("bang", {"loud", "sudden", "deafening"}),
    "beeps": ("beep", {"monitor", "machine", "phone", "alarm", "computer"}),
}

# Bells ring differently from phones: "the bell rings" -> a bell, "the phone rings" -> a phone.
BELL_CONTEXT = {"bell", "bells", "church", "chime", "chimes", "clock", "tower"}

MAX_CUES_PER_SENTENCE = 4

# Effects that are always worth hearing when the story mentions them.
BIG_EVENTS = {"boom", "thunder", "shots", "bang", "siren", "crash", "roar"}
# Context that makes an everyday sound the point of the sentence.
_AUDIBLE = re.compile(r"\b(loud(ly)?|sudden(ly)?|deafening|echo(es|ing)?|we hear|the sound of|"
                      r"rings out|thunderous|piercing|booming|violent(ly)?|hard|startl\w*)\b", re.I)
_RESONANT = re.compile(r"\b(door|doors|gate|wall|floor|ground|table|desk|window|car|truck|locker|"
                       r"metal|steel|iron|pipe|roof|shelf|shelves|glass|bell|gong)\b", re.I)
_INTO_WATER = re.compile(r"\b(in|into|onto)\s+(the\s+)?(water|river|lake|pool|sea|ocean|canal|puddle|"
                         r"bath|sewer|waves)\b", re.I)
_QUIET = re.compile(r"\b(face|faces|hands?|cheeks?|hair|teeth|eyes|mouth|neck|cup|mug|glass of|"
                    r"coffee|tea|sink|towel|gently|softly|quietly|lightly|barely|slightly|"
                    r"silently|faint(ly)?|absent-?mindedly|idly)\b", re.I)
_IDIOMS = re.compile(r"\b(knocks?|knocked|knocking)\s+(over|out|down|back|off|it off)\b|"
                     r"\brings?\s+(true|hollow|a bell)\b|\bslams?\s+on\s+the\s+brakes\b|"
                     r"\bcracks?\s+(a\s+)?(smile|joke|grin)\b|\bsnaps?\s+(at|back|out of)\b|"
                     r"\bhums?\s+(a\s+)?(tune|song|along)\b|\bcrash(es|ed)?\s+(on|at)\s+the\s+couch\b|"
                     r"\bclash(es|ed)?\s+with\b|\bchimes?\s+in\b|\broars?\s+with\s+laughter\b", re.I)
PLAY_THRESHOLD = 2

# "RING" in capitals is often a boxing/fighting ring: only a phone/bell ring when
# it stands alone ("RING!", "RIIING.") or a phone/bell is mentioned.
RING_WORDS = {"ring", "rings", "riiing", "rrring", "brring", "ringring"}
_FIGURATIVE = re.compile(r"\b(time|world|reality|mind|memory)\s+snaps?\b|\bsnaps?\s+(open|shut|awake|to\s+attention)\b|"
                         r"\beyes?\s+\w*\s*snaps?\b|\broars?\s+(back\s+)?to\s+life\b|\b(heart|stomach)\s+(drops|sinks)\b", re.I)
_BREAKABLE = re.compile(r"\b(glass|window|windows|vase|plate|plates|bottle|bottles|mirror|shelf|shelves|"
                        r"screen|lamp|jar|dishes|cabinet|windshield|door|table|chair|crate|crates)\b", re.I)
_ZAP_BEFORE = {"stun", "laser", "energy", "electric", "plasma", "blaster", "taser", "ion"}


# "SHOT(S)" is a gunshot only when the sentence is about guns.
_GUN_CONTEXT = re.compile(r"\b(gun|guns|gunfire|gunshots?|pistol|rifle|revolver|shotgun|handgun|"
                          r"blaster|firearm|sniper|bullets?|shoots|shooting|shooter|gunman|trigger|"
                          r"muzzle|fires|fired|opens\s+fire|rings?\s+out|ring\s+out|warning|echo|echoes|echoing)\b", re.I)
_SHOT_COMPOUND = {"screen", "photo", "mug", "camera", "close", "wide", "long", "medium", "establishing",
                  "tracking", "insert", "aerial", "two", "three", "money", "master", "reaction",
                  "group", "flu", "vaccine", "booster", "tequila", "whiskey", "vodka", "jello", "jump",
                  "free", "slap", "cheap", "big", "moon", "hot", "trick", "glamour", "head", "pov",
                  "drone", "dolly", "crane", "beauty", "insert", "action", "golf", "basketball"}
_COUNTS = {"two", "three", "four", "five", "six", "several", "more", "multiple", "few", "rapid"}
# Compounds that are never gunfire, even in a sentence about guns.
_SHOT_HARD_COMPOUND = {"screen", "photo", "mug", "camera", "flu", "vaccine", "booster", "tequila",
                       "whiskey", "vodka", "jello", "glamour", "beauty", "golf", "basketball"}
_NOT_SOUND_AFTER = {"boom": {"mic", "microphone", "operator", "pole", "box", "arm", "shot", "town"}}
_NOT_SOUND_BEFORE = {"boom": {"baby"}, "bang": {"big"}}


def is_figurative_use(low: str, words_low: list, i: int, text: str, n_spoken: int) -> bool:
    """True when a sound word is used for something that is not a sound:
    "SCREEN SHOTS", "MUG SHOT", "shots of tequila", "BOOM mic", "the BIG BANG"."""
    prev = next((w for w in reversed(words_low[:i]) if w), "")
    nxt = next((w for w in words_low[i + 1:] if w), "")
    if low in ("shot", "shots"):
        if _GUN_CONTEXT.search(text):  # about guns: only unmistakable compounds block it
            return prev in _SHOT_HARD_COMPOUND
        if low == "shots" and prev in _COUNTS and nxt != "of":
            return False  # "Two SHOTS." - counted gunfire (singular "TWO SHOT" is a camera term)
        if prev in _SHOT_COMPOUND or nxt == "of":
            return True  # "SCREEN SHOTS", "WIDE SHOT", "shots of tequila"
        return n_spoken > 2  # "SHOTS!" / "Two SHOTS." on their own are gunfire
    if prev in _NOT_SOUND_BEFORE.get(low, ()) or nxt in _NOT_SOUND_AFTER.get(low, ()):
        return True
    return False


def refine_effect(effect: str, low: str, words_low: list, i: int, text: str) -> str:
    """Pick the right variant from the whole sentence: hitting a person is a
    thud, smashing glass is a crash; a stun/laser blast is a zap."""
    if effect == "crash" and low.startswith("smash") and not _BREAKABLE.search(text):
        spoken_len = len([w for w in words_low if w])
        if spoken_len > 2:  # "SMASH!" on its own keeps the crash
            return "thud"
    if effect == "boom" and low == "blast" and i > 0 and words_low[i - 1] in _ZAP_BEFORE:
        return "zap"
    return effect

# Sound words that may also count in lower case - they still have to pass the
# sentence test. Ambiguous words (shot, pop, snap, crack, click, tick, hum, whip,
# bang, chime, ring) stay CAPS-only or contextual.
LOWER_OK = {"knock", "slam", "thud", "thump", "splash", "creak", "clang", "clank", "clangs",
            "clash", "clashes", "ding", "dong", "roar", "roars", "growl", "growls", "beep", "beeps",
            "buzz", "buzzes", "crash", "smash", "smashes", "rumble", "rumbles", "honk", "honks",
            "stomp", "stomps", "boom"}


def sentence_score(text: str, cue_word_index: int, words: list, effect: str, caps: bool,
                   contextual: bool = False) -> int:
    """How strongly a sentence is *about* a sound (>= PLAY_THRESHOLD plays it)."""
    if caps:
        # the writer capitalised the sound: intentional - unless it is a figure
        # of speech ("Time SNAPS back.", "His eyes SNAP OPEN.")
        return 3 - (3 if (_IDIOMS.search(text) or _FIGURATIVE.search(text)) else 0)
    spoken = [j for j, w in enumerate(words) if w.say]
    score = 2 if effect in BIG_EVENTS else 1
    if spoken and cue_word_index == spoken[0]:
        score += 1  # opens the sentence: "Footsteps on the stairs.", "Thunder rumbles."
    if _AUDIBLE.search(text):
        score += 1
    if _RESONANT.search(text) and effect in ("knock", "slam", "thud", "clang", "crash", "ding", "dong"):
        score += 1
    if effect == "splash" and _INTO_WATER.search(text):
        score += 1
    if _QUIET.search(text):
        score -= 2
    if _IDIOMS.search(text) or _FIGURATIVE.search(text):
        score -= 3
    if contextual:
        score += 1  # the context already confirmed it is the sound ("a phone rings")
    return score


@dataclass
class SoundCue:
    effect: str
    word_index: int  # index into the segment's words (start of the sound)
    trigger: str


def _bare(text: str) -> str:
    return re.sub(r"[^A-Za-z]", "", text)


def _prev_spoken(words, i: int) -> int:
    for j in range(i - 1, -1, -1):
        if words[j].say:
            return j
    return -1


def find_cues(segment) -> list[SoundCue]:
    """Sound cues in one narration segment (empty for dialogue)."""
    if segment.kind != "narration":
        return []
    words = segment.words
    text = " ".join(sw.word.text for sw in words)
    lowers = [_bare(sw.word.text).lower() for sw in words]
    cues: list[SoundCue] = []
    seen: set[str] = set()
    for i, sw in enumerate(words):
        if not sw.say:
            continue
        raw = _bare(sw.word.text)
        low = lowers[i]
        if not low:
            continue
        effect = None
        contextual = False
        if low in RING_WORDS and raw.isupper() and len(raw) >= 2:
            window = set(lowers[max(0, i - 3): i]) | set(lowers[i + 1: i + 4])
            alone = len([w for w in words if w.say and _bare(w.word.text)]) <= 2
            if alone or window & (CONTEXTUAL["rings"][1] | BELL_CONTEXT | {"doorbell"}):
                effect = "doorbell" if "doorbell" in window else (
                    "ding" if window & BELL_CONTEXT else "ring")
                contextual = not alone
        elif raw.isupper() and len(raw) >= 2 and low in CAPS_ONLY:
            effect = CAPS_ONLY[low]
        elif low in LOWER_OK and low in CAPS_ONLY and low not in CONTEXTUAL:
            effect = CAPS_ONLY[low]
        elif raw.isupper() and len(raw) >= 2 and low in UNAMBIGUOUS:
            effect = UNAMBIGUOUS[low]
        elif low in UNAMBIGUOUS:
            effect = UNAMBIGUOUS[low]
        elif low in CONTEXTUAL:
            eff, ctx = CONTEXTUAL[low]
            window = set(lowers[max(0, i - 3): i]) | set(lowers[i + 1: i + 4])
            if low in ("rings", "ringing") and "doorbell" in window:
                effect = "doorbell"
            elif low in ("rings", "ringing") and window & BELL_CONTEXT:
                effect = "ding"
            elif window & ctx:
                effect = eff
            contextual = effect is not None
        # A repeated sound word ("DING DING", "BANG! BANG!") plays once per word,
        # each at its own spoken word; otherwise one of each effect per sentence.
        repeat = (bool(cues) and cues[-1].effect == effect and lowers[cues[-1].word_index] == low
                  and cues[-1].word_index == _prev_spoken(words, i))
        n_spoken = len([w for w in words if w.say and _bare(w.word.text)])
        if effect and is_figurative_use(low, lowers, i, text, n_spoken):
            effect = None  # e.g. "THEM SCREEN SHOTS" is about screenshots, not gunfire
        if effect:
            effect = refine_effect(effect, low, lowers, i, text)
        caps = raw.isupper() and len(raw) >= 2
        if effect and caps and sentence_score(text, i, words, effect, True) < PLAY_THRESHOLD:
            effect = None  # capitalised, but used figuratively
        if effect and not caps and sentence_score(text, i, words, effect, caps,
                                                  contextual) < PLAY_THRESHOLD:
            effect = None  # mentioned, but the sentence is not about the sound
        if effect and (effect not in seen or repeat):
            seen.add(effect)
            cues.append(SoundCue(effect, i, sw.word.text))
            if len(cues) >= MAX_CUES_PER_SENTENCE:
                break
    return cues
