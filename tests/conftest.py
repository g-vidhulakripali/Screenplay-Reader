import os
import sys
import tempfile
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("SCREENPLAY_READER_DATA", tempfile.mkdtemp(prefix="sr_test_data_"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_LOGGING_RULES", "qt.multimedia.ffmpeg*=false;qt.qpa.fonts=false")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

from tests.synthetic_screenplay import build_pdf  # noqa: E402


@pytest.fixture(scope="session")
def sample_pdf(tmp_path_factory) -> str:
    return build_pdf(str(tmp_path_factory.mktemp("pdf") / "sample.pdf"))


@pytest.fixture(scope="session")
def flush_left_pdf(tmp_path_factory) -> str:
    return build_pdf(str(tmp_path_factory.mktemp("pdf") / "flush.pdf"), flush_left=True)


@pytest.fixture(scope="session")
def script(sample_pdf):
    from screenplay_reader.screenplay_parser import ScreenplayParser
    return ScreenplayParser().parse_pdf(sample_pdf)


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def db(tmp_path):
    from screenplay_reader.storage import Database
    d = Database(tmp_path / "test.sqlite3")
    yield d
    d.close()


def wait_until(app, cond, timeout=10.0):
    from PySide6.QtCore import QEventLoop
    t = time.time()
    while time.time() - t < timeout:
        app.processEvents(QEventLoop.AllEvents, 20)
        if cond():
            return True
        time.sleep(0.005)
    return cond()
