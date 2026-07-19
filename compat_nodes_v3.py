from __future__ import annotations

from copy import deepcopy

from .compat_nodes_v2 import (
    NAIGenerationSettings as _CompatibilitySettingsV2,
    NODE_CLASS_MAPPINGS as _NODE_CLASS_MAPPINGS,
    NODE_DISPLAY_NAME_MAPPINGS,
)
from .nai_models import MODEL_MODES


class NAIGenerationSettings(_CompatibilitySettingsV2):
    """Also migrates node instances created before image_count and UC preset existed."""

    @classmethod
    def INPUT_TYPES(cls):
        types = deepcopy(super().INPUT_TYPES())
        required = types["required"]
        required["image_count"] = ("INT", {"default": 1, "min": 0, "max": 4})
        required["add_quality_tags"] = (
            [True, False] + list(MODEL_MODES),
            {"default": True},
        )
        preset_values, preset_config = required["undesired_content_preset"]
        required["undesired_content_preset"] = (
            list(preset_values) + ["png", "webp"],
            preset_config,
        )
        mode_values, mode_config = required["model_mode"]
        required["model_mode"] = (
            list(mode_values) + [True, False],
            mode_config,
        )
        return types

    def build(self, model, width, height, steps, guidance, sampler, noise_schedule, seed,
              image_count, cfg_rescale, cfg_delay, smea, smea_dynamic, dynamic_thresholding,
              add_quality_tags, undesired_content_preset, model_mode, image_format,
              normalize_vibe_strengths=True):
        if int(image_count) == 0:
            # Layout before image_count + UC preset:
            # cfg_rescale, cfg_delay, sm, sm_dyn, dynamic, quality,
            # model_mode, image_format, normalize_vibes
            old_cfg_rescale = float(image_count)
            old_cfg_delay = float(cfg_rescale)
            old_smea = bool(cfg_delay)
            old_smea_dynamic = bool(smea)
            old_dynamic = bool(smea_dynamic)
            old_quality = bool(dynamic_thresholding)
            old_model_mode = add_quality_tags if add_quality_tags in MODEL_MODES else "普通"
            old_image_format = undesired_content_preset if undesired_content_preset in ("png", "webp") else "png"
            old_normalize = model_mode if isinstance(model_mode, bool) else True

            image_count = 1
            cfg_rescale = old_cfg_rescale
            cfg_delay = old_cfg_delay
            smea = old_smea
            smea_dynamic = old_smea_dynamic
            dynamic_thresholding = old_dynamic
            add_quality_tags = old_quality
            undesired_content_preset = "自定义"
            model_mode = old_model_mode
            image_format = old_image_format
            normalize_vibe_strengths = old_normalize

        return super().build(
            model, width, height, steps, guidance, sampler, noise_schedule, seed,
            image_count, cfg_rescale, cfg_delay, smea, smea_dynamic, dynamic_thresholding,
            add_quality_tags, undesired_content_preset, model_mode, image_format,
            normalize_vibe_strengths,
        )


NODE_CLASS_MAPPINGS = dict(_NODE_CLASS_MAPPINGS)
NODE_CLASS_MAPPINGS["NAIGenerationSettings"] = NAIGenerationSettings
