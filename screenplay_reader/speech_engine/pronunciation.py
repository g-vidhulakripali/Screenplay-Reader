"""Pronunciation of sounds that screenplays spell out ("Shhh.", "Zzz.", "Grr.").

Kokoro's English G2P treats unknown all-consonant words as abbreviations and
spells them letter by letter ("Shhh" -> "ess aitch aitch aitch"). For the
sounds below the Kokoro adapter supplies the phonemes directly using misaki's
``[word](/phonemes/)`` markup, which keeps the word itself as the token, so
word highlighting stays exact.

Each entry matches the whole word (letters and hyphens, any case, so
elongated spellings like "Shhhhh" or "Zzzzz" are covered). The phoneme
choices were checked by measuring the output: e.g. ``ʃːː`` gives ~0.5 s of
unvoiced hushing noise for "Shhh" instead of four spelled-out letters.

To add a sound, append (pattern, phonemes) - phonemes must use Kokoro's
symbol set (see models/kokoro/config.json "vocab").
"""
from __future__ import annotations

import re

#: (regex for the whole word, Kokoro phonemes)
SOUND_PHONEMES: list[tuple[str, str]] = [
    (r"sh", "ʃː"),  # "Sh!"
    (r"shh+", "ʃːː"),  # "Shh", "Shhh", "Shhhhh" - the hushing sound
    (r"z{3,}", "zːː"),  # "Zzz" - snoring
    (r"gr{2,}", "ɡɹːː"),  # "Grr" - growl
    (r"br{2,}", "bɹːː"),  # "Brrr" - cold
    (r"hu?mph", "hˈʌmf"),  # "Hmph", "Humph"
    (r"pf+t+", "pfːt"),  # "Pfft" - dismissive puff
    (r"tsk", "tsk"),  # "Tsk"
    (r"tsk-tsk", "tsk tsk"),
]

_COMPILED = [(re.compile(rf"(?<![A-Za-z'\-])({p})(?![A-Za-z'\-])", re.IGNORECASE), ph)
             for p, ph in SOUND_PHONEMES]

#: Bump when the table changes so cached audio is regenerated.
PRONUNCIATION_VERSION = 1


def sound_spans(text: str) -> list[tuple[int, int, str]]:
    """(start, end, phonemes) for every spelled-out sound in ``text``."""
    spans: list[tuple[int, int, str]] = []
    for rx, ph in _COMPILED:
        for m in rx.finditer(text):
            if not any(a < m.end(1) and m.start(1) < b for a, b, _ in spans):
                spans.append((m.start(1), m.end(1), ph))
    return sorted(spans)
