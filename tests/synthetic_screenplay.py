"""Generator for an original, synthetic screenplay PDF used as test data.

The story ("The Lighthouse Keeper") was written for this project and is free
of third-party copyright. It deliberately exercises the parser: a title page,
four characters (one introduced with they/them pronouns), emotional cue
extensions, parentheticals, camera directions, transitions, scene numbers,
sound cues (THUNDER, BOOM!, a ship's horn), an underlined and an all-caps
emphasised word,
page numbers, running headers/footers, and dialogue split across a page break
with (MORE)/(CONT'D).
"""
from __future__ import annotations

import textwrap

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover
    import fitz  # type: ignore

PAGE_W, PAGE_H = 612, 792
FONT, SIZE, PITCH = "cour", 12, 12
CHAR_W = 7.2  # Courier 12pt advance width
TOP, BOTTOM = 84, 720

X = {"action": 108, "dialogue": 180, "paren": 223, "cue": 266, "heading": 108}
WRAP = {"action": 60, "dialogue": 34, "paren": 24}

SCRIPT = [
    ("transition_left", "FADE IN:"),
    ("heading", "INT. LIGHTHOUSE - NIGHT", 1),
    ("action", "Rain hammers the windows. MAYA (30s), soaked and shivering, pushes the heavy "
               "door shut behind her. She drops a lantern on the table."),
    ("action", "THUNDER rolls across the bay. BOOM! The windows rattle in their frames."),
    ("action", "CLOSE ON the lantern. Its flame flickers, then steadies."),
    ("cue", "ELI (O.S.)"),
    ("dialogue", "Who's there?"),
    ("action", "ELI (60s), the old keeper, appears on the stairs with a wool blanket over his "
               "shoulders. He squints at her."),
    ("cue", "MAYA"),
    ("paren", "(whispering)"),
    ("dialogue", "It's me. I thought you were gone."),
    ("cue", "ELI (ANGRILY)"),
    ("dialogue", "Gone? I have kept this light burning for thirty years. Where have you been?"),
    ("camera", "ANGLE ON THE WINDOW"),
    ("action", "The CAMERA PANS across the room to the rain-streaked glass. Outside, a ship's "
               "horn sounds in the distance."),
    ("pagebreak",),
    ("cue", "MAYA"),
    ("dialogue_split", "The Aurora is out there. Their radio died an hour ago and the beam is "
                       "the only thing they can see. If the light goes out tonight, they will "
                       "hit the rocks.", 3),
    ("cue", "DR. OKAFOR (V.O.)"),
    ("paren", "(over the radio, fearful)"),
    ("dialogue", "Lighthouse, this is the Aurora. We cannot see the shore. Please, is anyone "
                 "there?"),
    ("action", "Maya grabs the radio handset."),
    ("action", "JUNE (20s), Eli's apprentice, bursts in from the storeroom, a toolbox in their "
               "hands. They set it down and grin at Maya."),
    ("cue", "JUNE"),
    ("paren", "(excited)"),
    ("dialogue", "I fixed the backup generator! We can run the lamp on full power!"),
    ("cue", "MAYA"),
    ("dialogue_u", "Then we have to go NOW.", ["have"]),
    ("cue", "ELI"),
    ("paren", "(calmly)"),
    ("dialogue", "Then go. Mr. Hale built this tower in 1890, and it has never gone dark."),
    ("transition", "CUT TO:"),
    ("pagebreak",),
    ("heading", "EXT. LIGHTHOUSE GALLERY - CONTINUOUS", 2),
    ("action", "Wind tears at June's coat as they climb onto the gallery. The great lamp "
               "turns, and a beam of white light sweeps across the black sea."),
    ("camera", "INSERT - THE SHIP'S RADAR SCREEN"),
    ("action", "A green dot drifts away from the rocks."),
    ("cue", "DR. OKAFOR (V.O.)"),
    ("paren", "(laughing, relieved)"),
    ("dialogue", "We see you! Thank you, lighthouse. Thank you."),
    ("cue", "MAYA"),
    ("paren", "(sarcastic)"),
    ("dialogue", "Oh, sure. Just another quiet night at the lighthouse."),
    ("cue", "ELI"),
    ("paren", "(sadly)"),
    ("dialogue", "Your mother used to say that. Every single storm."),
    ("action", "Maya looks at him. For a long moment, neither of them speaks."),
    ("transition", "FADE OUT."),
]

HEADER = "THE LIGHTHOUSE KEEPER - Draft 3"
FOOTER = "Synthetic test screenplay. Not for distribution."


def _text(page, x, y, s):
    page.insert_text((x, y), s, fontname=FONT, fontsize=SIZE)


def build_pdf(path: str, flush_left: bool = False) -> str:
    """Write the synthetic screenplay. ``flush_left`` removes all indentation
    to test the parser's text-only fallback."""
    doc = fitz.open()
    xs = {k: (108 if flush_left else v) for k, v in X.items()}

    # ---- title page -------------------------------------------------------
    tp = doc.new_page(width=PAGE_W, height=PAGE_H)
    for i, (s, y) in enumerate([("THE LIGHTHOUSE KEEPER", 300), ("Written by", 340),
                                ("A. Synthetic Author", 364)]):
        _text(tp, (PAGE_W - len(s) * CHAR_W) / 2, y, s)
    _text(tp, 108, 680, "Draft 3 - for software testing only")

    pages: list = []
    state = {"page": None, "y": TOP, "num": 1}

    def new_page():
        page = doc.new_page(width=PAGE_W, height=PAGE_H)
        state["num"] += 1
        num = f"{state['num']}."
        _text(page, 540 - len(num) * CHAR_W, 48, num)
        _text(page, 108, 48, HEADER)
        _text(page, (PAGE_W - len(FOOTER) * CHAR_W) / 2, 760, FOOTER)
        state["page"], state["y"] = page, TOP
        pages.append(page)

    def put(x, s):
        if state["page"] is None or state["y"] > BOTTOM:
            new_page()
        _text(state["page"], x, state["y"], s)
        state["y"] += PITCH

    def blank():
        if state["page"] is not None and state["y"] != TOP:
            state["y"] += PITCH

    new_page()
    last_cue = None
    for el in SCRIPT:
        kind = el[0]
        if kind == "pagebreak":
            new_page()
            continue
        if kind == "heading":
            blank()
            heading, number = el[1], el[2]
            if not flush_left:
                _text(state["page"], 72, state["y"], str(number))
                _text(state["page"], 548, state["y"], str(number))
            put(xs["heading"], heading)
        elif kind in ("action",):
            blank()
            for ln in textwrap.wrap(el[1], WRAP["action"]):
                put(xs["action"], ln)
        elif kind == "camera":
            blank()
            put(xs["action"], el[1])
        elif kind == "transition_left":
            blank()
            put(xs["action"], el[1])
        elif kind == "transition":
            blank()
            s = el[1]
            put(108 if flush_left else 540 - len(s) * CHAR_W, s)
        elif kind == "cue":
            blank()
            last_cue = el[1].split(" (")[0]
            put(xs["cue"], el[1])
        elif kind == "paren":
            for ln in textwrap.wrap(el[1], WRAP["paren"]):
                put(xs["paren"], ln)
        elif kind == "dialogue":
            for ln in textwrap.wrap(el[1], WRAP["dialogue"]):
                put(xs["dialogue"], ln)
        elif kind == "dialogue_u":  # dialogue with underlined (emphasised) words
            for ln in textwrap.wrap(el[1], WRAP["dialogue"]):
                if state["page"] is None or state["y"] > BOTTOM:
                    new_page()
                y = state["y"]
                put(xs["dialogue"], ln)
                for word in el[2]:
                    col = f" {ln} ".find(f" {word} ")
                    if col >= 0:
                        x0 = xs["dialogue"] + col * CHAR_W
                        state["page"].draw_line((x0, y + 2), (x0 + len(word) * CHAR_W, y + 2),
                                                width=0.8)
        elif kind == "dialogue_split":
            lines = textwrap.wrap(el[1], WRAP["dialogue"])
            k = el[2]
            for ln in lines[:k]:
                put(xs["dialogue"], ln)
            put(xs["cue"], "(MORE)")
            new_page()
            put(xs["cue"], f"{last_cue} (CONT'D)")
            for ln in lines[k:]:
                put(xs["dialogue"], ln)
    doc.save(path)
    doc.close()
    return path


#: Ground truth used by the tests.
EXPECTED_CHARACTERS = {"MAYA", "ELI", "DR. OKAFOR", "JUNE"}
EXPECTED_DIALOGUE_SENTENCES = [
    ("ELI", "Who's there?"),
    ("MAYA", "It's me."),
    ("MAYA", "I thought you were gone."),
    ("ELI", "Gone?"),
    ("ELI", "I have kept this light burning for thirty years."),
    ("ELI", "Where have you been?"),
    ("MAYA", "The Aurora is out there."),
    ("MAYA", "Their radio died an hour ago and the beam is the only thing they can see."),
    ("MAYA", "If the light goes out tonight, they will hit the rocks."),
    ("DR. OKAFOR", "Lighthouse, this is the Aurora."),
    ("DR. OKAFOR", "We cannot see the shore."),
    ("DR. OKAFOR", "Please, is anyone there?"),
    ("JUNE", "I fixed the backup generator!"),
    ("JUNE", "We can run the lamp on full power!"),
    ("MAYA", "Then we have to go NOW."),
    ("ELI", "Then go."),
    ("ELI", "Mr. Hale built this tower in 1890, and it has never gone dark."),
    ("DR. OKAFOR", "We see you!"),
    ("DR. OKAFOR", "Thank you, lighthouse."),
    ("DR. OKAFOR", "Thank you."),
    ("MAYA", "Oh, sure."),
    ("MAYA", "Just another quiet night at the lighthouse."),
    ("ELI", "Your mother used to say that."),
    ("ELI", "Every single storm."),
]
NEVER_READ = ["FADE IN", "CUT TO", "FADE OUT", "ANGLE ON", "INSERT", "CAMERA", "PANS", "Draft 3",
              "Not for distribution", "(MORE)", "CONT'D", "V.O.", "O.S."]


if __name__ == "__main__":  # pragma: no cover
    import sys
    build_pdf(sys.argv[1] if len(sys.argv) > 1 else "sample_screenplay.pdf")
