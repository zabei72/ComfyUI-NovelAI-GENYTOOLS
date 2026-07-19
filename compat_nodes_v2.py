from __future__ import annotations

from .compat_nodes import (
    NAIGenerationSettings as _CompatibilitySettings,
    NODE_CLASS_MAPPINGS as _NODE_CLASS_MAPPINGS,
    NODE_DISPLAY_NAME_MAPPINGS,
)
from .nai_models import MODEL_MODES


class NAIGenerationSettings(_CompatibilitySettings):
    def build(self, *args, **kwargs):
        settings, summary = super().build(*args, **kwargs)
        settings["model_mode"] = MODEL_MODES.get(settings.get("model_mode"), settings.get("model_mode", "normal"))
        return settings, summary


NODE_CLASS_MAPPINGS = dict(_NODE_CLASS_MAPPINGS)
NODE_CLASS_MAPPINGS["NAIGenerationSettings"] = NAIGenerationSettings
