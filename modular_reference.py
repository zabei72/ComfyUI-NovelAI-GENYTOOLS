from __future__ import annotations

import json
from copy import deepcopy
from urllib.parse import quote

import numpy as np
from PIL import Image

from .feature_cache import get_vibe, put_vibe, vibe_key
from .modular_models import V4_MODELS, capabilities, clone_pipe, resolve_model
from .modular_nodes import (
    CATEGORY_GENERATE,
    CATEGORY_REFERENCE,
    _client,
    _generate,
    _mask_numpy,
    composite_official_inpaint,
    prepare_official_inpaint_mask,
    _single_image,
)
from .vibe_export import extract_vibe_previews, save_encoded_vibe, save_pipe_vibes
from .vibe_authorization import consume_vibe_encode_authorization
from .vibe_files import list_vibe_files, safe_filename, select_vibes, vibe_directory
from .vibe_preview import image_bytes_to_tensor, save_comfy_preview


def _download_descriptor(filename: str, size: int | None = None) -> dict:
    path = vibe_directory() / safe_filename(filename)
    return {
        "filename": path.name,
        "url": f"/novelai_v2/vibes/download?name={quote(path.name)}",
        "size": int(path.stat().st_size if size is None else size),
    }


def _validated_vibe_strength(value) -> float:
    strength = float(value)
    if not -1.0 <= strength <= 1.0:
        raise ValueError("Vibe 强度必须在 -1 到 1 之间。")
    return strength

def _vibe_ui(filename: str | None, preview_image=None, preview_bytes=None, size: int | None = None) -> dict:
    images = []
    if preview_image is not None:
        images.extend(save_comfy_preview(preview_image, "NovelAI_Vibe"))
    for index, data in enumerate(preview_bytes or []):
        try:
            images.extend(save_comfy_preview(image_bytes_to_tensor(data), f"NovelAI_Vibe_{index + 1}"))
        except Exception:
            continue
    ui = {"images": images}
    if filename:
        ui["vibe_files"] = [_download_descriptor(filename, size)]
    return ui


class NAICharacterRegionEditor:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "nai_pipe": ("NAI_PIPE",),
            "core_settings": ("NAI_CORE_SETTINGS",),
            "roles_json": ("STRING", {"default": "[]", "multiline": True}),
        }}

    RETURN_TYPES = ("NAI_PIPE", "INT", "STRING")
    RETURN_NAMES = ("nai_pipe", "角色数量", "配置摘要")
    FUNCTION = "apply"
    CATEGORY = CATEGORY_REFERENCE

    def apply(self, nai_pipe, core_settings, roles_json):
        pipe = clone_pipe(nai_pipe)
        caps = capabilities(pipe["model"])
        if not caps["characters"]:
            raise ValueError("角色分区仅支持 V4、V4.5 和 V5 模型。")
        try:
            roles = json.loads(roles_json or "[]")
        except Exception as exc:
            raise ValueError("角色分区数据损坏，请在节点中重新编辑角色。") from exc
        max_characters = int(caps["max_characters"])
        if not isinstance(roles, list) or len(roles) > max_characters:
            raise ValueError(f"所选模型最多允许 {max_characters} 个角色提示。")
        characters, warnings = [], []
        for role in roles:
            if not isinstance(role, dict) or not role.get("enabled", True):
                continue
            ai_choice = bool(role.get("ai_choice", True))
            row = max(0, min(4, int(role.get("row", 2))))
            col = max(0, min(4, int(role.get("col", 2))))
            x = max(0.0, min(1.0, float(role.get("x", (col + 0.5) / 5.0))))
            y = max(0.0, min(1.0, float(role.get("y", (row + 0.5) / 5.0))))
            characters.append({
                "prompt": str(role.get("positive", "")),
                "negative_prompt": str(role.get("negative", "")),
                "enabled": True,
                "ai_choice": ai_choice,
                "x": x,
                "y": y,
            })
            if len(roles) == 1 and not ai_choice:
                warnings.append("单角色手动位置仅作为轻微位置引导")
        pipe["characters"] = characters
        width, height = int(core_settings["width"]), int(core_settings["height"])
        position_mode = "自由坐标" if caps["freeform_character_position"] else "兼容坐标"
        summary = f"{len(characters)} 个角色｜画布 {width}×{height}｜{position_mode}"
        if warnings:
            summary += "｜" + "；".join(warnings)
        return pipe, len(characters), summary


class NAIVibeFileLoader:
    @classmethod
    def INPUT_TYPES(cls):
        files = list_vibe_files()
        return {"required": {
            "nai_pipe": ("NAI_PIPE",),
            "vibe_file": (files, {"default": files[0]}),
            "bundle_item": ("STRING", {"default": "全部"}),
            "information_extracted": ("FLOAT", {"default": 0.7, "min": 0.0, "max": 1.0, "step": 0.01, "display": "slider"}),
            "strength": ("FLOAT", {"default": 0.6, "min": -1.0, "max": 1.0, "step": 0.01, "display": "slider"}),
            "enabled": ("BOOLEAN", {"default": True}),
        }}

    RETURN_TYPES = ("NAI_PIPE", "STRING")
    RETURN_NAMES = ("nai_pipe", "Vibe摘要")
    FUNCTION = "load"
    CATEGORY = CATEGORY_REFERENCE
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")

    def load(self, nai_pipe, vibe_file, bundle_item, information_extracted, strength, enabled):
        pipe = clone_pipe(nai_pipe)
        strength = _validated_vibe_strength(strength)
        if not enabled:
            return pipe, "Vibe 已禁用"
        if not capabilities(pipe["model"])["vibes"]:
            raise ValueError("V5 首发版本尚不支持 Vibe Transfer；请改用 V4.5/V4/V3。")
        if pipe.get("precise_references"):
            raise ValueError("Vibe 与精准参考不能同时使用。")
        items = select_vibes(vibe_file, bundle_item, information_extracted, strength, pipe["model"])
        if len(pipe["vibes"]) + len(items) > 16:
            raise ValueError("串联后 Vibe 数量超过 16 个。")
        pipe["vibes"].extend(items)
        path = vibe_directory() / safe_filename(vibe_file)
        previews = extract_vibe_previews(path)
        summary = f"已从 {vibe_file} 加载 {len(items)} 个 Vibe；管线共 {len(pipe['vibes'])} 个"
        if not previews:
            summary += "；此文件仅含编码或未内嵌预览图"
        return {"ui": _vibe_ui(path.name, preview_bytes=previews), "result": (pipe, summary)}


class NAIImageVibeEncoder:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "nai_pipe": ("NAI_PIPE",),
            "image": ("IMAGE",),
            "information_extracted": ("FLOAT", {"default": 0.7, "min": 0.0, "max": 1.0, "step": 0.01, "display": "slider"}),
            "strength": ("FLOAT", {"default": 0.6, "min": -1.0, "max": 1.0, "step": 0.01, "display": "slider"}),
            "use_cache": ("BOOLEAN", {"default": True}),
            "vibe_name": ("STRING", {"default": "自动（图片哈希）"}),
            "save_vibe_file": ("BOOLEAN", {"default": True}),
            "paid_encode": ("BOOLEAN", {"default": False}),
            "force_reencode": ("BOOLEAN", {"default": False}),
        }, "optional": {"mask": ("MASK",)}, "hidden": {"unique_id": "UNIQUE_ID"}}

    RETURN_TYPES = ("NAI_PIPE", "STRING")
    RETURN_NAMES = ("nai_pipe", "编码摘要")
    FUNCTION = "encode"
    CATEGORY = CATEGORY_REFERENCE
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")

    def encode(self, nai_pipe, image, information_extracted, strength, use_cache,
               vibe_name="自动（图片哈希）", save_vibe_file=True, paid_encode=False,
               force_reencode=False, mask=None, unique_id=None):
        pipe = clone_pipe(nai_pipe)
        strength = _validated_vibe_strength(strength)
        if not capabilities(pipe["model"])["vibes"]:
            raise ValueError("V5 首发版本尚不支持 Vibe 编码；本次未发送付费请求。")
        if pipe.get("precise_references"):
            raise ValueError("Vibe 与精准参考不能同时使用。")
        if len(pipe["vibes"]) >= 16:
            raise ValueError("Vibe 最多允许 16 个。")
        array = _single_image(image)
        mask_array = _mask_numpy(mask, array.shape[:2]) if mask is not None else None
        key = vibe_key(array, pipe["model"], information_extracted, mask_array)
        encoding = None if force_reencode else (get_vibe(key) if use_cache else None)
        hit = encoding is not None
        if encoding is None:
            authorized = bool(paid_encode) and (
                not unique_id or consume_vibe_encode_authorization(unique_id, force_reencode)
            )
            if not authorized:
                raise ValueError("当前图片没有匹配的 Vibe 缓存。请点击节点上的付费编码按钮后再执行。")
            encoding = _client().encode_vibe(array, information_extracted, pipe["model"], mask_array)
            if use_cache:
                put_vibe(key, encoding)
        pipe["vibes"].append({
            "name": str(vibe_name or "图片 Vibe"), "encoding": encoding,
            "information_extracted": float(information_extracted),
            "strength": float(strength), "enabled": True,
            "model": resolve_model(pipe["model"]), "image": array,
            "mask": mask_array,
        })
        filename, size = None, None
        if save_vibe_file and resolve_model(pipe["model"]) in V4_MODELS:
            filename, size = save_encoded_vibe(vibe_name, pipe["model"], encoding, array,
                                               information_extracted, strength, mask_array)
            pipe["vibes"][-1]["source"] = filename
        summary = f"图片 Vibe {'命中缓存（0 Anlas）' if hit else '已编码（官网当前通常 2 Anlas）'}；管线共 {len(pipe['vibes'])} 个"
        if filename:
            summary += f"；已保存 {filename}"
        return {"ui": _vibe_ui(filename, preview_image=image, size=size), "result": (pipe, summary)}


class NAIVibeFileSaver:
    """Save every enabled Vibe carried by an NAI_PIPE without an API call."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "nai_pipe": ("NAI_PIPE",),
            "vibe_name": ("STRING", {"default": "NovelAI-Vibes"}),
            "include_disabled": ("BOOLEAN", {"default": False}),
        }}

    RETURN_TYPES = ("NAI_PIPE", "STRING", "STRING")
    RETURN_NAMES = ("nai_pipe", "Vibe\u6587\u4ef6\u540d", "\u4fdd\u5b58\u6458\u8981")
    FUNCTION = "save"
    CATEGORY = CATEGORY_REFERENCE
    OUTPUT_NODE = True

    @classmethod
    def IS_CHANGED(cls, **_kwargs):
        return float("nan")

    def save(self, nai_pipe, vibe_name, include_disabled):
        pipe = clone_pipe(nai_pipe)
        filename, size, count = save_pipe_vibes(
            vibe_name, resolve_model(pipe["model"]), pipe.get("vibes", []),
            bool(include_disabled),
        )
        summary = (
            f"\u5df2\u4fdd\u5b58 {count} \u4e2a Vibe\uff1a{filename}\uff5c"
            f"{size / 1024:.1f} KiB\uff5c\u4e0d\u6d88\u8017 Anlas"
        )
        return {"ui": _vibe_ui(filename, size=size),
                "result": (pipe, filename, summary)}


class NAIImageToVibeFile:
    """Deprecated compatibility node; use encoder + Vibe file saver."""
    DEPRECATED = True
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "nai_pipe": ("NAI_PIPE",), "image": ("IMAGE",),
            "vibe_name": ("STRING", {"default": "自动（图片哈希）"}),
            "information_extracted": ("FLOAT", {"default": 0.7, "min": 0.0, "max": 1.0, "step": 0.01, "display": "slider"}),
            "strength": ("FLOAT", {"default": 0.6, "min": -1.0, "max": 1.0, "step": 0.01, "display": "slider"}),
            "use_cache": ("BOOLEAN", {"default": True}),
            "paid_encode": ("BOOLEAN", {"default": False}),
            "force_reencode": ("BOOLEAN", {"default": False}),
        }, "optional": {"mask": ("MASK",)}, "hidden": {"unique_id": "UNIQUE_ID"}}

    RETURN_TYPES = ("NAI_PIPE", "STRING", "STRING")
    RETURN_NAMES = ("nai_pipe", "Vibe文件名", "编码摘要")
    FUNCTION = "convert"
    CATEGORY = CATEGORY_REFERENCE

    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")

    def convert(self, nai_pipe, image, vibe_name, information_extracted, strength,
                use_cache, paid_encode, force_reencode, mask=None, unique_id=None):
        pipe = clone_pipe(nai_pipe)
        strength = _validated_vibe_strength(strength)
        model = resolve_model(pipe["model"])
        if model not in V4_MODELS:
            raise ValueError("图片转 .naiv4vibe 文件仅支持 V4 与 V4.5 模型。")
        if pipe.get("precise_references"):
            raise ValueError("Vibe 与精准参考不能同时使用。")
        if len(pipe["vibes"]) >= 16:
            raise ValueError("Vibe 最多允许 16 个；已在付费编码前停止。")
        array = _single_image(image)
        mask_array = _mask_numpy(mask, array.shape[:2]) if mask is not None else None
        key = vibe_key(array, model, information_extracted, mask_array)
        encoding = None if force_reencode else (get_vibe(key) if use_cache else None)
        hit = encoding is not None
        if encoding is None:
            authorized = bool(paid_encode) and (
                not unique_id or consume_vibe_encode_authorization(unique_id, force_reencode)
            )
            if not authorized:
                raise ValueError(
                    "当前图片没有匹配的 Vibe 缓存。请点击节点上的“编码并加载 Vibe（预计 2 Anlas）”按钮；"
                    "修改图片、模型、遮罩或信息提取量后需要重新编码。"
                )
            encoding = _client().encode_vibe(array, information_extracted, model, mask_array)
            if use_cache:
                put_vibe(key, encoding)
        filename, size = save_encoded_vibe(vibe_name, model, encoding, array,
                                           information_extracted, strength, mask_array)
        pipe["vibes"].append({
            "name": str(vibe_name or "图片 Vibe"), "encoding": encoding,
            "information_extracted": float(information_extracted), "strength": float(strength),
            "enabled": True, "source": filename,
        })
        cost = "缓存命中，0 Anlas" if hit else "已调用编码接口，官网当前通常 2 Anlas"
        summary = f"{cost}；已保存 {filename}；管线共 {len(pipe['vibes'])} 个 Vibe"
        return {"ui": _vibe_ui(filename, preview_image=image, size=size),
                "result": (pipe, filename, summary)}


class NAIPreciseReferenceApply:
    TYPES = {"角色": "character", "风格": "style", "角色与风格": "character&style",
             "服装（V5）": "costume", "角色，优先同款服装（V5）": "character_mainoutfit",
             "角色与风格，可换装（V5）": "character&style_anyoutfit"}

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "nai_pipe": ("NAI_PIPE",), "image": ("IMAGE",),
            "reference_type": (list(cls.TYPES), {"default": "角色"}),
            "strength": ("FLOAT", {"default": 1.0, "min": -5.0, "max": 5.0, "step": 0.01, "display": "slider"}),
            "fidelity": ("FLOAT", {"default": 1.0, "min": -5.0, "max": 5.0, "step": 0.01, "display": "slider"}),
            "enabled": ("BOOLEAN", {"default": True}),
        }}

    RETURN_TYPES = ("NAI_PIPE", "STRING")
    RETURN_NAMES = ("nai_pipe", "参考摘要")
    FUNCTION = "apply"
    CATEGORY = CATEGORY_REFERENCE

    def apply(self, nai_pipe, image, reference_type, strength, fidelity, enabled):
        pipe = clone_pipe(nai_pipe)
        if enabled:
            caps = capabilities(pipe["model"])
            if not caps["precise"]:
                raise ValueError("精准参考需要 V4.5 或 V5 模型。")
            if reference_type.endswith("（V5）") and not caps["v5"]:
                raise ValueError("所选服装参考选项需要 V5 模型。")
            if any(vibe.get("enabled", True) for vibe in pipe.get("vibes", [])):
                raise ValueError("精准参考与 Vibe 不能同时使用。")
            pipe["precise_references"].append({
                "image": _single_image(image), "description": self.TYPES[reference_type],
                "information_extracted": 1.0, "strength": float(strength),
                "fidelity": float(fidelity), "enabled": True,
            })
        return pipe, f"精准参考：{len(pipe['precise_references'])} 个"


class NAITextToImageSampler:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "nai_pipe": ("NAI_PIPE",), "positive": ("NAI_POSITIVE_PROMPT",),
            "negative": ("NAI_NEGATIVE_PROMPT",), "core_settings": ("NAI_CORE_SETTINGS",),
            "advanced_settings": ("NAI_ADVANCED_SETTINGS",),
            "seed": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFF}),
            "image_count": ("INT", {"default": 1, "min": 1, "max": 4, "display": "slider"}),
            "max_anlas": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 100000.0, "step": 1.0}),
        }}

    RETURN_TYPES = ("IMAGE", "STRING", "STRING")
    RETURN_NAMES = ("图像批次", "实际Seed列表", "费用与统计")
    FUNCTION = "sample"
    CATEGORY = CATEGORY_GENERATE
    @classmethod
    def IS_CHANGED(cls, **_kwargs): return float("nan")

    def sample(self, nai_pipe, positive, negative, core_settings, advanced_settings,
               seed, image_count, max_anlas):
        return _generate(nai_pipe, core_settings, advanced_settings, positive, negative,
                         seed, image_count, max_anlas)


class NAIImageToImageSampler(NAITextToImageSampler):
    @classmethod
    def INPUT_TYPES(cls):
        base = deepcopy(super().INPUT_TYPES()["required"])
        required = {"image": ("IMAGE",), **base,
                    "strength": ("FLOAT", {"default": 0.7, "min": 0.0, "max": 1.0, "step": 0.01, "display": "slider"}),
                    "noise": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1.0, "step": 0.01, "display": "slider"}),
                    "size_mode": (["保持输入尺寸", "使用核心参数尺寸"], {"default": "保持输入尺寸"})}
        return {"required": required}

    def sample(self, image, nai_pipe, positive, negative, core_settings, advanced_settings,
               seed, image_count, max_anlas, strength, noise, size_mode):
        array = _single_image(image)
        core = deepcopy(core_settings)
        if size_mode == "保持输入尺寸":
            core["width"] = max(64, int(round(array.shape[1] / 64)) * 64)
            core["height"] = max(64, int(round(array.shape[0] / 64)) * 64)
        return _generate(nai_pipe, core, advanced_settings, positive, negative,
                         seed, image_count, max_anlas, "img2img", array, None, strength, noise)


class NAIInpaintSampler(NAITextToImageSampler):
    @classmethod
    def INPUT_TYPES(cls):
        base = deepcopy(super().INPUT_TYPES()["required"])
        required = {"image": ("IMAGE",), "mask": ("MASK",), **base,
                    "strength": ("FLOAT", {"default": 1.0, "min": 0.01, "max": 1.0, "step": 0.01, "display": "slider"}),
                    "noise": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1.0, "step": 0.01, "display": "slider"}),
                    "add_original_image": ("BOOLEAN", {"default": True}),
                    "mask_expand": ("INT", {"default": 0, "min": 0, "max": 128, "step": 1, "display": "slider"}),
                    "mask_feather": ("INT", {"default": 20, "min": 0, "max": 64, "step": 1, "display": "slider"}),
                    "edge_protection": ("BOOLEAN", {"default": True})}
        return {"required": required}

    def sample(self, image, mask, nai_pipe, positive, negative, core_settings, advanced_settings,
               seed, image_count, max_anlas, strength, noise, add_original_image, mask_expand, mask_feather, edge_protection):
        array = _single_image(image)
        mask_array = _mask_numpy(mask, array.shape[:2])
        core = deepcopy(core_settings)
        core["width"] = max(64, int(round(array.shape[1] / 64)) * 64)
        core["height"] = max(64, int(round(array.shape[0] / 64)) * 64)
        request_mask = prepare_official_inpaint_mask(
            mask_array, (core["height"], core["width"]), mask_expand
        )
        request_image = array
        if array.shape[:2] != (core["height"], core["width"]):
            request_image = np.asarray(
                Image.fromarray(np.uint8(np.clip(array, 0, 1) * 255), mode="RGB").resize(
                    (core["width"], core["height"]), Image.Resampling.LANCZOS
                ),
                dtype=np.float32,
            ) / 255.0
        images, seeds, stats = _generate(
            nai_pipe, core, advanced_settings, positive, negative,
            seed, image_count, max_anlas, "infill", request_image, request_mask,
            strength, noise, False,
        )
        if add_original_image:
            images = composite_official_inpaint(
                images, request_image, request_mask, mask_feather if edge_protection else -1
            )
            stats += (
                f"｜NovelAI 官方式回贴：遮罩扩张 {int(mask_expand)}px / "
                f"潜空间膨胀 4格 / "
                f"{'软化 ' + str(max(20, int(mask_feather))) + 'px' if edge_protection else '硬边回贴'}"
            )
        stats += (
            f"｜Inpaint 强度 {float(strength):g} / "
            f"遮罩覆盖 {float((request_mask >= 0.5).mean()) * 100:.2f}% / "
            "服务端 add_original_image=false"
        )
        return images, seeds, stats
