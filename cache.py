from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Optional

import numpy as np
from PIL import Image


def default_cache_root() -> Path:
    try:
        import folder_paths

        return Path(folder_paths.get_user_directory()) / "novelai_tiled_upscale" / "cache"
    except Exception:
        return Path(tempfile.gettempdir()) / "novelai_tiled_upscale_cache"


class TileCache:
    def __init__(self, root: Optional[Path] = None, max_bytes: int = 10 * 1024**3):
        self.root = Path(root) if root is not None else default_cache_root()
        self.max_bytes = max(0, int(max_bytes))
        self.root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def make_key(tile: np.ndarray, metadata: dict[str, Any]) -> str:
        digest = hashlib.sha256()
        normalized = np.ascontiguousarray(np.clip(tile, 0.0, 1.0) * 255.0, dtype=np.uint8)
        digest.update(normalized.tobytes())
        digest.update(json.dumps(metadata, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        return digest.hexdigest()

    def path_for(self, key: str) -> Path:
        return self.root / key[:2] / f"{key}.png"

    def get(self, key: str) -> Optional[np.ndarray]:
        path = self.path_for(key)
        if not path.is_file():
            return None
        try:
            with Image.open(path) as image:
                result = np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0
            os.utime(path, None)
            return np.ascontiguousarray(result)
        except Exception:
            try:
                path.unlink()
            except OSError:
                pass
            return None

    def put(self, key: str, image: np.ndarray) -> Path:
        path = self.path_for(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_suffix(f".{os.getpid()}.tmp")
        data = np.asarray(np.clip(image, 0.0, 1.0) * 255.0, dtype=np.uint8)
        Image.fromarray(data, mode="RGB").save(temp_path, format="PNG")
        os.replace(temp_path, path)
        self.prune()
        return path

    def prune(self) -> int:
        if self.max_bytes <= 0:
            return 0
        files = []
        total = 0
        for path in self.root.rglob("*.png"):
            try:
                stat = path.stat()
            except OSError:
                continue
            files.append((stat.st_mtime, stat.st_size, path))
            total += stat.st_size
        removed = 0
        for _, size, path in sorted(files):
            if total <= self.max_bytes:
                break
            try:
                path.unlink()
                total -= size
                removed += 1
            except OSError:
                pass
        return removed

    def clear(self) -> int:
        removed = 0
        for path in self.root.rglob("*.png"):
            try:
                path.unlink()
                removed += 1
            except OSError:
                pass
        return removed

