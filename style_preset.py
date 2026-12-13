"""NAI 风格预设（浪白 NovelAI Studio）：把软件里的「风格提示词预设」引进 ComfyUI。

软件把风格存在 %APPDATA%\\novelai-image-desktop\\novelai-image-desktop.json 的
settings.stylePromptPresets 里，预览图放在
%APPDATA%\\novelai-image-desktop\\style-prompt-previews\\<预设ID>\\ 。

本包提供：
  * 节点「NAI 风格预设（浪白）」   —— 下拉选风格，输出正向提示词
  * 节点「NAI 风格预设清单（浪白）」 —— 把整个风格库导成文本
  * 节点「NAI 风格预览图（浪白）」   —— 把该风格的预览图当 IMAGE 输出
  * 前端扩展：节点上直接显示 3x3 缩略图，跟软件里一样

每次读取都按文件修改时间缓存，所以在软件里增删改风格后，ComfyUI 刷新页面即可同步。
"""

import json
import os
from urllib.parse import quote

import numpy as np
import torch
from PIL import Image

CATEGORY = "NovelAI 2.0/风格"

USER_DATA = os.path.join(
    os.environ.get("APPDATA", os.path.expanduser("~")),
    "novelai-image-desktop",
)
STUDIO_SETTINGS = os.path.join(USER_DATA, "novelai-image-desktop.json")
PREVIEW_ROOT = os.path.join(USER_DATA, "style-prompt-previews")

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
MAX_PREVIEW = 9
EMPTY_CHOICE = "（风格库为空或未找到软件配置）"

_cache = {"mtime": None, "options": None, "entries": {}}


def _as_float(value):
    """安全将排序数值字段转为 float，缺失或非法时返回 None。"""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _sort_presets(presets, sort_mode="custom", groups=None):
    """按浪白软件的分组顺序（stylePromptPresetGroups）与排序方式重排预设列表。"""
    group_list = groups if isinstance(groups, list) else []
    group_rank = {
        str(g).strip(): idx
        for idx, g in enumerate(group_list)
        if isinstance(g, str) and g.strip()
    }
    fallback_group_rank = len(group_rank)

    indexed = []
    for orig_idx, preset in enumerate(presets or []):
        if not isinstance(preset, dict) or not preset.get("prompt"):
            continue
        group = (preset.get("group") or "Default").strip()
        g_rank = group_rank.get(group, fallback_group_rank)
        indexed.append((orig_idx, g_rank, preset))

    mode = str(sort_mode or "custom").strip().lower()

    if mode in ("usage", "usagecount", "mostused", "most_used"):
        indexed.sort(key=lambda item: (
            item[1],
            -(_as_float(item[2].get("usageCount")) or 0.0),
            item[0],
        ))
    elif mode == "rating":
        indexed.sort(key=lambda item: (
            item[1],
            -(_as_float(item[2].get("rating")) or 0.0),
            item[0],
        ))
    elif mode in ("name", "name_asc"):
        indexed.sort(key=lambda item: (
            item[1],
            str(item[2].get("name") or "未命名").strip().lower(),
            item[0],
        ))
    elif mode in ("newest", "created_desc", "createdat"):
        # Timsort 稳定排序：先按创建时间降序（同时间按原索引升序），再按分组升序
        indexed.sort(key=lambda item: item[0])
        indexed.sort(key=lambda item: str(item[2].get("createdAt") or ""), reverse=True)
        indexed.sort(key=lambda item: item[1])
    elif mode in ("oldest", "created_asc"):
        indexed.sort(key=lambda item: (
            item[1],
            str(item[2].get("createdAt") or ""),
            item[0],
        ))
    else:
        def _custom_key(item):
            orig_idx, g_rank, preset = item
            order = _as_float(preset.get("sortOrder"))
            return (g_rank, 0 if order is not None else 1, order if order is not None else 0.0, orig_idx)

        indexed.sort(key=_custom_key)

    return [item[2] for item in indexed]


def _read_presets():
    """读取风格预设，按 settings 文件修改时间缓存。"""
    try:
        stamp = os.path.getmtime(STUDIO_SETTINGS)
    except OSError:
        _cache.update({"mtime": None, "options": [EMPTY_CHOICE], "entries": {}})
        return _cache["options"]

    if _cache["mtime"] == stamp and _cache["options"] is not None:
        return _cache["options"]

    try:
        with open(STUDIO_SETTINGS, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        settings = data.get("settings") or {}
        presets = settings.get("stylePromptPresets") or []
        groups = settings.get("stylePromptPresetGroups") or []
        sort_mode = settings.get("stylePromptPresetSort") or "custom"
    except (OSError, ValueError):
        presets, groups, sort_mode = [], [], "custom"

    presets = _sort_presets(presets, sort_mode=sort_mode, groups=groups)

    options, entries, used = [], {}, set()
    for preset in presets:
        if not isinstance(preset, dict) or not preset.get("prompt"):
            continue
        name = (preset.get("name") or "未命名").strip()
        group = (preset.get("group") or "Default").strip()
        label = f"{group} / {name}"
        if label in used:
            label = f"{label} #{str(preset.get('id', ''))[:6]}"
        used.add(label)
        options.append(label)
        entries[label] = {
            "id": str(preset.get("id") or ""),
            "name": name,
            "group": group,
            "prompt": str(preset["prompt"]),
            "rating": preset.get("rating", 0),
            "usageCount": preset.get("usageCount", 0),
            "previewImages": preset.get("previewImages") or [],
        }

    if not options:
        options = [EMPTY_CHOICE]

    _cache.update({"mtime": stamp, "options": options, "entries": entries})
    return options


def _entries():
    _read_presets()
    return _cache["entries"]


def _preset_directory(preset_id):
    """只允许访问风格预览根目录下的子目录。"""
    safe = "".join(ch for ch in preset_id if ch.isalnum() or ch in "-_")
    if not safe:
        return None
    path = os.path.join(PREVIEW_ROOT, safe)
    if not os.path.isdir(path):
        return None
    return path


def _preview_files(preset_id):
    """按 manifest 顺序返回 [(文件名, 绝对路径)]，最多 9 张。"""
    directory = _preset_directory(preset_id)
    if directory is None:
        return []

    ordered, seen = [], set()
    manifest = os.path.join(directory, "manifest.json")
    try:
        with open(manifest, "r", encoding="utf-8") as handle:
            rows = (json.load(handle) or {}).get("images") or []
        for row in rows:
            hint = str((row or {}).get("filePath") or "")
            stem = os.path.splitext(os.path.basename(hint))[0]
            if not stem:
                continue
            for name in os.listdir(directory):
                base, ext = os.path.splitext(name)
                if base == stem and ext.lower() in IMAGE_EXTS and name not in seen:
                    ordered.append(name)
                    seen.add(name)
                    break
    except (OSError, ValueError):
        pass

    for name in sorted(os.listdir(directory), key=lambda n: n.lower()):
        if name in seen:
            continue
        if os.path.splitext(name)[1].lower() in IMAGE_EXTS:
            ordered.append(name)
            seen.add(name)

    return [(name, os.path.join(directory, name)) for name in ordered[:MAX_PREVIEW]]


class NAIStylePreset:
    """从浪白 NovelAI Studio 的风格库里取一条风格提示词。"""

    @classmethod
    def INPUT_TYPES(cls):
        options = _read_presets()
        return {
            "required": {
                "风格": (options, {
                    "default": options[0],
                    "tooltip": "来自软件「角色与风格 → 风格」里的预设；软件里改完，刷新页面即可",
                }),
                "整体权重": ("FLOAT", {
                    "default": 1.0, "min": 0.0, "max": 2.0, "step": 0.05,
                    "tooltip": "1.0 = 原样输出；其它值会包成 N::风格:: 的权重语法",
                }),
                "分隔符": ("STRING", {
                    "default": ", ",
                    "tooltip": "接上正文提示词时用的连接符",
                }),
            },
            "optional": {
                "正文提示词": ("NAI_POSITIVE_PROMPT", {
                    "tooltip": "可选：把风格拼在它前面，输出拼好的正向提示词",
                }),
            },
        }

    RETURN_TYPES = ("NAI_POSITIVE_PROMPT", "STRING", "STRING")
    RETURN_NAMES = ("正向提示词", "风格文本", "风格名")
    FUNCTION = "build"
    CATEGORY = CATEGORY

    def build(self, 风格, 整体权重=1.0, 分隔符=", ", 正文提示词=None):
        entry = _entries().get(风格)
        if entry is None:
            raise ValueError(
                f"找不到风格「{风格}」。请在浪白 NovelAI Studio 里先保存，或在 ComfyUI 里刷新页面。"
            )

        style_text = entry["prompt"].strip()
        if abs(整体权重 - 1.0) > 1e-6:
            style_text = f"{整体权重:g}::{style_text}::"

        if 正文提示词:
            body = 正文提示词.get("text", "") if isinstance(正文提示词, dict) else str(正文提示词)
            body = body.strip()
            if body:
                # 风格串自己结尾带逗号时不再重复加分隔符，避免出现 ",,"
                joiner = "" if style_text.endswith((",", "，")) else 分隔符
                style_text = f"{style_text}{joiner}{body}"

        return ({"polarity": "positive", "text": style_text}, style_text, entry["name"])


class NAIStylePresetImages:
    """把某条风格的预览图读成 IMAGE 批次，可直接预览或当参考图用。"""

    @classmethod
    def INPUT_TYPES(cls):
        options = _read_presets()
        return {
            "required": {
                "风格": (options, {"default": options[0]}),
                "最长边": ("INT", {
                    "default": 1024, "min": 64, "max": 4096, "step": 64,
                    "tooltip": "所有预览图会等比缩放到这个尺寸内，再拼成批次",
                }),
            },
        }

    RETURN_TYPES = ("IMAGE", "INT")
    RETURN_NAMES = ("预览图", "张数")
    FUNCTION = "load"
    CATEGORY = CATEGORY

    def load(self, 风格, 最长边=1024):
        entry = _entries().get(风格)
        if entry is None:
            raise ValueError(f"找不到风格「{风格}」，请刷新页面或先在软件里保存。")

        files = _preview_files(entry["id"])
        if not files:
            empty = torch.zeros((1, 64, 64, 3), dtype=torch.float32)
            return (empty, 0)

        frames = []
        for _, path in files:
            try:
                image = Image.open(path).convert("RGB")
            except OSError:
                continue
            image.thumbnail((最长边, 最长边), Image.LANCZOS)
            frames.append(np.asarray(image).astype(np.float32) / 255.0)

        if not frames:
            empty = torch.zeros((1, 64, 64, 3), dtype=torch.float32)
            return (empty, 0)

        # 批次要求同尺寸：统一到第一张的尺寸
        height, width = frames[0].shape[:2]
        aligned = []
        for frame in frames:
            if frame.shape[:2] != (height, width):
                frame = np.asarray(
                    Image.fromarray((frame * 255).astype(np.uint8)).resize((width, height), Image.LANCZOS)
                ).astype(np.float32) / 255.0
            aligned.append(frame)

        return (torch.from_numpy(np.stack(aligned, axis=0)), len(aligned))


class NAIStylePresetList:
    """把风格库整个列成文本，方便查看/批量复制。"""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "格式": (["名称<TAB>提示词", "只看名称"], {"default": "名称<TAB>提示词"}),
            },
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("清单",)
    FUNCTION = "dump"
    CATEGORY = CATEGORY
    OUTPUT_NODE = False

    def dump(self, 格式):
        rows = []
        for label, entry in _entries().items():
            if 格式 == "只看名称":
                rows.append(label)
            else:
                rows.append(f"{entry['name']}\t{entry['prompt']}")
        return ("\n".join(rows) if rows else EMPTY_CHOICE,)


# ---------------------------------------------------------------- HTTP 路由
# 前端扩展通过这两个接口拿缩略图列表和图片本体。
def register_routes() -> None:
    try:
        from aiohttp import web
        from server import PromptServer
    except Exception:  # 没有 server 模块时（例如离线跑测试）跳过路由
        return

    routes = getattr(getattr(PromptServer, "instance", None), "routes", None)
    if routes is None:
        return

    @routes.get("/nai_style/images")
    async def _nai_style_images(request):
        label = request.query.get("preset", "")
        entry = _entries().get(label)
        no_store = {"Cache-Control": "no-store"}
        if entry is None:
            return web.json_response({"preset": label, "images": []}, headers=no_store)
        files = _preview_files(entry["id"])
        return web.json_response(
            {
                "preset": label,
                "name": entry["name"],
                "group": entry["group"],
                "id": entry["id"],
                "images": [
                    {
                        "name": name,
                        "url": f"/nai_style/file?preset={quote(str(entry['id']), safe='')}&name={quote(name, safe='')}",
                    }
                    for name, _ in files
                ],
            },
            headers=no_store,
        )

    @routes.get("/nai_style/file")
    async def _nai_style_file(request):
        preset_id = request.query.get("preset", "")
        name = os.path.basename(request.query.get("name", ""))
        directory = _preset_directory(preset_id)
        if directory is None or not name:
            raise web.HTTPNotFound()
        target = os.path.join(directory, name)
        if os.path.dirname(os.path.abspath(target)) != os.path.abspath(directory):
            raise web.HTTPNotFound()
        if os.path.splitext(name)[1].lower() not in IMAGE_EXTS or not os.path.isfile(target):
            raise web.HTTPNotFound()
        return web.FileResponse(target, headers={"Cache-Control": "no-store"})


register_routes()


NODE_CLASS_MAPPINGS = {
    "NAIStylePreset": NAIStylePreset,
    "NAIStylePresetImages": NAIStylePresetImages,
    "NAIStylePresetList": NAIStylePresetList,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "NAIStylePreset": "NAI 风格预设（浪白）",
    "NAIStylePresetImages": "NAI 风格预览图（浪白）",
    "NAIStylePresetList": "NAI 风格预设清单（浪白）",
}
