from __future__ import annotations

from copy import deepcopy

from .compat_nodes_v3 import (
    NAIGenerationSettings as _CompatibilitySettingsV3,
    NODE_CLASS_MAPPINGS as _NODE_CLASS_MAPPINGS,
    NODE_DISPLAY_NAME_MAPPINGS,
)
from .nai_models import UC_PRESETS


class NAIGenerationSettings(_CompatibilitySettingsV3):
    """Migrates settings nodes created before add_quality_tags existed."""

    @classmethod
    def INPUT_TYPES(cls):
        types = deepcopy(super().INPUT_TYPES())
        required = types["required"]
        values, config = required["add_quality_tags"]
        required["add_quality_tags"] = (
            list(dict.fromkeys(list(values) + list(UC_PRESETS))),
            config,
        )
        return types

    def build(self, model, width, height, steps, guidance, sampler, noise_schedule, seed,
              image_count, cfg_rescale, cfg_delay, smea, smea_dynamic, dynamic_thresholding,
              add_quality_tags, undesired_content_preset, model_mode, image_format,
              normalize_vibe_strengths=True):
        if add_quality_tags in UC_PRESETS:
            # The old layout had no quality toggle. Its UC preset occupies this
            # slot, and all trailing values are one slot early. V3's existing
            # compatibility layer repairs those trailing values; quality keeps
            # its historical default of enabled.
            add_quality_tags = True

        return super().build(
            model, width, height, steps, guidance, sampler, noise_schedule, seed,
            image_count, cfg_rescale, cfg_delay, smea, smea_dynamic, dynamic_thresholding,
            add_quality_tags, undesired_content_preset, model_mode, image_format,
            normalize_vibe_strengths,
        )


NODE_CLASS_MAPPINGS = dict(_NODE_CLASS_MAPPINGS)
NODE_CLASS_MAPPINGS["NAIGenerationSettings"] = NAIGenerationSettings
