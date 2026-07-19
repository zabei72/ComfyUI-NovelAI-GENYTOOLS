from __future__ import annotations

import base64
import hashlib
import io
import json
import time
import zipfile
from pathlib import Path
from typing import Any, Iterable

import numpy as np
from PIL import Image

from .vibe_files import MAX_FILE_BYTES, VIBE_MODEL_KEYS, safe_filename, vibe_directory


def _png_bytes(image: np.ndarray, mode: str = "RGB") -> bytes:
    array = np.asarray(image)
    if np.issubdtype(array.dtype, np.floating):
        array = np.asarray(np.clip(array, 0.0, 1.0) * 255.0, dtype=np.uint8)
    else:
        array = np.asarray(np.clip(array, 0, 255), dtype=np.uint8)
    if mode == "L" and array.ndim == 3:
        array = array[..., 0]
    buffer = io.BytesIO()
    Image.fromarray(array, mode=mode).save(buffer, format="PNG")
    return buffer.getvalue()


def _thumbnail_data_url(image: np.ndarray, maximum: int = 256) -> str:
    source = Image.open(io.BytesIO(_png_bytes(image))).convert("RGB")
    source.thumbnail((maximum, maximum), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    source.save(buffer, format="JPEG", quality=88, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _js_number(value: float) -> str:
    number = float(value)
    return str(int(number)) if number.is_integer() else format(number, ".15g")


def official_params_key(information_extracted: float, mask_b64: str | None = None) -> str:
    parts = [f"information_extracted:{_js_number(information_extracted)}"]
    if mask_b64 is not None:
        parts.append(f"mask:{mask_b64}")
    return hashlib.sha256(",".join(parts).encode("utf-8")).hexdigest()


def build_official_vibe(name: str, model: str, encoding: str, image: np.ndarray,
                        information_extracted: float = 0.7, strength: float = 0.6,
                        mask: np.ndarray | None = None) -> tuple[dict, str]:
    model_key = VIBE_MODEL_KEYS.get(str(model))
    if model_key is None:
        raise ValueError("\u5b98\u65b9 .naiv4vibe \u5bfc\u51fa\u4ec5\u652f\u6301 V4 \u4e0e V4.5 \u6a21\u578b\u3002")
    normalized = "".join(str(encoding or "").split())
    try:
        decoded = base64.b64decode(normalized + ("=" * (-len(normalized) % 4)), validate=True)
    except Exception as exc:
        raise ValueError("Vibe \u7f16\u7801\u65e0\u6548\uff0c\u65e0\u6cd5\u5bfc\u51fa\u6587\u4ef6\u3002") from exc
    if not decoded:
        raise ValueError("Vibe \u7f16\u7801\u4e3a\u7a7a\uff0c\u65e0\u6cd5\u5bfc\u51fa\u6587\u4ef6\u3002")
    image_b64 = base64.b64encode(_png_bytes(image)).decode("ascii")
    mask_b64 = base64.b64encode(_png_bytes(mask, "L")).decode("ascii") if mask is not None else None
    identifier = hashlib.sha256(image_b64.encode("utf-8")).hexdigest()
    display_name = str(name or "").strip()
    if not display_name or display_name in {"auto", "AUTO", "\u81ea\u52a8", "\u81ea\u52a8\uff08\u56fe\u7247\u54c8\u5e0c\uff09"}:
        display_name = f"{identifier[:6]}-{identifier[-6:]}"
    params: dict[str, Any] = {"information_extracted": float(information_extracted)}
    import_info: dict[str, Any] = {
        "model": str(model), "information_extracted": float(information_extracted),
        "strength": float(strength),
    }
    if mask_b64 is not None:
        params["mask"] = mask_b64
        import_info["mask"] = mask_b64
    document = {
        "identifier": "novelai-vibe-transfer", "version": 1, "type": "image",
        "image": image_b64, "id": identifier,
        "encodings": {model_key: {official_params_key(information_extracted, mask_b64): {
            "encoding": normalized, "params": params,
        }}},
        "name": display_name, "thumbnail": _thumbnail_data_url(image),
        "createdAt": int(time.time() * 1000), "importInfo": import_info,
    }
    return document, identifier


def _merge_encodings(target: dict, source: dict) -> None:
    for model_key, variants in source.get("encodings", {}).items():
        target.setdefault("encodings", {}).setdefault(model_key, {}).update(variants)


def _json_bytes(document: dict) -> bytes:
    data = json.dumps(document, ensure_ascii=False, indent=2).encode("utf-8")
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("\u5bfc\u51fa\u7684 Vibe \u6587\u4ef6\u8d85\u8fc7 128 MB \u5b89\u5168\u9650\u5236\u3002")
    return data


def save_encoded_vibe(name: str, model: str, encoding: str, image: np.ndarray,
                      information_extracted: float = 0.7, strength: float = 0.6,
                      mask: np.ndarray | None = None) -> tuple[str, int]:
    document, identifier = build_official_vibe(
        name, model, encoding, image, information_extracted, strength, mask,
    )
    root = vibe_directory()
    target: Path | None = None
    for existing in root.glob("*.naiv4vibe"):
        try:
            current = json.loads(existing.read_text(encoding="utf-8-sig"))
        except Exception:
            continue
        if current.get("identifier") == "novelai-vibe-transfer" and current.get("id") == identifier:
            _merge_encodings(current, document)
            current.update({"name": document["name"], "thumbnail": document["thumbnail"],
                            "importInfo": document["importInfo"]})
            document, target = current, existing
            break
    if target is None:
        filename = safe_filename(f"{document['name']}.naiv4vibe")
        target = root / filename
        if target.exists():
            target = root / safe_filename(f"{Path(filename).stem}-{identifier[:8]}.naiv4vibe")
    data = _json_bytes(document)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_bytes(data)
    temporary.replace(target)
    return target.name, len(data)



def build_encoding_vibe(name: str, model: str, encoding: str,
                        information_extracted: float = 0.7,
                        strength: float = 0.6) -> dict:
    """Build an official encoding-only Vibe document."""
    model_key = VIBE_MODEL_KEYS.get(str(model))
    if model_key is None:
        raise ValueError("\u5b98\u65b9 Vibe \u6587\u4ef6\u4ec5\u652f\u6301 V4 \u4e0e V4.5 \u6a21\u578b\u3002")
    normalized = "".join(str(encoding or "").split())
    try:
        decoded = base64.b64decode(normalized + ("=" * (-len(normalized) % 4)), validate=True)
    except Exception as exc:
        raise ValueError("Vibe \u7f16\u7801\u65e0\u6548\uff0c\u65e0\u6cd5\u4fdd\u5b58\u6587\u4ef6\u3002") from exc
    if not decoded:
        raise ValueError("Vibe \u7f16\u7801\u4e3a\u7a7a\uff0c\u65e0\u6cd5\u4fdd\u5b58\u6587\u4ef6\u3002")
    identifier = hashlib.sha256(decoded).hexdigest()
    display_name = str(name or "").strip() or f"vibe-{identifier[:12]}"
    params = {"information_extracted": float(information_extracted)}
    return {
        "identifier": "novelai-vibe-transfer", "version": 1,
        "type": "encoding", "id": identifier,
        "encodings": {model_key: {official_params_key(information_extracted): {
            "encoding": normalized, "params": params,
        }}},
        "name": display_name, "createdAt": int(time.time() * 1000),
        "importInfo": {
            "model": str(model),
            "information_extracted": float(information_extracted),
            "strength": float(strength),
        },
    }


def save_pipe_vibes(name: str, model: str, vibes: list[dict],
                    include_disabled: bool = False) -> tuple[str, int, int]:
    """Save one Vibe or an official multi-Vibe bundle from an NAI_PIPE."""
    selected = [item for item in list(vibes or [])
                if isinstance(item, dict) and (include_disabled or item.get("enabled", True))]
    if not selected:
        raise ValueError("\u7ba1\u7ebf\u4e2d\u6ca1\u6709\u53ef\u4fdd\u5b58\u7684 Vibe\u3002")
    if len(selected) > 16:
        raise ValueError("\u4e00\u4e2a Vibe \u6587\u4ef6\u6700\u591a\u4fdd\u5b58 16 \u4e2a Vibe\u3002")
    documents = []
    for index, item in enumerate(selected, 1):
        image = item.get("image")
        mask = item.get("mask")
        item_model = str(item.get("model") or model)
        item_name = str(item.get("name") or f"Vibe {index}")
        if image is not None:
            document, _identifier = build_official_vibe(
                item_name, item_model, item.get("encoding", ""), np.asarray(image),
                float(item.get("information_extracted", 0.7)),
                float(item.get("strength", 0.6)),
                None if mask is None else np.asarray(mask),
            )
        else:
            document = build_encoding_vibe(
                item_name, item_model, item.get("encoding", ""),
                float(item.get("information_extracted", 0.7)),
                float(item.get("strength", 0.6)),
            )
        documents.append(document)
    base_name = str(name or "").strip() or "NovelAI-Vibes"
    if base_name.lower().endswith((".naiv4vibe", ".naiv4vibebundle")):
        base_name = Path(base_name).stem
    if len(documents) == 1:
        payload = documents[0]
        filename = safe_filename(f"{base_name}.naiv4vibe")
    else:
        payload = {"identifier": "novelai-vibe-bundle", "version": 1, "vibes": documents}
        filename = safe_filename(f"{base_name}.naiv4vibeBundle")
    data = _json_bytes(payload)
    target = vibe_directory() / filename
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_bytes(data)
    temporary.replace(target)
    return target.name, len(data), len(documents)

def _image_candidate(value: Any) -> bytes | None:
    if isinstance(value, str):
        candidate = value.strip()
        if candidate.startswith("data:image/") and ";base64," in candidate:
            candidate = candidate.split(";base64,", 1)[1]
        try:
            return base64.b64decode(candidate + ("=" * (-len(candidate) % 4)), validate=True)
        except Exception:
            return None
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    return None


def _walk_preview_values(value: Any) -> Iterable[bytes]:
    if isinstance(value, list):
        for child in value:
            yield from _walk_preview_values(child)
        return
    if not isinstance(value, dict):
        return
    for key in ("thumbnail", "image", "preview"):
        candidate = _image_candidate(value.get(key))
        if candidate:
            yield candidate
            break
    for key, child in value.items():
        if key not in {"thumbnail", "image", "preview", "encoding", "encodedVibe", "vibeEncoding", "data"}:
            yield from _walk_preview_values(child)


def _decode_preview_container(data: bytes) -> Any:
    try:
        return json.loads(data.decode("utf-8-sig"))
    except Exception:
        try:
            import msgpack
            return msgpack.unpackb(data, raw=False, strict_map_key=False)
        except Exception:
            return None


def extract_vibe_previews(path: Path, limit: int = 16) -> list[bytes]:
    data = Path(path).read_bytes()
    candidates: list[bytes] = []
    if zipfile.is_zipfile(io.BytesIO(data)):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for member in archive.namelist()[:256]:
                lower = member.lower()
                if lower.endswith((".png", ".jpg", ".jpeg", ".webp")):
                    candidates.append(archive.read(member))
                elif lower.endswith((".json", ".msgpack", ".mpk", ".naiv4vibe")):
                    decoded = _decode_preview_container(archive.read(member))
                    if decoded is not None:
                        candidates.extend(_walk_preview_values(decoded))
    decoded = _decode_preview_container(data)
    if decoded is not None:
        candidates.extend(_walk_preview_values(decoded))
    previews, seen = [], set()
    for candidate in candidates:
        try:
            with Image.open(io.BytesIO(candidate)) as source:
                image = source.convert("RGB")
                image.thumbnail((512, 512), Image.Resampling.LANCZOS)
                buffer = io.BytesIO()
                image.save(buffer, format="PNG", optimize=True)
                normalized = buffer.getvalue()
        except Exception:
            continue
        digest = hashlib.sha256(normalized).digest()
        if digest in seen:
            continue
        seen.add(digest)
        previews.append(normalized)
        if len(previews) >= max(1, int(limit)):
            break
    return previews
