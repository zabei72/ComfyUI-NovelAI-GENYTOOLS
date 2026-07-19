from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "nai_price_probe_pkg", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
)
PKG = importlib.util.module_from_spec(SPEC)
sys.modules["nai_price_probe_pkg"] = PKG
SPEC.loader.exec_module(PKG)
from nai_price_probe_pkg import nai_client


settings_path = Path(r"G:\COMFYUI2\ComfyUI-aki-v2\ComfyUI\user\default\comfy.settings.json")
settings_data = json.loads(settings_path.read_text(encoding="utf-8"))
token = str(settings_data.get("NovelAI.ModularV2.PersistentToken", "")).strip()
if not token:
    raise RuntimeError("Token is not configured")

client = nai_client.NovelAIClient(lambda: token)
settings = {
    "model": "nai-diffusion-4-5-full", "width": 512, "height": 768,
    "steps": 23, "scale": 5.0, "seed": 1, "n_samples": 1,
    "sampler": "k_euler_ancestral", "noise_schedule": "karras",
    "cfg_rescale": 0.0, "quality": True, "uc_preset": "custom",
    "model_mode": "normal", "normalize_vibes": True, "image_format": "png",
}
request, _files = nai_client.build_generation_payload("1girl", "", settings)
candidates = [
    "0", "1", "2", "3", "4", "none", "free", "paper", "tablet", "scroll", "opus",
    "None", "Free", "Paper", "Tablet", "Scroll", "Opus",
    "NONE", "FREE", "PAPER", "TABLET", "SCROLL", "OPUS",
]
accepted = None
for candidate in candidates:
    try:
        response = client._post(
            nai_client.PRICE_ENDPOINT,
            payload={"request": request, "tier": candidate},
            json_request=True,
        ).json()
        accepted = candidate
        print(json.dumps({"accepted_tier": candidate, "response": response}))
        break
    except nai_client.NovelAIError:
        continue
if accepted is None:
    raise RuntimeError("No tested tier enum was accepted")

