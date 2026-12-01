"""Filesystem locations used by the application.

All locations can be overridden with environment variables so that tests and
portable installs can redirect them:

* ``SCREENPLAY_READER_DATA``   – settings database and audio cache
* ``SCREENPLAY_READER_MODELS`` – downloaded speech models
"""
from __future__ import annotations

import os
from pathlib import Path


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    env = os.environ.get("SCREENPLAY_READER_DATA")
    if env:
        path = Path(env)
    else:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
        path = Path(base) / "ScreenplayReader"
    path.mkdir(parents=True, exist_ok=True)
    return path


def models_dir() -> Path:
    env = os.environ.get("SCREENPLAY_READER_MODELS")
    path = Path(env) if env else project_root() / "models"
    path.mkdir(parents=True, exist_ok=True)
    return path


def cache_dir() -> Path:
    path = data_dir() / "audio_cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


def database_path() -> Path:
    return data_dir() / "screenplay_reader.sqlite3"


def assets_dir() -> Path:
    return project_root() / "assets"
