"""Mapping engine timings onto the PDF words of a sentence.

Chain of mappings maintained for every sentence::

    PDF word (page, rect) -> SpokenWord.say -> char range in the request text
        -> engine timing (char- or token-based) -> (start_ms, end_ms)

Words whose spoken form received no engine timing (rare: e.g. a token the
G2P dropped) are given an *estimated* time interpolated between their timed
neighbours and flagged ``source='estimated'``. The UI reports the share of
engine-timed words so the quality of synchronisation is always visible.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class WordTiming:
    word_index: int  # index into the segment's words list
    start_ms: int
    end_ms: int
    source: str  # 'engine' | 'estimated'


def build_request_text(says: list[str]) -> tuple[str, list[tuple[int, int] | None]]:
    """Join spoken forms with single spaces. Returns the text and, per word,
    its (start, end) character range, or None if the word is not spoken."""
    parts: list[str] = []
    ranges: list[tuple[int, int] | None] = []
    pos = 0
    for s in says:
        if not s:
            ranges.append(None)
            continue
        if parts:
            pos += 1
        ranges.append((pos, pos + len(s)))
        parts.append(s)
        pos += len(s)
    return " ".join(parts), ranges


def _norm_with_map(text: str) -> tuple[str, list[int]]:
    out, idx = [], []
    for i, ch in enumerate(text):
        if ch.isalnum():
            out.append(ch.lower())
            idx.append(i)
    return "".join(out), idx


def token_char_ranges(text: str, tokens: list[tuple[str, float, float]]
                      ) -> list[tuple[int, int, float, float]]:
    """Locate each timed token in ``text`` (sequentially, tolerant of tokens the
    engine normalised differently). Returns char timings."""
    norm, idx_map = _norm_with_map(text)
    out: list[tuple[int, int, float, float]] = []
    cursor = 0
    for tok, t0, t1 in tokens:
        ntok, _ = _norm_with_map(tok)
        if not ntok:
            continue
        found = norm.find(ntok, cursor, cursor + len(ntok) + 40)
        if found < 0:
            continue
        start = idx_map[found]
        end = idx_map[found + len(ntok) - 1] + 1
        out.append((start, end, t0, t1))
        cursor = found + len(ntok)
    return out


def align_words(ranges: list[tuple[int, int] | None],
                char_timings: list[tuple[int, int, float, float]],
                duration: float) -> list[WordTiming]:
    """Assign each spoken word the union of timings overlapping its range."""
    timings: list[WordTiming | None] = []
    for i, r in enumerate(ranges):
        if r is None:
            timings.append(None)
            continue
        a, b = r
        hits = [(t0, t1) for (c0, c1, t0, t1) in char_timings if c0 < b and c1 > a and t1 >= t0]
        if hits:
            t0 = min(h[0] for h in hits)
            t1 = max(h[1] for h in hits)
            timings.append(WordTiming(i, int(t0 * 1000), int(t1 * 1000), "engine"))
        else:
            timings.append(WordTiming(i, -1, -1, "estimated"))

    spoken = [t for t in timings if t is not None]
    total_ms = int(duration * 1000)
    # Interpolate untimed words between timed neighbours.
    for k, t in enumerate(spoken):
        if t.source != "estimated":
            continue
        prev_end = next((spoken[j].end_ms for j in range(k - 1, -1, -1)
                         if spoken[j].source == "engine"), 0)
        nxt = next((j for j in range(k + 1, len(spoken)) if spoken[j].source == "engine"), None)
        next_start = spoken[nxt].start_ms if nxt is not None else total_ms
        run_start = k
        while run_start > 0 and spoken[run_start - 1].source == "estimated":
            run_start -= 1
        run_end = nxt if nxt is not None else len(spoken)
        n = run_end - run_start
        span = max(0, next_start - prev_end)
        pos = k - run_start
        t.start_ms = prev_end + span * pos // max(1, n)
        t.end_ms = prev_end + span * (pos + 1) // max(1, n)
    # Enforce monotonic, non-overlapping order.
    last = 0
    for t in spoken:
        t.start_ms = max(t.start_ms, last)
        t.end_ms = max(t.end_ms, t.start_ms + 1)
        last = t.start_ms
    return spoken


def timing_quality(timings: list[WordTiming]) -> float:
    if not timings:
        return 0.0
    return sum(t.source == "engine" for t in timings) / len(timings)


def word_at(timings: list[WordTiming], ms: int) -> int | None:
    """Index (into the segment words) of the word being spoken at ``ms``."""
    current = None
    for t in timings:
        if t.start_ms <= ms:
            current = t
        else:
            break
    if current is None:
        return None
    return current.word_index


_WS = re.compile(r"\s+")
