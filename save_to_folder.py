"""保存到指定目录（NAI）：把图片写到任意绝对路径，支持日期占位符。

ComfyUI 原生 SaveImage 只能写在 output 目录下面，PreviewImage 只写 temp 且会被
启动/关闭时的清理删掉。这个节点允许填任意绝对路径，并在 PNG 里保留 prompt 和
工作流元数据，拖回 ComfyUI 就能完整还原参数。

作为普通节点（非输出节点）使用：把它串在采样器和 PreviewImage 之间，
某一路预览停用时它也不会执行，不会额外消耗 NovelAI 点数。
"""

import datetime
import json
import os
import re

import numpy as np
from PIL import Image, PngImagePlugin

ILLEGAL = re.compile(r'[<>:"|?*\x00-\x1f]')


def _log(message: str) -> None:
    """控制台编码是 GBK 时也不要因为中文报错而打断保存。"""
    try:
        print(message)
    except Exception:
        pass


def _expand(template: str, seed) -> str:
    """替换 {date} {time} {datetime} {yyyy} {mm} {dd} {seed} 占位符。"""
    now = datetime.datetime.now()
    pairs = {
        "{date}": now.strftime("%Y-%m-%d"),
        "{yyyy}": now.strftime("%Y"),
        "{mm}": now.strftime("%m"),
        "{dd}": now.strftime("%d"),
        "{time}": now.strftime("%H%M%S"),
        "{datetime}": now.strftime("%Y%m%d_%H%M%S"),
        "{seed}": str(seed) if seed is not None else "noseed",
    }
    out = template
    for key, value in pairs.items():
        out = out.replace(key, value)
    return out.strip()


def _unique_paths(targets, stem: str) -> list:
    paths = [os.path.join(folder, f"{stem}{ext}") for folder, ext in targets]
    index = 1
    while any(os.path.exists(path) for path in paths):
        paths = [os.path.join(folder, f"{stem}-{index}{ext}") for folder, ext in targets]
        index += 1
    return paths


class SaveToFolderNAI:
    """把一整批图片写到指定目录。"""

    def __init__(self):
        self.output_dir = None  # 仅用于 ComfyUI 内部一致性，这里不使用

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "images": ("IMAGE",),
                "保存目录": ("STRING", {
                    "default": r"C:\NovelAI\output\{date}",
                    "multiline": False,
                    "tooltip": "绝对路径，可用占位符 {date} {yyyy} {mm} {dd} {time} {datetime} {seed}",
                }),
                "文件名前缀": ("STRING", {
                    "default": "nai_{time}_{seed}",
                    "multiline": False,
                    "tooltip": "文件名主体，可用同样的占位符；同名文件会自动加 -1 -2 后缀",
                }),
                "格式": (["png", "jpg", "webp", "png+jpg", "png+webp", "jpg+webp"], {
                    "default": "png",
                    "tooltip": "单格式或双格式保存；双格式使用相同文件名，PNG 保留工作流，JPG/WebP 不含工作流",
                }),
            },
            "optional": {
                "seed": ("INT", {"forceInput": True}),
                "启用第二份": ("BOOLEAN", {"default": False}),
                "第二份保存目录": ("STRING", {"default": "", "tooltip": "第二份的独立绝对路径，支持日期与种子占位符"}),
                "第二份格式": (["png", "jpg", "webp"], {"default": "jpg"}),
            },
            "hidden": {
                "prompt": "PROMPT",
                "extra_pnginfo": "EXTRA_PNGINFO",
            },
        }

    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("images",)
    FUNCTION = "save"
    CATEGORY = "NovelAI 2.0/输出"
    OUTPUT_NODE = False

    def save(self, images, 保存目录, 文件名前缀, 格式, seed=None, prompt=None, extra_pnginfo=None,
             启用第二份=False, 第二份保存目录="", 第二份格式="jpg"):
        # 目录不去掉冒号，否则盘符 C:\ 会被打成 C_\
        folder = _expand(保存目录, seed)
        if not os.path.isabs(folder):
            raise ValueError(f"保存目录必须是绝对路径，当前是：{folder}")

        formats = 格式.lower().split("+")
        if 格式.lower() not in self.INPUT_TYPES()["required"]["格式"][0]:
            raise ValueError(f"不支持的保存格式：{格式}")
        targets = [(folder, "." + fmt) for fmt in formats]
        if 启用第二份:
            second_folder = _expand(第二份保存目录, seed)
            if not os.path.isabs(second_folder):
                raise ValueError(f"第二份保存目录必须是绝对路径，当前是：{second_folder}")
            if 第二份格式 not in ["png", "jpg", "webp"]:
                raise ValueError(f"不支持的第二份格式：{第二份格式}")
            targets.append((second_folder, "." + 第二份格式))
        # Identical directory/format selections represent the same file.
        targets = list({(os.path.normcase(os.path.abspath(path)), ext): (path, ext)
                        for path, ext in targets}.values())
        for path, _ in targets:
            os.makedirs(path, exist_ok=True)
        written = []

        for position, tensor in enumerate(images):
            array = (tensor.cpu().numpy() * 255.0).clip(0, 255).astype(np.uint8)
            image = Image.fromarray(array)

            stem_source = 文件名前缀 or "nai"
            if len(images) > 1:
                stem_source = f"{stem_source}_{position + 1:02d}"
            stem = ILLEGAL.sub("_", _expand(stem_source, seed))
            destinations = _unique_paths(targets, stem)

            for (_, ext), destination in zip(targets, destinations):
                if ext == ".png":
                    info = PngImagePlugin.PngInfo()
                    if prompt is not None:
                        info.add_text("prompt", json.dumps(prompt, ensure_ascii=False))
                    if extra_pnginfo is not None:
                        for key, value in extra_pnginfo.items():
                            try:
                                info.add_text(key, json.dumps(value, ensure_ascii=False))
                            except (TypeError, ValueError):
                                continue
                    image.save(destination, pnginfo=info, compress_level=4)
                elif ext == ".jpg":
                    image.convert("RGB").save(destination, quality=95)
                else:
                    image.convert("RGB").save(destination, quality=95, method=4)

                written.append(destination)

        _log(f"[NAI保存] {len(written)} 个文件")
        for path in written:
            _log(f"          {path}")
        return (images,)

NODE_CLASS_MAPPINGS = {"SaveToFolderNAI": SaveToFolderNAI}
NODE_DISPLAY_NAME_MAPPINGS = {"SaveToFolderNAI": "保存到指定目录（NAI）"}
