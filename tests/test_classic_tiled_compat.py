import importlib.util
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import torch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "nai_classic_tiled_test_pkg", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
)
PKG = importlib.util.module_from_spec(SPEC)
sys.modules.setdefault("nai_classic_tiled_test_pkg", PKG)
SPEC.loader.exec_module(PKG)

from nai_classic_tiled_test_pkg import modular_extra, modular_models, nodes, tiling


def gradient(height, width):
    y, x = np.mgrid[:height, :width]
    return np.stack(
        (x / max(1, width - 1), y / max(1, height - 1), np.full_like(x, 0.5)), axis=-1
    ).astype(np.float32)


class MemoryCache:
    metadata = []

    def __init__(self, *args, **kwargs):
        pass

    def make_key(self, _tile, metadata):
        self.metadata.append(metadata)
        return json.dumps(metadata, sort_keys=True)

    def get(self, _key):
        return None

    def put(self, _key, _value):
        return None


class ProgressRecorder:
    def __init__(self):
        self.updates = 0

    def update(self, amount):
        self.updates += amount


class PreviewProgressRecorder:
    def __init__(self):
        self.events = []

    def update_absolute(self, value, total=None, preview=None):
        self.events.append((value, total, preview))


class ClassicTiledCompatibilityTests(unittest.TestCase):
    def test_old_node_ids_are_registered_alongside_modular_nodes(self):
        for node_id in (
            "NAITilePlanner", "NAIV45TileRefine", "NAITileMerge",
            "NAISeamFix", "NAITiledRefineAllInOne",
        ):
            self.assertIn(node_id, PKG.NODE_CLASS_MAPPINGS)
        self.assertIn("NAIModularTiledRefineV2", PKG.NODE_CLASS_MAPPINGS)

    def test_identity_tiles_merge_back_pixel_exactly(self):
        source = gradient(1344, 768)
        canvas = gradient(896, 512)
        plan = tiling.create_tile_plan(source, canvas, 256, 256, 64, 64, 32)
        result = tiling.merge_processed(
            tiling.ProcessedTiles(plan, [tile.copy() for tile in plan.tiles], 0, 0)
        )
        self.assertEqual(result.shape, canvas.shape)
        self.assertLess(float(np.max(np.abs(result - canvas))), 1e-5)

    def test_tile_positions_are_evenly_distributed_without_changing_tile_size(self):
        self.assertEqual(tiling.compute_positions(1536, 768, 128), [0, 384, 768])
        self.assertEqual(tiling.compute_positions(2688, 1344, 128), [0, 672, 1344])

        source = gradient(1344, 768)
        canvas = gradient(2688, 1536)
        plan = tiling.create_tile_plan(source, canvas, 768, 1344, 128, 128, 64)
        self.assertEqual(plan.x_positions, [0, 384, 768])
        self.assertEqual(plan.y_positions, [0, 672, 1344])
        self.assertEqual(len(plan.specs), 9)
        self.assertTrue(all(tile.shape == (1344, 768, 3) for tile in plan.tiles))

    def test_even_positions_preserve_coverage_and_minimum_overlap(self):
        cases = (
            (1536, 768, 128), (2688, 1344, 128), (2048, 832, 64),
            (1001, 512, 127), (1024, 1024, 128), (200, 64, 63),
        )
        for length, tile_size, overlap in cases:
            with self.subTest(length=length, tile=tile_size, overlap=overlap):
                positions = tiling.compute_positions(length, tile_size, overlap)
                self.assertEqual(positions[0], 0)
                if length > tile_size:
                    self.assertEqual(positions[-1], length - tile_size)
                    gaps = [right - left for left, right in zip(positions, positions[1:])]
                    self.assertTrue(all(gap > 0 for gap in gaps))
                    self.assertTrue(all(gap <= tile_size - overlap for gap in gaps))
                    self.assertLessEqual(max(gaps) - min(gaps), 1)

    def test_classic_refine_emits_the_current_tile_preview(self):
        source = gradient(64, 64)
        plan = tiling.create_tile_plan(source, gradient(128, 128), 64, 64, 16, 16, 8)
        progress = PreviewProgressRecorder()
        with patch.object(nodes, "TileCache", MemoryCache), \
             patch.object(nodes, "_progress", return_value=progress), \
             patch.object(nodes.NovelAIClient, "img2img", autospec=True,
                          side_effect=lambda _self, tile, _payload: tile):
            nodes._process_tiles(
                plan, "1girl", "lowres", "V4.5 完整版", 0.2, 0.0, 8, 5.0,
                "欧拉祖先采样", "卡拉斯", True, 123, False, 1,
            )
        self.assertEqual(len(progress.events), len(plan.specs))
        for index, (value, total, preview) in enumerate(progress.events, start=1):
            self.assertEqual((value, total), (index, len(plan.specs)))
            self.assertEqual(preview[0], "JPEG")
            self.assertEqual(preview[1].mode, "RGB")
            self.assertEqual(preview[1].size, (64, 64))
            self.assertEqual(preview[2], 768)

    def test_reflect_padding_and_seam_mask(self):
        source = gradient(128, 128)
        padded = tiling.create_tile_plan(source, source, 256, 256, 64, 64, 32)
        self.assertEqual(padded.tiles[0].shape, (256, 256, 3))
        plan = tiling.create_tile_plan(source, gradient(256, 256), 128, 128, 32, 32, 16)
        orientation, seam, spec = tiling.seam_patch_specs(plan)[0]
        mask = tiling.seam_band_mask(orientation, seam, spec, 32)
        self.assertGreater(float(mask.max()), 0.9)
        self.assertLess(np.count_nonzero(mask > 0.01), mask.size)

    def test_classic_refine_updates_progress_for_every_tile(self):
        source = gradient(64, 64)
        plan = tiling.create_tile_plan(source, gradient(128, 128), 64, 64, 16, 16, 8)
        progress = ProgressRecorder()
        with patch.object(nodes, "TileCache", MemoryCache), \
             patch.object(nodes, "_progress", return_value=progress), \
             patch.object(nodes.NovelAIClient, "img2img", autospec=True, side_effect=lambda _self, tile, _payload: tile):
            processed = nodes._process_tiles(
                plan, "1girl", "lowres", "V4.5 完整版", 0.2, 0.0, 8, 5.0,
                "欧拉祖先采样", "卡拉斯", True, 123, False, 1,
            )
        self.assertEqual(progress.updates, len(plan.specs))
        self.assertEqual(processed.api_calls, len(plan.specs))

    def test_classic_refine_rejects_wrong_tile_size(self):
        source = gradient(64, 64)
        plan = tiling.create_tile_plan(source, source, 64, 64, 0, 0, 0)
        with patch.object(nodes, "TileCache", MemoryCache), \
             patch.object(nodes.NovelAIClient, "img2img", return_value=np.zeros((32, 32, 3), np.float32)):
            with self.assertRaisesRegex(Exception, "32"):
                nodes._process_tiles(
                    plan, "1girl", "", "V4.5 完整版", 0.2, 0.0, 8, 5.0,
                    "欧拉祖先采样", "卡拉斯", True, 1, False, 1,
                )

    def test_modular_tiled_progress_and_reference_hash_in_cache_key(self):
        source = torch.from_numpy(gradient(64, 64)).unsqueeze(0)
        progress = PreviewProgressRecorder()
        MemoryCache.metadata = []
        core = {
            "width": 64, "height": 64, "steps": 8, "scale": 5.0,
            "sampler": "k_euler_ancestral", "noise_schedule": "karras",
        }
        advanced = {
            "cfg_rescale": 0.0, "skip_cfg_above_sigma": None, "sm": False,
            "sm_dyn": False, "dynamic_thresholding": False, "quality": True,
            "uc_preset": "自定义", "model_mode": "normal", "normalize_vibes": True,
            "image_format": "png",
        }
        prepared = ({"parameters": {"seed": 1}}, {"director_reference_0": b"reference-a"}, {})

        class FakeClient:
            def generate(self, _payload, attachments):
                return [("image_0.png", np.zeros((64, 64, 3), np.float32))]

        with patch.object(modular_extra, "TileCache", MemoryCache), \
             patch.object(modular_extra, "_progress", return_value=progress), \
             patch.object(modular_extra, "_client", return_value=FakeClient()), \
             patch.object(modular_extra, "_prepare", return_value=prepared):
            output, _stats = modular_extra.NAIModularTiledRefine().run(
                source, source, modular_models.new_pipe("V4.5 完整版"),
                {"polarity": "positive", "text": "1girl"},
                {"polarity": "negative", "text": "lowres"},
                core, advanced, 64, 64, 0, 0, 0, 0.2, 0.0, 1, 0.65, False, 1,
            )
        self.assertEqual(tuple(output.shape), (1, 64, 64, 3))
        self.assertEqual(len(progress.events), 1)
        self.assertEqual(progress.events[0][0:2], (1, 1))
        self.assertEqual(progress.events[0][2][0], "JPEG")
        hashes = MemoryCache.metadata[0]["attachment_hashes"]
        self.assertIn("director_reference_0", hashes)
        self.assertNotIn("image", hashes)

    def test_classic_frontend_localization_is_present(self):
        script = (ROOT / "web" / "js" / "classic_tiled.js").read_text(encoding="utf-8")
        self.assertIn("NAITiledRefineAllInOne", script)
        self.assertIn("预计调用次数", script)
        self.assertIn("启用二次接缝修复", script)


if __name__ == "__main__":
    unittest.main()
