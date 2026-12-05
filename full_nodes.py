from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch
from PIL import Image

from .cache import TileCache
from .feature_cache import get_vibe, put_vibe, vibe_key
from .nai_client import (
    NovelAIClient,
    NovelAIError,
    build_generation_payload,
    image_to_png,
    suppress_chroma_speckles,
    upscale_price,
)
from .nai_models import (
    DEFAULT_NEGATIVE,
    MODEL_MODES,
    MODEL_OPTIONS,
    SAMPLER_OPTIONS,
    SCHEDULE_OPTIONS,
    UC_PRESETS,
    default_settings,
    inpaint_model,
    normalize_settings,
    resolve_model,
)
from .nodes import (
    NODE_CLASS_MAPPINGS as LEGACY_NODE_CLASS_MAPPINGS,
    NODE_DISPLAY_NAME_MAPPINGS as LEGACY_NODE_DISPLAY_NAME_MAPPINGS,
    _check_interrupted,
    derive_seed,
    tensor_to_numpy,
)
from .auth_config import get_active_runtime_profile
from .prompt_tools import process_prompt
from .routes import get_token
from .tiling import ProcessedTiles, create_tile_plan, merge_processed


CATEGORY_GENERATE = "NovelAI/生成"
CATEGORY_REFERENCE = "NovelAI/参考"
CATEGORY_TOOLS = "NovelAI/图像工具"
CATEGORY_PROMPT = "NovelAI/提示词"


def _client() -> NovelAIClient:
    return NovelAIClient(get_token, profile_provider=get_active_runtime_profile)


def _single_image(image: torch.Tensor) -> np.ndarray:
    return tensor_to_numpy(image)


def _images_tensor(images: List[np.ndarray]) -> torch.Tensor:
    if not images:
        raise NovelAIError("NovelAI 没有返回图片。")
    shapes = {image.shape for image in images}
    if len(shapes) != 1:
        raise NovelAIError("NovelAI 返回的图片尺寸不一致，无法组成 ComfyUI 批次。")
    return torch.from_numpy(np.stack([np.ascontiguousarray(np.clip(item, 0, 1)) for item in images])).float()


def _mask_numpy(mask: torch.Tensor, target_hw: Optional[Tuple[int, int]] = None) -> np.ndarray:
    if not isinstance(mask, torch.Tensor):
        raise ValueError("遮罩必须是 ComfyUI MASK。")
    value = mask.detach().cpu().float().numpy()
    if value.ndim == 3:
        value = value[0]
    elif value.ndim == 4:
        value = value[0, ..., 0]
    else:
        raise ValueError("遮罩格式应为 B×H×W。")
    value = np.clip(value, 0.0, 1.0).astype(np.float32)
    if target_hw and value.shape != target_hw:
        height, width = target_hw
        value = np.asarray(
            Image.fromarray(np.uint8(value * 255), mode="L").resize((width, height), Image.Resampling.NEAREST),
            dtype=np.float32,
        ) / 255.0
    return np.ascontiguousarray(value)


def _settings_for_image(settings: dict, image: np.ndarray, size_mode: str) -> dict:
    result = deepcopy(settings)
    if size_mode in ("保持输入尺寸", "input"):
        result["height"], result["width"] = image.shape[:2]
    return normalize_settings(result)


def _refs(characters=None, vibes=None, precise_references=None):
    return list(characters or []), list(vibes or []), list(precise_references or [])


def _run_generate(prompt: str, negative_prompt: str, settings: dict, action: str = "generate",
                  image: Optional[np.ndarray] = None, mask: Optional[np.ndarray] = None,
                  strength: Optional[float] = None, noise: Optional[float] = None,
                  characters=None, vibes=None, precise_references=None,
                  add_original_image: bool = True) -> Tuple[torch.Tensor, str]:
    characters, vibes, precise_references = _refs(characters, vibes, precise_references)
    payload, attachments = build_generation_payload(
        prompt, negative_prompt, settings, action, strength, noise,
        characters, vibes, precise_references, add_original_image,
    )
    if image is not None:
        attachments["image"] = image_to_png(image)
    if mask is not None:
        payload["parameters"]["mask"] = "mask"
        attachments["mask"] = image_to_png(mask, "L")
    results = _client().generate(payload, attachments)
    tensor = _images_tensor([value for _name, value in results])
    extra_cost = max(0, len(vibes) - 4) * 2 + len(precise_references) * 5
    return tensor, (
        f"返回 {len(results)} 张；模型 {payload['model']}；Seed {payload['parameters']['seed']}；"
        f"参考功能预计附加 {extra_cost} Anlas"
    )


class NAIGenerationSettings:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "model": (MODEL_OPTIONS, {"default": "V4.5 完整版"}),
            "width": ("INT", {"default": 832, "min": 64, "max": 4096, "step": 64}),
            "height": ("INT", {"default": 1216, "min": 64, "max": 4096, "step": 64}),
            "steps": ("INT", {"default": 23, "min": 1, "max": 50}),
            "guidance": ("FLOAT", {"default": 5.0, "min": 0.0, "max": 10.0, "step": 0.1}),
            "sampler": (SAMPLER_OPTIONS, {"default": "欧拉祖先采样"}),
            "noise_schedule": (SCHEDULE_OPTIONS, {"default": "卡拉斯"}),
            "seed": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFF}),
            "image_count": ("INT", {"default": 1, "min": 1, "max": 4}),
            "cfg_rescale": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1.0, "step": 0.01}),
            "cfg_delay": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 10.0, "step": 0.05}),
            "smea": ("BOOLEAN", {"default": False}),
            "smea_dynamic": ("BOOLEAN", {"default": False}),
            "dynamic_thresholding": ("BOOLEAN", {"default": False}),
            "add_quality_tags": ("BOOLEAN", {"default": True}),
            "undesired_content_preset": (list(UC_PRESETS), {"default": "自定义"}),
            "model_mode": (list(MODEL_MODES), {"default": "普通"}),
            "image_format": (["png", "webp"], {"default": "png"}),
            "normalize_vibe_strengths": ("BOOLEAN", {"default": True}),
        }}

    RETURN_TYPES = ("NAI_GENERATION_SETTINGS", "STRING")
    RETURN_NAMES = ("settings", "summary")
    FUNCTION = "build"
    CATEGORY = CATEGORY_GENERATE

    def build(self, model, width, height, steps, guidance, sampler, noise_schedule, seed,
              image_count, cfg_rescale, cfg_delay, smea, smea_dynamic, dynamic_thresholding,
              add_quality_tags, undesired_content_preset, model_mode, image_format,
              normalize_vibe_strengths):
        settings = default_settings()
        settings.update({
            "model": model, "width": width, "height": height, "steps": steps,
            "scale": guidance, "sampler": sampler, "noise_schedule": noise_schedule,
            "seed": seed, "n_samples": image_count, "cfg_rescale": cfg_rescale,
            "skip_cfg_above_sigma": cfg_delay or None, "sm": smea, "sm_dyn": smea_dynamic,
            "dynamic_thresholding": dynamic_thresholding, "quality": add_quality_tags,
            "uc_preset": undesired_content_preset, "model_mode": model_mode,
            "image_format": image_format, "normalize_vibes": normalize_vibe_strengths,
        })
        settings = normalize_settings(settings)
        summary = (
            f"{settings['model']}；{settings['width']}×{settings['height']}；{settings['steps']} 步；"
            f"{settings['sampler']} / {settings['noise_schedule']}；{settings['n_samples']} 张"
        )
        return settings, summary


class NAICharacter:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "prompt": ("STRING", {"default": "girl, black hair", "multiline": True}),
            "negative_prompt": ("STRING", {"default": "", "multiline": True}),
            "enabled": ("BOOLEAN", {"default": True}),
            "ai_choice": ("BOOLEAN", {"default": True}),
            "x": ("FLOAT", {"default": 0.5, "min": 0.0, "max": 1.0, "step": 0.02}),
            "y": ("FLOAT", {"default": 0.5, "min": 0.0, "max": 1.0, "step": 0.02}),
        }}
    RETURN_TYPES = ("NAI_CHARACTER",)
    FUNCTION = "build"
    CATEGORY = CATEGORY_REFERENCE

    def build(self, prompt, negative_prompt, enabled, ai_choice, x, y):
        return ({"prompt": prompt, "negative_prompt": negative_prompt, "enabled": enabled,
                 "ai_choice": ai_choice, "x": x, "y": y},)


class NAICharacterGroup:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"character": ("NAI_CHARACTER",)},
                "optional": {"character_group": ("NAI_CHARACTER_GROUP",)}}
    RETURN_TYPES = ("NAI_CHARACTER_GROUP", "INT")
    RETURN_NAMES = ("character_group", "count")
    FUNCTION = "append"
    CATEGORY = CATEGORY_REFERENCE

    def append(self, character, character_group=None):
        result = list(character_group or []) + [dict(character)]
        if len(result) > 6:
            raise ValueError("NovelAI 多角色提示最多允许 6 个角色。")
        return result, len(result)


class NAIVibeEncode:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "image": ("IMAGE",), "model": (MODEL_OPTIONS, {"default": "V4.5 完整版"}),
            "information_extracted": ("FLOAT", {"default": 1.0, "min": 0.0, "max": 1.0, "step": 0.01}),
            "use_cache": ("BOOLEAN", {"default": True}),
        }, "optional": {"mask": ("MASK",)}}
    RETURN_TYPES = ("NAI_VIBE", "STRING")
    RETURN_NAMES = ("vibe", "stats")
    FUNCTION = "encode"
    CATEGORY = CATEGORY_REFERENCE
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")

    def encode(self, image, model, information_extracted, use_cache, mask=None):
        array = _single_image(image)
        mask_array = _mask_numpy(mask, array.shape[:2]) if mask is not None else None
        image_bytes = image_to_png(array)
        mask_bytes = image_to_png(mask_array, "L") if mask_array is not None else b""
        model = resolve_model(model)
        key = vibe_key(image_bytes, model, information_extracted, mask_bytes)
        encoding = get_vibe(key) if use_cache else None
        hit = bool(encoding)
        if not encoding:
            encoding = _client().encode_vibe(array, information_extracted, model, mask_array)
            if use_cache:
                put_vibe(key, encoding)
        return ({"encoding": encoding, "information_extracted": information_extracted,
                 "model": model, "enabled": True}, "缓存命中" if hit else "已调用 Vibe 编码（V4+ 通常消耗 2 Anlas）")


class NAIVibeGroup:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "vibe": ("NAI_VIBE",),
            "strength": ("FLOAT", {"default": 0.6, "min": -1.0, "max": 1.0, "step": 0.01}),
            "enabled": ("BOOLEAN", {"default": True}),
        }, "optional": {"vibe_group": ("NAI_VIBE_GROUP",)}}
    RETURN_TYPES = ("NAI_VIBE_GROUP", "STRING")
    RETURN_NAMES = ("vibe_group", "summary")
    FUNCTION = "append"
    CATEGORY = CATEGORY_REFERENCE

    def append(self, vibe, strength, enabled, vibe_group=None):
        item = dict(vibe); item.update({"strength": strength, "enabled": enabled})
        result = list(vibe_group or []) + [item]
        if len(result) > 16:
            raise ValueError("NovelAI Vibe Transfer 最多允许 16 个参考。")
        surcharge = max(0, len([x for x in result if x.get("enabled", True)]) - 4) * 2
        return result, f"Vibe {len(result)} 个；预计每张附加 {surcharge} Anlas"


class NAIPreciseReference:
    TYPES = {"角色": "character", "风格": "style", "角色与风格": "character&style"}
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "image": ("IMAGE",), "reference_type": (list(cls.TYPES), {"default": "角色与风格"}),
            "strength": ("FLOAT", {"default": 1.0, "min": -1.0, "max": 1.0, "step": 0.01}),
            "fidelity": ("FLOAT", {"default": 1.0, "min": -1.0, "max": 1.0, "step": 0.01}),
            "information_extracted": ("FLOAT", {"default": 1.0, "min": 0.0, "max": 1.0, "step": 0.01}),
            "enabled": ("BOOLEAN", {"default": True}),
        }}
    RETURN_TYPES = ("NAI_PRECISE_REFERENCE",)
    FUNCTION = "build"
    CATEGORY = CATEGORY_REFERENCE

    def build(self, image, reference_type, strength, fidelity, information_extracted, enabled):
        return ({"image": _single_image(image), "description": self.TYPES[reference_type],
                 "strength": strength, "fidelity": fidelity,
                 "information_extracted": information_extracted, "enabled": enabled},)


class NAIPreciseReferenceGroup:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"reference": ("NAI_PRECISE_REFERENCE",)},
                "optional": {"reference_group": ("NAI_PRECISE_REFERENCE_GROUP",)}}
    RETURN_TYPES = ("NAI_PRECISE_REFERENCE_GROUP", "STRING")
    RETURN_NAMES = ("reference_group", "summary")
    FUNCTION = "append"
    CATEGORY = CATEGORY_REFERENCE

    def append(self, reference, reference_group=None):
        result = list(reference_group or []) + [dict(reference)]
        active = len([x for x in result if x.get("enabled", True)])
        return result, f"精准参考 {len(result)} 个；预计每张附加 {active * 5} Anlas"


class NAITextToImage:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "settings": ("NAI_GENERATION_SETTINGS",),
            "prompt": ("STRING", {"default": "1girl, masterpiece", "multiline": True}),
            "negative_prompt": ("STRING", {"default": DEFAULT_NEGATIVE, "multiline": True}),
        }, "optional": {
            "characters": ("NAI_CHARACTER_GROUP",), "vibes": ("NAI_VIBE_GROUP",),
            "precise_references": ("NAI_PRECISE_REFERENCE_GROUP",),
        }}
    RETURN_TYPES = ("IMAGE", "STRING")
    RETURN_NAMES = ("image", "stats")
    FUNCTION = "generate"
    CATEGORY = CATEGORY_GENERATE
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")

    def generate(self, settings, prompt, negative_prompt, characters=None, vibes=None, precise_references=None):
        return _run_generate(prompt, negative_prompt, settings, characters=characters,
                             vibes=vibes, precise_references=precise_references)


class NAIImageToImage:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "image": ("IMAGE",), "settings": ("NAI_GENERATION_SETTINGS",),
            "prompt": ("STRING", {"default": "1girl, masterpiece", "multiline": True}),
            "negative_prompt": ("STRING", {"default": DEFAULT_NEGATIVE, "multiline": True}),
            "strength": ("FLOAT", {"default": 0.7, "min": 0.0, "max": 1.0, "step": 0.01}),
            "noise": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1.0, "step": 0.01}),
            "size_mode": (["保持输入尺寸", "使用参数尺寸"], {"default": "保持输入尺寸"}),
        }, "optional": {
            "characters": ("NAI_CHARACTER_GROUP",), "vibes": ("NAI_VIBE_GROUP",),
            "precise_references": ("NAI_PRECISE_REFERENCE_GROUP",),
        }}
    RETURN_TYPES = ("IMAGE", "STRING")
    RETURN_NAMES = ("image", "stats")
    FUNCTION = "generate"
    CATEGORY = CATEGORY_GENERATE
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")

    def generate(self, image, settings, prompt, negative_prompt, strength, noise, size_mode,
                 characters=None, vibes=None, precise_references=None):
        array = _single_image(image)
        settings = _settings_for_image(settings, array, size_mode)
        return _run_generate(prompt, negative_prompt, settings, "img2img", array, None,
                             strength, noise, characters, vibes, precise_references)


class NAIInpaint:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "image": ("IMAGE",), "mask": ("MASK",), "settings": ("NAI_GENERATION_SETTINGS",),
            "prompt": ("STRING", {"default": "", "multiline": True}),
            "negative_prompt": ("STRING", {"default": DEFAULT_NEGATIVE, "multiline": True}),
            "strength": ("FLOAT", {"default": 1.0, "min": 0.01, "max": 1.0, "step": 0.01}),
            "noise": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1.0, "step": 0.01}),
            "add_original_image": ("BOOLEAN", {"default": True}),
        }, "optional": {
            "characters": ("NAI_CHARACTER_GROUP",),
            "precise_references": ("NAI_PRECISE_REFERENCE_GROUP",),
        }}
    RETURN_TYPES = ("IMAGE", "STRING")
    RETURN_NAMES = ("image", "stats")
    FUNCTION = "generate"
    CATEGORY = CATEGORY_GENERATE
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")

    def generate(self, image, mask, settings, prompt, negative_prompt, strength, noise,
                 add_original_image, characters=None, precise_references=None):
        array = _single_image(image)
        settings = _settings_for_image(settings, array, "保持输入尺寸")
        settings["model"] = inpaint_model(settings["model"])
        mask_array = _mask_numpy(mask, array.shape[:2])
        return _run_generate(prompt, negative_prompt, settings, "infill", array, mask_array,
                             strength, noise, characters, None, precise_references, add_original_image)


class NAIEnhance:
    LEVELS = [(0.2, 0.0), (0.4, 0.0), (0.5, 0.0), (0.6, 0.0), (0.7, 0.1)]
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "image": ("IMAGE",), "settings": ("NAI_GENERATION_SETTINGS",),
            "prompt": ("STRING", {"default": "", "multiline": True}),
            "negative_prompt": ("STRING", {"default": DEFAULT_NEGATIVE, "multiline": True}),
            "mode": (["简化强度", "高级参数"], {"default": "简化强度"}),
            "magnitude": ("INT", {"default": 3, "min": 1, "max": 5}),
            "strength": ("FLOAT", {"default": 0.5, "min": 0.0, "max": 1.0, "step": 0.01}),
            "noise": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1.0, "step": 0.01}),
            "upscale_percent": ("INT", {"default": 100, "min": 100, "max": 200, "step": 5}),
        }}
    RETURN_TYPES = ("IMAGE", "STRING")
    RETURN_NAMES = ("image", "stats")
    FUNCTION = "enhance"
    CATEGORY = CATEGORY_GENERATE
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")

    def enhance(self, image, settings, prompt, negative_prompt, mode, magnitude, strength, noise, upscale_percent):
        array = _single_image(image)
        if mode == "简化强度":
            strength, noise = self.LEVELS[magnitude - 1]
        settings = _settings_for_image(settings, array, "保持输入尺寸")
        settings["width"] = max(64, int(round(array.shape[1] * upscale_percent / 100 / 64)) * 64)
        settings["height"] = max(64, int(round(array.shape[0] * upscale_percent / 100 / 64)) * 64)
        return _run_generate(prompt, negative_prompt, settings, "img2img", array, None, strength, noise)


class NAIVariations:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "image": ("IMAGE",), "settings": ("NAI_GENERATION_SETTINGS",),
            "prompt": ("STRING", {"default": "", "multiline": True}),
            "negative_prompt": ("STRING", {"default": DEFAULT_NEGATIVE, "multiline": True}),
            "variation_count": ("INT", {"default": 4, "min": 1, "max": 4}),
            "strength": ("FLOAT", {"default": 0.35, "min": 0.0, "max": 1.0, "step": 0.01}),
            "noise": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1.0, "step": 0.01}),
        }}
    RETURN_TYPES = ("IMAGE", "STRING")
    RETURN_NAMES = ("image", "stats")
    FUNCTION = "variations"
    CATEGORY = CATEGORY_GENERATE
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")

    def variations(self, image, settings, prompt, negative_prompt, variation_count, strength, noise):
        array = _single_image(image)
        settings = _settings_for_image(settings, array, "保持输入尺寸")
        settings["n_samples"] = variation_count
        return _run_generate(prompt, negative_prompt, settings, "img2img", array, None, strength, noise)


def _director_one(tool: str, image: torch.Tensor, **parameters):
    results = _client().director(tool, _single_image(image), **parameters)
    return _images_tensor([value for _name, value in results]), f"{tool} 返回 {len(results)} 张"


class NAIRemoveBackground:
    @classmethod
    def INPUT_TYPES(cls): return {"required": {"image": ("IMAGE",)}}
    RETURN_TYPES = ("IMAGE", "IMAGE", "IMAGE", "STRING")
    RETURN_NAMES = ("masked", "generated", "blend", "stats")
    FUNCTION = "run"; CATEGORY = CATEGORY_TOOLS
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")
    def run(self, image):
        results = _client().director("bg-removal", _single_image(image))
        by_name = {name.lower(): value for name, value in results}
        values = [value for _name, value in results]
        def pick(term, fallback):
            return next((value for name, value in by_name.items() if term in name), values[min(fallback, len(values)-1)])
        return (_images_tensor([pick("mask", 0)]), _images_tensor([pick("generated", 1)]),
                _images_tensor([pick("blend", 2)]), f"移除背景返回 {len(results)} 个结果")


class NAIDeclutter:
    @classmethod
    def INPUT_TYPES(cls): return {"required": {"image": ("IMAGE",), "keep_text_bubbles": ("BOOLEAN", {"default": False})}}
    RETURN_TYPES = ("IMAGE", "STRING"); RETURN_NAMES = ("image", "stats")
    FUNCTION = "run"; CATEGORY = CATEGORY_TOOLS
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")
    def run(self, image, keep_text_bubbles):
        return _director_one("declutter-keep-bubbles" if keep_text_bubbles else "declutter", image)


class NAILineArt:
    @classmethod
    def INPUT_TYPES(cls): return {"required": {"image": ("IMAGE",)}}
    RETURN_TYPES = ("IMAGE", "STRING"); RETURN_NAMES = ("image", "stats")
    FUNCTION = "run"; CATEGORY = CATEGORY_TOOLS
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")
    def run(self, image): return _director_one("lineart", image)


class NAISketch:
    @classmethod
    def INPUT_TYPES(cls): return {"required": {"image": ("IMAGE",)}}
    RETURN_TYPES = ("IMAGE", "STRING"); RETURN_NAMES = ("image", "stats")
    FUNCTION = "run"; CATEGORY = CATEGORY_TOOLS
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")
    def run(self, image): return _director_one("sketch", image)


class NAIColorize:
    @classmethod
    def INPUT_TYPES(cls): return {"required": {
        "image": ("IMAGE",), "prompt": ("STRING", {"default": "", "multiline": True}),
        "defry": ("INT", {"default": 0, "min": 0, "max": 5}),
    }}
    RETURN_TYPES = ("IMAGE", "STRING"); RETURN_NAMES = ("image", "stats")
    FUNCTION = "run"; CATEGORY = CATEGORY_TOOLS
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")
    def run(self, image, prompt, defry): return _director_one("colorize", image, prompt=prompt, defry=defry)


class NAIEmotion:
    EMOTIONS = ["neutral", "happy", "sad", "angry", "scared", "surprised", "tired", "excited", "confused", "smug"]
    @classmethod
    def INPUT_TYPES(cls): return {"required": {
        "image": ("IMAGE",), "emotion": (cls.EMOTIONS, {"default": "happy"}),
        "emotion_level": ("INT", {"default": 0, "min": 0, "max": 5}),
        "extra_prompt": ("STRING", {"default": "", "multiline": True}),
    }}
    RETURN_TYPES = ("IMAGE", "STRING"); RETURN_NAMES = ("image", "stats")
    FUNCTION = "run"; CATEGORY = CATEGORY_TOOLS
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")
    def run(self, image, emotion, emotion_level, extra_prompt):
        prompt = f"{emotion};;{extra_prompt}"
        return _director_one("emotion", image, prompt=prompt, defry=emotion_level)


class NAIOfficialUpscale:
    @classmethod
    def INPUT_TYPES(cls): return {"required": {
        "image": ("IMAGE",),
        "scale": (["新版固定 2×（按输入像素计费）"], {"default": "新版固定 2×（按输入像素计费）"}),
    }}
    RETURN_TYPES = ("IMAGE", "STRING"); RETURN_NAMES = ("image", "stats")
    FUNCTION = "upscale"; CATEGORY = CATEGORY_TOOLS
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")
    def upscale(self, image, scale):
        source = _single_image(image)
        cost = upscale_price(source.shape[1], source.shape[0])
        output = _client().upscale(source)
        return _images_tensor([output]), (
            f"新版官方放大 2×；预计 {cost} Anlas；输出 {output.shape[1]}×{output.shape[0]}"
        )


class NAIPromptProcessor:
    @classmethod
    def INPUT_TYPES(cls): return {"required": {
        "prompt": ("STRING", {"default": "||1girl|1boy||, masterpiece", "multiline": True}),
        "chunks_json": ("STRING", {"default": "{}", "multiline": True}),
        "seed": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFF}),
        "render_text": ("STRING", {"default": ""}),
    }}
    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("processed_prompt", "summary")
    FUNCTION = "process"; CATEGORY = CATEGORY_PROMPT
    def process(self, prompt, chunks_json, seed, render_text): return process_prompt(prompt, chunks_json, seed, render_text)


class NAIImageMetadataReader:
    @classmethod
    def INPUT_TYPES(cls): return {"required": {"image_path": ("STRING", {"default": "", "multiline": False})}}
    RETURN_TYPES = ("STRING", "STRING", "NAI_GENERATION_SETTINGS", "STRING")
    RETURN_NAMES = ("prompt", "negative_prompt", "settings", "metadata_json")
    FUNCTION = "read"; CATEGORY = CATEGORY_PROMPT
    def read(self, image_path):
        path = Path(image_path).expanduser()
        if not path.is_file():
            raise ValueError(f"找不到图片：{path}")
        with Image.open(path) as image:
            info = dict(image.info)
        comment = info.get("Comment", "{}")
        try: metadata = json.loads(comment) if isinstance(comment, str) else {}
        except Exception: metadata = {}
        settings = default_settings()
        model = metadata.get("model") or info.get("Source")
        if model: settings["model"] = model
        for source, target in (("width", "width"), ("height", "height"), ("steps", "steps"),
                               ("scale", "scale"), ("seed", "seed"), ("sampler", "sampler"),
                               ("noise_schedule", "noise_schedule"), ("cfg_rescale", "cfg_rescale")):
            if source in metadata: settings[target] = metadata[source]
        settings = normalize_settings(settings)
        prompt = metadata.get("input", metadata.get("prompt", ""))
        negative = metadata.get("negative_prompt", metadata.get("uc", ""))
        return prompt, negative, settings, json.dumps({"png_info": info, "comment": metadata}, ensure_ascii=False, default=str)


class NAITagSuggestions:
    @classmethod
    def INPUT_TYPES(cls): return {"required": {
        "prompt": ("STRING", {"default": "1girl"}), "model": (MODEL_OPTIONS, {"default": "V4.5 完整版"}),
        "limit": ("INT", {"default": 10, "min": 1, "max": 50}),
    }}
    RETURN_TYPES = ("STRING",); RETURN_NAMES = ("suggestions_json",)
    FUNCTION = "suggest"; CATEGORY = CATEGORY_PROMPT
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")
    def suggest(self, prompt, model, limit):
        return (json.dumps(_client().suggest_tags(prompt, resolve_model(model), limit), ensure_ascii=False),)


class NAITiledRefineAdvanced:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "source_image": ("IMAGE",), "upscaled_image": ("IMAGE",),
            "settings": ("NAI_GENERATION_SETTINGS",),
            "prompt": ("STRING", {"default": "masterpiece, 1girl", "multiline": True}),
            "negative_prompt": ("STRING", {"default": DEFAULT_NEGATIVE, "multiline": True}),
            "tile_width": ("INT", {"default": 0, "min": 0, "max": 4096, "step": 64}),
            "tile_height": ("INT", {"default": 0, "min": 0, "max": 4096, "step": 64}),
            "overlap_x": ("INT", {"default": 128, "min": 0, "max": 1024, "step": 8}),
            "overlap_y": ("INT", {"default": 128, "min": 0, "max": 1024, "step": 8}),
            "blend_width": ("INT", {"default": 64, "min": 0, "max": 512, "step": 8}),
            "strength": ("FLOAT", {"default": 0.28, "min": 0.0, "max": 1.0, "step": 0.01}),
            "noise": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1.0, "step": 0.01}),
            "chroma_cleanup": ("FLOAT", {"default": 0.65, "min": 0.0, "max": 1.0, "step": 0.05}),
            "use_cache": ("BOOLEAN", {"default": True}),
            "cache_max_gb": ("INT", {"default": 10, "min": 1, "max": 100}),
        }, "optional": {
            "characters": ("NAI_CHARACTER_GROUP",), "vibes": ("NAI_VIBE_GROUP",),
            "precise_references": ("NAI_PRECISE_REFERENCE_GROUP",),
        }}
    RETURN_TYPES = ("IMAGE", "STRING"); RETURN_NAMES = ("image", "stats")
    FUNCTION = "run"; CATEGORY = "NovelAI/分块放大"
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")

    def run(self, source_image, upscaled_image, settings, prompt, negative_prompt, tile_width,
            tile_height, overlap_x, overlap_y, blend_width, strength, noise, chroma_cleanup,
            use_cache, cache_max_gb, characters=None, vibes=None, precise_references=None):
        plan = create_tile_plan(_single_image(source_image), _single_image(upscaled_image), tile_width,
                                tile_height, overlap_x, overlap_y, blend_width)
        cache = TileCache(max_bytes=int(cache_max_gb) * 1024**3)
        client = _client(); results = []; calls = hits = 0
        for spec, tile in zip(plan.specs, plan.tiles):
            _check_interrupted()
            tile_settings = deepcopy(settings)
            tile_settings.update({"width": spec.width, "height": spec.height,
                                  "seed": derive_seed(settings.get("seed", 0), spec.x, spec.y, "advanced")})
            payload, attachments = build_generation_payload(
                prompt, negative_prompt, tile_settings, "img2img", strength, noise,
                characters, vibes, precise_references,
            )
            attachments["image"] = image_to_png(tile)
            metadata = {"schema": 3, "x": spec.x, "y": spec.y, "request": payload,
                        "references": [item.get("description") for item in (precise_references or [])]}
            key = cache.make_key(tile, metadata)
            value = cache.get(key) if use_cache else None
            if value is None:
                value = client.generate(payload, attachments)[0][1]; calls += 1
                value = suppress_chroma_speckles(value, chroma_cleanup)
                if use_cache: cache.put(key, value)
            else: hits += 1
            results.append(value)
        merged = merge_processed(ProcessedTiles(plan, results, calls, hits))
        return _images_tensor([merged]), f"高级分块 {len(results)}；API {calls}；缓存 {hits}；彩噪抑制 {chroma_cleanup:.2f}"


NEW_NODE_CLASS_MAPPINGS = {
    "NAIGenerationSettings": NAIGenerationSettings,
    "NAICharacter": NAICharacter, "NAICharacterGroup": NAICharacterGroup,
    "NAIVibeEncode": NAIVibeEncode, "NAIVibeGroup": NAIVibeGroup,
    "NAIPreciseReference": NAIPreciseReference, "NAIPreciseReferenceGroup": NAIPreciseReferenceGroup,
    "NAITextToImage": NAITextToImage, "NAIImageToImage": NAIImageToImage, "NAIInpaint": NAIInpaint,
    "NAIEnhance": NAIEnhance, "NAIVariations": NAIVariations,
    "NAIRemoveBackground": NAIRemoveBackground, "NAIDeclutter": NAIDeclutter,
    "NAILineArt": NAILineArt, "NAISketch": NAISketch, "NAIColorize": NAIColorize,
    "NAIEmotion": NAIEmotion, "NAIOfficialUpscale": NAIOfficialUpscale,
    "NAIPromptProcessor": NAIPromptProcessor, "NAIImageMetadataReader": NAIImageMetadataReader,
    "NAITagSuggestions": NAITagSuggestions, "NAITiledRefineAdvanced": NAITiledRefineAdvanced,
}

NEW_NODE_DISPLAY_NAME_MAPPINGS = {
    "NAIGenerationSettings": "NovelAI 生成参数",
    "NAICharacter": "NovelAI 角色提示词", "NAICharacterGroup": "NovelAI 角色组",
    "NAIVibeEncode": "NovelAI Vibe 编码", "NAIVibeGroup": "NovelAI Vibe 组",
    "NAIPreciseReference": "NovelAI 精准参考", "NAIPreciseReferenceGroup": "NovelAI 精准参考组",
    "NAITextToImage": "NovelAI 文生图", "NAIImageToImage": "NovelAI 图生图",
    "NAIInpaint": "NovelAI 局部重绘", "NAIEnhance": "NovelAI Enhance 增强",
    "NAIVariations": "NovelAI 图片变体", "NAIRemoveBackground": "NovelAI 移除背景",
    "NAIDeclutter": "NovelAI 清理杂物", "NAILineArt": "NovelAI 提取线稿",
    "NAISketch": "NovelAI 转换草图", "NAIColorize": "NovelAI 自动上色",
    "NAIEmotion": "NovelAI 修改表情", "NAIOfficialUpscale": "NovelAI 官方放大",
    "NAIPromptProcessor": "NovelAI 提示词处理器", "NAIImageMetadataReader": "NovelAI 图片元数据读取",
    "NAITagSuggestions": "NovelAI 标签建议", "NAITiledRefineAdvanced": "NovelAI 高级分块放大",
}

NODE_CLASS_MAPPINGS = {**LEGACY_NODE_CLASS_MAPPINGS, **NEW_NODE_CLASS_MAPPINGS}
NODE_DISPLAY_NAME_MAPPINGS = {**LEGACY_NODE_DISPLAY_NAME_MAPPINGS, **NEW_NODE_DISPLAY_NAME_MAPPINGS}
