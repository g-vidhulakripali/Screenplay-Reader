"""Regular expressions and vocabularies describing screenplay conventions."""
from __future__ import annotations

import re

SCENE_HEADING_RE = re.compile(
    r"^(?:\d+[A-Z]{0,2}\.?\s+)?(?:INT\.?\s*/\s*EXT|EXT\.?\s*/\s*INT|I\s*/\s*E|INT|EXT|EST|"
    r"INTERIOR|EXTERIOR)[\.\s:\-\u2013\u2014]", re.IGNORECASE)

TRANSITION_WORDS = (
    "FADE IN", "FADE OUT", "FADE TO BLACK", "FADE TO WHITE", "FADE TO", "CUT TO", "SMASH CUT",
    "MATCH CUT", "JUMP CUT", "HARD CUT", "DISSOLVE TO", "DISSOLVE", "CROSSFADE", "WIPE TO",
    "IRIS IN", "IRIS OUT", "CUT TO BLACK", "BACK TO SCENE", "INTERCUT", "END OF", "THE END",
    "TIME CUT", "FLASH CUT", "FLASHBACK", "END FLASHBACK", "BACK TO PRESENT", "CONTINUOUS",
    "OPENING CREDITS", "END CREDITS", "ROLL CREDITS", "TITLE CARD", "SUPER", "TITLE:",
    "SUPERIMPOSE", "CHYRON", "MONTAGE", "END MONTAGE", "SERIES OF SHOTS", "END SERIES",
)
TRANSITION_RE = re.compile(
    r"^(?:" + "|".join(re.escape(t) for t in TRANSITION_WORDS) + r")\b.*$|^[A-Z0-9 '\-]+\s+TO:$")

CAMERA_WORDS = (
    "CLOSE ON", "CLOSE UP", "CLOSE-UP", "CLOSEUP", "EXTREME CLOSE UP", "EXTREME CLOSE-UP", "ECU",
    "MCU", "MEDIUM SHOT", "MEDIUM CLOSE", "WIDE SHOT", "WIDE ON", "WIDE ANGLE", "LONG SHOT",
    "ESTABLISHING SHOT", "ESTABLISHING", "ANGLE ON", "NEW ANGLE", "REVERSE ANGLE", "REVERSE ON",
    "ANOTHER ANGLE", "HIGH ANGLE", "LOW ANGLE", "OVERHEAD SHOT", "AERIAL SHOT", "AERIAL",
    "TWO SHOT", "THREE SHOT", "OVER THE SHOULDER", "OTS", "POV", "P.O.V.", "INSERT", "INSERT -",
    "TRACKING SHOT", "TRACKING", "DOLLY", "PAN", "PAN TO", "PANS", "PAN LEFT", "PAN RIGHT",
    "TILT", "TILT UP", "TILT DOWN", "ZOOM", "ZOOM IN", "ZOOM OUT", "PUSH IN", "PUSH IN ON",
    "PULL BACK", "PULL OUT", "CRANE", "CRANE UP", "CAMERA", "SLOW MOTION", "SLOW MO",
    "FREEZE FRAME", "SPLIT SCREEN", "OFF SCREEN", "ON SCREEN", "FOLLOW", "HANDHELD", "STEADICAM",
    "RACK FOCUS", "FOCUS ON", "WE SEE", "WE HEAR", "BACK ON", "SHOT OF", "SHOT",
)
CAMERA_LINE_RE = re.compile(
    r"^(?:" + "|".join(re.escape(c) for c in sorted(CAMERA_WORDS, key=len, reverse=True)) +
    r")(?:\b|$)")
# Camera *movement* inside an action sentence (case-sensitive: screenplays capitalise
# it). Such sentences describe the shot, not the story, and are skipped entirely.
CAMERA_MOVE_RE = re.compile(
    r"\bCAMERA\b|^(?:We\s+|WE\s+)?(?:PAN|PANS|TILT|TILTS|ZOOM|ZOOMS|DOLLY|DOLLIES|TRACK|TRACKS|"
    r"PUSH(?:ES)?\s+IN|PULLS?\s+(?:BACK|OUT)|CRANE|CRANES|WHIP\s+PAN)\b")
# Shot prefixes naming a subject ("CLOSE ON the lantern.") – the prefix is
# silenced and the subject is read, preserving story meaning.
CAMERA_PREFIX_RE = re.compile(
    r"^(?:(?:EXTREME\s+)?CLOSE(?:\s+|-)(?:ON|UP(?:\s+ON)?)|ANGLE\s+ON|NEW\s+ANGLE(?:\s+ON)?|"
    r"(?:WIDE|LONG|TWO|THREE|MEDIUM|ESTABLISHING|TRACKING|AERIAL|OVERHEAD)\s+SHOT(?:\s+(?:OF|ON))?|"
    r"WIDE\s+ON|INSERT(?:\s+ON)?|POV|P\.O\.V\.|BACK\s+(?:ON|TO)|FOCUS\s+ON|RACK\s+FOCUS(?:\s+TO)?|"
    r"SLOW\s+MOTION|FREEZE\s+FRAME)(?=[\s,:.\-\u2013\u2014]|$)[\s,:.\-\u2013\u2014]*")

CUE_EXTENSION_RE = re.compile(r"\(([^)]*)\)")
NAME_CHARS_RE = re.compile(r"^[A-Z0-9][A-Z0-9 .'\u2019\-&/#]*$")

ABBREVIATIONS = {
    "mr.", "mrs.", "ms.", "dr.", "st.", "jr.", "sr.", "prof.", "vs.", "etc.", "e.g.", "i.e.",
    "int.", "ext.", "v.o.", "o.s.", "o.c.", "lt.", "sgt.", "capt.", "col.", "gen.", "rev.", "mt.",
    "no.", "approx.", "dept.", "ave.", "blvd.", "fig.", "p.o.v.",
}

ACRONYMS = {
    "TV", "FBI", "CIA", "USA", "UK", "US", "OK", "ID", "DNA", "CEO", "NYC", "LA", "NASA", "ER", "ICU",
    "GPS", "ATM", "PC", "DJ", "VIP", "SUV", "AI", "UN", "EU", "BBC", "CNN", "NYPD", "LAPD", "MD",
    "PhD", "IV", "CPR", "ASAP", "RSVP", "HQ", "MI6", "KGB", "NSA", "IRS", "DMV", "AM", "PM", "TNT",
}

SENTENCE_END_RE = re.compile(r"[.!?\u2026]+[\"'\u201d\u2019)\]]*$")
