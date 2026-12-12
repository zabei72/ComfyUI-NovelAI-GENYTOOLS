from __future__ import annotations

import datetime
import glob
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

import numpy as np
from PIL import Image

from .save_to_folder import _strip_stealth_pixels

VALID_IMAGE_TYPES = ("temp", "output", "input")
VALID_BRIDGE_MODES = ("new_document", "place_layer")
_BRIDGE_CLEANUP_MAX_FILES = 50
_BRIDGE_CLEANUP_MAX_AGE_SECONDS = 24 * 3600


class BridgeError(ValueError):
    """发送到 Photoshop 或偏好配置过程中的可控业务异常。"""


def default_prefs_path() -> Path:
    override = os.environ.get("NAI_GENYTOOLS_PREFS_PATH", "").strip()
    if override:
        return Path(override)
    plugin_root = Path(__file__).resolve().parent
    comfy_user_default = plugin_root.parent.parent / "user" / "default"
    if comfy_user_default.is_dir():
        return comfy_user_default / "novelai_genytools_prefs.json"
    return plugin_root / ".nai_prefs.json"


def default_recipe_path() -> Path:
    override = os.environ.get("NAI_GENYTOOLS_RECIPE_PATH", "").strip()
    if override:
        return Path(override)
    plugin_root = Path(__file__).resolve().parent
    comfy_user_default = plugin_root.parent.parent / "user" / "default"
    if comfy_user_default.is_dir():
        return comfy_user_default / "nai_recipe_latest.naicard.json"
    return plugin_root / ".nai_recipe_latest.naicard.json"


def _scan_windows_photoshop_candidates() -> list[str]:
    patterns = [
        r"D:\Program Files\PS\Adobe Photoshop*\Photoshop.exe",
        r"C:\Program Files\Adobe\Adobe Photoshop*\Photoshop.exe",
        r"D:\Program Files\Adobe\Adobe Photoshop*\Photoshop.exe",
    ]
    found: list[str] = []
    for pattern in patterns:
        matches = sorted(glob.glob(pattern), reverse=True)
        for match in matches:
            if os.path.isfile(match):
                found.append(match)
    return found


def detect_photoshop_exe(configured_path: str = "") -> str:
    """按配置路径 -> Windows 注册表 App Paths -> 常见安装目录顺序定位 Photoshop.exe。"""
    candidate = str(configured_path or "").strip().strip('"')
    if candidate:
        if os.path.isfile(candidate):
            return candidate
        return ""

    if sys.platform == "win32":
        try:
            import winreg

            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(
                        hive,
                        r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\Photoshop.exe",
                    ) as key:
                        value = str(winreg.QueryValue(key, None) or "").strip().strip('"')
                        if value and os.path.isfile(value):
                            return value
                except OSError:
                    continue
        except Exception:
            pass

    for path in _scan_windows_photoshop_candidates():
        if os.path.isfile(path):
            return path
    return ""


class PrefsStore:
    """线程安全的本地偏好存储（预览去元数据开关 + Photoshop 路径 + 配方文件路径）。"""

    def __init__(self, file_path: Optional[Path] = None):
        self.file_path = Path(file_path) if file_path else default_prefs_path()
        self._lock = threading.RLock()

    def _read_raw(self) -> dict[str, Any]:
        defaults: dict[str, Any] = {
            "preview_strip_metadata": True,
            "photoshop_exe": "",
            "recipe_file_path": "",
        }
        if not self.file_path.is_file():
            return defaults
        try:
            data = json.loads(self.file_path.read_text(encoding="utf-8"))
        except Exception:
            return defaults
        if not isinstance(data, dict):
            return defaults
        strip = data.get("preview_strip_metadata", True)
        ps_exe = data.get("photoshop_exe", "")
        recipe_path = data.get("recipe_file_path", "")
        return {
            "preview_strip_metadata": bool(strip) if isinstance(strip, bool) else True,
            "photoshop_exe": str(ps_exe or "").strip(),
            "recipe_file_path": str(recipe_path or "").strip(),
        }

    def _write_raw(self, payload: dict[str, Any]) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.file_path.with_name(f"{self.file_path.name}.{uuid.uuid4().hex[:8]}.tmp")
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp_path, self.file_path)

    def get(self) -> dict[str, Any]:
        with self._lock:
            raw = self._read_raw()
        configured = raw["photoshop_exe"]
        configured_recipe = raw["recipe_file_path"]
        resolved_recipe = str(Path(configured_recipe)) if configured_recipe else str(default_recipe_path())
        return {
            "preview_strip_metadata": raw["preview_strip_metadata"],
            "photoshop_exe": configured,
            "detected_photoshop_exe": detect_photoshop_exe(configured),
            "recipe_file_path": configured_recipe,
            "resolved_recipe_file_path": resolved_recipe,
        }

    def get_preview_strip_metadata(self) -> bool:
        with self._lock:
            return bool(self._read_raw()["preview_strip_metadata"])

    def get_recipe_file_path(self) -> str:
        with self._lock:
            raw = self._read_raw()
        configured = raw["recipe_file_path"]
        return configured or str(default_recipe_path())

    def update(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise BridgeError("请求体必须是 JSON 对象。")
        with self._lock:
            current = self._read_raw()
            if "preview_strip_metadata" in payload:
                val = payload["preview_strip_metadata"]
                if not isinstance(val, bool):
                    raise BridgeError("preview_strip_metadata 必须是布尔值。")
                current["preview_strip_metadata"] = val
            if "photoshop_exe" in payload:
                raw_path = str(payload["photoshop_exe"] or "").strip().strip('"')
                if raw_path and not os.path.isfile(raw_path):
                    raise BridgeError(f"找不到指定的 Photoshop 可执行文件：{raw_path}")
                current["photoshop_exe"] = raw_path
            if "recipe_file_path" in payload:
                raw_recipe = str(payload["recipe_file_path"] or "").strip().strip('"')
                if raw_recipe and os.path.isdir(raw_recipe):
                    raise BridgeError(f"配方路径不能是目录，请指定具体文件路径：{raw_recipe}")
                current["recipe_file_path"] = raw_recipe
            self._write_raw(current)
        return self.get()


PREFS_STORE = PrefsStore()


def get_prefs() -> dict[str, Any]:
    return PREFS_STORE.get()


def update_prefs(payload: dict[str, Any]) -> dict[str, Any]:
    return PREFS_STORE.update(payload)


def get_preview_strip_metadata() -> bool:
    return PREFS_STORE.get_preview_strip_metadata()


def get_recipe_file_path() -> str:
    return PREFS_STORE.get_recipe_file_path()


def _get_folder_paths_module(folder_paths_module: Any = None) -> Any:
    if folder_paths_module is not None:
        return folder_paths_module
    if "folder_paths" in sys.modules:
        return sys.modules["folder_paths"]
    import folder_paths  # type: ignore

    return folder_paths


def _save_clean_preview_images(
    preview_node: Any,
    images: Any,
    filename_prefix: str = "ComfyUI",
    folder_paths_module: Any = None,
) -> dict[str, Any]:
    """仅用于 PreviewImage：写出零 PNG 元数据文本块且已清除 NovelAI 隐写的无损临时 PNG。"""
    fp = _get_folder_paths_module(folder_paths_module)
    results: list[dict[str, str]] = []
    if images is None or len(images) == 0:
        return {"ui": {"images": results}, "result": (images,)}

    prefix = f"{filename_prefix}{getattr(preview_node, 'prefix_append', '')}"
    first_h, first_w = int(images[0].shape[0]), int(images[0].shape[1])
    full_output_folder, filename, counter, subfolder, _ = fp.get_save_image_path(
        prefix,
        preview_node.output_dir,
        first_w,
        first_h,
    )
    os.makedirs(full_output_folder, exist_ok=True)
    compress_level = int(getattr(preview_node, "compress_level", 1))

    for batch_number, tensor in enumerate(images):
        raw_np = tensor.cpu().numpy() if hasattr(tensor, "cpu") else np.asarray(tensor)
        arr = np.clip(255.0 * raw_np, 0, 255).astype(np.uint8)
        clean_img = _strip_stealth_pixels(arr)

        filename_with_batch_num = filename.replace("%batch_num%", str(batch_number))
        file = f"{filename_with_batch_num}_{counter:05}_.png"
        # 不传入 pnginfo 和 exif，彻底避免 ComfyUI 写入 prompt / workflow 元数据
        clean_img.save(
            os.path.join(full_output_folder, file),
            format="PNG",
            compress_level=compress_level,
        )
        results.append({
            "filename": file,
            "subfolder": subfolder,
            "type": getattr(preview_node, "type", "temp"),
        })
        counter += 1

    return {"ui": {"images": results}, "result": (images,)}


def install_preview_patch(
    comfy_nodes_module: Any = None,
    folder_paths_module: Any = None,
) -> bool:
    """只给 ComfyUI 原生 PreviewImage 打无数据补丁，绝不影响 SaveImage。"""
    target_nodes = comfy_nodes_module if comfy_nodes_module is not None else sys.modules.get("nodes")
    if target_nodes is None:
        return False

    preview_cls = getattr(target_nodes, "PreviewImage", None)
    save_cls = getattr(target_nodes, "SaveImage", None)
    if (
        not isinstance(preview_cls, type)
        or not isinstance(save_cls, type)
        or preview_cls is save_cls
        or not issubclass(preview_cls, save_cls)
    ):
        return False

    current_method = getattr(preview_cls, "save_images", None)
    if not callable(current_method):
        return False
    if getattr(current_method, "_nai_clean_preview_patched", False):
        return True

    original_save_images = current_method

    def patched_preview_save_images(
        self: Any,
        images: Any,
        filename_prefix: str = "ComfyUI",
        prompt: Any = None,
        extra_pnginfo: Any = None,
    ) -> Any:
        if type(self) is preview_cls and get_preview_strip_metadata():
            return _save_clean_preview_images(
                self,
                images,
                filename_prefix=filename_prefix,
                folder_paths_module=folder_paths_module,
            )
        return original_save_images(
            self,
            images,
            filename_prefix=filename_prefix,
            prompt=prompt,
            extra_pnginfo=extra_pnginfo,
        )

    patched_preview_save_images._nai_clean_preview_patched = True  # type: ignore[attr-defined]
    preview_cls.save_images = patched_preview_save_images
    return True


def resolve_comfy_image_path(
    filename: str,
    subfolder: str = "",
    image_type: str = "temp",
    folder_paths_module: Any = None,
) -> Path:
    """严格限定在 ComfyUI 的 temp/output/input 目录内定位图像文件，防止路径穿越。"""
    clean_type = str(image_type or "temp").strip().lower()
    if clean_type not in VALID_IMAGE_TYPES:
        raise BridgeError(f"不支持的图像目录类型：{image_type}")

    clean_name = str(filename or "").strip()
    if not clean_name or "\x00" in clean_name:
        raise BridgeError("缺少有效的文件名。")
    if Path(clean_name).is_absolute() or ":" in clean_name:
        raise BridgeError("非法的绝对路径文件名。")

    clean_sub = str(subfolder or "").strip()
    if "\x00" in clean_sub or (clean_sub and (Path(clean_sub).is_absolute() or ":" in clean_sub)):
        raise BridgeError("非法的子目录路径。")

    fp = _get_folder_paths_module(folder_paths_module)
    if clean_type == "temp":
        root_dir = fp.get_temp_directory()
    elif clean_type == "output":
        root_dir = fp.get_output_directory()
    else:
        root_dir = fp.get_input_directory()

    resolved_root = Path(root_dir).resolve()
    target = (resolved_root / clean_sub / clean_name) if clean_sub else (resolved_root / clean_name)
    resolved_target = target.resolve()

    if not resolved_target.is_relative_to(resolved_root):
        raise BridgeError("拒绝访问目录外的文件路径。")
    if not resolved_target.is_file():
        raise BridgeError(f"找不到图片文件：{clean_name}")
    return resolved_target


def _cleanup_bridge_directory(bridge_dir: Path) -> None:
    try:
        entries = [
            p for p in bridge_dir.iterdir()
            if p.is_file() and p.name.startswith("ps_") and p.suffix.lower() in (".png", ".jsx")
        ]
    except OSError:
        return

    now = time.time()
    kept: list[tuple[float, Path]] = []
    for path in entries:
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if now - mtime > _BRIDGE_CLEANUP_MAX_AGE_SECONDS:
            try:
                path.unlink()
            except OSError:
                pass
        else:
            kept.append((mtime, path))

    if len(kept) > _BRIDGE_CLEANUP_MAX_FILES:
        kept.sort(key=lambda item: item[0])
        for _, old_path in kept[: len(kept) - _BRIDGE_CLEANUP_MAX_FILES]:
            try:
                old_path.unlink()
            except OSError:
                pass


def prepare_clean_bridge_png(
    source_path: Path,
    bridge_dir: Optional[Path] = None,
    folder_paths_module: Any = None,
) -> Path:
    """二次兜底清洗：清除全部 PNG/EXIF 元数据与 NovelAI Alpha/RGB 隐写，生成干净临时 PNG。"""
    source = Path(source_path)
    if not source.is_file():
        raise BridgeError(f"源图片不存在：{source}")

    if bridge_dir is None:
        fp = _get_folder_paths_module(folder_paths_module)
        target_dir = Path(fp.get_temp_directory()) / "nai_ps_bridge"
    else:
        target_dir = Path(bridge_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    _cleanup_bridge_directory(target_dir)

    with Image.open(source) as opened:
        has_alpha = (
            opened.mode in ("RGBA", "LA", "PA")
            or (opened.mode == "P" and "transparency" in opened.info)
        )
        converted = opened.convert("RGBA" if has_alpha else "RGB")
        array = np.asarray(converted, dtype=np.uint8)

    clean_image = _strip_stealth_pixels(array)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    dest_path = target_dir / f"ps_{stamp}_{uuid.uuid4().hex[:6]}.png"
    clean_image.save(dest_path, format="PNG", compress_level=1)
    return dest_path


def build_photoshop_jsx(
    clean_png_path: str | Path,
    mode: str = "new_document",
    layer_name: str = "",
) -> str:
    """生成用于 Photoshop ExtendScript 执行的脚本（新开文档或插为当前画布新图层）。"""
    clean_mode = str(mode or "new_document").strip()
    if clean_mode not in VALID_BRIDGE_MODES:
        raise BridgeError(f"不支持的 Photoshop 导入模式：{mode}")

    posix_path = str(Path(clean_png_path)).replace("\\", "/")
    path_literal = json.dumps(posix_path, ensure_ascii=False)
    safe_layer_name = str(layer_name or "").strip() or Path(clean_png_path).stem
    layer_literal = json.dumps(safe_layer_name[:120], ensure_ascii=False)

    if clean_mode == "new_document":
        return f"""#target photoshop
(function () {{
    var prevDialogs = app.displayDialogs;
    app.displayDialogs = DialogModes.NO;
    try {{
        var f = new File({path_literal});
        if (!f.exists) {{
            throw new Error("Clean PNG file not found");
        }}
        app.open(f);
        app.bringToFront();
        return "ok:opened_new";
    }} finally {{
        app.displayDialogs = prevDialogs;
    }}
}})();
"""

    return f"""#target photoshop
(function () {{
    var prevDialogs = app.displayDialogs;
    app.displayDialogs = DialogModes.NO;
    try {{
        var f = new File({path_literal});
        if (!f.exists) {{
            throw new Error("Clean PNG file not found");
        }}
        if (app.documents.length === 0) {{
            var opened = app.open(f);
            try {{
                opened.activeLayer.name = {layer_literal};
            }} catch (e) {{}}
            app.bringToFront();
            return "ok:opened_new_no_doc";
        }}
        var targetDoc = app.activeDocument;
        var srcDoc = app.open(f);
        try {{
            if (srcDoc.mode !== targetDoc.mode) {{
                if (targetDoc.mode === DocumentMode.RGB) {{
                    srcDoc.changeMode(ChangeMode.RGB);
                }} else if (targetDoc.mode === DocumentMode.CMYK) {{
                    srcDoc.changeMode(ChangeMode.CMYK);
                }} else if (targetDoc.mode === DocumentMode.GRAYSCALE) {{
                    srcDoc.changeMode(ChangeMode.GRAYSCALE);
                }}
            }}
            var dupLayer = srcDoc.activeLayer.duplicate(targetDoc, ElementPlacement.PLACEATBEGINNING);
            dupLayer.name = {layer_literal};
        }} finally {{
            srcDoc.close(SaveOptions.DONOTSAVECHANGES);
        }}
        app.activeDocument = targetDoc;
        app.bringToFront();
        return "ok:placed_layer";
    }} finally {{
        app.displayDialogs = prevDialogs;
    }}
}})();
"""


def _execute_jsx_via_com(jsx: str) -> str:
    if sys.platform != "win32":
        raise RuntimeError("COM automation is only available on Windows")
    import pythoncom  # type: ignore
    import win32com.client  # type: ignore

    pythoncom.CoInitialize()
    try:
        ps_app = win32com.client.Dispatch("Photoshop.Application")
        result = ps_app.DoJavaScript(jsx)
        return str(result or "")
    finally:
        pythoncom.CoUninitialize()


def _is_photoshop_process_running() -> bool:
    if sys.platform != "win32":
        return False
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq Photoshop.exe", "/NH"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=creationflags,
        )
        return "photoshop.exe" in (proc.stdout or "").lower()
    except Exception:
        return False


def _execute_jsx_via_subprocess(jsx: str, ps_exe: str, bridge_dir: Path) -> str:
    if not ps_exe or not os.path.isfile(ps_exe):
        raise BridgeError("未找到 Photoshop.exe，请在 ComfyUI 设置中填写正确的 Photoshop 路径。")
    bridge_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    jsx_path = bridge_dir / f"ps_{stamp}_{uuid.uuid4().hex[:6]}.jsx"
    # UTF-8 BOM 让 Photoshop ExtendScript 正确识别中文路径
    jsx_path.write_text(jsx, encoding="utf-8-sig")
    subprocess.Popen([ps_exe, str(jsx_path)], close_fds=True)
    return "ok:launched_jsx"


def send_image_to_photoshop(
    filename: str,
    subfolder: str = "",
    image_type: str = "temp",
    mode: str = "new_document",
    layer_name: str = "",
    folder_paths_module: Any = None,
) -> dict[str, Any]:
    """定位 ComfyUI 图片 -> 强制洗为无数据 PNG -> 经 COM/JSX 发往 Photoshop。"""
    clean_mode = str(mode or "new_document").strip()
    if clean_mode not in VALID_BRIDGE_MODES:
        raise BridgeError(f"不支持的导入模式：{mode}")

    source_path = resolve_comfy_image_path(
        filename=filename,
        subfolder=subfolder,
        image_type=image_type,
        folder_paths_module=folder_paths_module,
    )
    fp = _get_folder_paths_module(folder_paths_module)
    bridge_dir = Path(fp.get_temp_directory()) / "nai_ps_bridge"
    clean_png = prepare_clean_bridge_png(
        source_path,
        bridge_dir=bridge_dir,
        folder_paths_module=fp,
    )
    target_layer_name = str(layer_name or "").strip() or Path(filename).stem
    jsx = build_photoshop_jsx(clean_png, mode=clean_mode, layer_name=target_layer_name)

    prefs = get_prefs()
    configured_exe = prefs.get("photoshop_exe", "")
    ps_exe = detect_photoshop_exe(configured_exe)

    action = ""
    com_error: Optional[Exception] = None
    prefer_custom_launch = bool(configured_exe) and not _is_photoshop_process_running()

    if sys.platform == "win32" and not prefer_custom_launch:
        try:
            action = _execute_jsx_via_com(jsx)
        except Exception as exc:
            com_error = exc

    if not action:
        if ps_exe:
            action = _execute_jsx_via_subprocess(jsx, ps_exe, bridge_dir)
        elif com_error is not None:
            raise BridgeError(f"连接 Photoshop 失败：{com_error}")
        else:
            raise BridgeError("未检测到本机 Photoshop，请在 ComfyUI 设置中填写 Photoshop.exe 路径。")

    if action == "ok:placed_layer":
        message = f"已以无数据新图层「{target_layer_name}」置入 Photoshop 当前画布。"
    elif action == "ok:opened_new_no_doc":
        message = "Photoshop 当前未打开文档，已直接以无数据新文档打开。"
    elif action == "ok:launched_jsx":
        message = "已唤起 Photoshop 并发送无数据图像（如首次启动请稍候数秒）。"
    else:
        message = "已以无数据新文档发送到 Photoshop。"

    return {
        "ok": True,
        "mode": clean_mode,
        "action": action,
        "clean_path": str(clean_png),
        "message": message,
    }


install_preview_patch()
