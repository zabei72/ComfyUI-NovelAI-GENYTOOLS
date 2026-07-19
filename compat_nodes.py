from __future__ import annotations

from copy import deepcopy

from .full_nodes import (
    NAIGenerationSettings as _NAIGenerationSettings,
    NODE_CLASS_MAPPINGS as _NODE_CLASS_MAPPINGS,
    NODE_DISPLAY_NAME_MAPPINGS,
)
from .nai_models import MODEL_MODES, UC_PRESETS


class NAIGenerationSettings(_NAIGenerationSettings):
    """Generation settings with repair support for pre-1.0 widget ordering."""

    @classmethod
    def INPUT_TYPES(cls):
        types = deepcopy(super().INPUT_TYPES())
        required = types["required"]
        required["undesired_content_preset"] = (
            list(UC_PRESETS) + list(MODEL_MODES),
            {"default": "自定义"},
        )
        required["model_mode"] = (
            list(MODEL_MODES) + ["png", "webp"],
            {"default": "普通"},
        )
        required["image_format"] = (
            ["png", "webp", True, False],
            {"default": "png"},
        )
        return types

    def build(self, model, width, height, steps, guidance, sampler, noise_schedule, seed,
              image_count, cfg_rescale, cfg_delay, smea, smea_dynamic, dynamic_thresholding,
              add_quality_tags, undesired_content_preset, model_mode, image_format,
              normalize_vibe_strengths=True):
        # Old node instances did not contain the UC preset widget. Their last
        # three values therefore arrive one slot early: 普通 -> preset,
        # png -> model mode, True -> image format.
        if undesired_content_preset in MODEL_MODES:
            shifted_mode = undesired_content_preset
            if model_mode in ("png", "webp"):
                shifted_format = model_mode
                if isinstance(image_format, bool):
                    normalize_vibe_strengths = image_format
                image_format = shifted_format
            model_mode = shifted_mode
            undesired_content_preset = "自定义"
        if model_mode not in MODEL_MODES:
            model_mode = "普通"
        if image_format not in ("png", "webp"):
            image_format = "png"
        return super().build(
            model, width, height, steps, guidance, sampler, noise_schedule, seed,
            image_count, cfg_rescale, cfg_delay, smea, smea_dynamic, dynamic_thresholding,
            add_quality_tags, undesired_content_preset, model_mode, image_format,
            normalize_vibe_strengths,
        )


NODE_CLASS_MAPPINGS = dict(_NODE_CLASS_MAPPINGS)
NODE_CLASS_MAPPINGS["NAIGenerationSettings"] = NAIGenerationSettings
