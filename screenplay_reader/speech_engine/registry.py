"""Registry of available speech engines.

To add an engine: implement :class:`SpeechEngine` and add a factory here.
Engines are instantiated lazily and never loaded until first synthesis.
"""
from __future__ import annotations

from typing import Callable

from .base import SpeechEngine


def _kokoro(device: str) -> SpeechEngine:
    from .kokoro_engine import KokoroEngine
    return KokoroEngine(device=device)


def _sapi(device: str) -> SpeechEngine:
    from .sapi_engine import SapiEngine
    return SapiEngine()


def _edge(device: str) -> SpeechEngine:
    from .edge_engine import EdgeEngine
    return EdgeEngine()


FACTORIES: dict[str, tuple[str, Callable[[str], SpeechEngine]]] = {
    "kokoro": ("Kokoro-82M (neural, offline)", _kokoro),
    "sapi": ("Windows SAPI (built-in, lightweight)", _sapi),
    "edge": ("Microsoft Edge voices (online, free)", _edge),
}


class EngineRegistry:
    def __init__(self, device: str = "auto", extra: dict[str, SpeechEngine] | None = None):
        self.device = device
        self._instances: dict[str, SpeechEngine] = dict(extra or {})

    def ids(self) -> list[str]:
        return list(dict.fromkeys(list(FACTORIES) + list(self._instances)))

    def get(self, engine_id: str) -> SpeechEngine:
        if engine_id not in self._instances:
            if engine_id not in FACTORIES:
                raise KeyError(f"Unknown speech engine '{engine_id}'")
            self._instances[engine_id] = FACTORIES[engine_id][1](self.device)
        return self._instances[engine_id]

    def describe(self) -> list[tuple[str, str, bool, str]]:
        out = []
        for eid in self.ids():
            try:
                eng = self.get(eid)
                ok, why = eng.availability()
                out.append((eid, eng.name, ok, why))
            except Exception as exc:
                out.append((eid, FACTORIES.get(eid, (eid,))[0], False, str(exc)))
        return out

    def first_available(self, preferred: str) -> str | None:
        order = [preferred] + [e for e in self.ids() if e != preferred]
        for eid in order:
            try:
                if self.get(eid).availability()[0]:
                    return eid
            except Exception:
                continue
        return None

    def loaded_engines(self) -> list[SpeechEngine]:
        return [e for e in self._instances.values() if getattr(e, "loaded", False)]
