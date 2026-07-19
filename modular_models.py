from __future__ import annotations

from copy import deepcopy


MODELS = {
    "V4.5 完整版": "nai-diffusion-4-5-full",
    "V4.5 精选版": "nai-diffusion-4-5-curated",
    "V4 完整版": "nai-diffusion-4-full",
    "V4 精选版": "nai-diffusion-4-curated-preview",
    "动漫 V3": "nai-diffusion-3",
    "兽人 V3": "nai-diffusion-furry-3",
}

MODEL_LABELS = {value: key for key, value in MODELS.items()}
V45_MODELS = {MODELS["V4.5 完整版"], MODELS["V4.5 精选版"]}
V4_MODELS = V45_MODELS | {MODELS["V4 完整版"], MODELS["V4 精选版"]}
V3_MODELS = {MODELS["动漫 V3"], MODELS["兽人 V3"]}

SAMPLERS = {
    "欧拉祖先采样": "k_euler_ancestral",
    "欧拉采样": "k_euler",
    "DPM++ 2M": "k_dpmpp_2m",
    "DPM++ 2S 祖先采样": "k_dpmpp_2s_ancestral",
    "DPM++ SDE": "k_dpmpp_sde",
    "DPM2": "k_dpm_2",
    "DPM 快速": "k_dpm_fast",
    "DDIM": "ddim_v3",
}

SCHEDULES = {
    "卡拉斯": "karras",
    "指数": "exponential",
    "多项式指数": "polyexponential",
    "原生": "native",
}

RESOLUTIONS = {
    "自定义": None,
    "小型竖图 512×768": (512, 768),
    "小型横图 768×512": (768, 512),
    "普通竖图 832×1216": (832, 1216),
    "普通横图 1216×832": (1216, 832),
    "普通方图 1024×1024": (1024, 1024),
    "大型竖图 1024×1536": (1024, 1536),
    "大型横图 1536×1024": (1536, 1024),
}

UC_PRESETS = {
    "自定义": "",
    "轻度": "lowres, blurry, jpeg artifacts, worst quality, bad quality, very displeasing",
    "重度": (
        "lowres, artistic error, film grain, scan artifacts, worst quality, bad quality, "
        "jpeg artifacts, very displeasing, chromatic aberration, dithering, halftone, "
        "screentone, multiple views, logo, too many watermarks, negative space, blank page"
    ),
    "解剖与文字": (
        "lowres, blurry, bad anatomy, bad hands, malformed limbs, text, logo, watermark, signature"
    ),
}

MODEL_MODES = {"普通": "normal", "兽人数据集": "furry", "背景数据集": "background"}


def resolve_model(value: str) -> str:
    return MODELS.get(value, value)


def model_label(value: str) -> str:
    return MODEL_LABELS.get(resolve_model(value), value)


def capabilities(model: str) -> dict:
    model = resolve_model(model).replace("-inpainting", "")
    return {
        "v4": model in V4_MODELS,
        "v45": model in V45_MODELS,
        "characters": model in V4_MODELS,
        "vibes": model in V4_MODELS or model in V3_MODELS,
        "precise": model in V45_MODELS,
        "smea": model in V3_MODELS,
        "dynamic_thresholding": model in V3_MODELS,
        "prompt_mixing": model in V3_MODELS,
    }


def new_pipe(model: str) -> dict:
    return {
        "schema": 2,
        "model": resolve_model(model),
        "vibes": [],
        "precise_references": [],
        "characters": [],
    }


def clone_pipe(pipe: dict) -> dict:
    result = deepcopy(pipe or {})
    result.setdefault("schema", 2)
    result.setdefault("model", MODELS["V4.5 完整版"])
    result.setdefault("vibes", [])
    result.setdefault("precise_references", [])
    result.setdefault("characters", [])
    return result


def core_settings(resolution: str, width: int, height: int, steps: int, guidance: float,
                  sampler: str, noise_schedule: str) -> dict:
    preset = RESOLUTIONS.get(resolution)
    if preset:
        width, height = preset
    width = max(64, min(4096, int(round(width / 64)) * 64))
    height = max(64, min(4096, int(round(height / 64)) * 64))
    return {
        "width": width,
        "height": height,
        "steps": int(steps),
        "scale": float(guidance),
        "sampler": SAMPLERS.get(sampler, sampler),
        "noise_schedule": SCHEDULES.get(noise_schedule, noise_schedule),
    }


def advanced_settings(cfg_rescale: float, cfg_delay: float, decrisper: bool,
                      smea_mode: str, dynamic_thresholding: bool, add_quality_tags: bool,
                      uc_preset: str, model_mode: str, normalize_vibes: bool,
                      image_format: str) -> dict:
    return {
        "cfg_rescale": float(cfg_rescale),
        "skip_cfg_above_sigma": float(cfg_delay) if cfg_delay > 0 else None,
        "decrisper": bool(decrisper),
        "sm": smea_mode in ("SMEA", "SMEA DYN", "自动 SMEA"),
        "sm_dyn": smea_mode == "SMEA DYN",
        "auto_smea": smea_mode == "自动 SMEA",
        "dynamic_thresholding": bool(dynamic_thresholding),
        "quality": bool(add_quality_tags),
        "uc_preset": uc_preset,
        "uc_text": UC_PRESETS.get(uc_preset, ""),
        "model_mode": MODEL_MODES.get(model_mode, model_mode),
        "normalize_vibes": bool(normalize_vibes),
        "image_format": image_format,
    }


def validate_configuration(pipe: dict, core: dict, advanced: dict, action: str) -> None:
    model = resolve_model(pipe.get("model", ""))
    caps = capabilities(model)
    characters = [item for item in pipe.get("characters", []) if item.get("enabled", True)]
    vibes = [item for item in pipe.get("vibes", []) if item.get("enabled", True)]
    precise = [item for item in pipe.get("precise_references", []) if item.get("enabled", True)]
    if characters and not caps["characters"]:
        raise ValueError("所选模型不支持角色分区；请使用 V4 或 V4.5。")
    if len(characters) > 6:
        raise ValueError("角色分区最多允许 6 个角色。")
    if len(vibes) > 16:
        raise ValueError("Vibe 最多允许 16 个。")
    for vibe in vibes:
        try:
            vibe_strength = float(vibe.get("strength", 0.6))
        except (TypeError, ValueError) as exc:
            raise ValueError("Vibe 强度必须是 -1 到 1 之间的数字。") from exc
        if not -1.0 <= vibe_strength <= 1.0:
            raise ValueError("Vibe 强度必须在 -1 到 1 之间。")
    if precise and not caps["precise"]:
        raise ValueError("精准参考仅支持 V4.5 模型。")
    if vibes and precise:
        raise ValueError("NovelAI 不允许同时使用 Vibe 与精准参考。")
    if (advanced.get("sm") or advanced.get("sm_dyn") or advanced.get("auto_smea")) and not caps["smea"]:
        raise ValueError("SMEA、SMEA DYN 和自动 SMEA 仅适用于 V3 模型。")
    if advanced.get("dynamic_thresholding") and not caps["dynamic_thresholding"]:
        raise ValueError("动态阈值仅适用于 V3 模型。")
    if action in ("img2img", "infill") and core.get("sampler") in {"k_dpm_fast"}:
        raise ValueError("当前采样器不支持图生图或局部重绘。")


def generation_settings(pipe: dict, core: dict, advanced: dict, seed: int, count: int) -> dict:
    result = {
        "model": resolve_model(pipe["model"]),
        "seed": int(seed) & 0xFFFFFFFF,
        "n_samples": int(count),
    }
    result.update(deepcopy(core))
    result.update(deepcopy(advanced))
    return result
