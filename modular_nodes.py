from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import numpy as np
import torch
from PIL import Image, ImageFilter

from .account import AccountCache
from .auth_config import get_active_runtime_profile, register_cache_clearer
from .cache import TileCache
from .feature_cache import get_vibe, put_vibe, vibe_key
from .full_nodes import (
    NAIColorize,
    NAIDeclutter,
    NAIEmotion,
    NAILineArt,
    NAIOfficialUpscale,
    NAIRemoveBackground,
    NAISketch,
    NAITagSuggestions,
)
from .modular_models import (
    MODELS,
    MODEL_MODES,
    RESOLUTIONS,
    SAMPLERS,
    SCHEDULES,
    UC_PRESETS,
    V4_MODELS,
    V45_MODELS,
    advanced_settings,
    capabilities,
    clone_pipe,
    core_settings,
    generation_settings,
    model_label,
    new_pipe,
    resolve_model,
    validate_configuration,
)
from .nai_client import (
    NovelAIClient,
    NovelAIError,
    build_generation_payload,
    image_to_png,
    suppress_chroma_speckles,
)
from .prompt_tools import process_prompt
from .routes import get_token
from .tiling import ProcessedTiles, create_tile_plan, merge_processed
from .vibe_files import list_vibe_files, select_vibes


CATEGORY = "NovelAI 2.0"
CATEGORY_PROMPT = CATEGORY + "/提示词"
CATEGORY_REFERENCE = CATEGORY + "/参考与角色"
CATEGORY_GENERATE = CATEGORY + "/生成"
CATEGORY_TOOLS = CATEGORY + "/图像工具"
CATEGORY_TILED = CATEGORY + "/分块放大"

ACCOUNT = AccountCache(get_token, profile_provider=get_active_runtime_profile)
register_cache_clearer(ACCOUNT.clear)


def _client() -> NovelAIClient:
    return NovelAIClient(get_token, profile_provider=get_active_runtime_profile)


def _single_image(value: torch.Tensor) -> np.ndarray:
    if not isinstance(value, torch.Tensor) or value.ndim != 4 or value.shape[0] != 1:
        raise ValueError("该节点只接受单张输入图片，防止意外产生大量付费请求。")
    return np.ascontiguousarray(value[0].detach().cpu().float().numpy()[..., :3])


def _images_tensor(images: list[np.ndarray]) -> torch.Tensor:
    if not images:
        raise NovelAIError("NovelAI 没有返回图片。")
    if len({item.shape for item in images}) != 1:
        raise NovelAIError("返回图片尺寸不一致，无法组成 ComfyUI IMAGE 批次。")
    return torch.from_numpy(np.stack([np.clip(item, 0, 1).astype(np.float32) for item in images]))


def _mask_numpy(mask: torch.Tensor, target: tuple[int, int]) -> np.ndarray:
    if not isinstance(mask, torch.Tensor):
        raise ValueError("遮罩必须是 ComfyUI MASK。")
    value = mask.detach().cpu().float()
    if value.ndim == 3:
        value = value[0]
    elif value.ndim == 4:
        value = value[0, ..., 0]
    value = torch.nn.functional.interpolate(
        value[None, None], size=target, mode="bilinear", align_corners=False
    )[0, 0]
    return np.ascontiguousarray(np.clip(value.numpy(), 0, 1))


def expand_mask(mask: np.ndarray, pixels: int) -> np.ndarray:
    """Expand an inpaint mask so the model seam falls outside the user selection."""
    radius = max(0, min(128, int(pixels)))
    value = torch.from_numpy(np.ascontiguousarray(mask.astype(np.float32)))[None, None]
    if radius:
        value = torch.nn.functional.max_pool2d(
            value, kernel_size=radius * 2 + 1, stride=1, padding=radius
        )
    return np.ascontiguousarray(np.clip(value[0, 0].numpy(), 0, 1))


def prepare_official_inpaint_mask(
    mask: np.ndarray,
    target: tuple[int, int],
    expand: int = 0,
) -> np.ndarray:
    """Prepare a ComfyUI mask like NovelAI's production inpaint client."""
    height, width = (int(target[0]), int(target[1]))
    value = np.asarray(mask, dtype=np.float32)
    if value.ndim != 2 or not value.size:
        raise ValueError("局部重绘遮罩无效，必须连接一张 ComfyUI MASK。")
    value = np.clip(value, 0.0, 1.0)
    if float(value.max()) < 0.01:
        raise ValueError("局部重绘遮罩为空。请在遮罩编辑器中涂白需要重绘的区域。")
    if value.shape != (height, width):
        value = np.asarray(
            Image.fromarray(np.uint8(value * 255), mode="L").resize(
                (width, height), Image.Resampling.BILINEAR
            ),
            dtype=np.float32,
        ) / 255.0
    value = expand_mask(value, expand)
    latent_width = max(1, width // 8)
    latent_height = max(1, height // 8)
    latent = Image.fromarray(np.uint8(value * 255), mode="L").resize(
        (latent_width, latent_height), Image.Resampling.BILINEAR
    )
    # NovelAI's production client applies a 155/255 cut-off.
    latent_array = (np.asarray(latent, dtype=np.uint8) >= 155).astype(np.uint8) * 255
    aligned = Image.fromarray(latent_array, mode="L").resize(
        (width, height), Image.Resampling.NEAREST
    )
    result = np.asarray(aligned, dtype=np.float32) / 255.0
    if float(result.max()) < 0.5:
        raise ValueError("局部重绘遮罩在对齐 NovelAI 网格后为空，请把遮罩区域画大一些。")
    return np.ascontiguousarray(result)


def official_inpaint_blend_mask(mask: np.ndarray, feather: int = 20) -> np.ndarray:
    """Build the post-generation overlay mask used by NovelAI's web client."""
    if int(feather) < 0:
        return np.ascontiguousarray(np.clip(mask, 0.0, 1.0).astype(np.float32))
    height, width = mask.shape
    latent_width = max(1, width // 8)
    latent_height = max(1, height // 8)
    latent = Image.fromarray(np.uint8(np.clip(mask, 0, 1) * 255), mode="L").resize(
        (latent_width, latent_height), Image.Resampling.NEAREST
    )
    latent_array = np.asarray(latent, dtype=np.float32) / 255.0
    # Official client: dilate four latent pixels, scale by eight, then blur.
    value = torch.from_numpy(np.ascontiguousarray(latent_array))[None, None]
    value = torch.nn.functional.max_pool2d(value, kernel_size=9, stride=1, padding=4)
    expanded = Image.fromarray(
        np.uint8(np.clip(value[0, 0].numpy(), 0, 1) * 255), mode="L"
    ).resize((width, height), Image.Resampling.NEAREST)
    radius = max(1, int(feather), 20)
    expanded = expanded.filter(ImageFilter.GaussianBlur(radius=radius))
    return np.ascontiguousarray(np.asarray(expanded, dtype=np.float32) / 255.0)

def inpaint_feather_radius(shape: tuple[int, int], requested: int) -> int:
    """Return a resolution-aware seam width while preserving an explicit zero."""
    value = max(0, min(64, int(requested)))
    if value == 0:
        return 0
    adaptive = int(round(min(int(shape[0]), int(shape[1])) * 0.035))
    return max(value, min(64, adaptive))


def _rgb_lowpass(image: np.ndarray, radius: int) -> np.ndarray:
    encoded = np.uint8(np.clip(image, 0, 1) * 255)
    blurred = Image.fromarray(encoded, mode="RGB").filter(ImageFilter.GaussianBlur(radius=radius))
    return np.asarray(blurred, dtype=np.float32) / 255.0


def composite_inpaint_edges(
    generated: torch.Tensor,
    original: np.ndarray,
    mask: np.ndarray,
    feather: int,
) -> torch.Tensor:
    """Seamlessly blend inpaint pixels with adaptive feathering and colour matching.

    NovelAI may legitimately change low-frequency colour/lighting inside a mask.
    A narrow alpha blur alone leaves that difference visible as a coloured ring.
    The transition band is therefore scaled to the image resolution and its local
    low-frequency colour is aligned with the untouched source before compositing.
    """
    if not isinstance(generated, torch.Tensor) or generated.ndim != 4:
        raise ValueError("局部重绘返回了无效的图片批次。")
    height, width = int(generated.shape[1]), int(generated.shape[2])
    source = np.clip(original, 0, 1).astype(np.float32, copy=False)
    if source.shape[:2] != (height, width):
        source = np.asarray(
            Image.fromarray(np.uint8(source * 255), mode="RGB").resize(
                (width, height), Image.Resampling.LANCZOS
            ),
            dtype=np.float32,
        ) / 255.0
    alpha_image = Image.fromarray(np.uint8(np.clip(mask, 0, 1) * 255), mode="L")
    if alpha_image.size != (width, height):
        alpha_image = alpha_image.resize((width, height), Image.Resampling.BILINEAR)
    radius = inpaint_feather_radius((height, width), feather)
    if radius:
        alpha_image = alpha_image.filter(ImageFilter.GaussianBlur(radius=radius))
    alpha_np = np.asarray(alpha_image, dtype=np.float32) / 255.0

    generated_np = np.clip(generated.detach().cpu().float().numpy(), 0, 1)
    if radius:
        source_low = _rgb_lowpass(source, max(2, radius * 2))
        boundary = np.square(np.clip(4.0 * alpha_np * (1.0 - alpha_np), 0.0, 1.0))[..., None]
        corrected = []
        for image in generated_np:
            generated_low = _rgb_lowpass(image, max(2, radius * 2))
            corrected.append(np.clip(image + (source_low - generated_low) * boundary, 0, 1))
        generated_np = np.stack(corrected).astype(np.float32, copy=False)

    alpha = alpha_np[None, ..., None]
    output = generated_np * alpha + source[None] * (1.0 - alpha)
    return torch.from_numpy(np.ascontiguousarray(output.astype(np.float32, copy=False)))

def composite_official_inpaint(
    generated: torch.Tensor,
    original: np.ndarray,
    request_mask: np.ndarray,
    feather: int = 20,
) -> torch.Tensor:
    """Overlay the generated image using NovelAI's dilated soft mask path."""
    if not isinstance(generated, torch.Tensor) or generated.ndim != 4:
        raise ValueError("局部重绘返回了无效的图片批次。")
    height, width = int(generated.shape[1]), int(generated.shape[2])
    source = np.clip(original, 0, 1).astype(np.float32, copy=False)
    if source.shape[:2] != (height, width):
        source = np.asarray(
            Image.fromarray(np.uint8(source * 255), mode="RGB").resize(
                (width, height), Image.Resampling.LANCZOS
            ),
            dtype=np.float32,
        ) / 255.0
    mask = request_mask
    if mask.shape != (height, width):
        mask = np.asarray(
            Image.fromarray(np.uint8(np.clip(mask, 0, 1) * 255), mode="L").resize(
                (width, height), Image.Resampling.NEAREST
            ),
            dtype=np.float32,
        ) / 255.0
    alpha = official_inpaint_blend_mask(mask, feather)[None, ..., None]
    generated_np = np.clip(generated.detach().cpu().float().numpy(), 0, 1)
    output = generated_np * alpha + source[None] * (1.0 - alpha)
    return torch.from_numpy(np.ascontiguousarray(output.astype(np.float32, copy=False)))

def _prompt_text(prompt: Any, expected: str) -> str:
    if not isinstance(prompt, dict) or prompt.get("polarity") != expected:
        raise ValueError("提示词连接类型错误，请检查正面与负面提示词是否接反。")
    return str(prompt.get("text", ""))


def _append_uc(negative: str, advanced: dict) -> str:
    addition = advanced.get("uc_text", "")
    if not addition:
        return negative
    return f"{negative.rstrip()}, {addition}" if negative.strip() else addition


def _price_value(payload: Any) -> float | None:
    if isinstance(payload, (int, float)):
        return float(payload)
    if isinstance(payload, dict):
        for key in ("price", "cost", "anlas", "value"):
            if isinstance(payload.get(key), (int, float)):
                return float(payload[key])
        for value in payload.values():
            found = _price_value(value)
            if found is not None:
                return found
    return None


def _prepare(pipe: dict, core: dict, advanced: dict, positive: dict, negative: dict,
             seed: int, image_count: int, action: str, strength: float | None = None,
             noise: float | None = None, add_original_image: bool = True):
    pipe = clone_pipe(pipe)
    validate_configuration(pipe, core, advanced, action)
    count = int(image_count)
    if count < 1 or count > 4:
        raise ValueError("生成张数必须在 1 到 4 之间（NovelAI 官方单次上限）。")
    settings = generation_settings(pipe, core, advanced, seed, count)
    if advanced.get("auto_smea"):
        settings["sm"] = settings["width"] * settings["height"] > 1024 * 1024
    settings["uc_preset"] = "__custom__"
    text_positive = _prompt_text(positive, "positive")
    text_negative = _append_uc(_prompt_text(negative, "negative"), advanced)
    # The official client requests raw infill and overlays the source locally.
    request_add_original = False if action == "infill" else add_original_image
    payload, attachments = build_generation_payload(
        text_positive,
        text_negative,
        settings,
        action,
        strength,
        noise,
        pipe.get("characters"),
        pipe.get("vibes"),
        pipe.get("precise_references"),
        request_add_original,
    )
    # The 1.0 compatibility normalizer capped this value at four. NovelAI 2.0
    # validates against the price endpoint and supports the official 1-4 range.
    payload["parameters"]["n_samples"] = count
    payload["parameters"]["decrisper"] = bool(advanced.get("decrisper", False))
    return payload, attachments, settings


def _generate(pipe: dict, core: dict, advanced: dict, positive: dict, negative: dict,
              seed: int, image_count: int, max_anlas: float, action: str = "generate",
              image: np.ndarray | None = None, mask: np.ndarray | None = None,
              strength: float | None = None, noise: float | None = None,
              add_original_image: bool = True):
    payload, attachments, settings = _prepare(
        pipe, core, advanced, positive, negative, seed, image_count, action,
        strength, noise, add_original_image,
    )
    if image is not None:
        attachments["image"] = image_to_png(image)
    if mask is not None:
        attachments["mask"] = image_to_png(mask, "L")
        payload["parameters"]["mask"] = "mask"
    client = _client()
    price = None
    try:
        price = _price_value(client.price(payload))
    except Exception:
        if float(max_anlas) > 0:
            raise NovelAIError("无法取得官方费用预估；由于设置了费用上限，本次请求已停止。")
    if float(max_anlas) > 0 and price is not None and price > float(max_anlas):
        raise NovelAIError(f"预计消耗 {price:g} Anlas，超过本次上限 {float(max_anlas):g}，请求未发送。")
    results = client.generate(payload, attachments)
    images = [item for _name, item in results]
    seeds = [((int(seed) + index) & 0xFFFFFFFF) for index in range(len(images))]
    ACCOUNT.clear()
    try:
        balance = ACCOUNT.get(force=True).get("summary", "")
    except Exception:
        balance = "积分刷新失败，可在模型加载器手动刷新"
    stats = (
        f"模型：{model_label(settings['model'])}｜返回：{len(images)} 张｜"
        f"预计费用：{'未知' if price is None else f'{price:g} Anlas'}｜{balance}"
    )
    return _images_tensor(images), json.dumps(seeds, ensure_ascii=False), stats


class NAIModelLoader:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"model": (list(MODELS), {"default": "V5 精选版"})}}

    RETURN_TYPES = ("NAI_PIPE", "STRING")
    RETURN_NAMES = ("nai_pipe", "积分与订阅")
    FUNCTION = "load"
    CATEGORY = CATEGORY

    def load(self, model):
        try:
            summary = ACCOUNT.get().get("summary", "积分信息不可用")
        except Exception as exc:
            summary = str(exc)
        return new_pipe(model), summary


class NAIPositivePrompt:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"text": ("STRING", {"default": "1girl, masterpiece", "multiline": True})}}

    RETURN_TYPES = ("NAI_POSITIVE_PROMPT",)
    RETURN_NAMES = ("正面提示词",)
    FUNCTION = "build"
    CATEGORY = CATEGORY_PROMPT

    def build(self, text):
        return ({"polarity": "positive", "text": text},)


class NAINegativePrompt:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"text": ("STRING", {"default": "", "multiline": True})}}

    RETURN_TYPES = ("NAI_NEGATIVE_PROMPT",)
    RETURN_NAMES = ("负面提示词",)
    FUNCTION = "build"
    CATEGORY = CATEGORY_PROMPT

    def build(self, text):
        return ({"polarity": "negative", "text": text},)


class _PromptJoin:
    POLARITY = "positive"
    TYPE = "NAI_POSITIVE_PROMPT"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"a": (cls.TYPE,), "b": (cls.TYPE,),
                             "separator": ("STRING", {"default": ", "})}}

    FUNCTION = "join"
    CATEGORY = CATEGORY_PROMPT

    def join(self, a, b, separator):
        return ({"polarity": self.POLARITY, "text": _prompt_text(a, self.POLARITY) + separator + _prompt_text(b, self.POLARITY)},)


class NAIPositivePromptJoin(_PromptJoin):
    RETURN_TYPES = ("NAI_POSITIVE_PROMPT",)
    RETURN_NAMES = ("正面提示词",)


class NAINegativePromptJoin(_PromptJoin):
    POLARITY = "negative"
    TYPE = "NAI_NEGATIVE_PROMPT"
    RETURN_TYPES = ("NAI_NEGATIVE_PROMPT",)
    RETURN_NAMES = ("负面提示词",)


class _PromptProcessor:
    POLARITY = "positive"
    TYPE = "NAI_POSITIVE_PROMPT"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "prompt": (cls.TYPE,),
            "chunks_json": ("STRING", {"default": "{}", "multiline": True}),
            "seed": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFF}),
            "render_text": ("STRING", {"default": ""}),
        }}

    FUNCTION = "process"
    CATEGORY = CATEGORY_PROMPT

    def process(self, prompt, chunks_json, seed, render_text):
        value, summary = process_prompt(_prompt_text(prompt, self.POLARITY), chunks_json, seed, render_text)
        return {"polarity": self.POLARITY, "text": value}, summary


class NAIPositivePromptProcessor(_PromptProcessor):
    RETURN_TYPES = ("NAI_POSITIVE_PROMPT", "STRING")
    RETURN_NAMES = ("正面提示词", "摘要")


class NAINegativePromptProcessor(_PromptProcessor):
    POLARITY = "negative"
    TYPE = "NAI_NEGATIVE_PROMPT"
    RETURN_TYPES = ("NAI_NEGATIVE_PROMPT", "STRING")
    RETURN_NAMES = ("负面提示词", "摘要")


class NAICoreSettings:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "resolution": (list(RESOLUTIONS), {"default": "普通竖图 832×1216"}),
            "width": ("INT", {"default": 832, "min": 64, "max": 4096, "step": 64, "display": "slider"}),
            "height": ("INT", {"default": 1216, "min": 64, "max": 4096, "step": 64, "display": "slider"}),
            "steps": ("INT", {"default": 23, "min": 1, "max": 50, "display": "slider"}),
            "guidance": ("FLOAT", {"default": 7.0, "min": 0.0, "max": 10.0, "step": 0.1, "display": "slider"}),
            "sampler": (list(SAMPLERS), {"default": "欧拉祖先采样"}),
            "noise_schedule": (list(SCHEDULES), {"default": "卡拉斯"}),
        }}

    RETURN_TYPES = ("NAI_CORE_SETTINGS", "STRING")
    RETURN_NAMES = ("核心参数", "尺寸摘要")
    FUNCTION = "build"
    CATEGORY = CATEGORY_GENERATE

    def build(self, resolution, width, height, steps, guidance, sampler, noise_schedule):
        result = core_settings(resolution, width, height, steps, guidance, sampler, noise_schedule)
        return result, f"{result['width']}×{result['height']}｜{result['steps']} 步｜Guidance {result['scale']:g}"


class NAIAdvancedSettings:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "cfg_rescale": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1.0, "step": 0.01, "display": "slider"}),
            "cfg_delay": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 10.0, "step": 0.05, "display": "slider"}),
            "decrisper": ("BOOLEAN", {"default": False}),
            "smea_mode": (["关闭", "自动 SMEA", "SMEA", "SMEA DYN"], {"default": "关闭"}),
            "dynamic_thresholding": ("BOOLEAN", {"default": False}),
            "add_quality_tags": ("BOOLEAN", {"default": True}),
            "uc_preset": (list(UC_PRESETS), {"default": "自定义"}),
            "model_mode": (list(MODEL_MODES), {"default": "普通"}),
            "normalize_vibes": ("BOOLEAN", {"default": True}),
            "image_format": (["png", "webp"], {"default": "png"}),
            "quality_preset": (["标准", "轻量", "关闭"], {"default": "标准"}),
            "transparent_background": ("BOOLEAN", {"default": False}),
        }}

    RETURN_TYPES = ("NAI_ADVANCED_SETTINGS",)
    RETURN_NAMES = ("高级参数",)
    FUNCTION = "build"
    CATEGORY = CATEGORY_GENERATE

    def build(self, cfg_rescale, cfg_delay, decrisper, smea_mode, dynamic_thresholding,
              add_quality_tags, uc_preset, model_mode, normalize_vibes, image_format,
              quality_preset="标准", transparent_background=False):
        return (advanced_settings(cfg_rescale, cfg_delay, decrisper, smea_mode,
                                  dynamic_thresholding, add_quality_tags, uc_preset,
                                  model_mode, normalize_vibes, image_format,
                                  quality_preset, transparent_background),)



