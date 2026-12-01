"""Application entry point."""
from __future__ import annotations

import logging
import os
import sys
import traceback
from logging.handlers import RotatingFileHandler


def _ensure_std_streams() -> None:
    """Under pythonw.exe (run.bat) sys.stdout/sys.stderr are None. Libraries
    such as Kokoro (loguru) fail on import when they try to log to them, so
    route both streams to a console log file in the data directory."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    from .paths import data_dir
    try:
        stream = open(data_dir() / "console.log", "a", encoding="utf-8", buffering=1)
    except OSError:
        stream = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream


_ensure_std_streams()

# Never let model libraries reach for the network during normal operation.
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
# Keep Qt's FFmpeg backend quiet (it otherwise dumps every WAV header to stderr).
os.environ.setdefault("QT_LOGGING_RULES", "qt.multimedia.ffmpeg*=false")
os.environ.setdefault("QT_FFMPEG_DEBUG", "0")


def _setup_logging() -> str:
    from .paths import data_dir
    log_path = str(data_dir() / "screenplay_reader.log")
    handler = RotatingFileHandler(log_path, maxBytes=2_000_000, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    if sys.stderr:
        root.addHandler(logging.StreamHandler())
    for noisy in ("comtypes", "urllib3", "huggingface_hub", "transformers", "torch"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return log_path


def _first_run_defaults(db, settings, registry) -> None:
    if db.get_setting("initialised"):
        return
    try:
        import psutil
        total_gb = psutil.virtual_memory().total / 2**30
    except Exception:
        total_gb = 8
    if total_gb < 6:
        settings.low_resource_mode = True
        settings.infer_emotions = False
        settings.lookahead = 1
        if registry.get("sapi").availability()[0]:
            settings.engine_id = "sapi"
    db.set_setting("initialised", True)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    log_path = _setup_logging()
    log = logging.getLogger("screenplay_reader")

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication, QMessageBox

    from .. import APP_NAME
    from ..speech_engine.registry import EngineRegistry
    from ..speech_engine.service import GenerationService
    from ..storage import AppSettings, AudioCache, Database
    from ..ui.main_window import MainWindow
    from ..ui.theme import apply_theme
    from .paths import assets_dir, cache_dir, database_path

    if sys.platform == "win32":
        # Own taskbar identity, so Windows shows our icon instead of Python's.
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ScreenplayReader.App")
        except Exception:
            pass
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    icon = assets_dir() / "icon.png"
    if icon.is_file():
        app.setWindowIcon(QIcon(str(icon)))
    apply_theme(app)

    def excepthook(etype, value, tb):
        text = "".join(traceback.format_exception(etype, value, tb))
        log.error("Unhandled exception:\n%s", text)
        try:
            QMessageBox.critical(None, "Unexpected error",
                                 f"{value}\n\nThe error was logged to:\n{log_path}")
        except Exception:
            pass

    sys.excepthook = excepthook

    db = Database(database_path())
    settings = AppSettings.load(db)
    registry = EngineRegistry(device=settings.device)
    _first_run_defaults(db, settings, registry)
    cache = AudioCache(db, cache_dir(), settings.cache_limit_mb)
    service = GenerationService(registry, cache)
    win = MainWindow(db, settings, registry, cache, service)
    win.show()
    pdfs = [a for a in argv[1:] if a.lower().endswith(".pdf")]
    if pdfs:
        win.open_file(os.path.abspath(pdfs[0]))
    code = app.exec()
    service.shutdown()
    settings.save(db)
    db.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
