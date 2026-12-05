from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from typing import Any, Dict, List, Tuple

import numpy as np
import torch
from PIL import Image

from .auth_config import get_active_runtime_profile
from .cache import TileCache
from .nai_client import (
    MODEL_CURATED,
    MODEL_FULL,
    NovelAIClient,
    NovelAIError,
    build_payload,
    suppress_chroma_speckles,
)
from .routes import get_token
from .tiling import (
    ProcessedTiles,
    TilePlan,
    create_tile_plan,
    extract_tile,
    merge_processed,
    seam_band_mask,
    seam_patch_specs,
)


MODEL_LABELS = {
    "V4.5 完整版": MODEL_FULL,
    "V4.5 精选版": MODEL_CURATED,
}
SAMPLER_LABELS = {
    "欧拉祖先采样": "k_euler_ancestral",
    "欧拉采样": "k_euler",
    "DPM++ 2M": "k_dpmpp_2m",
    "DPM++ 2M 随机微分": "k_dpmpp_2m_sde",
    "DPM++ 随机微分": "k_dpmpp_sde",
    "DPM++ 2S 祖先采样": "k_dpmpp_2s_ancestral",
}
NOISE_SCHEDULE_LABELS = {
    "卡拉斯": "karras",
    "指数": "exponential",
    "多项式指数": "polyexponential",
}
MODELS = list(MODEL_LABELS) + [MODEL_FULL, MODEL_CURATED]
SAMPLERS = list(SAMPLER_LABELS) + list(SAMPLER_LABELS.values())
NOISE_SCHEDULES = list(NOISE_SCHEDULE_LABELS) + list(NOISE_SCHEDULE_LABELS.values())
DEFAULT_NEGATIVE = (
    "blurry, lowres, upscaled, artistic error, film grain, scan artifacts, worst quality, "
    "bad quality, jpeg artifacts, very displeasing, chromatic aberration, color noise, chroma noise, colored speckles, halftone, "
    "multiple views, logo, too many watermarks, negative space, blank page"
)


class _NullProgress:
    def update(self, _count: int) -> None:
        pass


def _progress(total: int):
    try:
        from comfy.utils import ProgressBar

        return ProgressBar(total)
    except Exception:
        return _NullProgress()


def _update_tile_progress(progress, completed: int, total: int, image: np.ndarray) -> None:
    """Update Tile-only progress and attach only the tile that just finished."""
    preview = Image.fromarray(
        np.clip(np.rint(image[..., :3] * 255.0), 0, 255).astype(np.uint8),
        mode="RGB",
    )
    update_absolute = getattr(progress, "update_absolute", None)
    if callable(update_absolute):
        update_absolute(completed, total, ("JPEG", preview, 768))
    else:
        progress.update(1)


def _check_interrupted() -> None:
    try:
        import comfy.model_management as model_management

        model_management.throw_exception_if_processing_interrupted()
    except ImportError:
        pass


def tensor_to_numpy(image: torch.Tensor) -> np.ndarray:
    if not isinstance(image, torch.Tensor) or image.ndim != 4:
        raise ValueError("输入必须是 ComfyUI IMAGE（B×H×W×C）。")
    if image.shape[0] != 1:
        raise ValueError("第一版只支持单张图片；请不要传入批次，以免产生意外 API 费用。")
    array = image[0].detach().cpu().float().numpy()
    if array.shape[-1] < 3:
        array = np.repeat(array[..., :1], 3, axis=-1)
    return np.ascontiguousarray(np.clip(array[..., :3], 0.0, 1.0).astype(np.float32))


def numpy_to_tensor(image: np.ndarray) -> torch.Tensor:
    return torch.from_numpy(np.ascontiguousarray(np.clip(image, 0.0, 1.0))).unsqueeze(0).float()


def derive_seed(base_seed: int, x: int, y: int, pass_name: str) -> int:
    material = f"{int(base_seed)}:{int(x)}:{int(y)}:{pass_name}".encode("utf-8")
    return int.from_bytes(hashlib.sha256(material).digest()[:4], "big")


def sampling_inputs(include_seed: bool = True) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "prompt": ("STRING", {"default": "masterpiece, 1girl", "multiline": True}),
        "negative_prompt": ("STRING", {"default": DEFAULT_NEGATIVE, "multiline": True}),
        "model": (MODELS, {"default": "V4.5 完整版"}),
        "strength": ("FLOAT", {"default": 0.28, "min": 0.0, "max": 1.0, "step": 0.01}),
        "noise": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1.0, "step": 0.01}),
        "steps": ("INT", {"default": 23, "min": 1, "max": 50}),
        "guidance": ("FLOAT", {"default": 5.0, "min": 0.0, "max": 10.0, "step": 0.1}),
        "sampler": (SAMPLERS, {"default": "欧拉祖先采样"}),
        "noise_schedule": (NOISE_SCHEDULES, {"default": "卡拉斯"}),
        "add_quality_tags": ("BOOLEAN", {"default": True}),
    }
    if include_seed:
        result["seed"] = ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFF})
    return result


def plan_inputs() -> Dict[str, Any]:
    return {
        "source_image": ("IMAGE",),
        "upscaled_image": ("IMAGE",),
        "tile_width": ("INT", {"default": 0, "min": 0, "max": 4096, "step": 64}),
        "tile_height": ("INT", {"default": 0, "min": 0, "max": 4096, "step": 64}),
        "overlap_x": ("INT", {"default": 128, "min": 0, "max": 1024, "step": 8}),
        "overlap_y": ("INT", {"default": 128, "min": 0, "max": 1024, "step": 8}),
        "blend_width": ("INT", {"default": 64, "min": 0, "max": 512, "step": 8}),
    }


def _resolve_sampling_options(model: str, sampler: str, noise_schedule: str) -> Tuple[str, str, str]:
    return (
        MODEL_LABELS.get(model, model),
        SAMPLER_LABELS.get(sampler, sampler),
        NOISE_SCHEDULE_LABELS.get(noise_schedule, noise_schedule),
    )

def _metadata_for_cache(payload: dict, x: int, y: int, pass_name: str) -> dict:
    return {
        "schema": 2,
        "pass": pass_name,
        "x": int(x),
        "y": int(y),
        "request": payload,
    }


def _process_tiles(
    plan: TilePlan,
    prompt: str,
    negative_prompt: str,
    model: str,
    strength: float,
    noise: float,
    steps: int,
    guidance: float,
    sampler: str,
    noise_schedule: str,
    add_quality_tags: bool,
    seed: int,
    use_cache: bool,
    cache_max_gb: int,
) -> ProcessedTiles:
    model, sampler, noise_schedule = _resolve_sampling_options(model, sampler, noise_schedule)
    cache = TileCache(max_bytes=int(cache_max_gb) * 1024**3)
    client = NovelAIClient(get_token, profile_provider=get_active_runtime_profile)
    progress = _progress(len(plan.specs))
    results: List[np.ndarray] = []
    api_calls = 0
    cache_hits = 0
    for completed, (spec, tile) in enumerate(zip(plan.specs, plan.tiles), start=1):
        _check_interrupted()
        tile_seed = derive_seed(seed, spec.x, spec.y, "base")
        payload = build_payload(
            prompt, negative_prompt, model, spec.width, spec.height, strength, noise,
            steps, guidance, sampler, noise_schedule, tile_seed, add_quality_tags,
        )
        key = cache.make_key(tile, _metadata_for_cache(payload, spec.x, spec.y, "base"))
        result = cache.get(key) if use_cache else None
        if result is not None:
            cache_hits += 1
        else:
            result = client.img2img(tile, payload)
            api_calls += 1
            if result.shape[:2] != (spec.height, spec.width):
                raise NovelAIError(
                    f"NovelAI 返回尺寸 {result.shape[1]}×{result.shape[0]}，"
                    f"预期 {spec.width}×{spec.height}。"
                )
            result = suppress_chroma_speckles(result)
            if use_cache:
                cache.put(key, result)
        results.append(result)
        _update_tile_progress(progress, completed, len(plan.specs), result)
    return ProcessedTiles(plan, results, api_calls, cache_hits)


def _seam_fix(
    image: np.ndarray,
    plan: TilePlan,
    prompt: str,
    negative_prompt: str,
    model: str,
    strength: float,
    noise: float,
    steps: int,
    guidance: float,
    sampler: str,
    noise_schedule: str,
    add_quality_tags: bool,
    seed: int,
    band_width: int,
    use_cache: bool,
    cache_max_gb: int,
) -> Tuple[np.ndarray, int, int, int]:
    model, sampler, noise_schedule = _resolve_sampling_options(model, sampler, noise_schedule)
    patches = seam_patch_specs(plan)
    if not patches:
        return image, 0, 0, 0
    cache = TileCache(max_bytes=int(cache_max_gb) * 1024**3)
    client = NovelAIClient(get_token, profile_provider=get_active_runtime_profile)
    progress = _progress(len(patches))
    canvas_h, canvas_w = image.shape[:2]
    color_sum = np.zeros_like(image, dtype=np.float32)
    weight_sum = np.zeros((canvas_h, canvas_w, 1), dtype=np.float32)
    api_calls = 0
    cache_hits = 0
    for completed, (orientation, seam_coordinate, spec) in enumerate(patches, start=1):
        _check_interrupted()
        tile = extract_tile(image, spec)
        tile_seed = derive_seed(seed, spec.x, spec.y, f"seam-{orientation}-{seam_coordinate}")
        payload = build_payload(
            prompt, negative_prompt, model, spec.width, spec.height, strength, noise,
            steps, guidance, sampler, noise_schedule, tile_seed, add_quality_tags,
        )
        pass_name = f"seam-{orientation}-{seam_coordinate}"
        key = cache.make_key(tile, _metadata_for_cache(payload, spec.x, spec.y, pass_name))
        result = cache.get(key) if use_cache else None
        if result is not None:
            cache_hits += 1
        else:
            result = client.img2img(tile, payload)
            api_calls += 1
            if result.shape[:2] != (spec.height, spec.width):
                raise NovelAIError("NovelAI 接缝修复图块的返回尺寸不正确。")
            result = suppress_chroma_speckles(result)
            if use_cache:
                cache.put(key, result)
        valid_h, valid_w = spec.valid_height, spec.valid_width
        mask = seam_band_mask(orientation, seam_coordinate, spec, band_width)[:valid_h, :valid_w, None]
        color_sum[spec.y : spec.y + valid_h, spec.x : spec.x + valid_w] += (
            result[:valid_h, :valid_w] * mask
        )
        weight_sum[spec.y : spec.y + valid_h, spec.x : spec.x + valid_w] += mask
        _update_tile_progress(progress, completed, len(patches), result)

    valid = weight_sum > 1e-8
    correction = np.where(valid, color_sum / np.maximum(weight_sum, 1e-8), image)
    alpha = np.clip(weight_sum, 0.0, 1.0)
    output = image * (1.0 - alpha) + correction * alpha
    return np.clip(output, 0.0, 1.0).astype(np.float32), api_calls, cache_hits, len(patches)


class NAITilePlanner:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": plan_inputs()}

    RETURN_TYPES = ("NAI_TILE_PLAN", "INT", "STRING")
    RETURN_NAMES = ("tile_plan", "planned_calls", "summary")
    FUNCTION = "plan"
    CATEGORY = "NovelAI/分块放大"

    def plan(self, source_image, upscaled_image, tile_width, tile_height, overlap_x, overlap_y, blend_width):
        plan = create_tile_plan(
            tensor_to_numpy(source_image), tensor_to_numpy(upscaled_image), tile_width, tile_height,
            overlap_x, overlap_y, blend_width,
        )
        return plan, len(plan.specs), plan.summary()


class NAIV45TileRefine:
    @classmethod
    def INPUT_TYPES(cls):
        required = {"tile_plan": ("NAI_TILE_PLAN",)}
        required.update(sampling_inputs())
        required.update({
            "use_cache": ("BOOLEAN", {"default": True}),
            "cache_max_gb": ("INT", {"default": 10, "min": 1, "max": 100}),
        })
        return {"required": required}

    RETURN_TYPES = ("NAI_PROCESSED_TILES", "STRING")
    RETURN_NAMES = ("processed_tiles", "stats")
    FUNCTION = "refine"
    CATEGORY = "NovelAI/分块放大"

    @classmethod
    def IS_CHANGED(cls, **_kwargs):
        return float("nan")

    def refine(self, tile_plan, prompt, negative_prompt, model, strength, noise, steps, guidance,
               sampler, noise_schedule, add_quality_tags, seed, use_cache, cache_max_gb):
        processed = _process_tiles(
            tile_plan, prompt, negative_prompt, model, strength, noise, steps, guidance,
            sampler, noise_schedule, add_quality_tags, seed, use_cache, cache_max_gb,
        )
        stats = f"基础图块 {len(tile_plan.specs)}；API 调用 {processed.api_calls}；缓存命中 {processed.cache_hits}"
        return processed, stats


class NAITileMerge:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"processed_tiles": ("NAI_PROCESSED_TILES",)}}

    RETURN_TYPES = ("IMAGE",)
    FUNCTION = "merge"
    CATEGORY = "NovelAI/分块放大"

    def merge(self, processed_tiles):
        return (numpy_to_tensor(merge_processed(processed_tiles)),)


class NAISeamFix:
    @classmethod
    def INPUT_TYPES(cls):
        required = {
            "image": ("IMAGE",),
            "tile_plan": ("NAI_TILE_PLAN",),
        }
        required.update(sampling_inputs())
        required.update({
            "seam_band_width": ("INT", {"default": 64, "min": 8, "max": 512, "step": 8}),
            "use_cache": ("BOOLEAN", {"default": True}),
            "cache_max_gb": ("INT", {"default": 10, "min": 1, "max": 100}),
        })
        return {"required": required}

    RETURN_TYPES = ("IMAGE", "STRING")
    RETURN_NAMES = ("image", "stats")
    FUNCTION = "fix"
    CATEGORY = "NovelAI/分块放大"

    @classmethod
    def IS_CHANGED(cls, **_kwargs):
        return float("nan")

    def fix(self, image, tile_plan, prompt, negative_prompt, model, strength, noise, steps,
            guidance, sampler, noise_schedule, add_quality_tags, seed, seam_band_width,
            use_cache, cache_max_gb):
        output, calls, hits, planned = _seam_fix(
            tensor_to_numpy(image), tile_plan, prompt, negative_prompt, model, strength, noise,
            steps, guidance, sampler, noise_schedule, add_quality_tags, seed, seam_band_width,
            use_cache, cache_max_gb,
        )
        return numpy_to_tensor(output), f"修缝图块 {planned}；API 调用 {calls}；缓存命中 {hits}"


class NAITiledRefineAllInOne:
    @classmethod
    def INPUT_TYPES(cls):
        required = plan_inputs()
        required.update(sampling_inputs())
        required.update({
            "enable_seam_fix": ("BOOLEAN", {"default": False}),
            "seam_strength": ("FLOAT", {"default": 0.16, "min": 0.0, "max": 1.0, "step": 0.01}),
            "seam_noise": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1.0, "step": 0.01}),
            "seam_band_width": ("INT", {"default": 64, "min": 8, "max": 512, "step": 8}),
            "use_cache": ("BOOLEAN", {"default": True}),
            "cache_max_gb": ("INT", {"default": 10, "min": 1, "max": 100}),
        })
        return {"required": required}

    RETURN_TYPES = ("IMAGE", "STRING")
    RETURN_NAMES = ("image", "stats")
    FUNCTION = "run"
    CATEGORY = "NovelAI/分块放大"

    @classmethod
    def IS_CHANGED(cls, **_kwargs):
        return float("nan")

    def run(self, source_image, upscaled_image, tile_width, tile_height, overlap_x, overlap_y,
            blend_width, prompt, negative_prompt, model, strength, noise, steps, guidance,
            sampler, noise_schedule, add_quality_tags, seed, enable_seam_fix, seam_strength,
            seam_noise, seam_band_width, use_cache, cache_max_gb):
        plan = create_tile_plan(
            tensor_to_numpy(source_image), tensor_to_numpy(upscaled_image), tile_width, tile_height,
            overlap_x, overlap_y, blend_width,
        )
        processed = _process_tiles(
            plan, prompt, negative_prompt, model, strength, noise, steps, guidance, sampler,
            noise_schedule, add_quality_tags, seed, use_cache, cache_max_gb,
        )
        output = merge_processed(processed)
        seam_calls = seam_hits = seam_planned = 0
        if enable_seam_fix:
            output, seam_calls, seam_hits, seam_planned = _seam_fix(
                output, plan, prompt, negative_prompt, model, seam_strength, seam_noise, steps,
                guidance, sampler, noise_schedule, add_quality_tags, seed, seam_band_width,
                use_cache, cache_max_gb,
            )
        stats = (
            f"基础计划 {len(plan.specs)}；基础 API {processed.api_calls}；基础缓存 {processed.cache_hits}；"
            f"修缝计划 {seam_planned}；修缝 API {seam_calls}；修缝缓存 {seam_hits}；"
            f"本次真实调用 {processed.api_calls + seam_calls}；彩噪抑制 已启用"
        )
        return numpy_to_tensor(output), stats


NODE_CLASS_MAPPINGS = {
    "NAITilePlanner": NAITilePlanner,
    "NAIV45TileRefine": NAIV45TileRefine,
    "NAITileMerge": NAITileMerge,
    "NAISeamFix": NAISeamFix,
    "NAITiledRefineAllInOne": NAITiledRefineAllInOne,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "NAITilePlanner": "NovelAI 分块规划",
    "NAIV45TileRefine": "NovelAI V4.5 逐块重绘",
    "NAITileMerge": "NovelAI 分块融合",
    "NAISeamFix": "NovelAI 二次接缝修复",
    "NAITiledRefineAllInOne": "NovelAI 一键分块放大",
}
