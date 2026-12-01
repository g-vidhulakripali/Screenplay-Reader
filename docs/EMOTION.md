# Emotion: what the app does, and what it cannot do

## Short version

Neither bundled speech engine has an emotion or style control.

- **Kokoro-82M** has no emotion input. Its voices are fixed style embeddings.
- **Windows SAPI** supports rate, pitch and volume only.

So the app cannot make a voice *act*. It changes the measurable prosody of the delivery (rate, pitch, loudness and intonation) in the direction of the emotion, and the UI says so whenever an emotion is active ("Approximated: …" / "Not supported: …").

Changing playback speed on its own does not create emotional acting, and the app does not claim that it does.

## Where emotions come from

The sources below are listed in priority order. The Reader tab shows which one was used.

| Priority | Source | Example |
|---|---|---|
| 1 | **User override** for one sentence (Reader → *Sentence emotion*) | saved per screenplay |
| 2 | **Explicit screenplay instruction** | `JOHN (ANGRILY)`, `(whispering)`, inline `(beat, sadly)` |
| 3 | **Character default emotion** (Characters tab), including the **Narrator** | a calm character; a suspenseful narrator for a thriller |
| 4 | **Rule-based inference** (optional, Settings) | `"GET OUT!"` → shouting; `"I'm so sorry"` → sad |
| 5 | Neutral | |

Inference is a small lexicon plus punctuation and capitalisation rules. It uses no model and no network. It is conservative: confidence is capped at 0.6, and it returns *neutral* unless there is a clear cue. Technical extensions such as `(V.O.)`, `(O.S.)` and `(CONT'D)` are never treated as emotions.

Suspense is recognised from directions such as `(tense)`, `(low, menacing)`, `(warily)`, `(ominous)` or `(hesitant)`. It is inferred from lines like "Don't move" or "Did you hear that?", and weakly from a line that trails off with "...".

## How each emotion is rendered

These parameters are defined in `screenplay_reader/emotion_engine/delivery.py`:

| Emotion | Rate | Pitch | Gain | Final "." → | Support |
|---|---|---|---|---|---|
| neutral | 1.00 | 1.00 | 1.00 | – | native |
| happy | 1.06 | 1.04 | 1.00 | `!` | approximate |
| sad | 0.88 | 0.96 | 0.85 | – | approximate |
| angry | 1.05 | 0.98 | 1.15 | `!` | approximate |
| excited | 1.12 | 1.06 | 1.08 | `!` | approximate |
| fearful | 1.08 | 1.05 | 0.90 | – | approximate |
| whispering | 0.92 | 1.00 | 0.45 | – | approximate (quiet speech, **not** a real whisper) |
| shouting | 1.00 | 1.06 | 1.35 | `!` | approximate (louder and higher, **not** a shouted voice quality) |
| calm | 0.93 | 0.99 | 0.92 | – | approximate |
| suspenseful | 0.86 | 0.96 | 0.75 | `...` | approximate (slower, lower, quieter, trailing off; no tense or breathy voice quality) |
| sarcastic | 0.94 | 0.98 | 1.00 | – | **unsupported**: no engine here can convey sarcasm |

Each parameter is applied as follows:

- **Rate** is engine-native. Kokoro uses its `speed` input; SAPI uses `<rate>`, which only has integer steps of about 11%, so small changes round to one step.
- **Pitch** is native in SAPI (`<pitch absmiddle>`). Kokoro has no pitch control, so the app resamples the audio. It synthesises at `speed/p`, then resamples by `1/p`, which keeps the duration. Resampling also shifts formants, so pitch is limited to 0.8–1.25×.
- **Punctuation** is the one *expressive* lever Kokoro really responds to. Its prosody predictor gives a wider, more emphatic intonation for `!`.
- **Gain** is applied after loudness normalisation (−24 dBFS active-speech RMS), and a soft limiter keeps positive gains from being cancelled by peak scaling.

## Measured effect

These numbers were produced by `python scripts/measure_expressiveness.py` on the sentence *"I can't believe you came back here tonight."* The script writes the WAVs to `emotion_samples/` so you can listen for yourself.

### Kokoro-82M, voice `af_heart`

| Emotion | Duration (s) | Δ dur | RMS (dBFS) | Δ loud | Median F0 (Hz) | Δ F0 | F0 range (Hz) |
|---|---|---|---|---|---|---|---|
| neutral | 2.58 | +0% | -27.2 | +0.0 dB | 192 | +0% | 89 |
| happy | 2.45 | -5% | -27.5 | -0.2 dB | 201 | +5% | 81 |
| sad | 2.92 | +13% | -28.8 | -1.5 dB | 180 | -6% | 71 |
| angry | 2.53 | -2% | -26.2 | +1.1 dB | 190 | -1% | 86 |
| excited | 2.33 | -9% | -26.8 | +0.5 dB | 207 | +8% | **125** |
| fearful | 2.45 | -5% | -28.3 | -1.0 dB | 202 | +5% | 78 |
| whispering | 2.77 | +8% | -34.2 | **-6.9 dB** | 189 | -2% | 73 |
| shouting | 2.57 | -0% | -24.6 | +2.6 dB | 199 | +4% | 77 |
| calm | 2.78 | +8% | -28.2 | -1.0 dB | 186 | -3% | 85 |
| sarcastic | 2.78 | +8% | -27.4 | -0.1 dB | 185 | -4% | 73 |
| suspenseful | 3.05 | +18% | -29.8 | -2.6 dB | 182 | -5% | 74 |

### Windows SAPI, voice Microsoft David

| Emotion | Duration (s) | Δ dur | RMS (dBFS) | Δ loud | Median F0 (Hz) | Δ F0 | F0 range (Hz) |
|---|---|---|---|---|---|---|---|
| neutral | 3.04 | +0% | -27.0 | +0.0 dB | 95 | +0% | 46 |
| happy | 2.64 | -13% | -27.0 | +0.0 dB | 98 | +4% | 46 |
| sad | 3.32 | +9% | -28.6 | -1.6 dB | 93 | -2% | 44 |
| angry | 3.03 | -0% | -25.9 | +1.1 dB | 96 | +2% | 45 |
| excited | 2.64 | -13% | -26.3 | +0.7 dB | 98 | +4% | 46 |
| fearful | 2.65 | -13% | -27.9 | -0.9 dB | 97 | +3% | 49 |
| whispering | 3.32 | +9% | -34.0 | -7.0 dB | 95 | +1% | 46 |
| shouting | 3.03 | -0% | -24.5 | +2.5 dB | 99 | +4% | 48 |
| calm | 3.32 | +9% | -27.8 | -0.8 dB | 95 | +1% | 46 |
| sarcastic | 3.32 | +9% | -27.1 | -0.1 dB | 95 | +1% | 46 |
| suspenseful | 3.32 | +9% | -29.7 | -2.7 dB | 93 | -2% | 44 |

### What the numbers show

- **Rate, loudness and median pitch move as intended** on both engines. Loudness normalisation keeps the two engines within 0.2 dB of each other, so switching engines does not cause a jump in volume.
- **Intonation:** only Kokoro changes its pitch *contour*. Exclamation marks widened the F0 range from 89 to 125 Hz for *excited*. SAPI's contour stays essentially flat (44–49 Hz) whatever the emotion.
- **Whispering** comes out about 7 dB quieter and slightly slower. It is still voiced speech, not breathy, unvoiced whispering.
- **Shouting** is about 2.5 dB louder and slightly higher. It does not have the strained voice quality of real shouting.
- **Suspense** is the slowest and one of the quietest deliveries, and sentences trail off (`...`) instead of ending firmly. It does not add tension to the voice itself.
- **Sarcasm** cannot be distinguished from a slightly slower neutral delivery.
- **SAPI's rate steps are coarse.** Happy, excited and fearful all collapse to the same −13% duration.

## If you need more expressive speech

The engine interface (`speech_engine/base.py`) is built so that an emotion-capable local engine could be added later, for example a local model with style prompts. It would declare `EngineCapabilities.emotion_styles=True` and read the emotion from `SynthesisParams.extra`. No such engine is bundled, because the ones currently available are much larger than Kokoro, contrary to this project's requirement to stay lightweight.
