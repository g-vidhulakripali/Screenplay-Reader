"""Finding sound cues in action lines.

Screenplays conventionally capitalise sounds ("A KNOCK at the door.",
"BOOM!"). The detector therefore:

* always fires on ALL-CAPS sound words,
* fires on lower-case words only when they are unambiguous sound events
  ("explodes", "thunder", "footsteps") or have context
  ("the phone rings", "a horn sounds") - "she wears rings" stays silent,
* only looks at narration (action), never at dialogue.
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
}
# word -> effect, fires only when written in CAPS
CAPS_ONLY = {
    "boom": "boom", "bang": "bang", "bam": "bang", "blam": "bang", "pow": "bang",
    "crash": "crash", "smash": "crash", "ring": "ring", "rings": "ring", "riiing": "ring",
    "horn": "horn", "pop": "click", "snap": "crack", "crack": "crack", "click": "click",
    "beep": "beep", "beeps": "beep", "thud": "thud", "thump": "thud", "wham": "thud",
    "splash": "splash", "whoosh": "whoosh", "swoosh": "whoosh", "tick": "tick",
    "buzz": "buzz", "buzzes": "buzz", "knock": "knock", "slam": "slam", "shot": "bang",
    "shots": "shots", "screech": "creak",
}
# word -> (effect, context words that must appear within 3 words before/after)
CONTEXTUAL = {
    "rings": ("ring", {"phone", "telephone", "doorbell", "bell", "cellphone", "landline"}),
    "ringing": ("ring", {"phone", "telephone", "doorbell", "bell"}),
    "horn": ("horn", {"sounds", "blares", "blasts", "honks", "blaring", "sounding"}),
    "shot": ("bang", {"rings", "fires", "fired", "echoes", "cracks"}),
    "crash": ("crash", {"loud", "glass", "deafening", "sudden"}),
    "bang": ("bang", {"loud", "sudden", "deafening"}),
    "beeps": ("beep", {"monitor", "machine", "phone", "alarm", "computer"}),
}

MAX_CUES_PER_SENTENCE = 2


@dataclass
class SoundCue:
    effect: str
    word_index: int  # index into the segment's words (start of the sound)
    trigger: str


def _bare(text: str) -> str:
    return re.sub(r"[^A-Za-z]", "", text)


def find_cues(segment) -> list[SoundCue]:
    """Sound cues in one narration segment (empty for dialogue)."""
    if segment.kind != "narration":
        return []
    words = segment.words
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
        if raw.isupper() and len(raw) >= 2 and low in CAPS_ONLY:
            effect = CAPS_ONLY[low]
        elif raw.isupper() and len(raw) >= 2 and low in UNAMBIGUOUS:
            effect = UNAMBIGUOUS[low]
        elif low in UNAMBIGUOUS:
            effect = UNAMBIGUOUS[low]
        elif low in CONTEXTUAL:
            eff, ctx = CONTEXTUAL[low]
            window = set(lowers[max(0, i - 3): i]) | set(lowers[i + 1: i + 4])
            if window & ctx:
                effect = eff
        if effect and effect not in seen:
            seen.add(effect)
            cues.append(SoundCue(effect, i, sw.word.text))
            if len(cues) >= MAX_CUES_PER_SENTENCE:
                break
    return cues
