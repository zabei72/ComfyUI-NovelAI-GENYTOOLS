import base64
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import torch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "nai_v25_test_pkg", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
)
PKG = importlib.util.module_from_spec(SPEC)
sys.modules.setdefault("nai_v25_test_pkg", PKG)
SPEC.loader.exec_module(PKG)

from nai_v25_test_pkg import modular_extra, modular_models, modular_nodes, modular_reference, vibe_export, vibe_files


class VibeV25Tests(unittest.TestCase):
    def test_all_sampler_widgets_stop_at_four(self):
        for node in (
            modular_reference.NAITextToImageSampler,
            modular_reference.NAIImageToImageSampler,
            modular_reference.NAIInpaintSampler,
        ):
            spec = node.INPUT_TYPES()["required"]["image_count"][1]
            self.assertEqual(spec["min"], 1)
            self.assertEqual(spec["max"], 4)
        variation = modular_extra.NAIVariationsModular.INPUT_TYPES()["required"]["variation_count"][1]
        self.assertEqual(variation["max"], 4)

    def test_saver_registered_and_legacy_converter_deprecated(self):
        self.assertIn("NAIVibeFileSaverV2", PKG.NODE_CLASS_MAPPINGS)
        self.assertTrue(modular_reference.NAIImageToVibeFile.DEPRECATED)
        saver = modular_reference.NAIVibeFileSaver.INPUT_TYPES()["required"]
        self.assertEqual(saver["nai_pipe"], ("NAI_PIPE",))

    def test_single_and_bundle_save_round_trip(self):
        first = {
            "name": "first", "encoding": base64.b64encode(b"first-vibe").decode("ascii"),
            "information_extracted": 0.7, "strength": 0.6, "enabled": True,
        }
        second = {
            "name": "second", "encoding": base64.b64encode(b"second-vibe").decode("ascii"),
            "information_extracted": 0.5, "strength": 0.4, "enabled": True,
        }
        model = "nai-diffusion-4-5-full"
        with tempfile.TemporaryDirectory() as directory, patch.object(
            vibe_export, "vibe_directory", return_value=Path(directory)
        ), patch.object(vibe_files, "vibe_directory", return_value=Path(directory)):
            name, size, count = vibe_export.save_pipe_vibes("single", model, [first])
            self.assertTrue(name.endswith(".naiv4vibe"))
            self.assertGreater(size, 0)
            self.assertEqual(count, 1)
            self.assertEqual(len(vibe_files.parse_vibe_file(Path(directory) / name)), 1)

            bundle, bundle_size, count = vibe_export.save_pipe_vibes("chain", model, [first, second])
            self.assertTrue(bundle.endswith(".naiv4vibeBundle"))
            self.assertGreater(bundle_size, size)
            self.assertEqual(count, 2)
            document = json.loads((Path(directory) / bundle).read_text(encoding="utf-8"))
            self.assertEqual(document["identifier"], "novelai-vibe-bundle")
            self.assertEqual(len(document["vibes"]), 2)
            self.assertEqual(len(vibe_files.parse_vibe_file(Path(directory) / bundle)), 2)

    def test_encoder_pipe_connects_to_saver_without_second_api_call(self):
        cached = base64.b64encode(b"cached-vibe").decode("ascii")
        pipe = modular_models.new_pipe("V4.5 \u5b8c\u6574\u7248")
        image = torch.zeros((1, 16, 16, 3), dtype=torch.float32)
        with tempfile.TemporaryDirectory() as directory, patch.object(
            modular_reference, "get_vibe", return_value=cached
        ), patch.object(vibe_export, "vibe_directory", return_value=Path(directory)), patch.object(
            vibe_files, "vibe_directory", return_value=Path(directory)
        ):
            encoded = modular_reference.NAIImageVibeEncoder().encode(
                pipe, image, 0.7, 0.6, True, "encoded", True, False, False
            )
            encoded_pipe = encoded["result"][0]
            self.assertIn("image", encoded_pipe["vibes"][0])
            saved = modular_reference.NAIVibeFileSaver().save(encoded_pipe, "saved-chain", False)
            self.assertTrue(saved["result"][1].endswith(".naiv4vibe"))
            self.assertTrue(saved["ui"]["vibe_files"][0]["url"].startswith("/novelai_v2/vibes/download"))

    def test_frontend_queue_success_and_download_route_binding(self):
        script = (ROOT / "web/js/settings.js").read_text(encoding="utf-8")
        self.assertIn("await app.queuePrompt(0, 1, [String(node.id)])", script)
        self.assertNotIn("if (!queued)", script)
        self.assertIn('type === "NAIVibeFileSaverV2"', script)
        self.assertIn("\u4e0b\u8f7d\u672c\u6b21 Vibe \u6587\u4ef6", script)
        routes = (ROOT / "routes_v2.py").read_text(encoding="utf-8")
        self.assertIn(
            '@routes.post("/novelai_v2/vibes/authorize")\n    async def authorize_vibe', routes
        )
        self.assertIn(
            '@routes.get("/novelai_v2/vibes/download")\n    async def download_vibe', routes
        )


    def test_vibe_encode_and_save_example_is_valid_and_connected(self):
        path = ROOT / "examples/scenarios/09_图片风格参考编码与保存.json"
        raw = path.read_text(encoding="utf-8")
        workflow = json.loads(raw)
        nodes = {node["id"]: node for node in workflow["nodes"]}
        encoder = next(node for node in nodes.values() if node["type"] == "NAIImageVibeEncoderV2")
        saver = next(node for node in nodes.values() if node["type"] == "NAIVibeFileSaverV2")
        self.assertIn([3, encoder["id"], 0, saver["id"], 0, "NAI_PIPE"], workflow["links"])
        self.assertNotIn("\ufffd", raw)
        self.assertEqual(encoder["widgets_values"][0], 0.7)

    def test_vibe_strength_is_limited_to_one_in_ui_and_backend(self):
        for node in (
            modular_reference.NAIVibeFileLoader,
            modular_reference.NAIImageVibeEncoder,
            modular_reference.NAIImageToVibeFile,
        ):
            spec = node.INPUT_TYPES()["required"]["strength"][1]
            self.assertEqual(spec["min"], -1.0)
            self.assertEqual(spec["max"], 1.0)

        pipe = modular_models.new_pipe("V4.5 完整版")
        image = torch.zeros((1, 8, 8, 3), dtype=torch.float32)
        with self.assertRaisesRegex(ValueError, "-1 到 1"):
            modular_reference.NAIImageVibeEncoder().encode(
                pipe, image, 0.7, 1.01, True, paid_encode=False
            )
        invalid_pipe = modular_models.clone_pipe(pipe)
        invalid_pipe["vibes"].append({"strength": 5.0, "enabled": True})
        with self.assertRaisesRegex(ValueError, "-1 到 1"):
            modular_models.validate_configuration(
                invalid_pipe, {"sampler": "k_euler_ancestral"}, {}, "generate"
            )

if __name__ == "__main__":
    unittest.main()
