"""Sound design: sound effects at the spoken word, scene ambience and a mood
score bed - all synthesised locally (user WAVs can replace any effect)."""
from .ambience import ScenePlan, make_bed, plan_scene
from .cues import SoundCue, find_cues
from .designer import SoundDesigner
from .sfx import DESCRIPTIONS, GENERATORS, SfxLibrary, user_sound_dirs

__all__ = ["ScenePlan", "make_bed", "plan_scene", "SoundCue", "find_cues", "SoundDesigner",
           "DESCRIPTIONS", "GENERATORS", "SfxLibrary", "user_sound_dirs"]
