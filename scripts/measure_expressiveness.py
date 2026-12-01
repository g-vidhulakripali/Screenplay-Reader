"""Measure what each emotional delivery actually changes in the generated audio.

    python scripts/measure_expressiveness.py [--engine kokoro|sapi] [--voice ID]

For one test sentence it synthesises every emotion with the same voice and
reports duration, loudness (RMS dBFS), median pitch (F0) and pitch range.
This is how docs/EMOTION.md was produced: the numbers show prosodic changes,
not "acting" – listen to the WAVs written to ./emotion_samples to judge.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from screenplay_reader.emotion_engine import DELIVERY, Emotion, apply_final_punctuation  # noqa: E402
from screenplay_reader.speech_engine.base import SynthesisParams  # noqa: E402
from screenplay_reader.speech_engine.postprocess import finalise  # noqa: E402
from screenplay_reader.speech_engine.registry import EngineRegistry  # noqa: E402
from screenplay_reader.storage import write_wav  # noqa: E402

SENTENCE = "I can't believe you came back here tonight."


def f0_track(x: np.ndarray, sr: int, fmin=70.0, fmax=400.0) -> np.ndarray:
    """Simple autocorrelation pitch tracker on voiced 40 ms frames."""
    frame, hop = int(0.04 * sr), int(0.01 * sr)
    lo, hi = int(sr / fmax), int(sr / fmin)
    rms_all = np.sqrt(np.mean(x ** 2)) + 1e-9
    out = []
    for i in range(0, len(x) - frame, hop):
        seg = x[i:i + frame] * np.hanning(frame)
        if np.sqrt(np.mean(seg ** 2)) < 0.3 * rms_all:
            continue
        ac = np.correlate(seg, seg, "full")[frame - 1:]
        if ac[0] <= 0:
            continue
        ac = ac / ac[0]
        lag = lo + int(np.argmax(ac[lo:hi]))
        if ac[lag] > 0.45:
            out.append(sr / lag)
    return np.array(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="kokoro")
    ap.add_argument("--voice", default=None)
    ap.add_argument("--out", default=str(ROOT / "emotion_samples"))
    args = ap.parse_args()
    eng = EngineRegistry().get(args.engine)
    ok, why = eng.availability()
    if not ok:
        print(why)
        return 1
    voice = args.voice or eng.list_voices()[0].id
    out = Path(args.out)
    out.mkdir(exist_ok=True)
    words = SENTENCE.split()
    rows = []
    for emo in Emotion:
        style = DELIVERY[emo]
        says = apply_final_punctuation(words, style)
        res = eng.synthesize(" ".join(says), SynthesisParams(voice, style.speed, style.pitch))
        x = finalise(res.samples, style.gain)  # exactly what the app plays
        write_wav(out / f"{args.engine}_{emo.value}.wav", x, res.sample_rate)
        f0 = f0_track(x, res.sample_rate)
        rms = 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-9)
        rows.append((emo.value, res.duration, rms, float(np.median(f0)) if len(f0) else 0.0,
                     float(np.percentile(f0, 90) - np.percentile(f0, 10)) if len(f0) else 0.0,
                     style.support))
    base = rows[0]
    print(f"Engine: {eng.name} - voice {voice} - sentence: \"{SENTENCE}\"\n")
    print("| Emotion | Duration (s) | chg dur | RMS (dBFS) | chg loud | Median F0 (Hz) | chg F0 | F0 range (Hz) | Support |")
    print("|---|---|---|---|---|---|---|---|---|")
    for name, dur, rms, f0, rng, sup in rows:
        print(f"| {name} | {dur:.2f} | {100 * (dur / base[1] - 1):+.0f}% | {rms:.1f} | {rms - base[2]:+.1f} dB | "
              f"{f0:.0f} | {100 * (f0 / base[3] - 1) if base[3] else 0:+.0f}% | {rng:.0f} | {sup} |")
    print(f"\nSamples written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
