"""How an emotion is turned into concrete synthesis parameters.

IMPORTANT – honesty about expressiveness
----------------------------------------
Neither Kokoro-82M nor Windows SAPI exposes an emotion/style control. What we
*can* change is:

* speaking rate (real, engine-native: Kokoro ``speed`` / SAPI rate),
* pitch (SAPI natively via XML; Kokoro via a resampling pitch shift),
* loudness (output gain),
* sentence-final punctuation, which genuinely changes Kokoro's intonation
  (``!`` gives a more emphatic contour, ``?`` a rising one).

These produce a *hint* of the emotion – e.g. whispering is rendered as quieter,
slower speech, NOT a breathy whisper; sarcasm cannot be conveyed at all beyond
a slightly slower, flatter delivery. ``supported`` documents this per emotion
and the UI surfaces it, so the app never claims more than it does.
See docs/EMOTION.md for measurements.
"""
from __future__ import annotations

from dataclasses import dataclass

from .emotions import Emotion


@dataclass(frozen=True)
class DeliveryStyle:
    speed: float = 1.0  # multiplier on the voice's speed
    pitch: float = 1.0  # multiplier on the voice's pitch
    gain: float = 1.0  # linear output gain
    final_punctuation: str | None = None  # replace a final '.' with this
    support: str = "approximate"  # 'native' | 'approximate' | 'unsupported'
    note: str = ""


DELIVERY: dict[Emotion, DeliveryStyle] = {
    Emotion.NEUTRAL: DeliveryStyle(support="native", note="Default voice delivery."),
    Emotion.HAPPY: DeliveryStyle(speed=1.08, pitch=1.07, gain=1.05, final_punctuation="!",
                                 note="Faster and brighter (higher), with emphatic intonation."),
    Emotion.SAD: DeliveryStyle(speed=0.88, pitch=0.93, gain=0.82,
                               note="Slower, lower and quieter. No crying/tremor is possible."),
    Emotion.ANGRY: DeliveryStyle(speed=1.07, pitch=0.95, gain=1.3, final_punctuation="!",
                                 note="Louder, lower and clipped with emphatic intonation."),
    Emotion.EXCITED: DeliveryStyle(speed=1.15, pitch=1.09, gain=1.12, final_punctuation="!",
                                   note="Faster, higher, emphatic intonation."),
    Emotion.FEARFUL: DeliveryStyle(speed=1.1, pitch=1.08, gain=0.88,
                                   note="Quicker, higher and quieter. No trembling voice quality."),
    Emotion.WHISPERING: DeliveryStyle(speed=0.92, pitch=1.0, gain=0.45,
                                      note="Rendered as quiet, slower speech. Engines cannot produce "
                                           "an actual (unvoiced) whisper."),
    Emotion.SHOUTING: DeliveryStyle(speed=1.0, pitch=1.06, gain=1.35, final_punctuation="!",
                                    note="Louder, raised pitch, emphatic intonation. Not a true "
                                         "shouted voice quality."),
    Emotion.CALM: DeliveryStyle(speed=0.93, pitch=0.99, gain=0.92,
                                note="Slower and softer."),
    Emotion.SUSPENSEFUL: DeliveryStyle(speed=0.86, pitch=0.96, gain=0.75, final_punctuation="...",
                                       note="Slower, lower and quieter, trailing off at the end "
                                            "of the sentence. No breathy or tense voice quality."),
    Emotion.SARCASTIC: DeliveryStyle(speed=0.94, pitch=0.98, gain=1.0, support="unsupported",
                                     note="No engine here can express sarcasm; delivery is only "
                                          "slightly slower and flatter."),
}


def delivery_for(emotion: Emotion | None) -> DeliveryStyle:
    return DELIVERY.get(emotion or Emotion.NEUTRAL, DELIVERY[Emotion.NEUTRAL])


#: How strongly emotions are rendered (Settings > Expressiveness).
EXPRESSIVENESS = {"subtle": 0.6, "normal": 1.0, "dramatic": 1.7}

#: Word emphasis shaping per expressiveness: (extra loudness in dB, pause before word in ms)
EMPHASIS_SHAPE = {"subtle": (2.0, 40), "normal": (3.5, 70), "dramatic": (5.0, 110)}


def scale_style(style: DeliveryStyle, level: str) -> DeliveryStyle:
    """Exaggerate (or soften) a delivery's deviation from neutral."""
    f = EXPRESSIVENESS.get(level, 1.0)
    if f == 1.0:
        return style
    speed = min(1.5, max(0.82, 1 + (style.speed - 1) * f))
    pitch = min(1.25, max(0.8, 1 + (style.pitch - 1) * f))
    gain = min(2.5, max(0.35, style.gain ** f))
    return DeliveryStyle(speed, pitch, gain, style.final_punctuation, style.support, style.note)


def apply_final_punctuation(says: list[str], style: DeliveryStyle) -> list[str]:
    """Return a copy of the per-word spoken strings with the sentence-final
    punctuation adjusted for the delivery style (a final '.' becomes '!' or '...')."""
    if not style.final_punctuation:
        return list(says)
    out = list(says)
    for i in range(len(out) - 1, -1, -1):
        s = out[i]
        if not s:
            continue
        stripped = s.rstrip("\"'”’)")
        tail = s[len(stripped):]
        if stripped.endswith(".") and not stripped.endswith(".."):
            out[i] = stripped[:-1] + style.final_punctuation + tail
        break
    return out
