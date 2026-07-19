from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
import time
import uuid
import zipfile
from datetime import datetime, timezone
from typing import Callable, Dict, Iterable, List, Optional, Tuple

import numpy as np
import requests
from PIL import Image, ImageFilter

from .nai_models import (
    MODEL_V45_CURATED,
    MODEL_V45_FULL,
    UC_PRESETS,
    add_quality_suffix,
    apply_model_mode,
    base_model,
    model_capabilities,
    normalize_settings,
)


NAI_ENDPOINT = "https://image.novelai.net/ai/generate-image"
VIBE_ENDPOINT = "https://image.novelai.net/ai/encode-vibe"
DIRECTOR_ENDPOINT = "https://image.novelai.net/ai/augment-image"
UPSCALE_ENDPOINT = "https://api.novelai.net/ai/upscale"
UPSCALE_MAX_PIXELS = 1_048_576
PRICE_ENDPOINT = "https://api.novelai.net/ai/generate-image/request-price"
TAG_ENDPOINT = "https://image.novelai.net/ai/generate-image/suggest-tags"
MODEL_FULL = MODEL_V45_FULL
MODEL_CURATED = MODEL_V45_CURATED

# Values used by NovelAI's production web client for Director Tools. Inputs
# are capped just below 3 MiPixels and small inputs are enlarged to 1 MiPixel.
DIRECTOR_MAX_PIXELS = 3_145_728 - 2_000
DIRECTOR_MIN_TRIGGER_PIXELS = 1_011_712
DIRECTOR_TARGET_PIXELS = 1_048_576


# The official web client uses a random per-session HMAC key for image cache
# identifiers. The value is opaque to the API; the corresponding data is
# still included in the multipart request on first use.
_IMAGE_CACHE_HMAC_KEY = os.urandom(32)


def _decode_vibe_encoding(value: str) -> Tuple[str, bytes]:
    """Validate a downloaded/encoded Vibe and return normalized base64 + bytes."""
    encoded = "".join(str(value or "").split())
    if not encoded:
        raise NovelAIError("Vibe \u7f16\u7801\u4e3a\u7a7a\uff0c\u65e0\u6cd5\u53d1\u9001\u8bf7\u6c42\u3002")
    padded = encoded + ("=" * (-len(encoded) % 4))
    try:
        data = base64.b64decode(padded, validate=True)
    except (ValueError, TypeError) as exc:
        raise NovelAIError("Vibe \u7f16\u7801\u4e0d\u662f\u6709\u6548\u7684 Base64\uff0c\u6587\u4ef6\u53ef\u80fd\u5df2\u635f\u574f\u3002") from exc
    if not data:
        raise NovelAIError("Vibe \u7f16\u7801\u4e3a\u7a7a\uff0c\u65e0\u6cd5\u53d1\u9001\u8bf7\u6c42\u3002")
    return encoded, data


def _image_cache_key(encoded: str) -> str:
    return hmac.new(_IMAGE_CACHE_HMAC_KEY, encoded.encode("utf-8"), hashlib.sha256).hexdigest()


class NovelAIError(RuntimeError):
    pass


def image_to_png(image: np.ndarray, mode: str = "RGB") -> bytes:
    array = np.asarray(np.clip(image, 0.0, 1.0) * 255.0, dtype=np.uint8)
    if mode == "L" and array.ndim == 3:
        array = array[..., 0]
    buffer = io.BytesIO()
    Image.fromarray(array, mode=mode).save(buffer, format="PNG")
    return buffer.getvalue()


def image_to_base64(image: np.ndarray, mode: str = "RGB") -> str:
    return base64.b64encode(image_to_png(image, mode)).decode("ascii")


def prepare_director_image(image: np.ndarray) -> Tuple[str, int, int]:
    """Prepare a Director Tools image like NovelAI's current web client.

    Unlike image generation and Vibe encoding, ``/ai/augment-image`` accepts a
    JSON request containing a base64 image plus explicit width and height. The
    production client also resizes images outside the Director pixel budget.
    """
    array = np.asarray(image)
    if array.ndim != 3 or array.shape[2] < 3 or array.shape[0] < 1 or array.shape[1] < 1:
        raise NovelAIError("Director Tools 输入图片无效，必须是单张 RGB 图像。")

    source_height, source_width = int(array.shape[0]), int(array.shape[1])
    width, height = source_width, source_height
    pixels = width * height
    if pixels > DIRECTOR_MAX_PIXELS:
        scale = (DIRECTOR_MAX_PIXELS / pixels) ** 0.5
        width, height = max(1, int(width * scale)), max(1, int(height * scale))
    if width * height < DIRECTOR_MIN_TRIGGER_PIXELS:
        scale = (DIRECTOR_TARGET_PIXELS / (width * height)) ** 0.5
        width, height = max(1, int(width * scale)), max(1, int(height * scale))

    rgb = np.asarray(np.clip(array[..., :3], 0.0, 1.0) * 255.0, dtype=np.uint8)
    pil_image = Image.fromarray(rgb, mode="RGB")
    if (width, height) != (source_width, source_height):
        pil_image = pil_image.resize((width, height), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    pil_image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii"), width, height


PRECISE_REFERENCE_SIZES = ((1024, 1536), (1536, 1024), (1472, 1472))


def prepare_precise_reference_image(image: np.ndarray) -> bytes:
    """Match the official client: fit the image on the closest black reference canvas."""
    array = np.asarray(np.clip(image[..., :3], 0.0, 1.0) * 255.0, dtype=np.uint8)
    if array.ndim != 3 or array.shape[2] != 3 or not array.shape[0] or not array.shape[1]:
        raise NovelAIError("\u7cbe\u51c6\u53c2\u8003\u56fe\u7247\u65e0\u6548\u3002")
    source = Image.fromarray(array, mode="RGB")
    ratio = source.width / source.height
    target = min(PRECISE_REFERENCE_SIZES, key=lambda size: abs(size[0] / size[1] - ratio))
    target_width, target_height = target
    scale = min(target_width / source.width, target_height / source.height)
    resized_width = max(1, int(round(source.width * scale)))
    resized_height = max(1, int(round(source.height * scale)))
    resized = source.resize((resized_width, resized_height), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", target, "black")
    canvas.paste(resized, ((target_width - resized_width) // 2, (target_height - resized_height) // 2))
    buffer = io.BytesIO()
    canvas.save(buffer, format="PNG")
    return buffer.getvalue()


def decode_image_bytes(content: bytes) -> np.ndarray:
    try:
        with Image.open(io.BytesIO(content)) as image:
            return np.ascontiguousarray(np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0)
    except Exception as exc:
        raise NovelAIError("无法解码 NovelAI 返回的图片。") from exc


def decode_zip_images(content: bytes) -> List[Tuple[str, np.ndarray]]:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = sorted(
                name for name in archive.namelist()
                if name.lower().endswith((".png", ".webp")) and name.lower().startswith("image")
            )
            if not names:
                raise NovelAIError("NovelAI 返回的 ZIP 中没有图片。")
            return [(name, decode_image_bytes(archive.read(name))) for name in names]
    except zipfile.BadZipFile as exc:
        raise NovelAIError("NovelAI 返回了损坏或不兼容的 ZIP 数据。") from exc


def decode_zip_image(content: bytes) -> np.ndarray:
    return decode_zip_images(content)[0][1]


def suppress_chroma_speckles(image: np.ndarray, amount: float = 0.65) -> np.ndarray:
    """Suppress isolated colour speckles while preserving luminance and line detail."""
    rgb = np.ascontiguousarray(np.clip(image[..., :3], 0.0, 1.0).astype(np.float32))
    amount = float(np.clip(amount, 0.0, 1.0))
    if amount <= 0.0:
        return rgb
    encoded = np.asarray(np.rint(rgb * 255.0), dtype=np.uint8)
    y, cb, cr = Image.fromarray(encoded, mode="RGB").convert("YCbCr").split()
    filtered = Image.merge(
        "YCbCr", (y, cb.filter(ImageFilter.MedianFilter(3)), cr.filter(ImageFilter.MedianFilter(3)))
    ).convert("RGB")
    cleaned = np.asarray(filtered, dtype=np.float32) / 255.0
    return np.ascontiguousarray(np.clip(rgb * (1.0 - amount) + cleaned * amount, 0.0, 1.0))


def _negative_prompt(value: str, preset: str) -> str:
    addition = UC_PRESETS.get(preset, "")
    if not addition:
        return value
    return f"{value.rstrip()}, {addition}" if value.strip() else addition


def _v4_prompt(prompt: str, negative: str, characters: Iterable[dict]) -> Tuple[dict, dict]:
    positive_chars, negative_chars = [], []
    use_coords = False
    for character in [item for item in characters if item.get("enabled", True)][:6]:
        center = {"x": float(character.get("x", 0.5)), "y": float(character.get("y", 0.5))}
        use_coords = use_coords or not bool(character.get("ai_choice", True))
        positive_chars.append({"char_caption": character.get("prompt", ""), "centers": [center]})
        negative_chars.append({"char_caption": character.get("negative_prompt", ""), "centers": [center]})
    positive = {
        "caption": {"base_caption": prompt, "char_captions": positive_chars},
        "use_coords": use_coords, "use_order": True, "legacy_uc": False,
    }
    negative_v4 = {
        "caption": {"base_caption": negative, "char_captions": negative_chars},
        "use_coords": use_coords, "use_order": False, "legacy_uc": False,
    }
    return positive, negative_v4


def build_generation_payload(
    prompt: str, negative_prompt: str, settings: dict, action: str = "generate",
    strength: Optional[float] = None, noise: Optional[float] = None,
    characters: Optional[List[dict]] = None, vibes: Optional[List[dict]] = None,
    precise_references: Optional[List[dict]] = None, add_original_image: bool = True,
) -> Tuple[dict, Dict[str, bytes]]:
    settings = normalize_settings(settings)
    model = settings["model"]
    caps = model_capabilities(model)
    characters = [item for item in (characters or []) if item.get("enabled", True)]
    vibes = [item for item in (vibes or []) if item.get("enabled", True)]
    precise_references = [item for item in (precise_references or []) if item.get("enabled", True)]
    if characters and not caps["characters"]:
        raise NovelAIError("所选模型不支持多角色提示。")
    if precise_references and not caps["precise"]:
        raise NovelAIError("精准参考仅支持 NovelAI V4.5 模型。")
    for vibe in vibes:
        try:
            vibe_strength = float(vibe.get("strength", 0.6))
        except (TypeError, ValueError) as exc:
            raise NovelAIError("Vibe 强度必须是 -1 到 1 之间的数字。") from exc
        if not -1.0 <= vibe_strength <= 1.0:
            raise NovelAIError("Vibe 强度必须在 -1 到 1 之间。")
    if vibes and precise_references:
        raise NovelAIError("NovelAI 当前不允许同时使用 Vibe Transfer 与精准参考。")
    if len(characters) > 6:
        raise NovelAIError("多角色提示最多允许 6 个角色。")
    if len(vibes) > 16:
        raise NovelAIError("Vibe Transfer 最多允许 16 个参考。")

    effective_prompt = add_quality_suffix(prompt, model, bool(settings.get("quality", True)))
    effective_prompt = apply_model_mode(effective_prompt, model, settings.get("model_mode", "normal"))
    effective_negative = _negative_prompt(negative_prompt, settings.get("uc_preset", "自定义"))
    positive_v4, negative_v4 = _v4_prompt(effective_prompt, effective_negative, characters)
    parameters = {
        "params_version": 3, "width": int(settings["width"]), "height": int(settings["height"]),
        "steps": int(settings["steps"]), "scale": float(settings["scale"]),
        "seed": int(settings["seed"]) & 0xFFFFFFFF, "n_samples": int(settings["n_samples"]),
        "sampler": settings["sampler"], "noise_schedule": settings["noise_schedule"],
        "negative_prompt": effective_negative, "qualityToggle": False, "ucPreset": 0,
        "dynamic_thresholding": bool(settings.get("dynamic_thresholding", False)),
        "cfg_rescale": float(settings.get("cfg_rescale", 0.0)),
        "sm": bool(settings.get("sm", False)), "sm_dyn": bool(settings.get("sm_dyn", False)),
        "legacy_v3_extend": False, "add_original_image": bool(add_original_image),
        "image_format": settings.get("image_format", "png"),
    }
    cfg_delay = settings.get("skip_cfg_above_sigma")
    if cfg_delay is not None and float(cfg_delay) > 0:
        parameters["skip_cfg_above_sigma"] = float(cfg_delay)
    if caps["v4"]:
        parameters.update({"v4_prompt": positive_v4, "v4_negative_prompt": negative_v4, "use_coords": positive_v4["use_coords"]})
    if action in ("img2img", "infill"):
        parameters.update({
            "image": "image", "strength": float(0.7 if strength is None else strength),
            "noise": float(0.0 if noise is None else noise),
            "request_type": "NativeInfillingRequest" if action == "infill" else "Img2ImgRequest",
        })
        if action == "infill" and caps["v4"]:
            inpaint_strength = float(1.0 if strength is None else strength)
            parameters["inpaintImg2ImgStrength"] = inpaint_strength
            if abs(inpaint_strength - 1.0) > 1e-8:
                parameters["img2img"] = {
                    "strength": inpaint_strength,
                    "color_correct": True,
                }
    else:
        parameters["request_type"] = "PromptGenerateRequest"

    files: Dict[str, bytes] = {}
    if vibes:
        strengths = [float(item.get("strength", 0.6)) for item in vibes]
        if settings.get("normalize_vibes", True) and len(strengths) > 1:
            total = sum(abs(value) for value in strengths)
            if total > 1e-8:
                strengths = [value / total for value in strengths]
        parameters["reference_strength_multiple"] = strengths
        parameters["reference_information_extracted_multiple"] = [float(item.get("information_extracted", 1.0)) for item in vibes]
        parameters["normalize_reference_strength_multiple"] = bool(settings.get("normalize_vibes", True))
        cached_vibes = []
        for index, item in enumerate(vibes):
            field = f"ref_multiple_{index}"
            encoded, data = _decode_vibe_encoding(item.get("encoding", ""))
            files[field] = data
            cached_vibes.append({"cache_secret_key": _image_cache_key(encoded), "data": field})
        parameters["reference_image_multiple_cached"] = cached_vibes
    if precise_references:
        descriptions = [str(item.get("description", "character&style")) for item in precise_references]
        reference_fields = []
        for index, item in enumerate(precise_references):
            field = f"director_reference_{index}"
            files[field] = prepare_precise_reference_image(item["image"])
            reference_fields.append(field)
        parameters["director_reference_images"] = reference_fields
        parameters["director_reference_descriptions"] = [
            {"caption": {"base_caption": description, "char_captions": []}, "legacy_uc": False}
            for description in descriptions
        ]
        parameters["director_reference_information_extracted"] = [float(item.get("information_extracted", 1.0)) for item in precise_references]
        parameters["director_reference_strength_values"] = [float(item.get("strength", 1.0)) for item in precise_references]
        parameters["director_reference_secondary_strength_values"] = [1.0 - float(item.get("fidelity", 1.0)) for item in precise_references]

    return {"input": effective_prompt, "model": model, "action": action,
            "parameters": parameters, "use_new_shared_trial": True}, files


def build_payload(prompt: str, negative_prompt: str, model: str, width: int, height: int,
                  strength: float, noise: float, steps: int, guidance: float, sampler: str,
                  noise_schedule: str, seed: int, add_quality_tags: bool) -> dict:
    """0.2.0-compatible Img2Img payload builder."""
    settings = {
        "model": model, "width": width, "height": height, "steps": steps,
        "scale": guidance, "sampler": sampler, "noise_schedule": noise_schedule,
        "seed": seed, "n_samples": 1, "cfg_rescale": 0.0, "sm": False,
        "sm_dyn": False, "dynamic_thresholding": False, "quality": add_quality_tags,
        "uc_preset": "自定义", "image_format": "png", "model_mode": "normal",
    }
    return build_generation_payload(prompt, negative_prompt, settings, "img2img", strength, noise)[0]


def _safe_error(status: int, body: str) -> str:
    body = (body or "")[:800].strip()
    if status == 400:
        return f"NovelAI 拒绝了请求参数（400）：{body}"
    if status == 401:
        return "NovelAI Token 无效或已失效（401），请在 ComfyUI 设置中重新配置。"
    if status == 402:
        return "NovelAI 账户没有有效订阅或 Anlas 不足（402）。"
    if status == 429:
        return "NovelAI 请求过于频繁（429）。"
    return f"NovelAI 请求失败（HTTP {status}）：{body}"


class NovelAIClient:
    def __init__(self, token_provider: Callable[[], str], endpoint: str = NAI_ENDPOINT,
                 timeout: int = 180, max_attempts: int = 3,
                 session: Optional[requests.Session] = None,
                 sleep: Callable[[float], None] = time.sleep):
        self.token_provider = token_provider
        self.endpoint = endpoint
        self.timeout = timeout
        self.max_attempts = max(1, int(max_attempts))
        self.session = session or requests.Session()
        self.sleep = sleep

    def _headers(self) -> dict:
        token = (self.token_provider() or "").strip()
        if not token:
            raise NovelAIError("尚未配置 NovelAI Persistent API Token，请打开 ComfyUI 设置进行配置。")
        return {"Authorization": f"Bearer {token}", "x-correlation-id": uuid.uuid4().hex[:6],
                "x-initiated-at": datetime.now(timezone.utc).isoformat()}

    def _post(self, url: str, *, payload: dict, attachments: Optional[Dict[str, bytes]] = None,
              json_request: bool = False):
        headers = self._headers()
        last_error: Optional[Exception] = None
        for attempt in range(self.max_attempts):
            try:
                if json_request:
                    response = self.session.post(url, headers=headers, json=payload, timeout=self.timeout)
                else:
                    files = {name: (f"{name}.png", data, "image/png") for name, data in (attachments or {}).items()}
                    files["request"] = ("request.json", json.dumps(payload), "application/json")
                    response = self.session.post(url, headers=headers, files=files, timeout=self.timeout)
            except requests.RequestException as exc:
                last_error = exc
                if attempt + 1 >= self.max_attempts:
                    break
                self.sleep((2, 5, 10)[min(attempt, 2)])
                continue
            if response.ok:
                return response
            message = _safe_error(response.status_code, getattr(response, "text", ""))
            if response.status_code != 429 and response.status_code < 500:
                raise NovelAIError(message)
            last_error = NovelAIError(message)
            if attempt + 1 < self.max_attempts:
                self.sleep((2, 5, 10)[min(attempt, 2)])
        if isinstance(last_error, NovelAIError):
            raise last_error
        raise NovelAIError(f"连接 NovelAI 失败，已重试 {self.max_attempts} 次。") from last_error

    def generate(self, payload: dict, attachments: Optional[Dict[str, bytes]] = None) -> List[Tuple[str, np.ndarray]]:
        return decode_zip_images(self._post(self.endpoint, payload=payload, attachments=attachments).content)

    def img2img(self, image: np.ndarray, payload: dict) -> np.ndarray:
        return self.generate(payload, {"image": image_to_png(image)})[0][1]

    def encode_vibe(self, image: np.ndarray, information_extracted: float, model: str,
                    mask: Optional[np.ndarray] = None) -> str:
        payload = {"image": "image", "information_extracted": float(information_extracted),
                   "mask": "mask" if mask is not None else None, "model": base_model(model)}
        attachments = {"image": image_to_png(image)}
        if mask is not None:
            attachments["mask"] = image_to_png(mask, "L")
        response = self._post(VIBE_ENDPOINT, payload=payload, attachments=attachments)
        return base64.b64encode(response.content).decode("ascii")

    def director(self, tool: str, image: np.ndarray, **parameters) -> List[Tuple[str, np.ndarray]]:
        encoded_image, width, height = prepare_director_image(image)
        payload = {
            "req_type": tool,
            "use_new_shared_trial": True,
            "width": width,
            "height": height,
            "image": encoded_image,
            **parameters,
        }
        response = self._post(DIRECTOR_ENDPOINT, payload=payload, json_request=True)
        return decode_zip_images(response.content)

    def upscale(self, image: np.ndarray, scale: int) -> np.ndarray:
        height, width = image.shape[:2]
        if scale not in (2, 4):
            raise NovelAIError("NovelAI 官方放大仅支持 2× 或 4×。")
        if width * height > UPSCALE_MAX_PIXELS:
            raise NovelAIError(
                "NovelAI 官方放大要求输入总像素不超过 1024×1024（1,048,576 像素）。"
            )
        payload = {"image": image_to_base64(image), "height": height, "width": width, "scale": scale}
        response = self._post(UPSCALE_ENDPOINT, payload=payload, json_request=True)
        try:
            return decode_zip_image(response.content)
        except NovelAIError:
            return decode_image_bytes(response.content)

    def price(self, payload: dict) -> dict:
        return self._post(PRICE_ENDPOINT, payload=payload, json_request=True).json()

    def suggest_tags(self, prompt: str, model: str, limit: int = 10):
        payload = {"prompt": prompt, "model": base_model(model), "limit": int(limit)}
        return self._post(TAG_ENDPOINT, payload=payload, json_request=True).json()
