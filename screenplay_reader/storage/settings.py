"""Typed application settings persisted in SQLite."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields

from .database import Database


@dataclass
class AppSettings:
    engine_id: str = "kokoro"
    device: str = "auto"  # 'auto' | 'cpu' | 'cuda'
    read_scene_headings: bool = True
    read_scene_prefix: bool = False  # INT./EXT. are skipped by default
    read_parentheticals: bool = False
    read_title_page: bool = False
    infer_emotions: bool = True
    apply_emotion_delivery: bool = True
    expressiveness: str = "dramatic"  # 'subtle' | 'normal' | 'dramatic'
    word_emphasis: bool = True  # stress underlined/italic/CAPS words
    # --- sound design (all generated locally) ---
    sfx_enabled: bool = True
    sfx_volume: float = 0.8
    ambience_enabled: bool = True
    ambience_volume: float = 0.35
    music_enabled: bool = True
    music_volume: float = 0.25
    word_highlight: bool = True
    follow_playback: bool = True
    lookahead: int = 3
    low_resource_mode: bool = False
    pregenerate_all: bool = False
    playback_speed: float = 1.0
    volume: float = 0.9
    sentence_gap_ms: int = 120
    cache_limit_mb: int = 1024
    zoom: float = 1.25
    ocr_mode: str = "auto"  # 'auto' | 'never' | 'always'
    last_dir: str = ""
    narrator: dict = field(default_factory=dict)  # serialised narrator profile
    window_geometry: str = ""
    show_performance: bool = False

    @classmethod
    def load(cls, db: Database) -> "AppSettings":
        data = db.get_setting("app_settings", {}) or {}
        s = cls()
        for f in fields(cls):
            if f.name in data:
                try:
                    setattr(s, f.name, type(getattr(s, f.name))(data[f.name]))
                except (TypeError, ValueError):
                    pass
        return s

    def save(self, db: Database) -> None:
        db.set_setting("app_settings", asdict(self))
