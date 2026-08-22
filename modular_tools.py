from __future__ import annotations

import json

from .modular_nodes import CATEGORY_TOOLS, _client, _images_tensor, _single_image
from .nai_client import upscale_price


def _director_one(tool, image, **parameters):
    results = _client().director(tool, _single_image(image), **parameters)
    return _images_tensor([value for _name, value in results]), f"{tool} 返回 {len(results)} 张"


class NAIRemoveBackgroundV2:
    @classmethod
    def INPUT_TYPES(cls): return {"required": {"image": ("IMAGE",)}}
    RETURN_TYPES = ("IMAGE", "IMAGE", "IMAGE", "STRING")
    RETURN_NAMES = ("遮罩结果", "生成结果", "混合结果", "统计")
    FUNCTION = "run"; CATEGORY = CATEGORY_TOOLS
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")
    def run(self, image):
        results = _client().director("bg-removal", _single_image(image))
        by_name = {name.lower(): value for name, value in results}
        values = [value for _name, value in results]
        if not values:
            raise ValueError("移除背景没有返回结果。")
        def pick(term, index):
            return next((value for name, value in by_name.items() if term in name), values[min(index, len(values) - 1)])
        return (_images_tensor([pick("mask", 0)]), _images_tensor([pick("generated", 1)]),
                _images_tensor([pick("blend", 2)]), f"移除背景返回 {len(results)} 个结果")


class NAIDeclutterV2:
    @classmethod
    def INPUT_TYPES(cls): return {"required": {"image": ("IMAGE",), "keep_text_bubbles": ("BOOLEAN", {"default": False})}}
    RETURN_TYPES = ("IMAGE", "STRING"); RETURN_NAMES = ("图像", "统计")
    FUNCTION = "run"; CATEGORY = CATEGORY_TOOLS
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")
    def run(self, image, keep_text_bubbles): return _director_one("declutter-keep-bubbles" if keep_text_bubbles else "declutter", image)


class NAILineArtV2:
    @classmethod
    def INPUT_TYPES(cls): return {"required": {"image": ("IMAGE",)}}
    RETURN_TYPES = ("IMAGE", "STRING"); RETURN_NAMES = ("图像", "统计")
    FUNCTION = "run"; CATEGORY = CATEGORY_TOOLS
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")
    def run(self, image): return _director_one("lineart", image)


class NAISketchV2(NAILineArtV2):
    def run(self, image): return _director_one("sketch", image)


class NAIColorizeV2:
    @classmethod
    def INPUT_TYPES(cls): return {"required": {
        "image": ("IMAGE",), "prompt": ("STRING", {"default": "", "multiline": True}),
        "defry": ("INT", {"default": 0, "min": 0, "max": 5, "display": "slider"})}}
    RETURN_TYPES = ("IMAGE", "STRING"); RETURN_NAMES = ("图像", "统计")
    FUNCTION = "run"; CATEGORY = CATEGORY_TOOLS
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")
    def run(self, image, prompt, defry): return _director_one("colorize", image, prompt=prompt, defry=defry)


class NAIEmotionV2:
    EMOTIONS = {"自然": "neutral", "开心": "happy", "悲伤": "sad", "生气": "angry", "害怕": "scared",
                "惊讶": "surprised", "疲倦": "tired", "兴奋": "excited", "困惑": "confused", "得意": "smug"}
    @classmethod
    def INPUT_TYPES(cls): return {"required": {
        "image": ("IMAGE",), "emotion": (list(cls.EMOTIONS), {"default": "开心"}),
        "emotion_level": ("INT", {"default": 0, "min": 0, "max": 5, "display": "slider"}),
        "extra_prompt": ("STRING", {"default": "", "multiline": True})}}
    RETURN_TYPES = ("IMAGE", "STRING"); RETURN_NAMES = ("图像", "统计")
    FUNCTION = "run"; CATEGORY = CATEGORY_TOOLS
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")
    def run(self, image, emotion, emotion_level, extra_prompt):
        return _director_one(
            "emotion", image,
            prompt=f"{self.EMOTIONS[emotion]};;{extra_prompt}",
            defry=emotion_level,
        )


class NAIOfficialUpscaleV2:
    @classmethod
    def INPUT_TYPES(cls): return {"required": {
        "image": ("IMAGE",),
        "scale": (["新版固定 2×（按输入像素计费）"], {"default": "新版固定 2×（按输入像素计费）"}),
    }}
    RETURN_TYPES = ("IMAGE", "STRING"); RETURN_NAMES = ("图像", "统计")
    FUNCTION = "run"; CATEGORY = CATEGORY_TOOLS
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")
    def run(self, image, scale):
        source = _single_image(image)
        cost = upscale_price(source.shape[1], source.shape[0])
        output = _client().upscale(source)
        legacy = "｜旧版 4× 已迁移为新版 2×" if scale == "4×" else ""
        return _images_tensor([output]), (
            f"新版官方放大 2×｜预计 {cost} Anlas｜"
            f"{output.shape[1]}×{output.shape[0]}{legacy}"
        )


class NAITagSuggestionsV2:
    @classmethod
    def INPUT_TYPES(cls): return {"required": {
        "nai_pipe": ("NAI_PIPE",), "prompt": ("STRING", {"default": "1girl"}),
        "limit": ("INT", {"default": 10, "min": 1, "max": 50, "display": "slider"})}}
    RETURN_TYPES = ("STRING",); RETURN_NAMES = ("标签建议JSON",)
    FUNCTION = "run"; CATEGORY = CATEGORY_TOOLS
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")
    def run(self, nai_pipe, prompt, limit):
        return (json.dumps(_client().suggest_tags(prompt, nai_pipe["model"], limit), ensure_ascii=False),)


TOOL_OVERRIDES = {
    "NAIRemoveBackgroundV2": NAIRemoveBackgroundV2, "NAIDeclutterV2": NAIDeclutterV2,
    "NAILineArtV2": NAILineArtV2, "NAISketchV2": NAISketchV2,
    "NAIColorizeV2": NAIColorizeV2, "NAIEmotionV2": NAIEmotionV2,
    "NAIOfficialUpscaleV2": NAIOfficialUpscaleV2, "NAITagSuggestionsV2": NAITagSuggestionsV2,
}
