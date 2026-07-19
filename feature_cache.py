from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Optional


def cache_root() -> Path:
    try:
        import folder_paths
        root = Path(folder_paths.get_user_directory())
    except Exception:
        root = Path(tempfile.gettempdir()) / "comfyui-user"
    path = root / "novelai_tiled_upscale" / "vibes"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _stable_bytes(value) -> bytes:
    if value is None:
        return b""
    if isinstance(value, bytes):
        return value
    if isinstance(value, (bytearray, memoryview)):
        return bytes(value)
    if hasattr(value, "tobytes"):
        return value.tobytes(order="C")
    return bytes(value)


def vibe_key(image_bytes, model: str, information_extracted: float, mask_bytes=None) -> str:
    digest = hashlib.sha256()
    digest.update(_stable_bytes(image_bytes))
    digest.update(_stable_bytes(mask_bytes))
    digest.update(model.encode("utf-8"))
    digest.update(f"{float(information_extracted):.8f}".encode("ascii"))
    return digest.hexdigest()


def get_vibe(key: str) -> Optional[str]:
    path = cache_root() / f"{key}.json"
    if not path.exists():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        os.utime(path, None)
        return value.get("encoding") if isinstance(value, dict) else None
    except Exception:
        return None


def put_vibe(key: str, encoding: str) -> None:
    path = cache_root() / f"{key}.json"
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps({"encoding": encoding}, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, path)
