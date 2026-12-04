"""Kokoro-82M adapter (Apache-2.0, ~330 MB, CPU friendly).

Word timing: Kokoro's duration predictor yields per-phoneme frame counts;
``KPipeline.join_timestamps`` converts these to per-token start/end times.
These are the model's *own* alignment of the audio it produced, so they are
real timings, not estimates.

Pitch: Kokoro has no pitch control. We implement it honestly via resampling:
synthesise at ``speed / p`` then resample by ``1 / p`` -> pitch x p with the
intended duration (timestamps are scaled by the same factor). This also
shifts formants, so keep it within roughly ±15 %.

Emotion: Kokoro has no style/emotion input; see emotion_engine/delivery.py.
"""
from __future__ import annotations

import gc
import logging
import os
import re
import threading
from pathlib import Path

import numpy as np

from ..app.paths import models_dir
from dataclasses import replace

from .pronunciation import PRONUNCIATION_VERSION, sound_spans
from .base import (EngineCapabilities, EngineError, EngineUnavailable, SpeechEngine,
                   SynthesisParams, SynthesisResult, VoiceInfo, assign_ages)

log = logging.getLogger(__name__)

SAMPLE_RATE = 24000
REPO_ID = "hexgrad/Kokoro-82M"

# (id, display name, gender, language, quality note). Ordered roughly by the
# published quality grades so automatic assignment prefers the best voices.
_VOICES = [
    ("af_heart", "Heart", "female", "en-US", "A"), ("af_bella", "Bella", "female", "en-US", "A-"),
    ("am_michael", "Michael", "male", "en-US", "C+"), ("am_fenrir", "Fenrir", "male", "en-US", "C+"),
    ("bf_emma", "Emma", "female", "en-GB", "B-"), ("am_puck", "Puck", "male", "en-US", "C+"),
    ("af_nicole", "Nicole", "female", "en-US", "B-"), ("bm_george", "George", "male", "en-GB", "C"),
    ("af_aoede", "Aoede", "female", "en-US", "C+"), ("bm_fable", "Fable", "male", "en-GB", "C"),
    ("af_kore", "Kore", "female", "en-US", "C+"), ("am_echo", "Echo", "male", "en-US", "D"),
    ("af_sarah", "Sarah", "female", "en-US", "C+"), ("bm_lewis", "Lewis", "male", "en-GB", "D+"),
    ("af_alloy", "Alloy", "female", "en-US", "C"), ("am_eric", "Eric", "male", "en-US", "D"),
    ("af_nova", "Nova", "female", "en-US", "C"), ("am_liam", "Liam", "male", "en-US", "D"),
    ("bf_isabella", "Isabella", "female", "en-GB", "C"), ("bm_daniel", "Daniel", "male", "en-GB", "D"),
    ("af_jessica", "Jessica", "female", "en-US", "D"), ("am_onyx", "Onyx", "male", "en-US", "D"),
    ("af_river", "River", "female", "en-US", "D"), ("am_adam", "Adam", "male", "en-US", "F+"),
    ("af_sky", "Sky", "female", "en-US", "C-"), ("am_santa", "Santa", "male", "en-US", "D-"),
    ("bf_alice", "Alice", "female", "en-GB", "D"), ("bf_lily", "Lily", "female", "en-GB", "D"),
]
# Gender-neutral presentations: averaged style vectors of two voices.
_BLENDS = [
    ("nx_river_echo", "River + Echo blend", ("af_river", "am_echo"), "en-US"),
    ("nx_sky_puck", "Sky + Puck blend", ("af_sky", "am_puck"), "en-US"),
    ("nx_nova_liam", "Nova + Liam blend", ("af_nova", "am_liam"), "en-US"),
    ("nx_emma_george", "Emma + George blend", ("bf_emma", "bm_george"), "en-GB"),
]


_WORD_CORE = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’-]*")


def mark_stress(text: str, ranges: list[tuple[int, int]]) -> str:
    """Add misaki markup: exact phonemes for spelled-out sounds ("Shhh" ->
    ``[Shhh](/ʃːː/)``) and stress ``[word](+2)`` for emphasised words.

    Only the word core is wrapped (punctuation stays outside) so the G2P
    tokens - and therefore Kokoro's word timestamps - keep the original text.
    A sound's phonemes win over emphasis on the same word."""
    marks: list[tuple[int, int, str]] = []
    for a, b, ph in sound_spans(text):
        marks.append((a, b, f"(/{ph}/)"))
    for a, b in sorted(ranges):
        m = _WORD_CORE.search(text, a, b)
        if m and not any(x < m.end() and m.start() < y for x, y, _ in marks):
            marks.append((m.start(), m.end(), "(+2)"))
    out, pos = [], 0
    for a, b, tag in sorted(marks):
        if a < pos:
            continue
        out.append(text[pos:a])
        out.append(f"[{text[a:b]}]{tag}")
        pos = b
    out.append(text[pos:])
    return "".join(out)


# Median pitch (Hz) of each voice, measured by synthesising the same sentence
# (see README "Voice ages"). Used to order voices younger -> older-sounding.
_PITCH_HZ = {
    "bf_alice": 218, "af_jessica": 216, "af_bella": 205, "af_heart": 203, "bf_isabella": 203,
    "bf_lily": 197, "af_sarah": 193, "af_aoede": 186, "bf_emma": 182, "af_river": 180,
    "af_nova": 164, "af_sky": 161, "af_nicole": 157, "af_kore": 155, "af_alloy": 146,
    "am_santa": 173, "am_eric": 161, "bm_george": 146, "am_fenrir": 143, "am_liam": 130,
    "bm_daniel": 127, "am_adam": 125, "bm_fable": 122, "am_michael": 120, "am_puck": 116,
    "am_echo": 114, "bm_lewis": 114, "am_onyx": 91,
    "nx_emma_george": 162, "nx_river_echo": 150, "nx_nova_liam": 145, "nx_sky_puck": 140,
}
# Pitch misleads for these: Santa is a high, jolly but elderly voice.
_AGE_OVERRIDES = {"am_santa": "older"}
# How animated each voice's intonation is: standard deviation of pitch in
# semitones over the same two narration sentences (measured). Higher = livelier.
_INTONATION_ST = {
    "am_onyx": 8.5, "am_fenrir": 6.0, "am_puck": 5.5, "bm_lewis": 5.2, "am_santa": 4.9,
    "af_nicole": 4.8, "am_michael": 4.7, "bm_fable": 4.7, "af_kore": 4.6, "am_adam": 4.4,
    "am_liam": 4.4, "af_jessica": 3.8, "bf_lily": 3.7, "af_sarah": 3.7, "af_sky": 3.6,
    "bf_alice": 3.6, "am_eric": 3.5, "af_aoede": 3.5, "af_river": 3.3, "af_heart": 3.3,
    "bm_daniel": 3.3, "am_echo": 3.1, "bm_george": 2.9, "af_nova": 2.7, "bf_emma": 2.7,
    "af_bella": 2.6, "bf_isabella": 2.5, "af_alloy": 2.5,
}
# Narrators: lively *and* clean voices first (Onyx/Lewis measure as animated
# but partly through creaky or breathy delivery, so they are not preferred).
PREFERRED_NARRATORS = ("am_fenrir", "am_michael", "af_kore", "am_puck", "bm_fable")


def kokoro_dir() -> Path:
    return models_dir() / "kokoro"


class KokoroEngine(SpeechEngine):
    id = "kokoro"
    name = "Kokoro-82M (neural, offline)"
    version = f"kokoro-v1_0-p{PRONUNCIATION_VERSION}"  # pronunciation changes refresh the cache
    preferred_narrators = PREFERRED_NARRATORS
    license = "Apache-2.0 (model weights and voices)"
    capabilities = EngineCapabilities(
        word_timing=True, native_pitch=False, pitch=True, speed=True, emotion_styles=False,
        notes="Natural neural voices. Word timing from the model's duration predictor. "
              "No native emotion or pitch control (pitch via resampling).")

    def __init__(self, device: str = "auto", threads: int | None = None):
        self._device_pref = device
        self._threads = threads
        self._model = None
        self._pipelines: dict[str, object] = {}
        self._voice_cache: dict[str, object] = {}
        self._lock = threading.RLock()
        self._device = "cpu"

    # ---------------------------------------------------------------- status
    def availability(self) -> tuple[bool, str]:
        kd = kokoro_dir()
        if not (kd / "kokoro-v1_0.pth").is_file() or not (kd / "config.json").is_file():
            return False, ("Kokoro model files are missing. Run 'python scripts/setup_models.py' "
                           "once (needs internet) to download them.")
        try:
            import importlib.util
            for mod in ("kokoro", "torch", "misaki"):
                if importlib.util.find_spec(mod) is None:
                    return False, f"Python package '{mod}' is not installed (pip install -r requirements.txt)."
        except Exception as exc:  # pragma: no cover
            return False, str(exc)
        if not self.list_voices():
            return False, "No Kokoro voice files found in models/kokoro/voices."
        return True, ""

    def list_voices(self) -> list[VoiceInfo]:
        vdir = kokoro_dir() / "voices"
        out = []
        for vid, name, gender, lang, grade in _VOICES:
            if (vdir / f"{vid}.pt").is_file():
                out.append(VoiceInfo(vid, name, gender, lang, self.id, f"quality grade {grade}"))
        for vid, name, (a, b), lang in _BLENDS:
            if (vdir / f"{a}.pt").is_file() and (vdir / f"{b}.pt").is_file():
                out.append(VoiceInfo(vid, name, "neutral", lang, self.id,
                                     "averaged voice embedding; androgynous presentation"))
        def tone(vid):
            blend = next((b for b in _BLENDS if b[0] == vid), None)
            if blend:
                return sum(_INTONATION_ST.get(x, 0.0) for x in blend[2]) / 2
            return _INTONATION_ST.get(vid, 0.0)
        out = [replace(v, pitch_hz=_PITCH_HZ.get(v.id, 0.0), intonation_st=tone(v.id)) for v in out]
        aged = {v.id: v for v in assign_ages(out, _AGE_OVERRIDES)}
        return [aged[v.id] for v in out]  # keep quality order for auto-assignment

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def device_description(self) -> str:
        return self._device.upper()

    # ------------------------------------------------------------ lifecycle
    def load(self) -> None:
        with self._lock:
            if self._model is not None:
                return
            ok, why = self.availability()
            if not ok:
                raise EngineUnavailable(why)
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
            # Kokoro's loguru setup logs to sys.stderr at import time; without a
            # console (pythonw.exe) that is None and the import fails.
            import sys
            if sys.stderr is None:
                sys.stderr = open(os.devnull, "w", encoding="utf-8")
            if sys.stdout is None:
                sys.stdout = sys.stderr
            try:
                import torch
                from kokoro import KModel
            except Exception as exc:
                raise EngineUnavailable(f"Could not import Kokoro/PyTorch: {exc}") from exc
            threads = self._threads or max(1, min(4, (os.cpu_count() or 2) - 1))
            torch.set_num_threads(threads)
            device = "cpu"
            if self._device_pref in ("auto", "cuda") and torch.cuda.is_available():
                device = "cuda"
            kd = kokoro_dir()
            try:
                model = KModel(repo_id=REPO_ID, config=str(kd / "config.json"),
                               model=str(kd / "kokoro-v1_0.pth")).to(device).eval()
            except Exception as exc:
                raise EngineError(f"Failed to load the Kokoro model: {exc}") from exc
            self._model = model
            self._device = device
            log.info("Kokoro loaded on %s with %d threads", device, threads)

    def unload(self) -> None:
        with self._lock:
            self._model = None
            self._pipelines.clear()
            self._voice_cache.clear()
            gc.collect()
            try:
                import torch
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:
                pass

    def _pipeline(self, lang_code: str):
        if lang_code not in self._pipelines:
            from kokoro import KPipeline
            try:
                self._pipelines[lang_code] = KPipeline(lang_code=lang_code, repo_id=REPO_ID,
                                                       model=self._model)
            except Exception as exc:
                raise EngineError(
                    f"Kokoro's English text processor failed to start ({exc}). "
                    "Run 'python scripts/setup_models.py' to install the spaCy model.") from exc
        return self._pipelines[lang_code]

    def _voice_pack(self, voice_id: str, pipeline):
        if voice_id in self._voice_cache:
            return self._voice_cache[voice_id]
        vdir = kokoro_dir() / "voices"
        blend = next((b for b in _BLENDS if b[0] == voice_id), None)
        parts = blend[2] if blend else (voice_id,)
        packs = []
        for p in parts:
            f = vdir / f"{p}.pt"
            if not f.is_file():
                raise EngineError(f"Kokoro voice '{p}' is not installed.")
            packs.append(pipeline.load_single_voice(str(f)))
        import torch
        pack = packs[0] if len(packs) == 1 else torch.mean(torch.stack(packs), dim=0)
        self._voice_cache[voice_id] = pack
        return pack

    # ------------------------------------------------------------ synthesis
    def synthesize(self, text: str, params: SynthesisParams) -> SynthesisResult:
        if not text.strip():
            return SynthesisResult(np.zeros(0, dtype=np.float32), SAMPLE_RATE, None, [])
        self.load()
        info = self.voice_info(params.voice_id)
        if info is None:
            raise EngineError(f"Unknown Kokoro voice '{params.voice_id}'.")
        lang = "b" if info.language == "en-GB" else "a"
        pitch = float(min(1.3, max(0.75, params.pitch)))
        speed = float(min(2.0, max(0.5, params.speed))) / pitch
        with self._lock:
            pipeline = self._pipeline(lang)
            pack = self._voice_pack(params.voice_id, pipeline)
            chunks: list[np.ndarray] = []
            tokens: list[tuple[str, float, float]] = []
            offset = 0.0
            try:
                marked = mark_stress(text, params.extra.get("emphasis") or [])
                for result in pipeline(marked, voice=pack, speed=speed, split_pattern=None):
                    audio = result.audio
                    if audio is None:
                        continue
                    arr = audio.detach().cpu().numpy().astype(np.float32).reshape(-1)
                    for t in (result.tokens or []):
                        if t.start_ts is not None and t.end_ts is not None:
                            tokens.append((t.text, offset + float(t.start_ts), offset + float(t.end_ts)))
                    chunks.append(arr)
                    offset += len(arr) / SAMPLE_RATE
            except Exception as exc:
                raise EngineError(f"Kokoro failed to synthesise this sentence: {exc}") from exc
        samples = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
        if abs(pitch - 1.0) > 1e-3 and len(samples):
            new_len = max(1, int(round(len(samples) / pitch)))
            x_new = np.linspace(0, len(samples) - 1, new_len)
            samples = np.interp(x_new, np.arange(len(samples)), samples).astype(np.float32)
            tokens = [(t, a / pitch, b / pitch) for (t, a, b) in tokens]
        return SynthesisResult(samples, SAMPLE_RATE, None, tokens)
