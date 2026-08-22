from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict


MODEL_V5_FULL = "nai-diffusion-5-full"
MODEL_V5_CURATED = "nai-diffusion-5-curated"
MODEL_V45_FULL = "nai-diffusion-4-5-full"
MODEL_V45_CURATED = "nai-diffusion-4-5-curated"
MODEL_V4_FULL = "nai-diffusion-4-full"
MODEL_V4_CURATED = "nai-diffusion-4-curated-preview"
MODEL_ANIME_V3 = "nai-diffusion-3"
MODEL_FURRY_V3 = "nai-diffusion-furry-3"

MODEL_LABELS = {
    "V5 精选版": MODEL_V5_CURATED,
    "V5 完整版": MODEL_V5_FULL,
    "V4.5 完整版": MODEL_V45_FULL,
    "V4.5 精选版": MODEL_V45_CURATED,
    "V4 完整版": MODEL_V4_FULL,
    "V4 精选版": MODEL_V4_CURATED,
    "动漫 V3": MODEL_ANIME_V3,
    "兽人 V3": MODEL_FURRY_V3,
}
MODEL_IDS = list(MODEL_LABELS.values())
MODEL_OPTIONS = list(MODEL_LABELS) + MODEL_IDS

INPAINT_MODELS = {
    # V5 Curated inpainting was not available at launch. NovelAI's production
    # client deliberately routes it through V4.5 Curated inpainting.
    MODEL_V5_FULL: MODEL_V5_FULL + "-inpainting",
    MODEL_V45_FULL: MODEL_V45_FULL + "-inpainting",
    MODEL_V45_CURATED: MODEL_V45_CURATED + "-inpainting",
    MODEL_V4_FULL: MODEL_V4_FULL + "-inpainting",
    MODEL_V4_CURATED: "nai-diffusion-4-curated-inpainting",
    MODEL_ANIME_V3: "nai-diffusion-3-inpainting",
    MODEL_FURRY_V3: "nai-diffusion-furry-3-inpainting",
}

SAMPLER_LABELS = {
    "欧拉祖先采样": "k_euler_ancestral",
    "欧拉采样": "k_euler",
    "DPM2": "k_dpm_2",
    "DPM2 祖先采样": "k_dpm_2_ancestral",
    "DPM++ 2S 祖先采样": "k_dpmpp_2s_ancestral",
    "DPM++ 随机微分": "k_dpmpp_sde",
    "DPM++ 2M": "k_dpmpp_2m",
    "DPM++ 2M 随机微分": "k_dpmpp_2m_sde",
    "DPM++ 3M 随机微分": "k_dpmpp_3m_sde",
    "DPM 快速": "k_dpm_fast",
    "DPM 自适应": "k_dpm_adaptive",
    "DDIM": "ddim_v3",
    "LMS": "k_lms",
    "PLMS": "plms",
}
SAMPLER_OPTIONS = list(SAMPLER_LABELS) + list(SAMPLER_LABELS.values())

SCHEDULE_LABELS = {
    "原生": "native",
    "卡拉斯": "karras",
    "指数": "exponential",
    "多项式指数": "polyexponential",
}
SCHEDULE_OPTIONS = list(SCHEDULE_LABELS) + list(SCHEDULE_LABELS.values())

QUALITY_SUFFIXES = {
    MODEL_V5_FULL: ", very aesthetic, masterpiece, no text",
    MODEL_V5_CURATED: ", very aesthetic, masterpiece, no text",
    MODEL_V45_FULL: ", location, very aesthetic, masterpiece, no text",
    MODEL_V45_CURATED: ", location, masterpiece, no text, -0.8::feet::, rating:general",
    MODEL_V4_FULL: ", no text, best quality, very aesthetic, absurdres",
    MODEL_V4_CURATED: ", rating:general, amazing quality, very aesthetic, absurdres",
    MODEL_ANIME_V3: ", best quality, amazing quality, very aesthetic, absurdres",
    MODEL_FURRY_V3: ", {best quality}, {amazing quality}",
}

DEFAULT_NEGATIVE = (
    "blurry, lowres, upscaled, artistic error, film grain, scan artifacts, worst quality, "
    "bad quality, jpeg artifacts, very displeasing, chromatic aberration, color noise, "
    "chroma noise, colored speckles, halftone, multiple views, logo, too many watermarks"
)

UC_PRESETS = {
    "自定义": "",
    "低质量": "lowres, blurry, jpeg artifacts, worst quality, bad quality, very displeasing",
    "低质量与解剖错误": (
        "lowres, blurry, jpeg artifacts, worst quality, bad quality, very displeasing, "
        "bad anatomy, bad hands, malformed limbs"
    ),
    "仅避免文字水印": "text, logo, watermark, signature, username",
}

MODEL_MODES = {
    "普通": "normal",
    "兽人数据集": "furry",
    "背景数据集": "background",
}

CAPABILITIES: Dict[str, Dict[str, bool]] = {
    MODEL_V5_FULL: dict(v4=True, v5=True, precise=False, characters=True, vibes=False,
                        smea=False, dynamic=False, transparency=True, max_enhance=True),
    MODEL_V5_CURATED: dict(v4=True, v5=True, precise=False, characters=True, vibes=False,
                           smea=False, dynamic=False, transparency=True, max_enhance=True),
    MODEL_V45_FULL: dict(v4=True, v5=False, precise=True, characters=True, vibes=True,
                         smea=False, dynamic=False, transparency=False, max_enhance=False),
    MODEL_V45_CURATED: dict(v4=True, v5=False, precise=True, characters=True, vibes=True,
                            smea=False, dynamic=False, transparency=False, max_enhance=False),
    MODEL_V4_FULL: dict(v4=True, v5=False, precise=False, characters=True, vibes=True,
                        smea=False, dynamic=False, transparency=False, max_enhance=False),
    MODEL_V4_CURATED: dict(v4=True, v5=False, precise=False, characters=True, vibes=True,
                           smea=False, dynamic=False, transparency=False, max_enhance=False),
    MODEL_ANIME_V3: dict(v4=False, v5=False, precise=False, characters=False, vibes=True,
                         smea=True, dynamic=True, transparency=False, max_enhance=False),
    MODEL_FURRY_V3: dict(v4=False, v5=False, precise=False, characters=False, vibes=True,
                         smea=True, dynamic=True, transparency=False, max_enhance=False),
}


def resolve_model(value: str) -> str:
    return MODEL_LABELS.get(value, value)


def resolve_sampler(value: str) -> str:
    return SAMPLER_LABELS.get(value, value)


def resolve_schedule(value: str) -> str:
    return SCHEDULE_LABELS.get(value, value)


def base_model(model: str) -> str:
    model = resolve_model(model)
    for source, inpaint in INPAINT_MODELS.items():
        if model == inpaint:
            return source
    return model


def model_capabilities(model: str) -> Dict[str, bool]:
    return CAPABILITIES.get(base_model(model), CAPABILITIES[MODEL_V5_CURATED])


def inpaint_model(model: str) -> str:
    model = base_model(model)
    if model == MODEL_V5_CURATED:
        return MODEL_V45_CURATED + "-inpainting"
    if model not in INPAINT_MODELS:
        raise ValueError(f"模型 {model} 没有可用的局部重绘版本。")
    return INPAINT_MODELS[model]


def add_quality_suffix(prompt: str, model: str, enabled: bool, preset: str = "标准") -> str:
    if not enabled or preset in ("关闭", "none"):
        return prompt
    resolved = base_model(model)
    if resolved in (MODEL_V5_FULL, MODEL_V5_CURATED) and preset in ("轻量", "light"):
        return prompt.rstrip() + ", very aesthetic, amazing quality, no text"
    return prompt.rstrip() + QUALITY_SUFFIXES.get(resolved, QUALITY_SUFFIXES[MODEL_V45_FULL])


def apply_model_mode(prompt: str, model: str, mode: str) -> str:
    mode = MODEL_MODES.get(mode, mode)
    if mode == "furry" and model_capabilities(model).get("v4"):
        return "fur dataset, " + prompt
    if mode == "background" and model_capabilities(model).get("v4"):
        return "background dataset, " + prompt
    return prompt


def normalize_settings(settings: Dict[str, Any]) -> Dict[str, Any]:
    result = deepcopy(settings)
    result["model"] = resolve_model(result.get("model", MODEL_V5_CURATED))
    result["sampler"] = resolve_sampler(result.get("sampler", "k_euler_ancestral"))
    result["noise_schedule"] = resolve_schedule(result.get("noise_schedule", "karras"))
    caps = model_capabilities(result["model"])
    if caps["v4"] and result["noise_schedule"] == "native":
        result["noise_schedule"] = "karras"
    sampler = result["sampler"]
    if sampler == "k_dpm_2" and result["noise_schedule"] not in ("exponential", "polyexponential"):
        result["noise_schedule"] = "exponential"
    if sampler not in {
        "k_euler", "k_euler_ancestral", "k_dpm_2", "k_dpmpp_2s_ancestral",
        "k_dpmpp_sde", "k_dpmpp_2m", "k_dpmpp_2m_sde",
    }:
        result["noise_schedule"] = "native" if not caps["v4"] else "karras"
    if not caps["smea"]:
        result["sm"] = False
        result["sm_dyn"] = False
    if not caps["dynamic"]:
        result["dynamic_thresholding"] = False
    if result.get("sm_dyn"):
        result["sm"] = True
    result["seed"] = int(result.get("seed", 0)) & 0xFFFFFFFF
    result["n_samples"] = max(1, min(4, int(result.get("n_samples", 1))))
    return result


def default_settings() -> Dict[str, Any]:
    return {
        "model": MODEL_V5_CURATED,
        "width": 832,
        "height": 1216,
        "steps": 23,
        "scale": 7.0,
        "sampler": "k_euler_ancestral",
        "noise_schedule": "karras",
        "seed": 0,
        "n_samples": 1,
        "cfg_rescale": 0.0,
        "skip_cfg_above_sigma": None,
        "sm": False,
        "sm_dyn": False,
        "dynamic_thresholding": False,
        "quality": True,
        "quality_preset": "标准",
        "transparent_background": False,
        "uc_preset": "自定义",
        "image_format": "png",
        "model_mode": "normal",
    }
