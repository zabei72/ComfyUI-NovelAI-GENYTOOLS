from __future__ import annotations

import copy
import datetime
import hashlib
import hmac
import io
import json
import os
import random
import re
import secrets
import shutil
import sys
import threading
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

from PIL import Image

UI_ONLY_NODE_TYPES = {
    "MarkdownNote",
    "Note",
    "WASFastGroups",
    "FastGroupsBypasser",
    "FastGroupsMuter",
    "Label (rgthree)",
    "Bookmark (rgthree)",
}

KNOWN_OUTPUT_NODE_TYPES = {
    "PreviewImage",
    "SaveImage",
    "SaveToFolderNAI",
    "NAIImageSaverV2",
    "PreviewAny",
    "ShowText|pysssss",
    "easy showAnything",
    "ImageCompare",
}

DEFAULT_GALLERY_DIR = r"F:\AI\综合\NAI\无数据"

# 常见内置/三方节点离线回退规格（ComfyUI 运行时优先从实时 NODE_CLASS_MAPPINGS 反射提取）
BUILTIN_FALLBACK_SPECS: dict[str, dict[str, Any]] = {
    "LoadImage": {
        "input_order": ["image", "upload"],
        "widgets": {
            "image": {"kind": "COMBO", "default": "", "options": []},
        },
        "link_inputs": {},
        "return_types": ["IMAGE", "MASK"],
        "output_node": False,
    },
    "PreviewImage": {
        "input_order": ["images"],
        "widgets": {},
        "link_inputs": {"images": "IMAGE"},
        "return_types": [],
        "output_node": True,
    },
    "SaveImage": {
        "input_order": ["images", "filename_prefix"],
        "widgets": {"filename_prefix": {"kind": "STRING", "default": "ComfyUI"}},
        "link_inputs": {"images": "IMAGE"},
        "return_types": [],
        "output_node": True,
    },
    "PreviewAny": {
        "input_order": ["source"],
        "widgets": {},
        "link_inputs": {"source": "*"},
        "return_types": [],
        "output_node": True,
    },
    "ShowText|pysssss": {
        "input_order": ["text"],
        "widgets": {},
        "link_inputs": {"text": "STRING"},
        "return_types": ["STRING"],
        "output_node": True,
    },
    "easy showAnything": {
        "input_order": ["anything"],
        "widgets": {},
        "link_inputs": {"anything": "*"},
        "return_types": ["*"],
        "output_node": True,
    },
    "ImageCompare": {
        "input_order": ["image_a", "image_b"],
        "widgets": {},
        "link_inputs": {"image_a": "IMAGE", "image_b": "IMAGE"},
        "return_types": [],
        "output_node": True,
    },
    "LayerUtility: TextJoin": {
        "input_order": ["text_1", "text_2", "text_3", "text_4"],
        "widgets": {
            "text_1": {"kind": "STRING", "default": ""},
            "text_2": {"kind": "STRING", "default": ""},
            "text_3": {"kind": "STRING", "default": ""},
            "text_4": {"kind": "STRING", "default": ""},
        },
        "link_inputs": {},
        "return_types": ["STRING"],
        "output_node": False,
    },
    "Seed (rgthree)": {
        "input_order": ["seed"],
        "widgets": {"seed": {"kind": "INT", "default": -1, "min": -1, "max": 0xFFFFFFFFFFFFFFFF}},
        "link_inputs": {},
        "return_types": ["INT"],
        "output_node": False,
    },
}


class MobileBridgeError(ValueError):
    """手机端控制器可控业务异常。"""


def _plugin_root() -> Path:
    return Path(__file__).resolve().parent


def _comfy_root() -> Path:
    # ComfyUI/custom_nodes/ComfyUI-NovelAI-Pro -> parents[1] == ComfyUI
    return _plugin_root().parents[1]


def default_mobile_config_path() -> Path:
    override = os.environ.get("NAI_GENYTOOLS_MOBILE_CONFIG", "").strip()
    if override:
        return Path(override)
    user_default = _comfy_root() / "user" / "default"
    if user_default.is_dir():
        return user_default / "novelai_mobile_config.json"
    return _plugin_root() / ".nai_mobile_config.json"


def workflows_directory() -> Path:
    override = os.environ.get("NAI_GENYTOOLS_WORKFLOWS_DIR", "").strip()
    if override:
        return Path(override)
    return _comfy_root() / "user" / "default" / "workflows"


def drafts_directory() -> Path:
    override = os.environ.get("NAI_GENYTOOLS_MOBILE_DRAFTS_DIR", "").strip()
    if override:
        return Path(override)
    user_default = _comfy_root() / "user" / "default"
    if user_default.is_dir():
        return user_default / "novelai_mobile_drafts"
    return _plugin_root() / ".nai_mobile_drafts"


def _get_folder_paths(folder_paths_module: Any = None) -> Any:
    if folder_paths_module is not None:
        return folder_paths_module
    if "folder_paths" in sys.modules:
        return sys.modules["folder_paths"]
    import folder_paths  # type: ignore

    return folder_paths


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


class MobileConfigStore:
    """线程安全的手机端配置存储（可选 PIN 锁、图库路径、当前激活工作流）。"""

    def __init__(self, file_path: Optional[Path] = None):
        self.file_path = Path(file_path) if file_path else default_mobile_config_path()
        self._lock = threading.RLock()
        self._sessions: set[str] = set()

    def _read_raw(self) -> dict[str, Any]:
        defaults = {
            "pin_salt": "",
            "pin_hash": "",
            "gallery_dir": DEFAULT_GALLERY_DIR,
            "active_workflow": "NovelAI.json",
        }
        if not self.file_path.is_file():
            return defaults
        try:
            data = json.loads(self.file_path.read_text(encoding="utf-8"))
        except Exception:
            return defaults
        if not isinstance(data, dict):
            return defaults
        return {
            "pin_salt": str(data.get("pin_salt") or ""),
            "pin_hash": str(data.get("pin_hash") or ""),
            "gallery_dir": str(data.get("gallery_dir") or DEFAULT_GALLERY_DIR),
            "active_workflow": str(data.get("active_workflow") or "NovelAI.json"),
        }

    def get_public(self) -> dict[str, Any]:
        with self._lock:
            raw = self._read_raw()
        return {
            "pin_enabled": bool(raw["pin_hash"]),
            "gallery_dir": raw["gallery_dir"],
            "active_workflow": raw["active_workflow"],
        }

    def get_gallery_dir(self) -> Path:
        with self._lock:
            return Path(self._read_raw()["gallery_dir"])

    def set_pin(self, pin: str) -> dict[str, Any]:
        clean = str(pin or "").strip()
        with self._lock:
            raw = self._read_raw()
            self._sessions.clear()
            if not clean:
                raw["pin_salt"] = ""
                raw["pin_hash"] = ""
                _atomic_write_json(self.file_path, raw)
                return {"ok": True, "pin_enabled": False}
            if len(clean) < 4 or len(clean) > 32:
                raise MobileBridgeError("PIN 码长度需在 4~32 位之间。")
            salt = secrets.token_hex(16)
            digest = hashlib.sha256(f"{salt}:{clean}".encode("utf-8")).hexdigest()
            raw["pin_salt"] = salt
            raw["pin_hash"] = digest
            _atomic_write_json(self.file_path, raw)
            token = secrets.token_urlsafe(24)
            self._sessions.add(token)
            return {"ok": True, "pin_enabled": True, "token": token}

    def verify_pin(self, pin: str) -> dict[str, Any]:
        clean = str(pin or "").strip()
        with self._lock:
            raw = self._read_raw()
            if not raw["pin_hash"]:
                return {"ok": True, "pin_enabled": False, "token": ""}
            expected = hashlib.sha256(f"{raw['pin_salt']}:{clean}".encode("utf-8")).hexdigest()
            if not hmac.compare_digest(expected, raw["pin_hash"]):
                raise MobileBridgeError("PIN 码不正确。")
            token = secrets.token_urlsafe(24)
            self._sessions.add(token)
            return {"ok": True, "pin_enabled": True, "token": token}

    def is_auth_required(self) -> bool:
        with self._lock:
            return bool(self._read_raw()["pin_hash"])

    def is_token_valid(self, token: str) -> bool:
        with self._lock:
            raw = self._read_raw()
            if not raw["pin_hash"]:
                return True
            return bool(token) and token in self._sessions

    def update_prefs(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            raw = self._read_raw()
            if "gallery_dir" in payload:
                val = str(payload["gallery_dir"] or "").strip().strip('"')
                raw["gallery_dir"] = val or DEFAULT_GALLERY_DIR
            if "active_workflow" in payload:
                raw["active_workflow"] = _safe_workflow_name(str(payload["active_workflow"] or "NovelAI.json"))
            _atomic_write_json(self.file_path, raw)
        return self.get_public()


MOBILE_CONFIG = MobileConfigStore()


def _safe_workflow_name(name: str) -> str:
    clean = Path(str(name or "NovelAI.json").strip()).name
    if not clean or clean.startswith(".") or not clean.lower().endswith(".json"):
        raise MobileBridgeError(f"非法的工作流文件名：{name}")
    return clean


def _draft_path_for(workflow_name: str) -> Path:
    safe_name = _safe_workflow_name(workflow_name)
    stem = safe_name[:-5]
    return drafts_directory() / f"{stem}.draft.json"


def list_workflows() -> list[dict[str, Any]]:
    wf_dir = workflows_directory()
    d_dir = drafts_directory()
    if not wf_dir.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for path in sorted(wf_dir.glob("*.json"), key=lambda p: (0 if p.name == "NovelAI.json" else 1, p.name.lower())):
        if path.name.startswith(".") or not path.is_file():
            continue
        draft_file = d_dir / f"{path.stem}.draft.json"
        items.append({
            "name": path.name,
            "is_default": path.name == "NovelAI.json",
            "has_draft": draft_file.is_file(),
            "mtime": path.stat().st_mtime,
        })
    return items


def _assign_node_groups(workflow: dict[str, Any]) -> dict[int, str]:
    groups = workflow.get("groups") or []
    result: dict[int, str] = {}
    for node in workflow.get("nodes") or []:
        nid = node.get("id")
        pos = node.get("pos")
        if nid is None or not isinstance(pos, (list, tuple)) or len(pos) < 2:
            continue
        x, y = float(pos[0]), float(pos[1])
        size = node.get("size") or [200, 100]
        cx = x + float(size[0] if len(size) > 0 else 200) * 0.5
        cy = y + float(size[1] if len(size) > 1 else 100) * 0.5
        matched = "未分组"
        best_area = float("inf")
        for g in groups:
            b = g.get("bounding")
            if not isinstance(b, (list, tuple)) or len(b) < 4:
                continue
            gx, gy, gw, gh = float(b[0]), float(b[1]), float(b[2]), float(b[3])
            # 节点左上角或中心落在分组矩形内即归属该组（多组重叠时取面积最小组）
            in_tl = (gx - 12 <= x <= gx + gw + 12) and (gy - 40 <= y <= gy + gh + 12)
            in_c = (gx <= cx <= gx + gw) and (gy - 30 <= cy <= gy + gh)
            if in_tl or in_c:
                area = abs(gw * gh)
                if area < best_area:
                    best_area = area
                    matched = str(g.get("title") or "未命名分组")
        result[int(nid)] = matched
    return result


def load_workflow_state(workflow_name: str = "NovelAI.json") -> dict[str, Any]:
    clean_name = _safe_workflow_name(workflow_name)
    wf_dir = workflows_directory().resolve()
    orig_path = (wf_dir / clean_name).resolve()
    if not orig_path.is_relative_to(wf_dir) or not orig_path.is_file():
        raise MobileBridgeError(f"找不到工作流文件：{clean_name}")

    draft_path = _draft_path_for(clean_name)
    has_draft = draft_path.is_file()
    source_path = draft_path if has_draft else orig_path

    try:
        workflow = json.loads(source_path.read_text(encoding="utf-8"))
    except Exception as exc:
        if has_draft:
            workflow = json.loads(orig_path.read_text(encoding="utf-8"))
            has_draft = False
        else:
            raise MobileBridgeError(f"解析工作流失败：{exc}") from exc

    group_map = _assign_node_groups(workflow)
    specs = extract_node_specs()
    aligned_widgets: dict[str, dict[str, Any]] = {}
    for node in workflow.get("nodes") or []:
        nid = str(node.get("id"))
        ntype = str(node.get("type") or "")
        spec = specs.get(ntype) or _infer_spec_from_node(node)
        aligned_widgets[nid] = extract_node_widget_values(node, spec)

    return {
        "ok": True,
        "name": clean_name,
        "has_draft": has_draft,
        "workflow": workflow,
        "node_groups": {str(k): v for k, v in group_map.items()},
        "aligned_widgets": aligned_widgets,
    }


def save_workflow_draft(workflow_name: str, workflow_data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(workflow_data, dict) or not isinstance(workflow_data.get("nodes"), list):
        raise MobileBridgeError("无效的工作流数据。")
    clean_name = _safe_workflow_name(workflow_name)
    draft_path = _draft_path_for(clean_name)
    _atomic_write_json(draft_path, workflow_data)
    return {"ok": True, "name": clean_name, "has_draft": True}


def reset_workflow_draft(workflow_name: str) -> dict[str, Any]:
    clean_name = _safe_workflow_name(workflow_name)
    draft_path = _draft_path_for(clean_name)
    if draft_path.is_file():
        draft_path.unlink()
    return load_workflow_state(clean_name)


def _spec_from_input_types(cls: Any) -> dict[str, Any]:
    widgets: dict[str, dict[str, Any]] = {}
    link_inputs: dict[str, str] = {}
    input_order: list[str] = []

    try:
        it = cls.INPUT_TYPES() or {}
    except Exception:
        it = {}

    for group_name in ("required", "optional"):
        grp = it.get(group_name) or {}
        if not isinstance(grp, dict):
            continue
        for name, spec_val in grp.items():
            if not isinstance(spec_val, (list, tuple)) or not spec_val:
                continue
            raw_type = spec_val[0]
            cfg = spec_val[1] if len(spec_val) > 1 and isinstance(spec_val[1], dict) else {}
            if raw_type == "IMAGEUPLOAD" or str(raw_type) == "IMAGEUPLOAD":
                continue
            input_order.append(name)
            force_input = bool(cfg.get("forceInput"))
            is_combo = isinstance(raw_type, (list, tuple))
            if is_combo:
                options = list(raw_type)
                widgets[name] = {
                    "kind": "COMBO",
                    "options": options,
                    "default": cfg.get("default", options[0] if options else ""),
                    "force_input": force_input,
                }
            elif raw_type in ("INT", "FLOAT", "STRING", "BOOLEAN"):
                widgets[name] = {
                    "kind": str(raw_type),
                    "default": cfg.get("default"),
                    "min": cfg.get("min"),
                    "max": cfg.get("max"),
                    "step": cfg.get("step"),
                    "multiline": bool(cfg.get("multiline")),
                    "control_after_generate": cfg.get("control_after_generate"),
                    "force_input": force_input,
                }
            else:
                link_inputs[name] = str(raw_type)

    return {
        "input_order": input_order,
        "widgets": widgets,
        "link_inputs": link_inputs,
        "return_types": list(getattr(cls, "RETURN_TYPES", ()) or ()),
        "output_node": bool(getattr(cls, "OUTPUT_NODE", False)),
    }


def extract_node_specs(node_mappings: Optional[dict[str, Any]] = None) -> dict[str, dict[str, Any]]:
    specs: dict[str, dict[str, Any]] = copy.deepcopy(BUILTIN_FALLBACK_SPECS)

    if node_mappings is None:
        comfy_nodes = sys.modules.get("nodes")
        runtime_map = getattr(comfy_nodes, "NODE_CLASS_MAPPINGS", None)
        if isinstance(runtime_map, dict) and runtime_map:
            node_mappings = runtime_map
        else:
            try:
                from .modular_registry_v3 import NODE_CLASS_MAPPINGS as LOCAL_MAPPINGS

                node_mappings = LOCAL_MAPPINGS
            except Exception:
                node_mappings = {}

    for cls_name, cls in (node_mappings or {}).items():
        if cls_name and cls is not None:
            specs[str(cls_name)] = _spec_from_input_types(cls)

    return specs


def _infer_spec_from_node(node: dict[str, Any]) -> dict[str, Any]:
    """针对未安装或离线缺失的第三方节点，从其工作流 inputs 结构兜底还原规格。"""
    input_order: list[str] = []
    widgets: dict[str, dict[str, Any]] = {}
    link_inputs: dict[str, str] = {}
    for inp in node.get("inputs") or []:
        name = str(inp.get("name") or "")
        if not name:
            continue
        raw_type = str(inp.get("type") or "*")
        if raw_type == "IMAGEUPLOAD":
            continue
        input_order.append(name)
        if isinstance(inp.get("widget"), dict):
            kind = raw_type if raw_type in ("INT", "FLOAT", "STRING", "BOOLEAN", "COMBO") else "STRING"
            widgets[name] = {"kind": kind, "default": None, "options": []}
        else:
            link_inputs[name] = raw_type
    ntype = str(node.get("type") or "")
    return {
        "input_order": input_order,
        "widgets": widgets,
        "link_inputs": link_inputs,
        "return_types": [str(o.get("type") or "*") for o in (node.get("outputs") or [])],
        "output_node": ntype in KNOWN_OUTPUT_NODE_TYPES or any(
            k in ntype.lower() for k in ("preview", "save", "showtext", "showanything", "compare")
        ),
    }


def _value_matches_widget(val: Any, meta: dict[str, Any]) -> tuple[bool, int]:
    """校验值与 widget 元数据是否类型和边界兼容，返回 (是否可用, 匹配得分)。"""
    kind = meta.get("kind", "STRING")
    if kind == "BOOLEAN":
        if isinstance(val, bool):
            return True, 4
        return False, -4
    if kind == "INT":
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            return False, -4
        iv = int(round(float(val)))
        lo, hi = meta.get("min"), meta.get("max")
        if lo is not None and iv < lo:
            return False, -2
        if hi is not None and iv > hi:
            return False, -2
        return True, 3 if isinstance(val, int) or float(val).is_integer() else 1
    if kind == "FLOAT":
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            return False, -4
        fv = float(val)
        lo, hi = meta.get("min"), meta.get("max")
        if lo is not None and fv < lo:
            return False, -2
        if hi is not None and fv > hi:
            return False, -2
        return True, 2
    if kind == "COMBO":
        opts = meta.get("options") or []
        if opts and val in opts:
            return True, 5
        if isinstance(val, str):
            return True, 1
        return False, -4
    # STRING
    if isinstance(val, str):
        return True, 3
    if val is None:
        return True, 0
    return False, -2


def _coerce_widget_value(val: Any, meta: dict[str, Any]) -> Any:
    kind = meta.get("kind", "STRING")
    default = meta.get("default")
    if kind == "BOOLEAN":
        return val if isinstance(val, bool) else bool(default if default is not None else False)
    if kind == "INT":
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            return default if default is not None else 0
        iv = int(round(float(val)))
        lo, hi = meta.get("min"), meta.get("max")
        if lo is not None and iv < lo:
            return default if default is not None else int(lo)
        if hi is not None and iv > hi:
            return default if default is not None else int(hi)
        return iv
    if kind == "FLOAT":
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            return default if default is not None else 0.0
        fv = float(val)
        lo, hi = meta.get("min"), meta.get("max")
        if lo is not None and fv < lo:
            return default if default is not None else float(lo)
        if hi is not None and fv > hi:
            return default if default is not None else float(hi)
        return fv
    if kind == "COMBO":
        opts = meta.get("options") or []
        if opts and val not in opts:
            return default if default in opts else opts[0]
        return val if val is not None else (default or "")
    # STRING
    if val is None:
        return default if default is not None else ""
    return str(val)


def _is_control_value(val: Any) -> bool:
    if val in ("fixed", "increment", "decrement", "randomize"):
        return True
    if isinstance(val, int) and not isinstance(val, bool) and val in (0, 1, 2, 3):
        return True
    return False


def extract_node_widget_values(node: dict[str, Any], node_spec: dict[str, Any]) -> dict[str, Any]:
    """智能对齐工作流 nodes[].widgets_values 与后端 INPUT_TYPES widget 名称。"""
    raw_wv = node.get("widgets_values")
    widgets_meta = node_spec.get("widgets") or {}
    input_order = node_spec.get("input_order") or []

    # 按 input_order 过滤出真正的 widget 字段（非 forceInput）
    ordered_names = [
        name for name in input_order
        if name in widgets_meta and not widgets_meta[name].get("force_input")
    ]
    if not ordered_names:
        return {}

    if isinstance(raw_wv, dict):
        return {
            name: _coerce_widget_value(raw_wv.get(name, widgets_meta[name].get("default")), widgets_meta[name])
            for name in ordered_names
        }

    if not isinstance(raw_wv, list) or not raw_wv:
        return {name: widgets_meta[name].get("default") for name in ordered_names}

    n_spec = len(ordered_names)
    n_wv = len(raw_wv)

    # 候选偏移路径生成器：0=顺序前缀，其它=在 seed/noise_seed 后面跳过 control_after_generate
    seed_indices = [
        i for i, wname in enumerate(ordered_names)
        if wname in ("seed", "noise_seed") or widgets_meta[wname].get("control_after_generate")
    ]

    candidates: list[tuple[int, list[Any]]] = []
    # 方案 1：直接顺序映射
    candidates.append((0, [raw_wv[i] if i < n_wv else widgets_meta[ordered_names[i]].get("default") for i in range(n_spec)]))

    # 方案 2：若多出元素且节点含 seed，尝试在 seed 后跳过 control_after_generate 槽位（同分时优先此方案）
    if n_wv > n_spec and seed_indices:
        mapped: list[Any] = []
        cursor = 0
        skipped = False
        for idx, wname in enumerate(ordered_names):
            val = raw_wv[cursor] if cursor < n_wv else widgets_meta[wname].get("default")
            mapped.append(val)
            cursor += 1
            if idx in seed_indices and cursor < n_wv and _is_control_value(raw_wv[cursor]):
                cursor += 1
                skipped = True
        if skipped:
            candidates.append((2, mapped))

    # 评分选最优匹配
    best_score = -10**9
    best_mapped = candidates[0][1]
    for bonus, cand in candidates:
        score = bonus
        for wname, val in zip(ordered_names, cand):
            _, s = _value_matches_widget(val, widgets_meta[wname])
            score += s
        if score > best_score:
            best_score = score
            best_mapped = cand

    result = {
        wname: _coerce_widget_value(val, widgets_meta[wname])
        for wname, val in zip(ordered_names, best_mapped)
    }
    overrides = node.get("mobile_widgets")
    if isinstance(overrides, dict):
        for wname in ordered_names:
            if wname in overrides:
                result[wname] = _coerce_widget_value(overrides[wname], widgets_meta[wname])
    return result


def _resolve_subgraph_expansion(
    workflow: dict[str, Any],
    node_specs: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """展开处于启用态 (mode == 0) 的 ComfyUI Subgraph，静音/旁路的子图跳过。"""
    defs = workflow.get("definitions") or {}
    subgraphs = defs.get("subgraphs") or []
    if not subgraphs:
        return workflow

    sg_by_id = {str(sg.get("id")): sg for sg in subgraphs if isinstance(sg, dict) and sg.get("id")}
    wf = copy.deepcopy(workflow)
    nodes = list(wf.get("nodes") or [])
    links = list(wf.get("links") or [])

    # 快速判断是否有启用的 subgraph
    active_sg_nodes = [n for n in nodes if str(n.get("type") or "") in sg_by_id and int(n.get("mode", 0)) == 0]
    if not active_sg_nodes:
        return wf

    max_node_id = max([int(n.get("id", 0)) for n in nodes] + [1000])
    max_link_id = max([int(l[0]) for l in links if isinstance(l, (list, tuple)) and l] + [1000])

    # 如果某 subgraph 处于启用态，将其内部节点与链接展平到顶层图
    for sg_node in active_sg_nodes:
        sg_def = sg_by_id[str(sg_node["type"])]
        sg_nodes = sg_def.get("nodes") or []
        sg_links = sg_def.get("links") or []
        sg_in_node = next((sn for sn in sg_nodes if str(sn.get("id")) == "-10"), None)
        sg_out_node = next((sn for sn in sg_nodes if str(sn.get("id")) == "-20"), None)

        id_map: dict[int, int] = {}
        new_inner_nodes: list[dict[str, Any]] = []
        for sn in sg_nodes:
            old_id = int(sn.get("id", 0))
            if old_id < 0:
                continue
            max_node_id += 1
            id_map[old_id] = max_node_id
            cloned = copy.deepcopy(sn)
            cloned["id"] = max_node_id
            new_inner_nodes.append(cloned)

        # 查找连接外部 -> sg_node 输入端口的 link
        ext_in_source_by_name: dict[str, tuple[int, int]] = {}
        links_by_id = {int(l[0]): l for l in links if isinstance(l, (list, tuple)) and len(l) >= 5}
        for ext_inp in sg_node.get("inputs") or []:
            lid = ext_inp.get("link")
            if lid and int(lid) in links_by_id:
                lobj = links_by_id[int(lid)]
                ext_in_source_by_name[str(ext_inp.get("name") or "")] = (int(lobj[1]), int(lobj[2]))

        # 替换内部链接并映射到外层
        inner_out_source_by_slot: dict[int, tuple[int, int]] = {}
        for sl in sg_links:
            if isinstance(sl, dict):
                o_id, o_slot = int(sl.get("origin_id", 0)), int(sl.get("origin_slot", 0))
                t_id, t_slot = int(sl.get("target_id", 0)), int(sl.get("target_slot", 0))
                l_type = str(sl.get("type") or "*")
            elif isinstance(sl, (list, tuple)) and len(sl) >= 6:
                o_id, o_slot, t_id, t_slot, l_type = int(sl[1]), int(sl[2]), int(sl[3]), int(sl[4]), str(sl[5])
            else:
                continue

            # 解析源头
            if o_id == -10:
                sg_outputs = (sg_in_node or {}).get("outputs") or []
                port_name = str(sg_outputs[o_slot].get("name") or "") if o_slot < len(sg_outputs) else ""
                src = ext_in_source_by_name.get(port_name)
                if not src:
                    continue
                real_src_id, real_src_slot = src
            elif o_id in id_map:
                real_src_id, real_src_slot = id_map[o_id], o_slot
            else:
                continue

            if t_id == -20:
                inner_out_source_by_slot[t_slot] = (real_src_id, real_src_slot)
                continue

            if t_id not in id_map:
                continue
            max_link_id += 1
            real_dst_id = id_map[t_id]
            # 更新目标节点 input link 编号
            for dn in new_inner_nodes:
                if dn["id"] == real_dst_id:
                    inps = dn.get("inputs") or []
                    if t_slot < len(inps):
                        inps[t_slot]["link"] = max_link_id
            links.append([max_link_id, real_src_id, real_src_slot, real_dst_id, t_slot, l_type])

        # 将原指向 sg_node 输出的外部链接重定向至内部真实节点
        sg_parent_id = int(sg_node["id"])
        for lobj in links:
            if isinstance(lobj, list) and len(lobj) >= 5 and int(lobj[1]) == sg_parent_id:
                mapped_out = inner_out_source_by_slot.get(int(lobj[2]))
                if mapped_out:
                    lobj[1], lobj[2] = mapped_out[0], mapped_out[1]

        # 去掉外层占位 sg_node，加入展开后的节点
        nodes = [n for n in nodes if int(n.get("id", 0)) != sg_parent_id] + new_inner_nodes

    wf["nodes"] = nodes
    wf["links"] = links
    return wf


def compile_ui_workflow_to_api(
    workflow: dict[str, Any],
    node_specs: Optional[dict[str, dict[str, Any]]] = None,
    random_seed_fn: Optional[Callable[[], int]] = None,
) -> dict[str, Any]:
    """将 ComfyUI UI 工作流完整编译为标准 /prompt API 执行图（支持 mode=0/2/4、Reroute、Subgraph、Seed(rgthree)）。"""
    if not isinstance(workflow, dict) or not isinstance(workflow.get("nodes"), list):
        raise MobileBridgeError("工作流缺少 nodes 列表，无法编译。")

    specs = node_specs if node_specs is not None else extract_node_specs()
    rng = random_seed_fn or (lambda: random.randint(1, 0xFFFFFFFF))

    expanded_wf = _resolve_subgraph_expansion(workflow, specs)
    raw_nodes = expanded_wf.get("nodes") or []
    raw_links = expanded_wf.get("links") or []

    nodes_by_id: dict[int, dict[str, Any]] = {}
    for n in raw_nodes:
        if isinstance(n, dict) and n.get("id") is not None:
            nodes_by_id[int(n["id"])] = n

    links_by_id: dict[int, tuple[int, int, str]] = {}
    for lobj in raw_links:
        if isinstance(lobj, (list, tuple)) and len(lobj) >= 5:
            lid = int(lobj[0])
            origin_id = int(lobj[1])
            origin_slot = int(lobj[2])
            ltype = str(lobj[5]) if len(lobj) > 5 else "*"
            links_by_id[lid] = (origin_id, origin_slot, ltype)

    resolved_seeds: dict[str, int] = {}

    def _resolve_scalar(node_id: int, visited: set[int]) -> Any:
        if node_id in visited:
            return None
        visited = visited | {node_id}
        src = nodes_by_id.get(node_id)
        if not src:
            return None
        mode = int(src.get("mode", 0))
        if mode == 2:
            return None
        ntype = str(src.get("type") or "")
        if ntype == "PrimitiveNode":
            wv = src.get("widgets_values")
            return wv[0] if isinstance(wv, list) and wv else None
        if ntype == "Seed (rgthree)":
            sid = str(node_id)
            if sid not in resolved_seeds:
                wv = src.get("widgets_values")
                raw_seed = wv[0] if isinstance(wv, list) and wv else -1
                try:
                    val = int(raw_seed)
                except Exception:
                    val = -1
                resolved_seeds[sid] = rng() if val < 0 else val
            return resolved_seeds[sid]
        return None

    def _resolve_source(
        origin_id: int,
        origin_slot: int,
        expected_type: str = "*",
        visited: Optional[set[int]] = None,
    ) -> Optional[list[Any]]:
        seen = visited or set()
        if origin_id in seen:
            return None
        seen = seen | {origin_id}

        src = nodes_by_id.get(origin_id)
        if not src:
            return None
        mode = int(src.get("mode", 0))
        if mode == 2:  # Muted
            return None

        ntype = str(src.get("type") or "")
        if ntype in UI_ONLY_NODE_TYPES:
            return None

        # Seed(rgthree) / PrimitiveNode 在输入端如果是标量节点，优先看目标字段是标量还是节点输出
        if ntype == "PrimitiveNode":
            return None

        if ntype == "Reroute":
            for inp in src.get("inputs") or []:
                lid = inp.get("link")
                if lid is not None and int(lid) in links_by_id:
                    up_id, up_slot, up_type = links_by_id[int(lid)]
                    return _resolve_source(up_id, up_slot, expected_type or up_type, seen)
            return None

        if mode == 4:  # Bypassed：沿同类型输入透传向上游回溯
            src_inputs = src.get("inputs") or []
            matched_link = None
            fallback_link = None
            for inp in src_inputs:
                lid = inp.get("link")
                if lid is None or int(lid) not in links_by_id:
                    continue
                if fallback_link is None:
                    fallback_link = int(lid)
                inp_type = str(inp.get("type") or "*")
                if expected_type and expected_type != "*" and (inp_type == expected_type or inp_type == "*"):
                    matched_link = int(lid)
                    break
            chosen = matched_link or fallback_link
            if chosen is not None:
                up_id, up_slot, up_type = links_by_id[chosen]
                return _resolve_source(up_id, up_slot, expected_type or up_type, seen)
            return None

        return [str(origin_id), int(origin_slot)]

    api_nodes: dict[str, dict[str, Any]] = {}
    output_node_ids: list[str] = []

    for nid, node in nodes_by_id.items():
        mode = int(node.get("mode", 0))
        if mode != 0:
            continue
        ntype = str(node.get("type") or "")
        if ntype in UI_ONLY_NODE_TYPES or ntype in ("Reroute", "PrimitiveNode"):
            continue

        spec = specs.get(ntype) or _infer_spec_from_node(node)
        widgets = extract_node_widget_values(node, spec)
        node_inputs: dict[str, Any] = {}

        # 先记录所有带有效连接且向上能追踪到非静音节点的输入端口
        linked_inputs: dict[str, Any] = {}
        for inp in node.get("inputs") or []:
            iname = str(inp.get("name") or "")
            if not iname:
                continue
            lid = inp.get("link")
            if lid is None or int(lid) not in links_by_id:
                continue
            up_id, up_slot, up_type = links_by_id[int(lid)]
            # 检查上游是不是标量节点（PrimitiveNode 或 Seed (rgthree) 连 INT widget）
            up_node = nodes_by_id.get(up_id)
            up_type_name = str((up_node or {}).get("type") or "")
            if up_type_name in ("PrimitiveNode", "Seed (rgthree)") and int((up_node or {}).get("mode", 0)) == 0:
                scalar_val = _resolve_scalar(up_id, set())
                if scalar_val is not None:
                    linked_inputs[iname] = scalar_val
                    continue
            expected = str(inp.get("type") or up_type or "*")
            resolved = _resolve_source(up_id, up_slot, expected)
            if resolved is not None:
                linked_inputs[iname] = resolved

        # 合并 widget 值与连线输入（连线优先；如果某 widget 被连线到无效/静音节点则回落 widget 值）
        for wname, wval in widgets.items():
            if wname in linked_inputs:
                node_inputs[wname] = linked_inputs[wname]
            else:
                # 处理 Seed(rgthree) 自身作为节点执行（若被留下），确保不传 -1
                if ntype == "Seed (rgthree)" and wname == "seed":
                    sid = str(nid)
                    if sid not in resolved_seeds:
                        try:
                            s_int = int(wval)
                        except Exception:
                            s_int = -1
                        resolved_seeds[sid] = rng() if s_int < 0 else s_int
                    node_inputs[wname] = resolved_seeds[sid]
                else:
                    node_inputs[wname] = wval

        for iname, lval in linked_inputs.items():
            if iname not in node_inputs:
                node_inputs[iname] = lval

        api_entry: dict[str, Any] = {
            "class_type": ntype,
            "inputs": node_inputs,
        }
        title = str(node.get("title") or "").strip()
        if title:
            api_entry["_meta"] = {"title": title}

        api_nodes[str(nid)] = api_entry
        if spec.get("output_node") or ntype in KNOWN_OUTPUT_NODE_TYPES:
            output_node_ids.append(str(nid))

    if not output_node_ids:
        raise MobileBridgeError("当前启用的分支里没有任何预览或保存输出节点，请至少启用一个输出节点。")

    # 从活跃输出节点反向 BFS 裁剪不可达死节点
    reachable: set[str] = set()
    queue = list(output_node_ids)
    while queue:
        cur = queue.pop()
        if cur in reachable or cur not in api_nodes:
            continue
        reachable.add(cur)
        for val in (api_nodes[cur].get("inputs") or {}).values():
            if isinstance(val, list) and len(val) == 2:
                dep_id = str(val[0])
                if dep_id in api_nodes and dep_id not in reachable:
                    queue.append(dep_id)

    pruned_prompt = {nid: api_nodes[nid] for nid in api_nodes if nid in reachable}
    return {
        "ok": True,
        "prompt": pruned_prompt,
        "node_count": len(pruned_prompt),
        "output_nodes": [nid for nid in output_node_ids if nid in reachable],
        "resolved_seeds": resolved_seeds,
    }


def build_langbai_style_catalog() -> dict[str, Any]:
    """返回对齐浪白排序规则的风格清单及首张预览图 URL，供手机端网格选择器使用。"""
    from . import style_preset

    labels = style_preset._read_presets()
    entries = style_preset._entries()
    groups_order: list[str] = []
    items: list[dict[str, Any]] = []

    for idx, label in enumerate(labels):
        if label == style_preset.EMPTY_CHOICE:
            continue
        entry = entries.get(label)
        if not entry:
            continue
        group = entry["group"]
        if group not in groups_order:
            groups_order.append(group)
        files = style_preset._preview_files(entry["id"])
        thumb_url = ""
        if files:
            from urllib.parse import quote

            thumb_url = f"/nai_style/file?preset={quote(entry['id'], safe='')}&name={quote(files[0][0], safe='')}"
        items.append({
            "index": idx + 1,
            "label": label,
            "name": entry["name"],
            "group": group,
            "id": entry["id"],
            "thumb_url": thumb_url,
            "preview_count": len(files),
        })

    return {"ok": True, "groups": groups_order, "items": items}


def save_uploaded_image_or_mask(
    filename: str,
    image_bytes: bytes,
    mask_bytes: Optional[bytes] = None,
    input_dir: Optional[Path] = None,
    folder_paths_module: Any = None,
) -> dict[str, Any]:
    """保存手机端上传的原图，或按 ComfyUI LoadImage 规范合成局部重绘 Alpha 蒙版图。"""
    if not image_bytes:
        raise MobileBridgeError("上传的图片数据为空。")

    if input_dir is None:
        fp = _get_folder_paths(folder_paths_module)
        base_input = Path(fp.get_input_directory())
    else:
        base_input = Path(input_dir)

    target_dir = base_input / "mobile_uploads"
    target_dir.mkdir(parents=True, exist_ok=True)

    clean_stem = re.sub(r"[^A-Za-z0-9_\u4e00-\u9fff-]", "_", Path(filename or "upload").stem)[:48] or "upload"
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix = Path(filename or "upload.png").suffix.lower()
    if suffix not in (".png", ".jpg", ".jpeg", ".webp"):
        suffix = ".png"

    with Image.open(io.BytesIO(image_bytes)) as src_img:
        if mask_bytes:
            # 局部重绘：ComfyUI LoadImage 将 Alpha == 0 视作 MASK=1.0（需要重绘区域）
            rgba = src_img.convert("RGBA")
            with Image.open(io.BytesIO(mask_bytes)) as mask_img:
                mask_l = mask_img.convert("RGBA")
                if mask_l.size != rgba.size:
                    mask_l = mask_l.resize(rgba.size, Image.Resampling.NEAREST)
                import numpy as np

                base_arr = np.array(rgba, dtype=np.uint8)
                mask_arr = np.array(mask_l, dtype=np.uint8)
                # 涂抹区（画布绘制的蒙版像素非透明或高亮）→ Alpha=0
                drawn = mask_arr[:, :, 3] > 20
                new_alpha = np.where(drawn, 0, base_arr[:, :, 3])
                base_arr[:, :, 3] = new_alpha.astype(np.uint8)
                out_img = Image.fromarray(base_arr, mode="RGBA")
            out_name = f"mask_{stamp}_{clean_stem}_{uuid.uuid4().hex[:6]}.png"
            out_path = target_dir / out_name
            out_img.save(out_path, format="PNG", compress_level=1)
        else:
            out_name = f"img_{stamp}_{clean_stem}_{uuid.uuid4().hex[:6]}{suffix}"
            out_path = target_dir / out_name
            has_alpha = "A" in src_img.getbands()
            if suffix == ".png":
                src_img.convert("RGBA" if has_alpha else "RGB").save(out_path, format="PNG", compress_level=1)
            elif suffix in (".jpg", ".jpeg"):
                src_img.convert("RGB").save(out_path, format="JPEG", quality=94)
            else:
                src_img.convert("RGBA" if has_alpha else "RGB").save(out_path, format="WEBP", quality=92)

    rel_name = f"mobile_uploads/{out_name}"
    return {
        "ok": True,
        "name": rel_name,
        "filename": out_name,
        "subfolder": "mobile_uploads",
        "type": "input",
        "has_mask": bool(mask_bytes),
    }


def transfer_image_to_input(
    source_kind: str,
    filename: str,
    subfolder: str = "",
    image_type: str = "temp",
    folder_paths_module: Any = None,
) -> dict[str, Any]:
    """将 ComfyUI 刚生成的图或无数据图库里的图转入 input/mobile_uploads/，供二次编辑节点使用。"""
    kind = str(source_kind or "comfy").strip().lower()
    if kind == "gallery":
        src_path = resolve_gallery_file(filename)
    elif kind == "comfy":
        from .preview_ps_bridge import resolve_comfy_image_path

        src_path = resolve_comfy_image_path(
            filename=filename,
            subfolder=subfolder,
            image_type=image_type,
            folder_paths_module=folder_paths_module,
        )
    else:
        raise MobileBridgeError(f"不支持的图片来源类型：{source_kind}")

    fp = _get_folder_paths(folder_paths_module)
    input_dir = Path(fp.get_input_directory())
    target_dir = input_dir / "mobile_uploads"
    target_dir.mkdir(parents=True, exist_ok=True)

    ext = src_path.suffix.lower() if src_path.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") else ".png"
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_name = f"xfer_{stamp}_{uuid.uuid4().hex[:6]}{ext}"
    shutil.copy2(src_path, target_dir / out_name)

    return {
        "ok": True,
        "name": f"mobile_uploads/{out_name}",
        "filename": out_name,
        "subfolder": "mobile_uploads",
        "type": "input",
    }


def list_gallery_images(page: int = 1, page_size: int = 24, gallery_dir: Optional[Path] = None) -> dict[str, Any]:
    root = Path(gallery_dir) if gallery_dir else MOBILE_CONFIG.get_gallery_dir()
    if not root.is_dir():
        return {"ok": True, "dir": str(root), "exists": False, "total": 0, "page": 1, "pages": 1, "items": []}

    valid_exts = {".png", ".jpg", ".jpeg", ".webp"}
    entries: list[tuple[float, int, str]] = []
    try:
        for de in os.scandir(root):
            if not de.is_file():
                continue
            if Path(de.name).suffix.lower() not in valid_exts:
                continue
            st = de.stat()
            entries.append((st.st_mtime, st.st_size, de.name))
    except OSError as exc:
        raise MobileBridgeError(f"读取图库目录失败：{exc}") from exc

    entries.sort(key=lambda item: (item[0], item[2]), reverse=True)
    total = len(entries)
    clean_size = max(6, min(60, int(page_size)))
    pages = max(1, (total + clean_size - 1) // clean_size)
    clean_page = max(1, min(pages, int(page)))
    start = (clean_page - 1) * clean_size
    slice_items = entries[start : start + clean_size]

    from urllib.parse import quote

    items = []
    for mtime, size_bytes, name in slice_items:
        q = quote(name, safe="")
        items.append({
            "name": name,
            "mtime": mtime,
            "size_bytes": size_bytes,
            "thumb_url": f"/novelai_v2/mobile/gallery/thumb?name={q}",
            "file_url": f"/novelai_v2/mobile/gallery/file?name={q}",
        })

    return {
        "ok": True,
        "dir": str(root),
        "exists": True,
        "total": total,
        "page": clean_page,
        "page_size": clean_size,
        "pages": pages,
        "items": items,
    }


def resolve_gallery_file(filename: str, gallery_dir: Optional[Path] = None) -> Path:
    clean = str(filename or "").strip()
    if not clean or "\x00" in clean or "/" in clean or "\\" in clean or ":" in clean:
        raise MobileBridgeError("非法的图库文件名。")
    root = (Path(gallery_dir) if gallery_dir else MOBILE_CONFIG.get_gallery_dir()).resolve()
    target = (root / clean).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        raise MobileBridgeError(f"找不到图库文件：{clean}")
    return target


def build_gallery_thumbnail(
    filename: str,
    max_side: int = 380,
    gallery_dir: Optional[Path] = None,
    thumb_cache_dir: Optional[Path] = None,
    folder_paths_module: Any = None,
) -> Path:
    src = resolve_gallery_file(filename, gallery_dir=gallery_dir)
    if thumb_cache_dir is None:
        fp = _get_folder_paths(folder_paths_module)
        cache_dir = Path(fp.get_temp_directory()) / "nai_mobile_thumbs"
    else:
        cache_dir = Path(thumb_cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)

    st = src.stat()
    key = hashlib.sha1(f"{src.name}|{st.st_mtime_ns}|{st.st_size}|{max_side}".encode("utf-8")).hexdigest()[:16]
    thumb_path = cache_dir / f"{key}.jpg"
    if thumb_path.is_file():
        return thumb_path

    with Image.open(src) as img:
        rgb = img.convert("RGB")
        rgb.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        tmp = thumb_path.with_name(f"{thumb_path.name}.{uuid.uuid4().hex[:6]}.tmp")
        rgb.save(tmp, format="JPEG", quality=82)
        os.replace(tmp, thumb_path)
    return thumb_path
