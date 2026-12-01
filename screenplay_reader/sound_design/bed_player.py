"""Continuous background player for ambience and score beds.

A push-mode ``QAudioSink`` is fed from a timer on the UI thread, mixing any
number of looping layers. Each layer has its own gain that glides towards a
target, which gives smooth crossfades between scenes and fade-outs on
pause, with no extra thread. Like the speech player it reopens the default
device if Windows invalidates the stream.
"""
from __future__ import annotations

import logging

import numpy as np
from PySide6.QtCore import QObject, QTimer
from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices

from .synth import SR

log = logging.getLogger(__name__)

CHUNK_MS = 40
FADE_S = 1.8


def _name(value) -> str:
    return getattr(value, "name", str(value))


class _Layer:
    def __init__(self, key: str, loop: np.ndarray, gain: float):
        self.key = key
        self.loop = loop  # (n, 2) float32 at device rate
        self.pos = 0
        self.gain = 0.0
        self.target = gain

    def take(self, n: int) -> np.ndarray:
        out = np.empty((n, 2), np.float32)
        got = 0
        L = len(self.loop)
        while got < n:
            k = min(n - got, L - self.pos)
            out[got:got + k] = self.loop[self.pos:self.pos + k]
            got += k
            self.pos = (self.pos + k) % L
        return out


class BedPlayer(QObject):
    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._layers: dict[str, _Layer] = {}
        self._sink: QAudioSink | None = None
        self._io = None
        self._rate = 48000
        self._float = False
        self._running = False  # should be audible
        self._master = 1.0
        self._master_target = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(CHUNK_MS // 2)
        self._timer.timeout.connect(self._pump)
        self._raw_loops: dict[str, np.ndarray] = {}

    # ----------------------------------------------------------- public API
    def set_layers(self, wanted: dict[str, tuple[np.ndarray, float]]) -> None:
        """``wanted``: key -> (loop at SR Hz, gain). Missing keys fade out."""
        for key, (loop, gain) in wanted.items():
            if key in self._layers:
                self._layers[key].target = gain
            else:
                self._raw_loops[key] = loop
                self._layers[key] = _Layer(key, self._resample(loop), gain)
        for key, layer in self._layers.items():
            if key not in wanted:
                layer.target = 0.0

    def play(self) -> None:
        self._running = True
        self._master_target = 1.0
        if self._sink is None:
            self._open()
        self._timer.start()

    def fade_out(self) -> None:
        self._running = False
        self._master_target = 0.0

    def stop(self) -> None:
        self._running = False
        self._master = self._master_target = 0.0
        self._timer.stop()
        self._close()

    def active_keys(self) -> list[str]:
        return [k for k, l in self._layers.items() if l.target > 0]

    # ------------------------------------------------------------- internals
    def _resample(self, loop: np.ndarray) -> np.ndarray:
        if self._rate == SR:
            return loop
        n = int(round(len(loop) * self._rate / SR))
        x = np.linspace(0, len(loop), n, endpoint=False)
        idx = np.arange(len(loop) + 1)
        ext = np.vstack([loop, loop[:1]])  # wrap so the loop stays seamless
        return np.stack([np.interp(x, idx, ext[:, c]) for c in range(2)], axis=1).astype(np.float32)

    def _open(self) -> bool:
        device = QMediaDevices.defaultAudioOutput()
        if device.isNull():
            return False
        pref = device.preferredFormat()
        fmt = QAudioFormat()
        fmt.setSampleRate(pref.sampleRate() or 48000)
        fmt.setChannelCount(2)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        if not device.isFormatSupported(fmt):
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Float)
        if fmt.sampleRate() != self._rate:
            self._rate = fmt.sampleRate()
            for key, layer in self._layers.items():
                layer.loop = self._resample(self._raw_loops[key])
                layer.pos = 0
        self._float = fmt.sampleFormat() == QAudioFormat.SampleFormat.Float
        self._sink = QAudioSink(device, fmt, self)
        self._sink.setBufferSize(int(self._rate * 4 * 0.25))  # ~250 ms
        self._io = self._sink.start()
        if self._io is None or _name(self._sink.error()) not in ("NoError", "UnderrunError"):
            log.warning("ambience output could not start: %s", _name(self._sink.error()))
            self._close()
            return False
        return True

    def _close(self) -> None:
        sink = self._sink
        self._sink = None
        self._io = None
        if sink is not None:
            sink.stop()
            sink.deleteLater()

    def _pump(self) -> None:
        if self._sink is None:
            if self._running and not self._open():
                return
            if self._sink is None:
                return
        if _name(self._sink.state()) == "StoppedState" and \
                _name(self._sink.error()) not in ("NoError", "UnderrunError"):
            self._close()  # device went away: reopen on the next tick
            return
        frame_bytes = 8 if self._float else 4
        free = self._sink.bytesFree() // frame_bytes
        n = min(free, int(self._rate * CHUNK_MS / 1000) * 2)
        if n <= 0:
            return
        step = n / self._rate / FADE_S
        mix = np.zeros((n, 2), np.float32)
        for key in list(self._layers):
            layer = self._layers[key]
            g0 = layer.gain
            if layer.gain < layer.target:
                layer.gain = min(layer.target, layer.gain + step)
            elif layer.gain > layer.target:
                layer.gain = max(layer.target, layer.gain - step)
            if g0 == 0 and layer.gain == 0 and layer.target == 0:
                del self._layers[key]
                self._raw_loops.pop(key, None)
                continue
            ramp = np.linspace(g0, layer.gain, n, dtype=np.float32)[:, None]
            mix += layer.take(n) * ramp
        m0 = self._master
        mstep = n / self._rate / 0.6
        self._master = min(self._master_target, m0 + mstep) if m0 < self._master_target \
            else max(self._master_target, m0 - mstep)
        mix *= np.linspace(m0, self._master, n, dtype=np.float32)[:, None]
        np.clip(mix, -1.0, 1.0, out=mix)
        data = mix.astype("<f4").tobytes() if self._float else (mix * 32767).astype("<i2").tobytes()
        self._io.write(data)
        if not self._running and self._master <= 0.0:
            self._timer.stop()
            self._close()  # release the device while paused
