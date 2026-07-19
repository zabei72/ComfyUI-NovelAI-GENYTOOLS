from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "nai_batch_xy_tests", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
)
PKG = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = PKG
assert SPEC.loader is not None
SPEC.loader.exec_module(PKG)

from nai_batch_xy_tests import batch_xy, cache


PIPE = {"schema": 2, "model": "nai-diffusion-4-5-full", "vibes": [],
        "precise_references": [], "characters": []}
CORE = {"width": 64, "height": 64, "steps": 23, "scale": 5.0,
        "sampler": "k_euler_ancestral", "noise_schedule": "karras"}
ADVANCED = {"cfg_rescale": 0.0, "skip_cfg_above_sigma": None, "decrisper": False,
            "sm": False, "sm_dyn": False, "auto_smea": False,
            "dynamic_thresholding": False, "quality": False, "uc_preset": "__custom__",
            "uc_text": "", "model_mode": "normal", "normalize_vibes": True,
            "image_format": "png"}


class DummyProgress:
    def update(self, _value):
        pass


class FakeClient:
    def __init__(self, price=1.0):
        self.price_value = price
        self.payloads = []

    def price(self, payload):
        return {"price": self.price_value}

    def generate(self, payload, attachments):
        self.payloads.append((payload, attachments))
        seed = int(payload["parameters"]["seed"])
        value = np.full((64, 64, 3), (seed % 251) / 250.0, dtype=np.float32)
        return [("image_0.png", value)]


class BatchXYTests(unittest.TestCase):
    def test_nodes_registered_and_task_template(self):
        for node_id in (
            "NAIBatchPromptTasksV2", "NAIBatchTextToImageTaskV2", "NAIXYAxisV2", "NAIXYPlotV2"
        ):
            self.assertIn(node_id, PKG.NODE_CLASS_MAPPINGS)
        tasks, count, summary = PKG.NODE_CLASS_MAPPINGS["NAIBatchPromptTasksV2"]().build(
            {"polarity": "positive", "text": "same style"},
            {"polarity": "negative", "text": "bad anatomy"},
            "红发::1girl, red hair\n蓝发::1girl, blue hair",
            "{base}, {item}", "",
        )
        self.assertEqual(count, 2)
        self.assertEqual(tasks["tasks"][0]["positive"], "same style, 1girl, red hair")
        self.assertEqual(tasks["tasks"][1]["negative"], "bad anatomy")
        self.assertIn("红发", summary)

    def test_batch_is_strictly_one_image_per_request_and_cache_resumes(self):
        task_data = {"tasks": [
            {"name": "a", "positive": "a", "negative": "bad"},
            {"name": "b", "positive": "b", "negative": "bad"},
            {"name": "c", "positive": "c", "negative": "bad"},
        ]}
        client = FakeClient()
        runner = PKG.NODE_CLASS_MAPPINGS["NAIBatchTextToImageTaskV2"]()
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(cache, "default_cache_root", return_value=Path(directory)), \
             patch.object(batch_xy, "_client", return_value=client), \
             patch.object(batch_xy, "_progress", return_value=DummyProgress()), \
             patch.object(batch_xy, "_check_interrupted", return_value=None), \
             patch.object(batch_xy.ACCOUNT, "clear", return_value=None):
            images, seeds, report, stats = runner.run(
                PIPE, CORE, ADVANCED, task_data, 100, "递增", 1, 0,
                0.0, 0.0, True, 1,
            )
            self.assertEqual(tuple(images.shape), (3, 64, 64, 3))
            self.assertEqual(json.loads(seeds), [100, 101, 102])
            self.assertEqual(len(client.payloads), 3)
            self.assertTrue(all(item[0]["parameters"]["n_samples"] == 1 for item in client.payloads))
            self.assertIn("真实API调用 3", stats)
            first_report = json.loads(report)
            self.assertTrue(all(not item["cache_hit"] for item in first_report))

            images2, _seeds2, report2, stats2 = runner.run(
                PIPE, CORE, ADVANCED, task_data, 100, "递增", 1, 0,
                0.0, 0.0, True, 1,
            )
            self.assertEqual(tuple(images2.shape), (3, 64, 64, 3))
            self.assertEqual(len(client.payloads), 3)
            self.assertTrue(all(item["cache_hit"] for item in json.loads(report2)))
            self.assertIn("缓存命中 3", stats2)

    def test_xy_builds_every_combination_and_preview_grid(self):
        axis_node = PKG.NODE_CLASS_MAPPINGS["NAIXYAxisV2"]()
        x_axis = axis_node.build("Guidance", "4\n6", "CFG")[0]
        y_axis = axis_node.build("采样步数", "20\n30", "Steps")[0]
        client = FakeClient()
        runner = PKG.NODE_CLASS_MAPPINGS["NAIXYPlotV2"]()
        with tempfile.TemporaryDirectory() as directory, \
             patch.object(cache, "default_cache_root", return_value=Path(directory)), \
             patch.object(batch_xy, "_client", return_value=client), \
             patch.object(batch_xy, "_progress", return_value=DummyProgress()), \
             patch.object(batch_xy, "_check_interrupted", return_value=None), \
             patch.object(batch_xy.ACCOUNT, "clear", return_value=None):
            grid, cells, report, stats = runner.run(
                PIPE, {"polarity": "positive", "text": "1girl"},
                {"polarity": "negative", "text": "bad"}, CORE, ADVANCED,
                x_axis, y_axis, 10, 10.0, 0.0, False, 1, 4, 48, 256,
            )
        self.assertEqual(len(client.payloads), 4)
        self.assertEqual(tuple(cells.shape), (4, 64, 64, 3))
        self.assertEqual(grid.shape[0], 1)
        values = [(p[0]["parameters"]["scale"], p[0]["parameters"]["steps"]) for p in client.payloads]
        self.assertEqual(values, [(4.0, 20), (6.0, 20), (4.0, 30), (6.0, 30)])
        self.assertEqual(len(json.loads(report)), 4)
        self.assertIn("网格 2×2", stats)

    def test_xy_rejects_same_parameter_and_axes_larger_than_six(self):
        axis_node = PKG.NODE_CLASS_MAPPINGS["NAIXYAxisV2"]()
        with self.assertRaises(ValueError):
            axis_node.build("Guidance", "1\n2\n3\n4\n5\n6\n7", "")
        axis = axis_node.build("Guidance", "4\n5", "")[0]
        with self.assertRaises(ValueError):
            PKG.NODE_CLASS_MAPPINGS["NAIXYPlotV2"]().run(
                PIPE, {"polarity": "positive", "text": "a"},
                {"polarity": "negative", "text": "b"}, CORE, ADVANCED,
                axis, axis, 0, 0.0, 0.0, False, 1, 4, 48, 256,
            )


if __name__ == "__main__":
    unittest.main()
