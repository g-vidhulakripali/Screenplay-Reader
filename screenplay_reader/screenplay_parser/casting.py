"""Who is each character? Gender presentation and age, read from the screenplay.

Screenplays introduce characters in a fairly fixed way, and that is what this
reads (in order of how much it is trusted):

* words in the character's own name - ``UNKNOWN MALE``, ``SHIRLEY THE DRAGON
  QUEEN``, ``OLD MAN``, ``LITTLE GIRL``, ``REVEREND HALE``;
* the introduction right after the name - ``ANTONIO RICARDO, 40s, a desert
  goblin ... his left eye``, ``JUSTIN ADAMS, a human boy``, ``MAYA (30s)``;
* a relation just before the name - ``her older brother, CHARLES, 17``;
* pronouns in the sentence where the character is the subject and at the start
  of the next sentence (``... She drops a lantern``);
* common first names, only when the script itself says nothing.

The result is a suggestion with a short human-readable reason; the user can
always change it in the cast list.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

AGE_BANDS = ("child", "younger", "adult", "mature", "older")


def band_for_age(years: float | None) -> str:
    if years is None:
        return ""
    if years < 13:
        return "child"
    if years < 28:
        return "younger"
    if years < 45:
        return "adult"
    if years < 60:
        return "mature"
    return "older"


# --------------------------------------------------------------- vocabulary
MALE_NOUNS = {
    "man", "men", "boy", "guy", "male", "king", "prince", "lord", "sir", "mr", "mister", "father",
    "dad", "daddy", "papa", "pops", "grandpa", "grandfather", "son", "brother", "uncle", "nephew",
    "husband", "boyfriend", "gentleman", "monk", "priest", "duke", "emperor", "waiter", "actor",
    "policeman", "fireman", "butler", "groom", "bishop", "pope", "sultan", "baron", "count",
    "landlord", "headmaster", "salesman", "businessman", "chairman", "dude", "lad", "fella",
    "fellow", "widower", "godfather", "stepfather", "stepson", "schoolboy", "cowboy", "wizard",
    "warlock", "sheikh", "tsar", "czar", "abbot", "friar", "patriarch", "bachelor", "handyman",
    "doorman", "boyhood", "grandson", "manservant", "gent", "brothers",
}
FEMALE_NOUNS = {
    "woman", "women", "girl", "lady", "female", "queen", "princess", "mrs", "ms", "miss", "madam",
    "madame", "mother", "mom", "mommy", "mum", "mama", "grandma", "grandmother", "granny",
    "daughter", "sister", "aunt", "auntie", "niece", "wife", "girlfriend", "nun", "duchess",
    "empress", "waitress", "actress", "hostess", "stewardess", "bride", "goddess", "witch",
    "priestess", "heroine", "baroness", "countess", "headmistress", "saleswoman",
    "businesswoman", "chairwoman", "gal", "lass", "widow", "godmother", "stepmother",
    "stepdaughter", "schoolgirl", "cowgirl", "sorceress", "matriarch", "maiden", "granddaughter",
    "housewife", "mistress", "dame", "sisters", "ballerina", "matron",
}
# Titles that usually, but not always, mean a man: a weak hint only.
WEAK_MALE = {"reverend", "pastor", "rev", "deacon", "vicar", "rabbi", "imam"}

MALE_NAMES = set("""
aaron adam adrian alan albert alexander alfred andrew angelo anthony antonio arthur austin
barry ben benjamin bernard bill billy bob bobby brad bradley brandon brian bruce bryan carl
carlos charles charlie chris christopher clarence colin connor craig dale dan daniel danny
darren dave david dean dennis derek dominic donald doug douglas duncan dylan earl eddie edgar
edward eli elijah eric ernest ethan eugene evan felix frank franklin fred frederick gabriel
gary gavin george gerald gordon graham greg gregory hank harold harry harvey henry howard hugh
hugo ian isaac ivan jack jacob jake james jason jeff jeffrey jeremy jerry jesse jim jimmy joe
joel john johnny jonathan jordan joseph josh joshua juan julian justin keith ken kenneth kevin
kyle lance larry lawrence leo leon leonard liam lionel logan louis lucas luke malcolm marcus
mario mark martin marvin matt matthew max michael mike miles mitchell nathan neil nick nicholas
noah norman oliver omar oscar owen patrick paul pedro peter phil philip ralph randy ray raymond
ricardo richard rick ricky rob robert roberto roger ronald ross roy russell ryan samuel scott
sean sebastian seth shane simon stanley stephen steve steven stuart ted terry theo thomas tim
timothy todd tom tommy tony travis trevor tyler victor vincent walter wayne wesley will william
winston xavier zach zachary
""".split())
FEMALE_NAMES = set("""
abigail ada agnes alice alicia alison amanda amber amelia amy andrea angela anna anne annie
april ashley audrey ava barbara beatrice becky bella beth betty beverly bianca brenda brittany
brooke camila carla carmen carol caroline catherine cecilia charlotte chloe christina christine
cindy claire clara claudia colleen courtney cynthia daisy dana daphne deborah debra denise diana
diane donna dorothy edith eleanor elena eliza elizabeth ella ellen emily emma erica erin esther
eva evelyn fiona florence frances gabriella gemma georgia gloria grace hailey hannah harriet
hazel heather helen holly ingrid irene isabel isabella ivy jane janet janice jasmine jean
jennifer jenny jessica jill joan joanna jocelyn josephine joy joyce judith judy julia juliet
june karen kate katherine kathleen kathy katie kayla kelly kimberly kristen laura lauren leah
lena lily linda lisa lois lori louise lucy lydia lynn madison maggie margaret maria marie marilyn
martha mary maya megan melanie melissa mia michelle mildred molly monica nancy naomi natalie
nicole nina nora olivia paige pamela patricia paula pauline peggy penelope phoebe priscilla
rachel rebecca regina rita rosa rose rosemary ruby ruth sabrina sally samantha sandra sara
sarah savannah scarlett sharon sheila shirley sofia sophia sophie stella stephanie sue susan
sylvia tamara tanya teresa tessa tiffany tina valerie vanessa vera veronica victoria violet
virginia vivian wanda wendy whitney yvonne zoe
""".split())

_DECADES = {"teens": 16, "twenties": 25, "thirties": 35, "forties": 45, "fifties": 55,
            "sixties": 65, "seventies": 75, "eighties": 85, "nineties": 92}
_AGE_WORDS = {
    "baby": 2, "infant": 1, "toddler": 3, "newborn": 0, "kid": 9, "child": 9, "little": 8,
    "teen": 16, "teenage": 16, "teenager": 16, "adolescent": 15, "boy": 11, "girl": 11,
    "schoolboy": 11, "schoolgirl": 11, "young": 22, "youthful": 22, "middle-aged": 50,
    "elderly": 75, "old": 70, "aged": 75, "ancient": 85, "grandpa": 72, "grandma": 72,
    "grandfather": 72, "grandmother": 72, "granny": 75, "senior": 70,
}
# Words that may open an introduction after the name's comma.
_INTRO_START = {"a", "an", "the", "mid", "early", "late", "now", "still", "once", "about",
                "around", "maybe", "barely", "nearly", "almost", "over", "under", "who", "aka",
                "his", "her", "their", "our"} | set(_DECADES) | set(_AGE_WORDS)
_LEAD = re.compile(r"^\W*(?:(?:a|an|the|young|younger|old|older|little|big|tiny|another|then|"
                   r"and|but|suddenly|meanwhile)\W+)*$", re.IGNORECASE)

_OBJECT_NEXT = ("by|to|at|in|on|off|up|down|out|away|back|into|onto|with|from|for|and|or|as|a|an|"
                "the|this|that|close|aside|over|around|toward|towards|again|too|before|after|"
                "while|so|if|then|through|across|against|behind|inside|outside|along|free|go|"
                "alone|now|here|there|something|anything|nothing|what|why|how|when|where|who|"
                "’s|'s")
_POSS = {"male": re.compile(r"\b(his|himself)\b", re.I),
         "female": re.compile(r"\b(hers|herself|her(?!\s*(?:[.,;:!?)\-]|$|(?:" + _OBJECT_NEXT +
                              r")\b)))\b", re.I),
         "neutral": re.compile(r"\b(their|theirs|themself|themselves)\b", re.I)}
_SUBJ = {"male": re.compile(r"^\W*he\b", re.I), "female": re.compile(r"^\W*she\b", re.I),
         "neutral": re.compile(r"^\W*they\b", re.I)}
_CLAUSE_SUBJ = re.compile(r"(?:[;,]|\band|\bthen|\bbut)\s+(he|she)\b", re.I)
_WORD = re.compile(r"[a-z][a-z'\-]*", re.I)
_SENT = re.compile(r"(?<=[.!?])\s+")


@dataclass
class Casting:
    gender: str = "any"  # 'male' | 'female' | 'neutral' | 'any'
    age_years: float | None = None
    age_band: str = ""
    sure: bool = False
    note: str = ""  # why, in plain words
    votes: dict[str, float] = field(default_factory=lambda: {"male": 0.0, "female": 0.0,
                                                               "neutral": 0.0})
    reasons: dict[str, list[str]] = field(default_factory=lambda: {"male": [], "female": [],
                                                                  "neutral": []})
    ages: list[tuple[float, float, str]] = field(default_factory=list)  # (weight, years, why)
    name_vote: tuple[str, str] | None = None  # (gender, why) from the first-name list

    def vote(self, gender: str, weight: float, why: str) -> None:
        self.votes[gender] += weight
        if why not in self.reasons[gender]:
            self.reasons[gender].append(why)


def _words(text: str) -> list[str]:
    return [w.lower().strip("'-") for w in _WORD.findall(text)]


def _gender_of(word: str) -> str | None:
    if word in MALE_NOUNS:
        return "male"
    if word in FEMALE_NOUNS:
        return "female"
    return None


def describe_age(text: str) -> list[tuple[float, float, str]]:
    """Age clues in a short description -> [(weight, years, quoted clue)]."""
    out: list[tuple[float, float, str]] = []
    for m in re.finditer(r"(?<![\w$#])(?:(early|mid|late)[\s-]*)?(\d{1,2})(\s*(?:s|'s|’s)\b|"
                         r"[\s-]*(?:years?|yrs?)[\s-]*old\b|\b)(?![%:.,]?\d)", text, re.I):
        mod, n, suf = m.group(1), int(m.group(2)), m.group(3) or ""
        years = float(n)
        if re.match(r"\s*(?:s|'s|’s)", suf, re.I):
            years = n + {"early": 2, "mid": 5, "late": 8}.get((mod or "mid").lower(), 5)
        if 0 < years < 110:
            out.append((3.0, years, m.group(0).strip()))
    low = text.lower()
    for m in re.finditer(r"\b(?:(early|mid|late)[\s-]*)?(teens|twenties|thirties|forties|fifties|"
                         r"sixties|seventies|eighties|nineties)\b", low):
        base = _DECADES[m.group(2)]
        shift = {"early": -3, "mid": 0, "late": 3}.get(m.group(1) or "mid", 0)
        out.append((3.0, base + shift, m.group(0)))
    ws = _words(text)
    for i, w in enumerate(ws):
        if w in _AGE_WORDS:
            years = _AGE_WORDS[w]
            nxt = ws[i + 1] if i + 1 < len(ws) else ""
            if w in ("young", "little") and nxt in ("boy", "girl", "child", "kid", "son",
                                                     "daughter"):
                years = 9 if w == "little" else 10
            elif w == "young" and nxt in ("man", "woman", "lady", "guy", "gal", "couple"):
                years = 22
            elif w == "old" and nxt not in ("man", "woman", "lady", "men", "women", "timer",
                                            "keeper", "guy", "fellow", "fella", "soldier",
                                            "sailor", "goblin", "wizard", "witch", "king",
                                            "queen", "ghoul", "dwarf", "elf", "orc"):
                continue  # "old friend", "old car" - not the character's age
            elif w in ("boy", "girl") and i and ws[i - 1] in ("young", "little"):
                continue  # already counted
            out.append((1.5, float(years), w))
    return out


def _introduction(after: str) -> str:
    """The description that follows a name: '(30s)' and/or ', 40s, a desert goblin ...'."""
    parts: list[str] = []
    s = after
    m = re.match(r"\s*\(([^)]{1,40})\)", s)
    if m:
        inner = m.group(1).strip()
        if not re.fullmatch(r"(?i)(?:o\.?s\.?|v\.?o\.?|cont'?d|o\.?c\.?|off|on phone|"
                            r"into phone|pre-?lap|filtered)", inner):
            parts.append(inner)
        s = s[m.end():]
    if not s.lstrip().startswith(","):
        return ", ".join(parts)
    sentence = _SENT.split(s, 1)[0]
    for seg in sentence.split(",")[1:]:
        t = seg.strip()
        if not t:
            continue
        first = _words(t)[:1]
        if re.match(r"\d", t) or (first and (first[0] in _INTRO_START or
                                            first[0].endswith("-year-old"))):
            parts.append(t)
        else:
            break
    return ", ".join(parts)


def _name_patterns(names: list[str], blob: str) -> dict[str, re.Pattern]:
    """Full names, plus a first name when no other character shares it and it
    is a known first name or the script uses it on its own ('Antonio')."""
    firsts: dict[str, int] = {}
    for n in names:
        toks = n.split()
        if toks:
            firsts[toks[0]] = firsts.get(toks[0], 0) + 1
    pats = {}
    for n in names:
        alts = [re.escape(n)]
        toks = n.split()
        if len(toks) > 1 and firsts[toks[0]] == 1 and len(toks[0]) > 2:
            first = toks[0]
            used_alone = re.search(r"(?<![A-Za-z])" + re.escape(first.title()) + r"(?![A-Za-z])",
                                   blob)
            common = re.search(r"(?<![A-Za-z])" + re.escape(first.lower()) + r"(?![A-Za-z])", blob)
            if first.lower() in MALE_NAMES | FEMALE_NAMES or (used_alone and not common):
                alts.append(re.escape(first))
        pats[n] = re.compile(r"(?<![A-Za-z])(?:" + "|".join(alts) + r")(?:'s|’s)?(?![A-Za-z])",
                             re.IGNORECASE)
    return pats


def infer_casting(action_texts: list[str], characters) -> dict[str, Casting]:
    """``action_texts``: every action block's text, in script order.
    ``characters``: character names (upper case)."""
    names = list(characters)
    cast = {n: Casting() for n in names}
    if not names:
        return cast
    pats = _name_patterns(names, "\n".join(action_texts))

    # 1) the character's own name
    for n in names:
        c = cast[n]
        for w in _words(n):
            g = _gender_of(w)
            if g:
                c.vote(g, 5.0, f"name “{n.title()}”")
            elif w in WEAK_MALE:
                c.vote("male", 2.0, f"title “{w.title()}”")
            if w in _AGE_WORDS:  # OLD MAN, LITTLE GIRL, YOUNG JUSTIN, GRANDMA ...
                years = 14.0 if w == "young" else float(_AGE_WORDS[w])
                c.ages.append((4.0, years, f"name “{n.title()}”"))
        first = n.split()[0].lower().strip(".")
        if first in MALE_NAMES and first not in FEMALE_NAMES:
            c.name_vote = ("male", f"first name “{first.title()}”")
        elif first in FEMALE_NAMES and first not in MALE_NAMES:
            c.name_vote = ("female", f"first name “{first.title()}”")

    # 2) introductions, relations and pronouns in action lines
    for text in action_texts:
        sentences = [s for s in _SENT.split(text) if s.strip()]
        for si, sent in enumerate(sentences):
            hits = []
            for n, p in pats.items():
                for m in p.finditer(sent):
                    hits.append((m.start(), m.end(), n, m.group(0)))
            if not hits:
                continue
            hits.sort()
            for k, (start, end, n, matched) in enumerate(hits):
                c = cast[n]
                before = sent[:start]
                # "A YOUNGER JUSTIN": a flashback, not the character's age now
                flashback = bool(re.search(r"(?i)\b(?:younger|young)\W*$", before))
                intro = _introduction(sent[end:]) if not matched.endswith(("'s", "’s")) else ""
                if intro:
                    short = intro if len(intro) <= 60 else intro[:57] + "…"
                    for w in _words(intro):
                        g = _gender_of(w)
                        if g:
                            c.vote(g, 4.0, f"“{w}” in “{short}”")
                    for g, rx in _POSS.items():
                        for seg in intro.split(","):
                            seg = seg.strip()
                            if rx.match(seg):
                                continue  # "her son": the possessive is someone else's
                            hits_ = len(rx.findall(seg))
                            if hits_:
                                c.vote(g, 3.0 * hits_ if g != "neutral" else 1.5 * hits_,
                                       f"“{rx.findall(seg)[0].lower()}” in “{short}”")
                    for wgt, years, why in describe_age(intro):
                        if flashback:
                            wgt *= 0.3
                        c.ages.append((wgt, years, f"“{why}” in “{short}”"))
                # relation right before the name: "her older brother, CHARLES"
                rel = re.search(r"([A-Za-z'-]+)\W{0,3}$", before)
                if rel and matched.isupper():
                    g = _gender_of(rel.group(1).lower())
                    if g:
                        c.vote(g, 4.0, f"“{rel.group(1).lower()} {matched.title()}”")
                        pre = _words(before)[-3:]
                        if "little" in pre or "baby" in pre:
                            c.ages.append((2.0, 8.0, f"“{' '.join(pre)}”"))
                # pronouns: only when this character is the subject of the sentence
                if k == 0 and _LEAD.match(before):
                    # other characters named as subjects/objects (not "Eli's apprentice")
                    others = [h for h in hits[1:] if not h[3].endswith(("'s", "’s"))]
                    rest = sent[end:others[0][0] if others else len(sent)]
                    if intro:
                        rest = rest.replace(intro, " ", 1)
                    for g, rx in _POSS.items():
                        found = rx.findall(rest)
                        if found:
                            w = 1.5 if g != "neutral" else 0.75  # "their" is often plural
                            c.vote(g, w * len(found), f"“{found[0].lower()}” after "
                                                      f"“{matched}”")
                    for pron in _CLAUSE_SUBJ.findall(rest):  # "...; he looks up"
                        g = "male" if pron.lower() == "he" else "female"
                        c.vote(g, 2.5, f"“{pron.lower()}” after “{matched}”")
                    if not others and si + 1 < len(sentences):
                        for g, rx in _SUBJ.items():
                            if rx.search(sentences[si + 1]):
                                c.vote(g, 2.5 if g != "neutral" else 1.0,
                                       f"“{sentences[si + 1].split()[0]}” after "
                                       f"“{matched}”")
    for n in names:
        _decide(cast[n])
    return cast


def _decide(c: Casting) -> None:
    v = c.votes
    total = sum(v.values())
    best = max(v, key=v.get)
    gender_note = ""
    if v["male"] == v["female"] == 0 and v["neutral"] >= 1.5:
        # 'they' and never 'he' / 'she': the writer chose singular they
        c.gender = "neutral"
        c.sure = v["neutral"] >= 3
        gender_note = f"neutral ({', '.join(c.reasons['neutral'][:2])})"
    elif total >= 2 and v[best] >= 1.6 * max(x for g, x in v.items() if g != best):
        # a clear lead: pronouns about other people ("holds the eagle by her
        # talons") add some noise, so a strict majority would be too fussy
        c.gender = best
        c.sure = v[best] >= 4 and v[best] >= 3 * max(x for g, x in v.items() if g != best)
        gender_note = f"{best} ({', '.join(c.reasons[best][:2])})"
    elif total < 2 and c.name_vote:
        c.gender, why = c.name_vote
        gender_note = f"{c.gender} ({why})"
    elif total:
        gender_note = "unclear (" + ", ".join(f"{g}: {', '.join(r[:1])}" for g, r in
                                             c.reasons.items() if r) + ")"
    else:
        gender_note = "not described"
    ages = [a for a in c.ages if a[0] >= 0.5]  # flashback-only clues are not their age now
    if ages:
        wgt, years, why = max(ages, key=lambda a: a[0])
        c.age_years = years
        c.age_band = band_for_age(years)
        age_note = f"{c.age_band} ~{int(round(years))} ({why})"
    else:
        age_note = "age not given"
    c.note = f"{gender_note}; {age_note}"
