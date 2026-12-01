"""SQLite persistence: application settings, per-document state and the audio
cache index. Screenplay text itself is never stored – only the user's
corrections, voice choices and reading position, keyed by file fingerprint.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS documents (
    fingerprint TEXT PRIMARY KEY,
    path TEXT NOT NULL,
    title TEXT,
    last_segment INTEGER DEFAULT 0,
    last_opened REAL,
    overrides TEXT,
    characters TEXT
);
CREATE TABLE IF NOT EXISTS audio_cache (
    key TEXT PRIMARY KEY,
    file TEXT NOT NULL,
    engine TEXT NOT NULL,
    voice TEXT NOT NULL,
    duration_ms INTEGER NOT NULL,
    size_bytes INTEGER NOT NULL,
    timings TEXT NOT NULL,
    created REAL NOT NULL,
    last_used REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cache_used ON audio_cache(last_used);
"""


class Database:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, timeout=10)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------- settings
    def get_setting(self, key: str, default=None):
        with self._lock:
            row = self._conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row[0])
        except ValueError:
            return default

    def set_setting(self, key: str, value) -> None:
        with self._lock:
            self._conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)",
                               (key, json.dumps(value)))
            self._conn.commit()

    # ------------------------------------------------------------ documents
    def get_document(self, fingerprint: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT path, title, last_segment, last_opened, overrides, characters "
                "FROM documents WHERE fingerprint=?", (fingerprint,)).fetchone()
        if row is None:
            return None
        return {"path": row[0], "title": row[1], "last_segment": row[2] or 0,
                "last_opened": row[3], "overrides": json.loads(row[4] or "{}"),
                "characters": json.loads(row[5] or "{}")}

    def save_document(self, fingerprint: str, path: str, title: str | None = None,
                      last_segment: int | None = None, overrides: dict | None = None,
                      characters: dict | None = None) -> None:
        with self._lock:
            existing = self.get_document(fingerprint)
            data = existing or {"last_segment": 0, "overrides": {}, "characters": {}, "title": None}
            if last_segment is not None:
                data["last_segment"] = last_segment
            if overrides is not None:
                data["overrides"] = overrides
            if characters is not None:
                data["characters"] = characters
            if title is not None:
                data["title"] = title
            self._conn.execute(
                "INSERT OR REPLACE INTO documents(fingerprint, path, title, last_segment, "
                "last_opened, overrides, characters) VALUES(?,?,?,?,?,?,?)",
                (fingerprint, path, data["title"], data["last_segment"], time.time(),
                 json.dumps(data["overrides"]), json.dumps(data["characters"])))
            self._conn.commit()

    def recent_documents(self, limit: int = 8) -> list[tuple[str, str]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT path, title FROM documents ORDER BY last_opened DESC LIMIT ?",
                (limit,)).fetchall()
        return [(r[0], r[1] or Path(r[0]).name) for r in rows]

    # -------------------------------------------------------------- cache
    def cache_get(self, key: str) -> dict | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT file, engine, voice, duration_ms, timings FROM audio_cache WHERE key=?",
                (key,)).fetchone()
            if row is None:
                return None
            self._conn.execute("UPDATE audio_cache SET last_used=? WHERE key=?", (time.time(), key))
            self._conn.commit()
        return {"file": row[0], "engine": row[1], "voice": row[2], "duration_ms": row[3],
                "timings": json.loads(row[4])}

    def cache_put(self, key: str, file: str, engine: str, voice: str, duration_ms: int,
                  size_bytes: int, timings: list) -> None:
        now = time.time()
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO audio_cache(key, file, engine, voice, duration_ms, "
                "size_bytes, timings, created, last_used) VALUES(?,?,?,?,?,?,?,?,?)",
                (key, file, engine, voice, duration_ms, size_bytes, json.dumps(timings), now, now))
            self._conn.commit()

    def cache_delete(self, key: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM audio_cache WHERE key=?", (key,))
            self._conn.commit()

    def cache_total_bytes(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COALESCE(SUM(size_bytes),0), COUNT(*) FROM audio_cache").fetchone()
        return int(row[0])

    def cache_count(self) -> int:
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) FROM audio_cache").fetchone()[0])

    def cache_oldest(self, limit: int) -> list[tuple[str, str, int]]:
        with self._lock:
            return self._conn.execute(
                "SELECT key, file, size_bytes FROM audio_cache ORDER BY last_used ASC LIMIT ?",
                (limit,)).fetchall()

    def cache_clear(self) -> list[str]:
        with self._lock:
            files = [r[0] for r in self._conn.execute("SELECT file FROM audio_cache").fetchall()]
            self._conn.execute("DELETE FROM audio_cache")
            self._conn.commit()
        return files
