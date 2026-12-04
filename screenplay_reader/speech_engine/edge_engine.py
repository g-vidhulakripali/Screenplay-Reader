"""Microsoft Edge online voices (via the free ``edge-tts`` package).

* Free, no account or API key; natural neural voices incl. child voices.
* ONLINE: the sentence text is sent to Microsoft's read-aloud service. This
  is the only engine that does not keep the screenplay on this computer, so
  the app asks for consent before switching to it. Kokoro stays the offline
  default.
* Unofficial: it uses the service behind Edge's "Read aloud" feature, not a
  documented commercial API, so availability is not guaranteed.
* Word timing: real per-word boundaries reported by the service.
* Emotion: Microsoft blocks custom SSML (incl. ``express-as`` styles) on this
  service, so emotions are rendered like the other engines - rate, pitch,
  loudness, punctuation and emphasis shaping.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import threading
import time
from dataclasses import replace

import numpy as np

from .base import (EngineCapabilities, EngineError, EngineUnavailable, SpeechEngine,
                   SynthesisParams, SynthesisResult, VoiceInfo, assign_ages)

log = logging.getLogger(__name__)

CHILD_VOICES = {"en-US-AnaNeural", "en-GB-MaisieNeural"}
_LIVELY = {"Lively", "Passion", "Passionate", "Energetic", "Cheerful", "Excited", "Bright",
           "Expressive", "Animated", "Enthusiastic"}
_CALM = {"Calm", "Soft", "Gentle", "Reliable", "Rational", "Considerate", "Comfort", "Pleasant",
         "Warm", "Sincere"}
_LOCALE_ORDER = ("en-US", "en-GB", "en-AU", "en-CA", "en-IE", "en-NZ", "en-IN", "en-ZA")


def _cache_path():
    from ..app.paths import data_dir
    return data_dir() / "edge_voices.json"


class EdgeEngine(SpeechEngine):
    id = "edge"
    name = "Microsoft Edge voices (online, free)"
    version = "edge-tts-7"
    license = "Free online service (unofficial use of Edge Read Aloud)"
    capabilities = EngineCapabilities(
        word_timing=True, native_pitch=True, pitch=True, speed=True, emotion_styles=False,
        notes="ONLINE - sends sentence text to Microsoft. Free, no account. Natural neural voices "
              "including child voices; exact word timing. Emotion styles are blocked on this "
              "service, so emotions use pace, pitch, loudness and emphasis.")
    preferred_narrators = ("en-US-GuyNeural", "en-US-AndrewNeural", "en-US-RogerNeural",
                           "en-US-AvaNeural")

    def __init__(self):
        self._voices: list[VoiceInfo] | None = None
        self._lock = threading.RLock()

    # ---------------------------------------------------------------- voices
    def availability(self) -> tuple[bool, str]:
        try:
            import edge_tts  # noqa: F401
        except Exception:
            return False, "The 'edge-tts' package is not installed (pip install edge-tts)."
        # No network here: this is called at start-up. The voice list is
        # fetched when the engine is actually selected (see list_voices).
        return True, ""

    def _fetch(self) -> list[dict]:
        import edge_tts
        return asyncio.run(edge_tts.list_voices())

    def list_voices(self) -> list[VoiceInfo]:
        with self._lock:
            if self._voices is not None:
                return self._voices
            raw = None
            path = _cache_path()
            try:
                if path.is_file() and time.time() - path.stat().st_mtime < 30 * 86400:
                    raw = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                raw = None
            if raw is None:
                try:
                    raw = self._fetch()
                    path.write_text(json.dumps(raw), encoding="utf-8")
                except Exception as exc:
                    log.info("edge voice list unavailable: %s", exc)
                    try:
                        raw = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
                    except Exception:
                        raw = []
            voices = []
            for v in raw:
                loc = v.get("Locale", "")
                if not loc.startswith("en-"):
                    continue
                short = v["ShortName"]
                gender = {"Female": "female", "Male": "male"}.get(v.get("Gender"), "neutral")
                pers = list((v.get("VoiceTag") or {}).get("VoicePersonalities") or [])
                lively = 5.0 if set(pers) & _LIVELY else (3.0 if set(pers) & _CALM else 4.0)
                name = short.split("-", 2)[-1].replace("Neural", "").replace("Multilingual", " (multi)")
                voices.append(VoiceInfo(short, name, gender, loc, self.id, ", ".join(pers),
                                        intonation_st=lively))
            voices.sort(key=lambda v: (_LOCALE_ORDER.index(v.language) if v.language in _LOCALE_ORDER
                                       else 99, "(multi)" in v.name, v.name))
            # Ages: the two child voices are known; adult voices carry no age data.
            aged = {v.id: v for v in assign_ages(voices, {c: "child" for c in CHILD_VOICES})}
            for v in voices:
                if v.id not in CHILD_VOICES:
                    aged[v.id] = replace(aged[v.id], age="adult")
            self._voices = [aged[v.id] for v in voices]
            return self._voices

    # ------------------------------------------------------------- synthesis
    def synthesize(self, text: str, params: SynthesisParams) -> SynthesisResult:
        if not text.strip():
            return SynthesisResult(np.zeros(0, np.float32), 24000, None, [])
        try:
            import edge_tts
            import soundfile as sf
        except Exception as exc:
            raise EngineUnavailable(f"Online voices need 'edge-tts' and 'soundfile': {exc}") from exc
        rate = int(round((max(0.5, min(2.0, params.speed)) - 1) * 100))
        pitch = int(round((max(0.75, min(1.3, params.pitch)) - 1) * 120))

        async def run():
            c = edge_tts.Communicate(text, params.voice_id, rate=f"{rate:+d}%", pitch=f"{pitch:+d}Hz",
                                     boundary="WordBoundary", connect_timeout=10, receive_timeout=40)
            audio = bytearray()
            words = []
            async for ch in c.stream():
                if ch["type"] == "audio":
                    audio.extend(ch["data"])
                elif ch["type"] == "WordBoundary":
                    start = ch["offset"] / 1e7
                    words.append((ch["text"], start, start + ch["duration"] / 1e7))
            return bytes(audio), words

        try:
            audio, words = asyncio.run(run())
        except Exception as exc:
            raise EngineError("Could not reach Microsoft's online voice service "
                              f"({exc.__class__.__name__}). Check your internet connection, or "
                              "switch to Kokoro in Settings to read offline.") from exc
        if not audio:
            raise EngineError("The online voice service returned no audio for this sentence.")
        try:
            x, sr = sf.read(io.BytesIO(audio), dtype="float32")
        except Exception as exc:
            raise EngineError(f"Could not decode the online voice audio: {exc}") from exc
        if x.ndim > 1:
            x = x.mean(axis=1)
        return SynthesisResult(x.astype(np.float32), int(sr), None, words)
