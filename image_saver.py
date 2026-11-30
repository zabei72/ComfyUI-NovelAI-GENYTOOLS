from __future__ import annotations

import html
import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from .modular_models import clone_pipe
from .modular_nodes import CATEGORY_TOOLS, _prepare, _prompt_text


MODEL_SOURCES = {
    "nai-diffusion-4-5-full": "NovelAI Diffusion V4.5",
    "nai-diffusion-4-5-curated": "NovelAI Diffusion V4.5 B5A2A797",
    "nai-diffusion-4-full": "NovelAI Diffusion V4",
    "nai-diffusion-4-curated-preview": "NovelAI Diffusion V4 Curated",
    "nai-diffusion-3": "NovelAI Diffusion Anime V3",
    "nai-diffusion-furry-3": "NovelAI Diffusion Furry V3",
}

REQUEST_TYPES = {
    "文生图": ("generate", "PromptGenerateRequest"),
    "图生图": ("img2img", "Img2ImgRequest"),
    "局部重绘": ("infill", "NativeInfillingRequest"),
}

NAI_METADATA_KEYS = ("Description", "Software", "Source", "Generation time", "Comment")
XMP_NS = "https://novelai.net/metadata/1.0/"


def _parse_seeds(value: Any, count: int, fallback: int = 0) -> list[int]:
    values: list[Any]
    if isinstance(value, (list, tuple)):
        values = list(value)
    else:
        text = str(value or "").strip()
        try:
            parsed = json.loads(text)
            values = list(parsed) if isinstance(parsed, list) else [parsed]
        except Exception:
            values = [part for part in re.split(r"[,\s]+", text) if part]
    seeds: list[int] = []
    for item in values:
        try:
            seeds.append(int(item) & 0xFFFFFFFF)
        except (TypeError, ValueError):
            continue
    if not seeds:
        seeds = [int(fallback) & 0xFFFFFFFF]
    while len(seeds) < count:
        seeds.append((seeds[-1] + 1) & 0xFFFFFFFF)
    return seeds[:count]


def _official_comment(
    nai_pipe: dict,
    positive: dict,
    negative: dict,
    core_settings: dict,
    advanced_settings: dict,
    seed: int,
    request_kind: str,
    strength: float,
    noise: float,
) -> tuple[str, dict, str]:
    action, request_type = REQUEST_TYPES.get(request_kind, REQUEST_TYPES["文生图"])
    payload, _attachments, settings = _prepare(
        nai_pipe, core_settings, advanced_settings, positive, negative,
        seed, 1, action, strength, noise,
    )
    parameters = deepcopy(payload["parameters"])
    effective_prompt = str(payload.get("input", ""))
    effective_negative = str(parameters.get("negative_prompt", ""))

    # Multipart field names and web-UI switches are transport data, not reusable
    # generation metadata. Official downloaded images store the encoded Vibes.
    for key in (
        "params_version", "negative_prompt", "qualityToggle", "ucPreset",
        "image_format", "add_original_image", "image", "mask", "use_coords",
        "reference_image_multiple_cached", "director_reference_images", "director_reference_images_cached",
    ):
        parameters.pop(key, None)
    vibes = [item for item in clone_pipe(nai_pipe).get("vibes", []) if item.get("enabled", True)]
    if vibes:
        parameters["reference_image_multiple"] = [str(item.get("encoding", "")) for item in vibes]

    official = {
        "prompt": effective_prompt,
        "steps": int(parameters.pop("steps", settings.get("steps", 23))),
        "height": int(parameters.pop("height", settings.get("height", 1216))),
        "width": int(parameters.pop("width", settings.get("width", 832))),
        "scale": float(parameters.pop("scale", settings.get("scale", 5.0))),
        "uncond_scale": 0.0,
        "cfg_rescale": float(parameters.pop("cfg_rescale", 0.0)),
        "seed": int(seed) & 0xFFFFFFFF,
        "n_samples": 1,
        "noise_schedule": parameters.pop("noise_schedule", settings.get("noise_schedule", "karras")),
        "legacy_v3_extend": bool(parameters.pop("legacy_v3_extend", False)),
    }
    official.update(parameters)
    official.setdefault("reference_information_extracted_multiple", [])
    official.setdefault("reference_strength_multiple", [])
    official.setdefault("extra_passthrough_testing", {
        "prompt": None, "uc": None, "hide_debug_overlay": False,
        "r": 0.0, "eta": 1.0, "negative_momentum": 0.0,
    })
    official.setdefault("sampler", settings.get("sampler", "k_euler_ancestral"))
    official.setdefault("controlnet_strength", 1.0)
    official.setdefault("controlnet_model", None)
    official.setdefault("dynamic_thresholding", False)
    official.setdefault("dynamic_thresholding_percentile", 0.999)
    official.setdefault("dynamic_thresholding_mimic_scale", 10.0)
    official.setdefault("sm", False)
    official.setdefault("sm_dyn", False)
    official.setdefault("skip_cfg_above_sigma", None)
    official.setdefault("skip_cfg_below_sigma", 0.0)
    official.setdefault("lora_unet_weights", None)
    official.setdefault("lora_clip_weights", None)
    official.setdefault("deliberate_euler_ancestral_bug", False)
    official.setdefault("prefer_brownian", True)
    official.setdefault("cfg_sched_eligibility", "enable_for_post_summer_samplers")
    official.setdefault("explike_fine_detail", False)
    official.setdefault("minimize_sigma_inf", False)
    official.setdefault("uncond_per_vibe", True)
    official.setdefault("wonky_vibe_correlation", True)
    official["version"] = 1
    official["uc"] = effective_negative
    official["request_type"] = request_type
    # signed_hash is deliberately absent: only NovelAI's server can issue it.
    model = str(payload.get("model", nai_pipe.get("model", ""))).replace("-inpainting", "")
    return effective_prompt, official, MODEL_SOURCES.get(model, f"NovelAI Diffusion ({model})")


def build_nai_metadata(*args, generation_time: str = "0", **kwargs) -> dict[str, str]:
    description, comment, source = _official_comment(*args, **kwargs)
    return {
        "Description": description,
        "Software": "NovelAI",
        "Source": source,
        "Generation time": str(generation_time),
        "Comment": json.dumps(comment, ensure_ascii=False, separators=(",", ":")),
    }


def _png_info(metadata: dict[str, str], prompt=None, extra_pnginfo=None, include_workflow=False) -> PngInfo:
    info = PngInfo()
    for key in NAI_METADATA_KEYS:
        info.add_itxt(key, metadata[key])
    if include_workflow and prompt is not None:
        info.add_itxt("prompt", json.dumps(prompt, ensure_ascii=False))
    if include_workflow and extra_pnginfo:
        for key, value in extra_pnginfo.items():
            info.add_itxt(str(key), json.dumps(value, ensure_ascii=False))
    return info


def _xmp(metadata: dict[str, str]) -> bytes:
    fields = "".join(
        f"<nai:{key.replace(' ', '_')}>{html.escape(metadata[key])}</nai:{key.replace(' ', '_')}>"
        for key in NAI_METADATA_KEYS
    )
    return (
        '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>'
        '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF '
        'xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        f'<rdf:Description rdf:about="" xmlns:nai="{XMP_NS}">{fields}</rdf:Description>'
        '</rdf:RDF></x:xmpmeta><?xpacket end="w"?>'
    ).encode("utf-8")


def _webp_exif(metadata: dict[str, str]) -> bytes:
    exif = Image.Exif()
    exif[270] = metadata["Description"]
    exif[305] = metadata["Software"]
    exif[315] = metadata["Source"]
    exif[37510] = b"UNICODE\x00" + metadata["Comment"].encode("utf-8")
    return exif.tobytes()


def read_nai_metadata(image: Image.Image) -> dict[str, str]:
    result = {key: str(image.info[key]) for key in NAI_METADATA_KEYS if key in image.info}
    if image.format == "WEBP":
        exif = image.getexif()
        result.setdefault("Description", str(exif.get(270, "")))
        result.setdefault("Software", str(exif.get(305, "")))
        result.setdefault("Source", str(exif.get(315, "")))
        user_comment = exif.get(37510, b"")
        if isinstance(user_comment, bytes):
            user_comment = user_comment.removeprefix(b"UNICODE\x00").decode("utf-8", "replace")
        if user_comment:
            result.setdefault("Comment", str(user_comment))
        xmp = image.info.get("xmp", b"")
        if isinstance(xmp, bytes):
            xmp = xmp.decode("utf-8", "replace")
        for key in NAI_METADATA_KEYS:
            tag = key.replace(" ", "_")
            match = re.search(rf"<nai:{tag}>(.*?)</nai:{tag}>", str(xmp), re.DOTALL)
            if match:
                result[key] = html.unescape(match.group(1))
    return {key: value for key, value in result.items() if value != ""}


class NAIImageSaver:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "image": ("IMAGE",),
                "nai_pipe": ("NAI_PIPE",),
                "positive": ("NAI_POSITIVE_PROMPT",),
                "negative": ("NAI_NEGATIVE_PROMPT",),
                "core_settings": ("NAI_CORE_SETTINGS",),
                "advanced_settings": ("NAI_ADVANCED_SETTINGS",),
                "seed_list": ("STRING", {"default": "[0]"}),
                "request_kind": (list(REQUEST_TYPES), {"default": "文生图"}),
                "filename_prefix": ("STRING", {"default": "NovelAI/GENYTOOLS"}),
                "format_mode": (["跟随高级参数", "PNG", "WebP"], {"default": "跟随高级参数"}),
                "webp_quality": ("INT", {"default": 95, "min": 1, "max": 100, "display": "slider"}),
                "webp_lossless": ("BOOLEAN", {"default": True}),
                "include_comfy_workflow": ("BOOLEAN", {"default": False}),
                "strength": ("FLOAT", {"default": 0.7, "min": 0.0, "max": 1.0, "step": 0.01}),
                "noise": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1.0, "step": 0.01}),
            },
            "hidden": {"prompt": "PROMPT", "extra_pnginfo": "EXTRA_PNGINFO"},
        }

    RETURN_TYPES = ("IMAGE", "STRING")
    RETURN_NAMES = ("图像", "保存摘要")
    FUNCTION = "save"
    CATEGORY = CATEGORY_TOOLS
    OUTPUT_NODE = True

    def save(self, image, nai_pipe, positive, negative, core_settings, advanced_settings,
             seed_list, request_kind, filename_prefix, format_mode, webp_quality,
             webp_lossless, include_comfy_workflow, strength, noise,
             prompt=None, extra_pnginfo=None):
        if not hasattr(image, "detach") or image.ndim != 4 or image.shape[0] < 1:
            raise ValueError("NAI 图片保存器需要标准 ComfyUI IMAGE 批次。")
        _prompt_text(positive, "positive")
        _prompt_text(negative, "negative")
        batch = image.detach().cpu().float().numpy()
        seeds = _parse_seeds(seed_list, len(batch), int(core_settings.get("seed", 0)))
        requested = str(advanced_settings.get("image_format", "png")).lower()
        output_format = requested if format_mode == "跟随高级参数" else format_mode.lower()
        output_format = "webp" if output_format == "webp" else "png"

        try:
            import folder_paths
            output_dir = folder_paths.get_output_directory()
            height, width = int(batch[0].shape[0]), int(batch[0].shape[1])
            folder, name, counter, subfolder, _ = folder_paths.get_save_image_path(
                filename_prefix, output_dir, width, height,
            )
        except Exception:
            output_dir = str(Path.cwd() / "output")
            safe = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(filename_prefix).name) or "NovelAI"
            folder, name, counter, subfolder = output_dir, safe, 1, ""
        Path(folder).mkdir(parents=True, exist_ok=True)

        ui_images = []
        saved = []
        for index, (array, seed) in enumerate(zip(batch, seeds)):
            channels = 4 if array.shape[-1] >= 4 else 3
            encoded = np.uint8(np.clip(array[..., :channels], 0.0, 1.0) * 255.0 + 0.5)
            pil_image = Image.fromarray(encoded, mode="RGBA" if channels == 4 else "RGB")
            metadata = build_nai_metadata(
                nai_pipe, positive, negative, core_settings, advanced_settings,
                seed, request_kind, strength, noise,
            )
            filename = f"{name}_{counter + index:05}_.{output_format}"
            path = Path(folder) / filename
            if output_format == "png":
                pil_image.save(
                    path, format="PNG", compress_level=4,
                    pnginfo=_png_info(metadata, prompt, extra_pnginfo, include_comfy_workflow),
                )
            else:
                pil_image.save(
                    path, format="WEBP", quality=int(webp_quality), lossless=bool(webp_lossless),
                    method=6, exif=_webp_exif(metadata), xmp=_xmp(metadata),
                )
            saved.append(str(path))
            ui_images.append({"filename": filename, "subfolder": subfolder, "type": "output"})
        signature_note = "未伪造 NovelAI 服务器 signed_hash"
        summary = f"已保存 {len(saved)} 张 {output_format.upper()}｜{signature_note}｜" + "；".join(saved)
        return {"ui": {"images": ui_images}, "result": (image, summary)}


__all__ = ["NAIImageSaver", "build_nai_metadata", "read_nai_metadata"]
