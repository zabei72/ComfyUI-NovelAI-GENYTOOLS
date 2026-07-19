from __future__ import annotations

import io
from typing import Any

import numpy as np
import torch
from PIL import Image


def image_bytes_to_tensor(data: bytes) -> torch.Tensor:
    """Decode an embedded Vibe preview into a single ComfyUI IMAGE tensor."""
    with Image.open(io.BytesIO(data)) as source:
        image = source.convert("RGB")
        array = np.asarray(image, dtype=np.float32) / 255.0
    return torch.from_numpy(array).unsqueeze(0)


def save_comfy_preview(image: Any, prefix: str = "NovelAI_Vibe") -> list[dict]:
    """Use ComfyUI's native preview writer when running inside ComfyUI."""
    try:
        from nodes import PreviewImage

        result = PreviewImage().save_images(image[:1], filename_prefix=prefix)
        return list(result.get("ui", {}).get("images", []))
    except Exception:
        return []
