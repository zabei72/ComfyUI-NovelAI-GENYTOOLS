from __future__ import annotations

import base64
import io
import json
import re
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Iterable


ALLOWED_EXTENSIONS = {".naiv4vibe", ".naiv4vibebundle"}
MAX_FILE_BYTES = 128 * 1024 * 1024
VIBE_MODEL_KEYS = {
    "nai-diffusion-4-full": "v4full",
    "nai-diffusion-4-curated-preview": "v4curated",
    "nai-diffusion-4-5-full": "v4-5full",
    "nai-diffusion-4-5-curated": "v4-5curated",
}


def vibe_directory() -> Path:
    try:
        import folder_paths
        root = Path(folder_paths.get_input_directory())
    except Exception:
        root = Path(tempfile.gettempdir()) / "comfyui_input"
    path = root / "novelai_vibes"
    path.mkdir(parents=True, exist_ok=True)
    return path


def safe_filename(name: str) -> str:
    source = Path(name or "vibe.naiv4vibe").name
    stem = re.sub(r"[^0-9A-Za-z._\-\u4e00-\u9fff]+", "_", Path(source).stem).strip("._") or "vibe"
    suffix = Path(source).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise ValueError("只允许上传 .naiv4vibe 或 .naiv4vibeBundle 文件。")
    canonical_suffix = ".naiv4vibeBundle" if suffix == ".naiv4vibebundle" else ".naiv4vibe"
    return stem[:120] + canonical_suffix


def list_vibe_files() -> list[str]:
    root = vibe_directory()
    return sorted(
        [item.name for item in root.iterdir() if item.is_file() and item.suffix.lower() in ALLOWED_EXTENSIONS],
        key=str.lower,
    ) or ["（请点击上传 Vibe 文件）"]


def _decode_container(data: bytes) -> Any:
    try:
        return json.loads(data.decode("utf-8-sig"))
    except Exception:
        pass
    if zipfile.is_zipfile(io.BytesIO(data)):
        values = []
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for name in archive.namelist():
                if name.lower().endswith((".json", ".msgpack", ".mpk", ".naiv4vibe")):
                    try:
                        values.append(_decode_container(archive.read(name)))
                    except Exception:
                        continue
        if values:
            return values
    try:
        import msgpack
        return msgpack.unpackb(data, raw=False, strict_map_key=False)
    except Exception as exc:
        raise ValueError("无法解析该 Vibe 文件；文件可能已损坏或不是 NovelAI V4 Vibe。") from exc


def _as_b64(value: Any) -> str | None:
    if isinstance(value, str):
        candidate = value.strip()
        try:
            base64.b64decode(candidate, validate=True)
            return candidate
        except Exception:
            return None
    if isinstance(value, (bytes, bytearray, memoryview)):
        return base64.b64encode(bytes(value)).decode("ascii")
    if isinstance(value, list) and value and all(isinstance(item, int) and 0 <= item <= 255 for item in value):
        return base64.b64encode(bytes(value)).decode("ascii")
    return None


def _walk(value: Any, inherited_name: str = "Vibe", inherited_information: float = 1.0,
          inherited_strength: float = 0.6, inherited_model_key: str | None = None,
          inherited_vibe_id: str | None = None) -> Iterable[dict]:
    if isinstance(value, list):
        for index, item in enumerate(value):
            fallback_id = inherited_vibe_id or f"{inherited_name}:{index + 1}"
            yield from _walk(item, f"{inherited_name} {index + 1}", inherited_information,
                             inherited_strength, inherited_model_key, fallback_id)
        return
    if not isinstance(value, dict):
        return
    name = str(value.get("name") or value.get("label") or value.get("displayName") or inherited_name)
    params = value.get("params") if isinstance(value.get("params"), dict) else {}
    import_info = value.get("importInfo") if isinstance(value.get("importInfo"), dict) else {}
    vibe_id = str(value.get("id") or inherited_vibe_id or "") or None
    model_key = inherited_model_key
    import_model = str(import_info.get("model") or "")
    if import_model in VIBE_MODEL_KEYS:
        model_key = VIBE_MODEL_KEYS[import_model]
    information = value.get(
        "information_extracted",
        value.get("informationExtracted", value.get(
            "information", params.get(
                "information_extracted", import_info.get("information_extracted", inherited_information),
            ),
        )),
    )
    strength = value.get(
        "strength", value.get("referenceStrength", import_info.get("strength", inherited_strength)),
    )
    for key in ("encoding", "encodedVibe", "vibeEncoding", "data"):
        encoded = _as_b64(value.get(key))
        if encoded:
            yield {
                "name": name,
                "encoding": encoded,
                "information_extracted": float(information),
                "strength": float(strength),
                "model_key": model_key,
                "vibe_id": vibe_id,
            }
            break
    for key, child in value.items():
        if key in {"encoding", "encodedVibe", "vibeEncoding", "data", "image", "thumbnail", "importInfo"}:
            continue
        if key == "encodings" and isinstance(child, dict):
            for child_model_key, variants in child.items():
                yield from _walk(variants, name, float(information), float(strength),
                                 str(child_model_key), vibe_id)
            continue
        yield from _walk(child, name, float(information), float(strength), model_key, vibe_id)


def parse_vibe_file(path: Path) -> list[dict]:
    path = Path(path)
    if path.suffix.lower() not in ALLOWED_EXTENSIONS or not path.is_file():
        raise ValueError("找不到有效的 NovelAI Vibe 文件。")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("Vibe 文件超过 128 MB 安全限制。")
    result = list(_walk(_decode_container(path.read_bytes()), path.stem))
    unique = []
    seen = set()
    for item in result:
        marker = (item["name"], item["information_extracted"], item.get("model_key"), item["encoding"][:64])
        if marker not in seen:
            seen.add(marker)
            unique.append(item)
    if not unique:
        raise ValueError("Vibe 文件中没有找到可用的已编码数据。")
    return unique


def select_vibes(filename: str, item_selector: str, information_extracted: float,
                 strength: float, model: str | None = None) -> list[dict]:
    path = vibe_directory() / safe_filename(filename)
    items = parse_vibe_file(path)
    expected_model_key = VIBE_MODEL_KEYS.get(str(model or ""))
    official_model_keys = set(VIBE_MODEL_KEYS.values())
    target = float(information_extracted)
    grouped: dict[str, list[dict]] = {}
    for item in items:
        group_id = str(item.get("vibe_id") or f"legacy:{item['name']}:{item['encoding'][:32]}")
        grouped.setdefault(group_id, []).append(item)
    groups = list(grouped.values())
    if item_selector and item_selector not in ("全部", "all"):
        matching_groups = []
        if str(item_selector).isdigit():
            index = int(item_selector) - 1
            if 0 <= index < len(groups):
                matching_groups.append(groups[index])
        else:
            matching_groups = [variants for variants in groups if variants[0]["name"] == item_selector]
        if not matching_groups:
            raise ValueError(f"Vibe 文件中找不到项目：{item_selector}")
        groups = matching_groups
    selected = []
    for variants in groups:
        exact = [item for item in variants if item.get("model_key") == expected_model_key]
        recognized = [item for item in variants if item.get("model_key") in official_model_keys]
        if expected_model_key and exact:
            compatible = exact
        elif recognized:
            available = "、".join(sorted({str(item.get("model_key")) for item in recognized}))
            name = variants[0]["name"]
            raise ValueError(
                f"Vibe“{name}”没有当前模型对应的编码（需要 {expected_model_key or model}；文件包含 {available}）。"
                "请切换到匹配模型，或用当前模型重新编码图片 Vibe。"
            )
        else:
            compatible = variants
        best = min(compatible, key=lambda item: abs(float(item["information_extracted"]) - target))
        selected.append({**best, "strength": float(strength), "enabled": True, "source": filename})
    return selected


def save_uploaded_vibe(filename: str, data: bytes) -> tuple[str, int]:
    name = safe_filename(filename)
    if not data or len(data) > MAX_FILE_BYTES:
        raise ValueError("Vibe 文件为空或超过 128 MB。")
    decoded = _decode_container(data)
    if not list(_walk(decoded, Path(name).stem)):
        raise ValueError("Vibe 文件中没有找到可用的已编码数据。")
    root = vibe_directory()
    target = root / name
    temporary = target.with_suffix(target.suffix + ".tmp")
    try:
        temporary.write_bytes(data)
    except Exception:
        temporary.unlink(missing_ok=True)
    temporary.replace(target)
    return name, len(data)
