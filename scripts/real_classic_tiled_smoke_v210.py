from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "nai_classic_real_pkg", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
)
PKG = importlib.util.module_from_spec(SPEC)
sys.modules["nai_classic_real_pkg"] = PKG
SPEC.loader.exec_module(PKG)

from nai_classic_real_pkg import account, nodes, routes, tiling


SETTINGS_PATH = Path(r"G:\COMFYUI2\ComfyUI-aki-v2\ComfyUI\user\default\comfy.settings.json")
INPUT_PATH = ROOT.parent / "real_api_smoke_2.0.4" / "precise_character.png"
OUTPUT_DIR = ROOT.parent / "real_api_smoke_2.1.0"
MAX_EXPECTED_ANLAS = 10.0


def read_token():
    settings = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    token = str(settings.get("NovelAI.ModularV2.PersistentToken", "")).strip()
    if not token:
        raise RuntimeError("Persistent API token is not configured")
    return token


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    routes.set_token(read_token())
    with Image.open(INPUT_PATH) as image:
        source = np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0

    cache = account.AccountCache(read_token)
    before = float(cache.get(force=True).get("total_anlas", 0))
    plan = tiling.create_tile_plan(
        source, source, source.shape[1], source.shape[0], 0, 0, 0
    )
    if len(plan.specs) != 1:
        raise RuntimeError(f"Smoke test must use exactly one tile, got {len(plan.specs)}")

    processed = nodes._process_tiles(
        plan,
        "1girl, solo, detailed eyes, high quality",
        "lowres, bad anatomy, bad hands, color noise",
        "V4.5 完整版",
        0.18,
        0.0,
        8,
        5.0,
        "欧拉祖先采样",
        "卡拉斯",
        True,
        2100001,
        False,
        1,
    )
    output = tiling.merge_processed(processed)
    Image.fromarray(np.asarray(np.clip(output, 0, 1) * 255, dtype=np.uint8)).save(
        OUTPUT_DIR / "classic_single_tile.png"
    )

    cache.clear()
    after = float(cache.get(force=True).get("total_anlas", before))
    used = max(0.0, before - after)
    if used > MAX_EXPECTED_ANLAS:
        raise RuntimeError(f"Unexpected usage: {used} Anlas")
    report = {
        "version": "2.1.0",
        "classic_node_path": True,
        "planned_tiles": len(plan.specs),
        "api_calls": processed.api_calls,
        "cache_hits": processed.cache_hits,
        "output_shape": list(output.shape),
        "actual_anlas": used,
        "seed": 2100001,
    }
    (OUTPUT_DIR / "classic_single_tile_report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=True))


if __name__ == "__main__":
    main()
