"""Thin Qt Multimedia wrapper: plays one WAV file at a time.

Contains no screenplay logic – the reading controller decides *what* to play.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer


class AudioPlayer(QObject):
    finished = Signal()
    error = Signal(str)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._player = QMediaPlayer(self)
        self._output = QAudioOutput(self)
        self._player.setAudioOutput(self._output)
        self._pending_pos: int | None = None
        self._player.mediaStatusChanged.connect(self._on_status)
        self._player.errorOccurred.connect(self._on_error)
        self._active = False

    # ---------------------------------------------------------------- control
    def play_file(self, path: str, start_ms: int = 0) -> None:
        self._active = True
        self._pending_pos = start_ms if start_ms > 0 else None
        self._player.stop()
        self._player.setSource(QUrl.fromLocalFile(path))
        if self._pending_pos is not None:
            self._player.setPosition(self._pending_pos)
        self._player.play()

    def pause(self) -> None:
        self._player.pause()

    def resume(self) -> None:
        self._player.play()

    def stop(self) -> None:
        self._active = False
        self._player.stop()

    def seek(self, ms: int) -> None:
        self._player.setPosition(max(0, ms))

    def position(self) -> int:
        return int(self._player.position())

    def duration(self) -> int:
        return int(self._player.duration())

    def is_playing(self) -> bool:
        return self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState

    def set_volume(self, volume: float) -> None:
        self._output.setVolume(max(0.0, min(1.0, volume)))

    def volume(self) -> float:
        return self._output.volume()

    def release(self) -> None:
        self._active = False
        self._player.stop()
        self._player.setSource(QUrl())

    # --------------------------------------------------------------- internals
    def _on_status(self, status) -> None:
        S = QMediaPlayer.MediaStatus
        if status in (S.LoadedMedia, S.BufferedMedia) and self._pending_pos is not None:
            self._player.setPosition(self._pending_pos)
            self._pending_pos = None
        elif status == S.EndOfMedia and self._active:
            self._active = False
            self.finished.emit()
        elif status == S.InvalidMedia:
            self.error.emit("The generated audio file could not be played.")

    def _on_error(self, err, message: str = "") -> None:
        if err != QMediaPlayer.Error.NoError:
            self.error.emit(message or self._player.errorString() or "Audio playback error")
