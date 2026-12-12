from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import threading
import uuid
from pathlib import Path
from typing import Any, Optional

from .modular_models import MODEL_MODES, RESOLUTIONS, SAMPLERS, SCHEDULES, UC_PRESETS
from .preview_ps_bridge import default_recipe_path, get_recipe_file_path

RECIPE_SCHEMA = "novelai_genytools_recipe_v1"
MAX_HISTORY_ITEMS = 20

_HISTORY_FILENAME_RE = re.compile(r"^[A-Za-z0-9_.-]+\.naicard\.json$")

_SAMPLER_ALIASES: dict[str, str] = {
    **{k.lower(): k for k in SAMPLERS},
    **{v.lower(): k for k, v in SAMPLERS.items()},
    "euler_ancestral": "欧拉祖先采样",
    "euler a": "欧拉祖先采样",
    "k_euler_ancestral": "欧拉祖先采样",
    "euler": "欧拉采样",
    "k_euler": "欧拉采样",
    "dpmpp_2m": "DPM++ 2M",
    "dpm++ 2m": "DPM++ 2M",
    "dpmpp_2s_ancestral": "DPM++ 2S 祖先采样",
    "dpm++ 2s ancestral": "DPM++ 2S 祖先采样",
    "dpmpp_sde": "DPM++ SDE",
    "dpm++ sde": "DPM++ SDE",
    "dpm_2": "DPM2",
    "dpm2": "DPM2",
    "dpm_fast": "DPM 快速",
    "ddim": "DDIM",
    "ddim_v3": "DDIM",
}

_SCHEDULE_ALIASES: dict[str, str] = {
    **{k.lower(): k for k in SCHEDULES},
    **{v.lower(): k for k, v in SCHEDULES.items()},
}

_SMEA_ALIASES: dict[str, str] = {
    "关闭": "关闭",
    "off": "关闭",
    "none": "关闭",
    "false": "关闭",
    "自动 smea": "自动 SMEA",
    "auto": "自动 SMEA",
    "smea": "SMEA",
    "smea dyn": "SMEA DYN",
    "smea_dyn": "SMEA DYN",
    "dyn": "SMEA DYN",
}

_MODEL_MODE_ALIASES: dict[str, str] = {
    **{k.lower(): k for k in MODEL_MODES},
    **{v.lower(): k for k, v in MODEL_MODES.items()},
}

_QUALITY_PRESET_ALIASES: dict[str, str] = {
    "标准": "标准",
    "standard": "标准",
    "normal": "标准",
    "轻量": "轻量",
    "light": "轻量",
    "关闭": "关闭",
    "off": "关闭",
    "none": "关闭",
}

_UC_PRESET_ALIASES: dict[str, str] = {
    **{k.lower(): k for k in UC_PRESETS},
    "none": "自定义",
    "custom": "自定义",
    "light": "轻度",
    "v5 light": "V5 轻度",
    "human focus": "V5 人物重点",
    "furry focus": "V5 兽人重点",
    "heavy": "重度",
}

_IMAGE_FORMAT_ALIASES: dict[str, str] = {
    "png": "png",
    "webp": "webp",
}

_RESOLUTION_BY_SIZE: dict[tuple[int, int], str] = {
    size: name for name, size in RESOLUTIONS.items() if size is not None
}


class RecipeError(ValueError):
    """配方解析、校验或持久化过程中可控的业务异常。"""


def resolve_recipe_paths(configured_path: str | Path = "") -> tuple[Path, Path]:
    """返回 (主配方文件路径, 历史快照目录路径)。"""
    raw = str(configured_path or "").strip().strip('"')
    latest = Path(raw) if raw else default_recipe_path()
    history_dir = latest.parent / "nai_recipe_history"
    return latest, history_dir


def _clamp_int(val: Any, min_val: int, max_val: int, field: str) -> int:
    try:
        num = int(round(float(val)))
    except Exception as exc:
        raise RecipeError(f"字段 {field} 必须是整数。") from exc
    return max(min_val, min(max_val, num))


def _clamp_float(val: Any, min_val: float, max_val: float, field: str, digits: int = 3) -> float:
    try:
        num = float(val)
    except Exception as exc:
        raise RecipeError(f"字段 {field} 必须是数字。") from exc
    clamped = max(min_val, min(max_val, num))
    return round(clamped, digits)


def _to_bool(val: Any, field: str) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        low = val.strip().lower()
        if low in ("true", "1", "yes", "on"):
            return True
        if low in ("false", "0", "no", "off"):
            return False
    raise RecipeError(f"字段 {field} 必须是布尔值。")


def _normalize_characters(raw_chars: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_chars, list):
        raise RecipeError("characters 字段必须是数组。")
    normalized: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_chars[:32]):
        if not isinstance(item, dict):
            raise RecipeError(f"characters[{idx}] 必须是对象。")
        pos = item.get("positive")
        if pos is None:
            pos = item.get("prompt", "")
        neg = item.get("negative")
        if neg is None:
            neg = item.get("negative_prompt", "")

        has_xy = "x" in item or "y" in item
        has_rc = "row" in item or "col" in item

        if "col" in item and "x" not in item:
            col = _clamp_int(item["col"], 0, 4, f"characters[{idx}].col")
            x = round((col + 0.5) / 5.0, 3)
        elif "x" in item:
            x = _clamp_float(item["x"], 0.0, 1.0, f"characters[{idx}].x", 3)
            col = min(4, max(0, int(x * 5.0)))
        else:
            col = 2
            x = 0.5

        if "row" in item and "y" not in item:
            row = _clamp_int(item["row"], 0, 4, f"characters[{idx}].row")
            y = round((row + 0.5) / 5.0, 3)
        elif "y" in item:
            y = _clamp_float(item["y"], 0.0, 1.0, f"characters[{idx}].y", 3)
            row = min(4, max(0, int(y * 5.0)))
        else:
            row = 2
            y = 0.5

        if "ai_choice" in item:
            ai_choice = _to_bool(item["ai_choice"], f"characters[{idx}].ai_choice")
        else:
            ai_choice = not (has_xy or has_rc)

        enabled = _to_bool(item["enabled"], f"characters[{idx}].enabled") if "enabled" in item else True

        normalized.append({
            "positive": str(pos or ""),
            "negative": str(neg or ""),
            "enabled": enabled,
            "ai_choice": ai_choice,
            "x": x,
            "y": y,
            "row": row,
            "col": col,
        })
    return normalized


def _normalize_core_settings(raw_core: Any) -> dict[str, Any]:
    if not isinstance(raw_core, dict):
        raise RecipeError("core_settings 字段必须是对象。")

    out: dict[str, Any] = {}

    if "resolution" in raw_core and raw_core["resolution"] is not None:
        res_name = str(raw_core["resolution"]).strip()
        if res_name in RESOLUTIONS:
            out["resolution"] = res_name
            size = RESOLUTIONS[res_name]
            if size is not None:
                out["width"], out["height"] = size

    if "width" in raw_core and raw_core["width"] is not None:
        out["width"] = _clamp_int(raw_core["width"], 64, 4096, "core_settings.width")
    if "height" in raw_core and raw_core["height"] is not None:
        out["height"] = _clamp_int(raw_core["height"], 64, 4096, "core_settings.height")

    if "width" in out and "height" in out:
        matched_preset = _RESOLUTION_BY_SIZE.get((out["width"], out["height"]))
        out["resolution"] = matched_preset if matched_preset else "自定义"

    if "steps" in raw_core and raw_core["steps"] is not None:
        out["steps"] = _clamp_int(raw_core["steps"], 1, 50, "core_settings.steps")

    guidance_val = raw_core.get("guidance", raw_core.get("scale"))
    if guidance_val is not None:
        out["guidance"] = _clamp_float(guidance_val, 0.0, 10.0, "core_settings.guidance", 2)

    sampler_val = raw_core.get("sampler")
    if sampler_val is not None and str(sampler_val).strip():
        key = str(sampler_val).strip().lower()
        if key not in _SAMPLER_ALIASES:
            raise RecipeError(f"不支持的采样器：{sampler_val}")
        out["sampler"] = _SAMPLER_ALIASES[key]

    sched_val = raw_core.get("noise_schedule", raw_core.get("scheduler"))
    if sched_val is not None and str(sched_val).strip():
        key = str(sched_val).strip().lower()
        if key not in _SCHEDULE_ALIASES:
            raise RecipeError(f"不支持的调度器：{sched_val}")
        out["noise_schedule"] = _SCHEDULE_ALIASES[key]

    return out


def _normalize_advanced_settings(raw_adv: Any) -> dict[str, Any]:
    if not isinstance(raw_adv, dict):
        raise RecipeError("advanced_settings 字段必须是对象。")

    out: dict[str, Any] = {}
    if "cfg_rescale" in raw_adv and raw_adv["cfg_rescale"] is not None:
        out["cfg_rescale"] = _clamp_float(raw_adv["cfg_rescale"], 0.0, 1.0, "advanced_settings.cfg_rescale", 2)

    delay_val = raw_adv.get("cfg_delay", raw_adv.get("variety_plus"))
    if delay_val is not None:
        if isinstance(delay_val, bool):
            out["cfg_delay"] = 2.0 if delay_val else 0.0
        else:
            out["cfg_delay"] = _clamp_float(delay_val, 0.0, 10.0, "advanced_settings.cfg_delay", 2)

    for bool_key in ("decrisper", "dynamic_thresholding", "add_quality_tags", "normalize_vibes", "transparent_background"):
        if bool_key in raw_adv and raw_adv[bool_key] is not None:
            out[bool_key] = _to_bool(raw_adv[bool_key], f"advanced_settings.{bool_key}")

    if "smea_mode" in raw_adv and raw_adv["smea_mode"] is not None:
        key = str(raw_adv["smea_mode"]).strip().lower()
        if key not in _SMEA_ALIASES:
            raise RecipeError(f"不支持的 smea_mode：{raw_adv['smea_mode']}")
        out["smea_mode"] = _SMEA_ALIASES[key]

    if "uc_preset" in raw_adv and raw_adv["uc_preset"] is not None:
        key = str(raw_adv["uc_preset"]).strip().lower()
        if key not in _UC_PRESET_ALIASES:
            raise RecipeError(f"不支持的 uc_preset：{raw_adv['uc_preset']}")
        out["uc_preset"] = _UC_PRESET_ALIASES[key]

    if "model_mode" in raw_adv and raw_adv["model_mode"] is not None:
        key = str(raw_adv["model_mode"]).strip().lower()
        if key not in _MODEL_MODE_ALIASES:
            raise RecipeError(f"不支持的 model_mode：{raw_adv['model_mode']}")
        out["model_mode"] = _MODEL_MODE_ALIASES[key]

    if "image_format" in raw_adv and raw_adv["image_format"] is not None:
        key = str(raw_adv["image_format"]).strip().lower()
        if key not in _IMAGE_FORMAT_ALIASES:
            raise RecipeError(f"不支持的 image_format：{raw_adv['image_format']}")
        out["image_format"] = _IMAGE_FORMAT_ALIASES[key]

    if "quality_preset" in raw_adv and raw_adv["quality_preset"] is not None:
        key = str(raw_adv["quality_preset"]).strip().lower()
        if key not in _QUALITY_PRESET_ALIASES:
            raise RecipeError(f"不支持的 quality_preset：{raw_adv['quality_preset']}")
        out["quality_preset"] = _QUALITY_PRESET_ALIASES[key]

    return out


def _normalize_style_preset(raw_style: Any) -> dict[str, Any]:
    if isinstance(raw_style, str):
        name = raw_style.strip()
        if not name:
            raise RecipeError("style_preset 不能为空字符串。")
        return {"name": name}
    if not isinstance(raw_style, dict):
        raise RecipeError("style_preset 必须是字符串或对象。")

    name = str(raw_style.get("name", raw_style.get("风格", "")) or "").strip()
    if not name:
        raise RecipeError("style_preset.name 不能为空。")

    out: dict[str, Any] = {"name": name}
    weight_val = raw_style.get("weight", raw_style.get("整体权重"))
    if weight_val is not None:
        out["weight"] = _clamp_float(weight_val, 0.0, 2.0, "style_preset.weight", 2)
    if "separator" in raw_style or "分隔符" in raw_style:
        sep = raw_style.get("separator", raw_style.get("分隔符"))
        if sep is not None:
            out["separator"] = str(sep)
    return out


def normalize_recipe(raw: Any) -> dict[str, Any]:
    """校验并规范化配方 JSON；非本插件配方协议的普通 JSON 会被明确拒绝。"""
    if not isinstance(raw, dict):
        raise RecipeError("配方内容必须是 JSON 对象。")
    if raw.get("schema") != RECIPE_SCHEMA:
        raise RecipeError(
            f"不是有效的 NovelAI 配方文件（需要 schema={RECIPE_SCHEMA!r}），已拒绝加载以免覆盖工作流。"
        )

    title = str(raw.get("title") or "").strip() or "未命名配方"
    notes = str(raw.get("notes") or "").strip()
    updated_at = str(raw.get("updated_at") or "").strip() or (
        datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    )

    result: dict[str, Any] = {
        "schema": RECIPE_SCHEMA,
        "title": title,
        "notes": notes,
        "updated_at": updated_at,
    }
    present_sections: list[str] = []

    if "positive" in raw and raw["positive"] is not None:
        result["positive"] = str(raw["positive"])
        present_sections.append("positive")

    if "positive_extra" in raw and raw["positive_extra"] is not None:
        result["positive_extra"] = str(raw["positive_extra"])
        present_sections.append("positive_extra")

    if "negative" in raw and raw["negative"] is not None:
        result["negative"] = str(raw["negative"])
        present_sections.append("negative")

    if "negative_extra" in raw and raw["negative_extra"] is not None:
        result["negative_extra"] = str(raw["negative_extra"])
        present_sections.append("negative_extra")

    if "characters" in raw and raw["characters"] is not None:
        result["characters"] = _normalize_characters(raw["characters"])
        present_sections.append("characters")

    if "core_settings" in raw and raw["core_settings"] is not None:
        core = _normalize_core_settings(raw["core_settings"])
        if core:
            result["core_settings"] = core
            present_sections.append("core_settings")

    if "advanced_settings" in raw and raw["advanced_settings"] is not None:
        adv = _normalize_advanced_settings(raw["advanced_settings"])
        if adv:
            result["advanced_settings"] = adv
            present_sections.append("advanced_settings")

    if "style_preset" in raw and raw["style_preset"] is not None:
        result["style_preset"] = _normalize_style_preset(raw["style_preset"])
        present_sections.append("style_preset")

    if "seed" in raw and raw["seed"] is not None:
        seed_val = _clamp_int(raw["seed"], -1, 0xFFFFFFFF, "seed")
        result["seed"] = seed_val
        present_sections.append("seed")

    if not present_sections:
        raise RecipeError("配方文件里没有任何可填入的参数字段。")

    result["present_sections"] = present_sections
    return result


def compute_recipe_fingerprint(normalized: dict[str, Any]) -> str:
    """计算配方有效内容指纹（忽略 updated_at，避免重复保存相同内容刷屏历史）。"""
    canonical = {
        k: v
        for k, v in normalized.items()
        if k not in ("updated_at",)
    }
    encoded = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:12]


def _atomic_write_json(target_path: Path, payload: dict[str, Any]) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(f"{target_path.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp_path, target_path)


def _list_history_files(history_dir: Path) -> list[Path]:
    if not history_dir.is_dir():
        return []
    files = [
        p
        for p in history_dir.iterdir()
        if p.is_file() and _HISTORY_FILENAME_RE.match(p.name)
    ]
    files.sort(key=lambda p: (p.name, p.stat().st_mtime), reverse=True)
    return files


class RecipeStore:
    """单主文件 + 最近 20 条历史快照的线程安全管理器。"""

    def __init__(self, path_provider: Any = None, max_history: int = MAX_HISTORY_ITEMS):
        self._path_provider = path_provider or get_recipe_file_path
        self.max_history = max(1, int(max_history))
        self._lock = threading.RLock()

    def _paths(self) -> tuple[Path, Path]:
        configured = self._path_provider() if callable(self._path_provider) else self._path_provider
        return resolve_recipe_paths(configured)

    def _extract_fp_from_history_name(self, name: str) -> str:
        stem = name[:-len(".naicard.json")] if name.endswith(".naicard.json") else name
        parts = stem.split("_")
        return parts[-1] if parts else ""

    def _archive_if_needed(self, normalized: dict[str, Any], history_dir: Path) -> str:
        fp = compute_recipe_fingerprint(normalized)
        existing = _list_history_files(history_dir)
        if existing and self._extract_fp_from_history_name(existing[0].name) == fp:
            return fp

        history_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        snap_name = f"hist_{stamp}_{fp}.naicard.json"
        snap_payload = {k: v for k, v in normalized.items() if k != "present_sections"}
        _atomic_write_json(history_dir / snap_name, snap_payload)

        all_files = _list_history_files(history_dir)
        for stale in all_files[self.max_history :]:
            try:
                stale.unlink()
            except OSError:
                pass
        return fp

    def _read_normalized_file(self, path: Path) -> dict[str, Any]:
        try:
            raw_text = path.read_text(encoding="utf-8-sig")
        except Exception as exc:
            raise RecipeError(f"读取配方文件失败：{exc}") from exc
        try:
            raw_json = json.loads(raw_text)
        except Exception as exc:
            raise RecipeError(f"配方文件 JSON 解析失败：{exc}") from exc
        return normalize_recipe(raw_json)

    def get_latest_meta(self) -> dict[str, Any]:
        with self._lock:
            latest_path, _ = self._paths()
            if not latest_path.is_file():
                return {
                    "ok": True,
                    "exists": False,
                    "path": str(latest_path),
                    "mtime": 0.0,
                    "fingerprint": "",
                    "title": "",
                }
            stat = latest_path.stat()
            try:
                normalized = self._read_normalized_file(latest_path)
                fp = compute_recipe_fingerprint(normalized)
                return {
                    "ok": True,
                    "exists": True,
                    "path": str(latest_path),
                    "mtime": stat.st_mtime,
                    "fingerprint": fp,
                    "title": normalized["title"],
                    "updated_at": normalized["updated_at"],
                }
            except Exception as exc:
                return {
                    "ok": False,
                    "exists": True,
                    "path": str(latest_path),
                    "mtime": stat.st_mtime,
                    "fingerprint": "",
                    "title": "",
                    "error": str(exc),
                }

    def read_latest(self) -> dict[str, Any]:
        with self._lock:
            latest_path, history_dir = self._paths()
            if not latest_path.is_file():
                return {
                    "ok": True,
                    "exists": False,
                    "path": str(latest_path),
                    "mtime": 0.0,
                    "fingerprint": "",
                    "recipe": None,
                }
            normalized = self._read_normalized_file(latest_path)
            fp = self._archive_if_needed(normalized, history_dir)
            mtime = latest_path.stat().st_mtime
            return {
                "ok": True,
                "exists": True,
                "path": str(latest_path),
                "mtime": mtime,
                "fingerprint": fp,
                "recipe": normalized,
            }

    def save_recipe(self, raw_payload: Any) -> dict[str, Any]:
        normalized = normalize_recipe(raw_payload)
        disk_payload = {k: v for k, v in normalized.items() if k != "present_sections"}
        with self._lock:
            latest_path, history_dir = self._paths()
            _atomic_write_json(latest_path, disk_payload)
            fp = self._archive_if_needed(normalized, history_dir)
            mtime = latest_path.stat().st_mtime
            return {
                "ok": True,
                "exists": True,
                "path": str(latest_path),
                "mtime": mtime,
                "fingerprint": fp,
                "recipe": normalized,
            }

    def list_history(self) -> list[dict[str, Any]]:
        with self._lock:
            _, history_dir = self._paths()
            files = _list_history_files(history_dir)
            items: list[dict[str, Any]] = []
            for path in files[: self.max_history]:
                try:
                    normalized = self._read_normalized_file(path)
                except Exception:
                    continue
                chars = normalized.get("characters")
                items.append({
                    "id": path.name,
                    "title": normalized["title"],
                    "updated_at": normalized["updated_at"],
                    "mtime": path.stat().st_mtime,
                    "fingerprint": self._extract_fp_from_history_name(path.name),
                    "present_sections": normalized["present_sections"],
                    "character_count": len(chars) if isinstance(chars, list) else None,
                })
            return items

    def read_history_item(self, item_id: str) -> dict[str, Any]:
        clean_id = str(item_id or "").strip()
        if not clean_id or not _HISTORY_FILENAME_RE.match(clean_id):
            raise RecipeError("非法的历史配方文件名。")
        with self._lock:
            _, history_dir = self._paths()
            resolved_root = history_dir.resolve()
            target = (resolved_root / clean_id).resolve()
            if not target.is_relative_to(resolved_root) or not target.is_file():
                raise RecipeError(f"找不到指定的历史配方：{clean_id}")
            normalized = self._read_normalized_file(target)
            return {
                "ok": True,
                "id": clean_id,
                "path": str(target),
                "fingerprint": compute_recipe_fingerprint(normalized),
                "recipe": normalized,
            }


RECIPE_STORE = RecipeStore()


def get_latest_recipe_meta() -> dict[str, Any]:
    return RECIPE_STORE.get_latest_meta()


def read_latest_recipe() -> dict[str, Any]:
    return RECIPE_STORE.read_latest()


def save_latest_recipe(payload: Any) -> dict[str, Any]:
    return RECIPE_STORE.save_recipe(payload)


def list_recipe_history() -> list[dict[str, Any]]:
    return RECIPE_STORE.list_history()


def read_recipe_history_item(item_id: str) -> dict[str, Any]:
    return RECIPE_STORE.read_history_item(item_id)
