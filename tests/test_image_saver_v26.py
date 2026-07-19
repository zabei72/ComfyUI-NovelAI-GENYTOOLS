from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

import torch
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "nai_image_saver_tests", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
)
PKG = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = PKG
assert SPEC.loader is not None
SPEC.loader.exec_module(PKG)


PIPE = {
    "schema": 2, "model": "nai-diffusion-4-5-full", "vibes": [],
    "precise_references": [], "characters": [],
}
POSITIVE = {"polarity": "positive", "text": "1girl, blue sky"}
NEGATIVE = {"polarity": "negative", "text": "bad anatomy"}
CORE = {
    "width": 64, "height": 64, "steps": 23, "scale": 5.0,
    "sampler": "k_euler_ancestral", "noise_schedule": "karras",
}
ADVANCED = {
    "cfg_rescale": 0.0, "skip_cfg_above_sigma": None, "decrisper": False,
    "sm": False, "sm_dyn": False, "auto_smea": False,
    "dynamic_thresholding": False, "quality": False, "uc_preset": "__custom__",
    "uc_text": "", "model_mode": "normal", "normalize_vibes": True,
    "image_format": "png",
}


class ImageSaverTests(unittest.TestCase):
    def test_registered_output_node(self):
        cls = PKG.NODE_CLASS_MAPPINGS["NAIImageSaverV2"]
        self.assertTrue(cls.OUTPUT_NODE)
        self.assertEqual(PKG.NODE_DISPLAY_NAME_MAPPINGS["NAIImageSaverV2"], "NAI 图片保存器")

    def test_official_layout_has_no_forged_signature(self):
        from nai_image_saver_tests.image_saver import build_nai_metadata

        metadata = build_nai_metadata(
            PIPE, POSITIVE, NEGATIVE, CORE, ADVANCED, 123, "文生图", 0.7, 0.0
        )
        self.assertEqual(
            set(metadata), {"Description", "Software", "Source", "Generation time", "Comment"}
        )
        comment = json.loads(metadata["Comment"])
        self.assertEqual(comment["prompt"], "1girl, blue sky")
        self.assertEqual(comment["uc"], "bad anatomy")
        self.assertEqual(comment["seed"], 123)
        self.assertEqual(comment["request_type"], "PromptGenerateRequest")
        self.assertNotIn("signed_hash", comment)

    def test_png_and_webp_are_real_files_and_round_trip_metadata(self):
        from nai_image_saver_tests.image_saver import read_nai_metadata

        node = PKG.NODE_CLASS_MAPPINGS["NAIImageSaverV2"]()
        tensor = torch.rand(2, 64, 64, 3)
        with tempfile.TemporaryDirectory() as directory:
            fake = types.ModuleType("folder_paths")
            fake.get_output_directory = lambda: directory
            fake.get_save_image_path = lambda *_args: (directory, "NovelAI", 1, "", "NovelAI")
            old = sys.modules.get("folder_paths")
            sys.modules["folder_paths"] = fake
            try:
                for label, extension, expected_format in (
                    ("PNG", "png", "PNG"), ("WebP", "webp", "WEBP")
                ):
                    result = node.save(
                        tensor, PIPE, POSITIVE, NEGATIVE, CORE, ADVANCED, "[12,13]",
                        "文生图", "NovelAI", label, 95, True, False, 0.7, 0.0,
                    )
                    self.assertIn(f"2 张 {expected_format}", result["result"][1])
                    paths = sorted(Path(directory).glob(f"*.{extension}"))
                    self.assertEqual(len(paths), 2)
                    for index, path in enumerate(paths):
                        with Image.open(path) as image:
                            self.assertEqual(image.format, expected_format)
                            metadata = read_nai_metadata(image)
                        self.assertEqual(metadata["Software"], "NovelAI")
                        self.assertEqual(json.loads(metadata["Comment"])["seed"], 12 + index)
                    for path in paths:
                        path.unlink()
            finally:
                if old is None:
                    sys.modules.pop("folder_paths", None)
                else:
                    sys.modules["folder_paths"] = old


if __name__ == "__main__":
    unittest.main()
