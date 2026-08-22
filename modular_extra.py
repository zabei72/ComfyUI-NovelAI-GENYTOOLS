from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path

from PIL import Image

from .cache import TileCache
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
from .modular_models import capabilities, clone_pipe
from .modular_nodes import (
    CATEGORY_GENERATE,
    CATEGORY_PROMPT,
    CATEGORY_TILED,
    _client,
    _generate,
    _images_tensor,
    _prepare,
    _prompt_text,
    _single_image,
)
from .nai_client import image_to_png, suppress_chroma_speckles
from .image_saver import read_nai_metadata
from .nodes import _check_interrupted, _progress, _update_tile_progress, derive_seed
from .tiling import ProcessedTiles, create_tile_plan, merge_processed


class NAIEnhanceModular:
    LEVELS = [(0.2, 0.0), (0.4, 0.0), (0.5, 0.0), (0.6, 0.0), (0.7, 0.1)]

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "image": ("IMAGE",), "nai_pipe": ("NAI_PIPE",),
            "positive": ("NAI_POSITIVE_PROMPT",), "negative": ("NAI_NEGATIVE_PROMPT",),
            "core_settings": ("NAI_CORE_SETTINGS",), "advanced_settings": ("NAI_ADVANCED_SETTINGS",),
            "mode": (["简化强度", "高级参数"], {"default": "简化强度"}),
            "magnitude": ("INT", {"default": 2, "min": 1, "max": 5, "display": "slider"}),
            "strength": ("FLOAT", {"default": 0.4, "min": 0.0, "max": 1.0, "step": 0.01, "display": "slider"}),
            "noise": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1.0, "step": 0.01, "display": "slider"}),
            "upscale_percent": ("INT", {"default": 100, "min": 100, "max": 200, "step": 5, "display": "slider"}),
            "seed": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFF}),
            "max_anlas": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 100000.0}),
            "enhance_scale": ([
                "1×", "1.5×", "2×", "Max✨（仅 V5）", "普通缩放",
            ], {"default": "1×"}),
        }}

    RETURN_TYPES = ("IMAGE", "STRING", "STRING")
    RETURN_NAMES = ("图像", "实际Seed列表", "费用与统计")
    FUNCTION = "run"
    CATEGORY = CATEGORY_GENERATE
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")

    def run(self, image, nai_pipe, positive, negative, core_settings, advanced_settings,
            mode, magnitude, strength, noise, upscale_percent, seed, max_anlas,
            enhance_scale="普通缩放"):
        array = _single_image(image)
        if mode == "简化强度":
            strength, noise = self.LEVELS[int(magnitude) - 1]
        core = deepcopy(core_settings)
        advanced = deepcopy(advanced_settings)
        advanced["enhance_request"] = True
        if enhance_scale == "Max✨（仅 V5）":
            if not capabilities(nai_pipe.get("model", ""))["max_enhance"]:
                raise ValueError("Max Enhance 仅支持 NovelAI Diffusion V5。")
            core["width"], core["height"] = int(array.shape[1]), int(array.shape[0])
            advanced["upscaled_enhance"] = True
        elif enhance_scale in {"1×", "1.5×", "2×"}:
            factor = {"1×": 1.0, "1.5×": 1.5, "2×": 2.0}[enhance_scale]
            width = int(array.shape[1] * factor)
            height = int(array.shape[0] * factor)
            if width * height > 3_145_728:
                raise ValueError("该 Enhance 倍率会超过官网 3,145,728 像素上限。")
            core["width"], core["height"] = width, height
        else:
            core["width"] = max(64, int(round(array.shape[1] * upscale_percent / 100 / 64)) * 64)
            core["height"] = max(64, int(round(array.shape[0] * upscale_percent / 100 / 64)) * 64)
        return _generate(nai_pipe, core, advanced, positive, negative,
                         seed, 1, max_anlas, "img2img", array, None, strength, noise)


class NAIVariationsModular:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "image": ("IMAGE",), "nai_pipe": ("NAI_PIPE",),
            "positive": ("NAI_POSITIVE_PROMPT",), "negative": ("NAI_NEGATIVE_PROMPT",),
            "core_settings": ("NAI_CORE_SETTINGS",), "advanced_settings": ("NAI_ADVANCED_SETTINGS",),
            "variation_count": ("INT", {"default": 4, "min": 1, "max": 4, "display": "slider"}),
            "strength": ("FLOAT", {"default": 0.35, "min": 0.0, "max": 1.0, "step": 0.01, "display": "slider"}),
            "noise": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1.0, "step": 0.01, "display": "slider"}),
            "seed": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFF}),
            "max_anlas": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 100000.0}),
        }}

    RETURN_TYPES = ("IMAGE", "STRING", "STRING")
    RETURN_NAMES = ("图像批次", "实际Seed列表", "费用与统计")
    FUNCTION = "run"
    CATEGORY = CATEGORY_GENERATE
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")

    def run(self, image, nai_pipe, positive, negative, core_settings, advanced_settings,
            variation_count, strength, noise, seed, max_anlas):
        array = _single_image(image)
        core = deepcopy(core_settings)
        core["width"] = max(64, int(round(array.shape[1] / 64)) * 64)
        core["height"] = max(64, int(round(array.shape[0] / 64)) * 64)
        return _generate(nai_pipe, core, advanced_settings, positive, negative,
                         seed, variation_count, max_anlas, "img2img", array, None, strength, noise)


class NAIModularTiledRefine:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "source_image": ("IMAGE",), "upscaled_image": ("IMAGE",),
            "nai_pipe": ("NAI_PIPE",), "positive": ("NAI_POSITIVE_PROMPT",),
            "negative": ("NAI_NEGATIVE_PROMPT",), "core_settings": ("NAI_CORE_SETTINGS",),
            "advanced_settings": ("NAI_ADVANCED_SETTINGS",),
            "tile_width": ("INT", {"default": 0, "min": 0, "max": 4096, "step": 64}),
            "tile_height": ("INT", {"default": 0, "min": 0, "max": 4096, "step": 64}),
            "overlap_x": ("INT", {"default": 128, "min": 0, "max": 1024, "step": 8}),
            "overlap_y": ("INT", {"default": 128, "min": 0, "max": 1024, "step": 8}),
            "blend_width": ("INT", {"default": 64, "min": 0, "max": 512, "step": 8}),
            "strength": ("FLOAT", {"default": 0.28, "min": 0.0, "max": 1.0, "step": 0.01, "display": "slider"}),
            "noise": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1.0, "step": 0.01, "display": "slider"}),
            "seed": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFF}),
            "chroma_cleanup": ("FLOAT", {"default": 0.65, "min": 0.0, "max": 1.0, "step": 0.05, "display": "slider"}),
            "use_cache": ("BOOLEAN", {"default": True}),
            "cache_max_gb": ("INT", {"default": 10, "min": 1, "max": 100}),
        }}

    RETURN_TYPES = ("IMAGE", "STRING")
    RETURN_NAMES = ("图像", "统计")
    FUNCTION = "run"
    CATEGORY = CATEGORY_TILED
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")

    def run(self, source_image, upscaled_image, nai_pipe, positive, negative,
            core_settings, advanced_settings, tile_width, tile_height, overlap_x,
            overlap_y, blend_width, strength, noise, seed, chroma_cleanup,
            use_cache, cache_max_gb):
        source, upscaled = _single_image(source_image), _single_image(upscaled_image)
        plan = create_tile_plan(source, upscaled, tile_width, tile_height,
                                overlap_x, overlap_y, blend_width)
        cache = TileCache(max_bytes=int(cache_max_gb) * 1024 ** 3)
        progress = _progress(len(plan.specs))
        client, results, calls, hits = _client(), [], 0, 0
        for completed, (spec, tile) in enumerate(zip(plan.specs, plan.tiles), start=1):
            _check_interrupted()
            core = deepcopy(core_settings)
            core["width"], core["height"] = spec.width, spec.height
            tile_seed = derive_seed(seed, spec.x, spec.y, "modular-v2")
            payload, attachments, _settings = _prepare(
                nai_pipe, core, advanced_settings, positive, negative,
                tile_seed, 1, "img2img", strength, noise,
            )
            attachments["image"] = image_to_png(tile)
            attachment_hashes = {
                name: hashlib.sha256(data).hexdigest()
                for name, data in attachments.items() if name != "image"
            }
            metadata = {"schema": 5, "x": spec.x, "y": spec.y, "request": payload,
                        "chroma_cleanup": float(chroma_cleanup), "attachment_hashes": attachment_hashes}
            key = cache.make_key(tile, metadata)
            value = cache.get(key) if use_cache else None
            if value is None:
                value = client.generate(payload, attachments)[0][1]
                if value.shape[:2] != (spec.height, spec.width):
                    raise ValueError(
                        f"NovelAI tile size {value.shape[1]}x{value.shape[0]} does not match "
                        f"the planned size {spec.width}x{spec.height}."
                    )
                calls += 1
                value = suppress_chroma_speckles(value, chroma_cleanup)
                if use_cache:
                    cache.put(key, value)
            else:
                hits += 1
            results.append(value)
            _update_tile_progress(progress, completed, len(plan.specs), value)
        merged = merge_processed(ProcessedTiles(plan, results, calls, hits))
        return _images_tensor([merged]), f"图块 {len(results)}｜API {calls}｜缓存 {hits}｜彩色噪点抑制 {chroma_cleanup:.2f}"


class NAIImageMetadataReaderModular:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"image_path": ("STRING", {"default": ""})}}

    RETURN_TYPES = ("NAI_POSITIVE_PROMPT", "NAI_NEGATIVE_PROMPT", "STRING")
    RETURN_NAMES = ("正面提示词", "负面提示词", "元数据JSON")
    FUNCTION = "read"
    CATEGORY = CATEGORY_PROMPT

    def read(self, image_path):
        path = Path(image_path).expanduser()
        if not path.is_file():
            raise ValueError(f"找不到图片：{path}")
        with Image.open(path) as image:
            info = dict(image.info)
            info.update(read_nai_metadata(image))
        try:
            metadata = json.loads(info.get("Comment", "{}"))
        except Exception:
            metadata = {}
        positive = metadata.get("input", metadata.get("prompt", ""))
        negative = metadata.get("negative_prompt", metadata.get("uc", ""))
        return ({"polarity": "positive", "text": positive},
                {"polarity": "negative", "text": negative},
                json.dumps({"png_info": info, "comment": metadata}, ensure_ascii=False, default=str))


DIRECTOR_AND_TOOL_NODES = {
    "NAIRemoveBackgroundV2": NAIRemoveBackground,
    "NAIDeclutterV2": NAIDeclutter,
    "NAILineArtV2": NAILineArt,
    "NAISketchV2": NAISketch,
    "NAIColorizeV2": NAIColorize,
    "NAIEmotionV2": NAIEmotion,
    "NAIOfficialUpscaleV2": NAIOfficialUpscale,
    "NAITagSuggestionsV2": NAITagSuggestions,
}
