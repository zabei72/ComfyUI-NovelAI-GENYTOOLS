from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "nai_real_smoke_pkg", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
)
PKG = importlib.util.module_from_spec(SPEC)
sys.modules["nai_real_smoke_pkg"] = PKG
SPEC.loader.exec_module(PKG)

from nai_real_smoke_pkg import account, nai_client


SETTINGS_PATH = Path(r"G:\COMFYUI2\ComfyUI-aki-v2\ComfyUI\user\default\comfy.settings.json")
REFERENCE_DIR = Path(r"G:\COMFYUI2\ComfyUI-aki-v2\ComfyUI\input")
OUTPUT_DIR = ROOT.parent / "real_api_smoke_2.0.4"
MAX_BUDGET = 30.0


def read_token() -> str:
    data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    token = str(data.get("NovelAI.ModularV2.PersistentToken", "")).strip()
    if not token:
        raise RuntimeError("Persistent API token is not configured")
    return token


def load_reference() -> np.ndarray:
    matches = list(REFERENCE_DIR.glob("*3287397529*.png"))
    if not matches:
        raise RuntimeError("Reference image was not found")
    with Image.open(matches[0]) as image:
        return np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0


def price_value(value):
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, dict):
        for key in ("price", "cost", "anlas", "value"):
            if key in value:
                found = price_value(value[key])
                if found is not None:
                    return found
        for child in value.values():
            found = price_value(child)
            if found is not None:
                return found
    return None


def base_settings(seed: int, width: int, height: int) -> dict:
    return {
        "model": "nai-diffusion-4-5-full",
        "width": width,
        "height": height,
        "steps": 23,
        "scale": 5.0,
        "seed": seed,
        "n_samples": 1,
        "sampler": "k_euler_ancestral",
        "noise_schedule": "karras",
        "cfg_rescale": 0.0,
        "quality": True,
        "uc_preset": "custom",
        "model_mode": "normal",
        "normalize_vibes": True,
        "image_format": "png",
    }


def save_result(results, name: str):
    if len(results) != 1:
        raise RuntimeError(f"Expected one image, got {len(results)}")
    array = np.asarray(np.clip(results[0][1], 0.0, 1.0) * 255.0, dtype=np.uint8)
    path = OUTPUT_DIR / name
    Image.fromarray(array, mode="RGB").save(path)
    return path


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    client = nai_client.NovelAIClient(lambda: read_token())
    reference = load_reference()
    jobs = []

    precise_payload, precise_files = nai_client.build_generation_payload(
        "1girl, solo, portrait, detailed eyes, looking at viewer",
        "lowres, bad anatomy, bad hands",
        base_settings(2040001, 512, 768),
        precise_references=[{
            "image": reference,
            "description": "character",
            "information_extracted": 1.0,
            "strength": 1.0,
            "fidelity": 1.0,
            "enabled": True,
        }],
    )
    jobs.append(("precise_character.png", precise_payload, precise_files, "precise_reference"))

    characters = [
        {"prompt": "1girl, red hair, red dress", "negative_prompt": "blue hair, blue dress",
         "enabled": True, "ai_choice": False, "x": 0.3, "y": 0.5},
        {"prompt": "1girl, blue hair, blue dress", "negative_prompt": "red hair, red dress",
         "enabled": True, "ai_choice": False, "x": 0.7, "y": 0.5},
    ]
    region_payload, region_files = nai_client.build_generation_payload(
        "2girls, full body, standing side by side, simple background",
        "lowres, bad anatomy, bad hands, merged bodies",
        base_settings(2040002, 768, 512),
        characters=characters,
    )
    jobs.append(("role_regions.png", region_payload, region_files, "role_regions"))
    account_cache = account.AccountCache(lambda: read_token())
    balance_before = float(account_cache.get(force=True).get("total_anlas", 0))
    reserved = {"precise_reference": 20.0, "role_regions": 10.0}
    reserved_total = 0.0

    total = 0.0
    report = {"version": "2.0.4", "budget_limit": MAX_BUDGET, "jobs": []}
    for filename, payload, attachments, kind in jobs:
        reserved_total += reserved[kind]
        if reserved_total > MAX_BUDGET:
            raise RuntimeError(f"Budget guard stopped before {kind}")
        results = client.generate(payload, attachments)
        output = save_result(results, filename)
        account_cache.clear()
        balance_after = float(account_cache.get(force=True).get("total_anlas", balance_before))
        total = max(0.0, balance_before - balance_after)
        if total > MAX_BUDGET:
            raise RuntimeError(f"Actual usage exceeded budget: {total} > {MAX_BUDGET}")
        params = payload["parameters"]
        report["jobs"].append({
            "kind": kind,
            "actual_anlas_so_far": total,
            "seed": params["seed"],
            "output": output.name,
            "multipart_fields": sorted(attachments),
            "director_references": params.get("director_reference_images", []),
            "character_count": len(params.get("v4_prompt", {}).get("caption", {}).get("char_captions", [])),
            "use_coords": params.get("use_coords", False),
        })
    report["total_actual_anlas"] = total
    (OUTPUT_DIR / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True))


if __name__ == "__main__":
    main()
