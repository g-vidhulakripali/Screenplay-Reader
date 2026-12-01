"""Windows SAPI 5 adapter (built into Windows, zero download, very light).

Word timing: SAPI raises a *Word* event for every word with the exact byte
offset in the generated audio stream (``StreamPosition``) and the character
position in the input. Synthesis is rendered to an in-memory stream, so the
timings are exact for the audio we play.

Pitch and rate are native (SAPI XML ``<pitch>`` / ``<rate>``). Voices are
whatever is installed in Windows (typically Microsoft David and Zira;
additional ones via Settings > Time & Language > Speech).
"""
from __future__ import annotations

import ctypes
import logging
import math
import sys
import threading
import time

import numpy as np

from .base import (EngineCapabilities, EngineError, EngineUnavailable, SpeechEngine,
                   SynthesisParams, SynthesisResult, VoiceInfo, assign_ages)

_KNOWN_PITCH = {"Zira": 178.0, "David": 100.0}  # measured median pitch (Hz)

log = logging.getLogger(__name__)

SAMPLE_RATE = 22050
_BYTES_PER_SEC = SAMPLE_RATE * 2
_SAFT22kHz16BitMono = 22
_SVSFlagsAsync, _SVSFIsXML = 1, 8
_SVEAllEvents = 33790


class SapiEngine(SpeechEngine):
    id = "sapi"
    name = "Windows SAPI (built-in, lightweight)"
    version = "sapi5"
    license = "Part of Microsoft Windows"
    capabilities = EngineCapabilities(
        word_timing=True, native_pitch=True, pitch=True, speed=True, emotion_styles=False,
        notes="Robotic but very light and always available on Windows. Exact word timing "
              "from SAPI word-boundary events. Native pitch and rate.")

    def __init__(self):
        self._voices: list[VoiceInfo] | None = None
        self._tokens: dict[str, object] = {}
        self._thread_id: int | None = None
        self._voice = None
        self._lock = threading.RLock()

    def availability(self) -> tuple[bool, str]:
        if sys.platform != "win32":
            return False, "Windows SAPI is only available on Windows."
        try:
            import comtypes.client  # noqa: F401
        except Exception:
            return False, "The 'comtypes' package is not installed."
        try:
            if not self.list_voices():
                return False, "No Windows speech voices are installed."
        except Exception as exc:
            return False, f"Windows speech is unavailable: {exc}"
        return True, ""

    # ---------------------------------------------------------------- helpers
    def _ensure_com(self):
        import comtypes
        import comtypes.client
        tid = threading.get_ident()
        if self._thread_id != tid or self._voice is None:
            try:
                comtypes.CoInitializeEx(comtypes.COINIT_APARTMENTTHREADED)
            except OSError:
                pass  # already initialised in this thread
            self._voice = comtypes.client.CreateObject("SAPI.SpVoice")
            self._tokens = {}
            for tok in self._voice.GetVoices():
                self._tokens[tok.Id] = tok
            self._thread_id = tid
        return self._voice

    def list_voices(self) -> list[VoiceInfo]:
        if self._voices is not None:
            return self._voices
        if sys.platform != "win32":
            return []
        with self._lock:
            voice = self._ensure_com()
            out = []
            for tok in voice.GetVoices():
                desc = tok.GetDescription()
                try:
                    gender = (tok.GetAttribute("Gender") or "").lower()
                except Exception:
                    gender = ""
                gender = gender if gender in ("male", "female") else "neutral"
                name = desc.split(" - ")[0].replace("Microsoft ", "").replace(" Desktop", "")
                lang = "en-GB" if "United Kingdom" in desc else ("en-US" if "English" in desc else "other")
                out.append(VoiceInfo(tok.Id, name, gender, lang, self.id, desc,
                                     pitch_hz=_KNOWN_PITCH.get(name, 0.0)))
            aged = {v.id: v for v in assign_ages(out)}
            out = [aged[v.id] for v in out]
            self._voices = out
            return out

    def unload(self) -> None:
        with self._lock:
            self._voice = None
            self._tokens = {}
            self._thread_id = None

    @staticmethod
    def _pump():
        user32 = ctypes.windll.user32
        msg = ctypes.wintypes.MSG()
        while user32.PeekMessageW(ctypes.byref(msg), 0, 0, 0, 1):
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    # -------------------------------------------------------------- synthesis
    def synthesize(self, text: str, params: SynthesisParams) -> SynthesisResult:
        if not text.strip():
            return SynthesisResult(np.zeros(0, dtype=np.float32), SAMPLE_RATE, [], None)
        ok, why = self.availability()
        if not ok:
            raise EngineUnavailable(why)
        import ctypes.wintypes  # noqa: F401
        import comtypes.client
        with self._lock:
            voice = self._ensure_com()
            token = self._tokens.get(params.voice_id)
            if token is None:
                raise EngineError(f"Windows voice '{params.voice_id}' is not installed.")
            voice.Voice = token
            stream = comtypes.client.CreateObject("SAPI.SpMemoryStream")
            fmt = comtypes.client.CreateObject("SAPI.SpAudioFormat")
            fmt.Type = _SAFT22kHz16BitMono
            stream.Format = fmt
            voice.AudioOutputStream = stream

            events: list[tuple[float, int, int]] = []
            done = {"end": None}

            class Sink:
                def _ISpeechVoiceEvents_Word(self, this, stream_no, stream_pos, char_pos, length):
                    events.append((float(stream_pos), int(char_pos), int(length)))

                def _ISpeechVoiceEvents_EndStream(self, this, stream_no, stream_pos):
                    done["end"] = float(stream_pos)

            conn = comtypes.client.GetEvents(voice, Sink())
            voice.EventInterests = _SVEAllEvents
            rate = int(round(10 * math.log(max(0.34, min(3.0, params.speed))) / math.log(3)))
            pitch = int(round(12 * math.log2(max(0.5, min(2.0, params.pitch)))))
            rate, pitch = max(-10, min(10, rate)), max(-10, min(10, pitch))
            safe = text.replace("<", " ").replace(">", " ").replace("&", "+")
            prefix = f'<pitch absmiddle="{pitch}"><rate absspeed="{rate}">'
            body, body_map = _with_emph(safe, params.extra.get("emphasis") or [])
            try:
                voice.Speak(prefix + body + "</rate></pitch>", _SVSFlagsAsync | _SVSFIsXML)
                deadline = time.time() + 30 + len(text) * 0.2
                while time.time() < deadline:
                    self._pump()
                    if voice.WaitUntilDone(5) and done["end"] is not None:
                        break
                self._pump()
                data = bytes(stream.GetData())
            except Exception as exc:
                raise EngineError(f"Windows speech failed: {exc}") from exc
            finally:
                del conn
                voice.AudioOutputStream = None
        pcm = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
        duration = len(pcm) / SAMPLE_RATE
        char_timings = []
        for k, (pos, cpos, length) in enumerate(events):
            start = pos / _BYTES_PER_SEC
            end = events[k + 1][0] / _BYTES_PER_SEC if k + 1 < len(events) else duration
            k = cpos - len(prefix)
            if k < 0 or k >= len(body_map):
                continue
            # map the position in the XML body back to the plain request text
            c0 = next((body_map[j] for j in range(k, len(body_map)) if body_map[j] >= 0), -1)
            if c0 < 0:
                continue
            char_timings.append((c0, c0 + length, start, max(start, end)))
        return SynthesisResult(pcm, SAMPLE_RATE, char_timings, None)


def _with_emph(text: str, ranges: list[tuple[int, int]]) -> tuple[str, list[int]]:
    """Insert SAPI ``<emph>`` tags; return the XML body and, for each body
    character, its index in ``text`` (-1 for tag characters)."""
    out: list[str] = []
    mapping: list[int] = []
    pos = 0
    for a, b in sorted(ranges):
        if a < pos:
            continue
        out.append(text[pos:a])
        mapping.extend(range(pos, a))
        out.append("<emph>")
        mapping.extend([-1] * 6)
        out.append(text[a:b])
        mapping.extend(range(a, b))
        out.append("</emph>")
        mapping.extend([-1] * 7)
        pos = b
    out.append(text[pos:])
    mapping.extend(range(pos, len(text)))
    return "".join(out), mapping


def _ensure_wintypes():  # pragma: no cover - import side effect helper
    import ctypes.wintypes  # noqa: F401


if sys.platform == "win32":
    _ensure_wintypes()
