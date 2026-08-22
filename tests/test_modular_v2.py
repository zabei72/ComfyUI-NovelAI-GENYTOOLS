import base64
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import torch
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("nai_v2_test_pkg", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)])
PKG = importlib.util.module_from_spec(SPEC)
sys.modules.setdefault("nai_v2_test_pkg", PKG)
SPEC.loader.exec_module(PKG)

from nai_v2_test_pkg import modular_models, modular_nodes, modular_reference, nai_client, vibe_files


POSITIVE = {"polarity": "positive", "text": "1girl, outdoors"}
NEGATIVE = {"polarity": "negative", "text": "bad anatomy"}
CORE = modular_models.core_settings("自定义", 832, 1216, 23, 5.0, "欧拉祖先采样", "卡拉斯")
ADVANCED = modular_models.advanced_settings(0.0, 0.0, False, "关闭", False, True, "自定义", "普通", True, "png")


class FakeClient:
    def __init__(self, price=1):
        self.cost = price
        self.generated = 0

    def price(self, payload):
        return {"price": self.cost}

    def generate(self, payload, attachments=None):
        self.generated += 1
        count = payload["parameters"]["n_samples"]
        return [(f"image_{index}.png", np.zeros((64, 64, 3), np.float32)) for index in range(count)]


class ModularV2Tests(unittest.TestCase):
    def test_only_v2_modular_nodes_are_registered(self):
        self.assertIn("NAIModelLoaderV2", PKG.NODE_CLASS_MAPPINGS)
        self.assertIn("NAICharacterRegionEditorV2", PKG.NODE_CLASS_MAPPINGS)
        self.assertIn("NAITextToImageSamplerV2", PKG.NODE_CLASS_MAPPINGS)
        self.assertNotIn("NAIGenerationSettings", PKG.NODE_CLASS_MAPPINGS)
        self.assertNotIn("NAITextToImage", PKG.NODE_CLASS_MAPPINGS)

    def test_prompt_ports_are_distinct(self):
        positive = PKG.NODE_CLASS_MAPPINGS["NAIPositivePromptV2"]().build("a")[0]
        negative = PKG.NODE_CLASS_MAPPINGS["NAINegativePromptV2"]().build("b")[0]
        self.assertEqual(positive["polarity"], "positive")
        self.assertEqual(negative["polarity"], "negative")
        with self.assertRaisesRegex(ValueError, "接反"):
            modular_nodes._prompt_text(negative, "positive")

    def test_role_grid_coordinates_and_v3_rejection(self):
        editor = modular_reference.NAICharacterRegionEditor()
        roles = json.dumps([
            {"positive": "girl", "negative": "", "enabled": True, "ai_choice": False, "row": 0, "col": 4},
            {"positive": "boy", "negative": "", "enabled": True, "ai_choice": True, "row": 2, "col": 2},
        ])
        pipe, count, summary = editor.apply(modular_models.new_pipe("V4.5 完整版"), CORE, roles)
        self.assertEqual(count, 2)
        self.assertAlmostEqual(pipe["characters"][0]["x"], 0.9)
        self.assertAlmostEqual(pipe["characters"][0]["y"], 0.1)
        self.assertIn("832×1216", summary)
        with self.assertRaisesRegex(ValueError, "V4"):
            editor.apply(modular_models.new_pipe("动漫 V3"), CORE, roles)

    def test_role_regions_are_sent_in_v4_prompt(self):
        editor = modular_reference.NAICharacterRegionEditor()
        roles = json.dumps([
            {"positive": "red hair", "negative": "blue hair", "enabled": True,
             "ai_choice": False, "row": 2, "col": 1},
            {"positive": "blue hair", "negative": "red hair", "enabled": True,
             "ai_choice": False, "row": 2, "col": 3},
        ])
        pipe, count, _summary = editor.apply(
            modular_models.new_pipe("V4.5 \u5b8c\u6574\u7248"), CORE, roles
        )
        payload, attachments, _settings = modular_nodes._prepare(
            pipe, CORE, ADVANCED, POSITIVE, NEGATIVE, 123, 1, "generate"
        )
        params = payload["parameters"]
        positive_chars = params["v4_prompt"]["caption"]["char_captions"]
        negative_chars = params["v4_negative_prompt"]["caption"]["char_captions"]
        self.assertEqual(count, 2)
        self.assertEqual(attachments, {})
        self.assertTrue(params["use_coords"])
        self.assertTrue(params["v4_prompt"]["use_order"])
        self.assertEqual([item["char_caption"] for item in positive_chars], ["red hair", "blue hair"])
        self.assertEqual([item["char_caption"] for item in negative_chars], ["blue hair", "red hair"])
        self.assertEqual(positive_chars[0]["centers"], [{"x": 0.3, "y": 0.5}])
        self.assertEqual(positive_chars[1]["centers"], [{"x": 0.7, "y": 0.5}])

    def test_precise_reference_form_part_matches_json_reference(self):
        image = np.ones((64, 64, 3), dtype=np.float32)
        settings = dict(CORE, **ADVANCED, model="nai-diffusion-4-5-full", seed=1, n_samples=1)
        payload, attachments = nai_client.build_generation_payload(
            "portrait", "", settings,
            precise_references=[{"image": image, "description": "character", "enabled": True}],
        )
        field = payload["parameters"]["director_reference_images"][0]
        self.assertEqual(field, "director_reference_0")
        self.assertIn(field, attachments)
        self.assertTrue(attachments[field].startswith(b"\x89PNG\r\n\x1a\n"))
    def test_official_four_image_batch_limit(self):
        client = FakeClient(3)
        with patch.object(modular_nodes, "_client", return_value=client), \
             patch.object(modular_nodes.ACCOUNT, "get", return_value={"summary": "余额已刷新"}):
            images, seeds, stats = modular_nodes._generate(
                modular_models.new_pipe("V4.5 完整版"), CORE, ADVANCED,
                POSITIVE, NEGATIVE, 10, 4, 0,
            )
        self.assertEqual(images.shape[0], 4)
        self.assertEqual(json.loads(seeds), [10, 11, 12, 13])
        self.assertIn("返回：4 张", stats)
        with self.assertRaisesRegex(ValueError, "1 .* 4"):
            modular_nodes._prepare(
                modular_models.new_pipe("V4.5 完整版"), CORE, ADVANCED,
                POSITIVE, NEGATIVE, 10, 5, "generate",
            )

    def test_cost_guard_stops_before_generation(self):
        client = FakeClient(8)
        with patch.object(modular_nodes, "_client", return_value=client):
            with self.assertRaisesRegex(Exception, "超过本次上限"):
                modular_nodes._generate(modular_models.new_pipe("V4.5 完整版"), CORE, ADVANCED,
                                        POSITIVE, NEGATIVE, 0, 1, 5)
        self.assertEqual(client.generated, 0)

    def test_inpaint_uses_inpainting_model(self):
        payload, _attachments, _settings = modular_nodes._prepare(
            modular_models.new_pipe("V4.5 完整版"), CORE, ADVANCED,
            POSITIVE, NEGATIVE, 1, 1, "infill", 1.0, 0.0,
        )
        self.assertTrue(payload["model"].endswith("-inpainting"))
        self.assertEqual(payload["parameters"]["request_type"], "NativeInfillingRequest")

    def test_strict_capability_matrix(self):
        invalid = dict(ADVANCED, sm=True)
        with self.assertRaisesRegex(ValueError, "V3"):
            modular_models.validate_configuration(modular_models.new_pipe("V4.5 完整版"), CORE, invalid, "generate")
        pipe = modular_models.new_pipe("V4.5 完整版")
        pipe["vibes"] = [{"enabled": True}]
        pipe["precise_references"] = [{"enabled": True}]
        with self.assertRaisesRegex(ValueError, "同时"):
            modular_models.validate_configuration(pipe, CORE, ADVANCED, "generate")

    def test_json_vibe_container_parsing(self):
        encoded = "YWJjZA=="
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.naiv4vibe"
            path.write_text(json.dumps({"name": "测试", "encodings": [{"informationExtracted": 0.7, "encoding": encoded}]}), encoding="utf-8")
            values = vibe_files.parse_vibe_file(path)
        self.assertEqual(values[0]["encoding"], encoded)
        self.assertAlmostEqual(values[0]["information_extracted"], 0.7)

    def test_frontend_contains_dynamic_grid_and_upload(self):
        script = (ROOT / "web" / "js" / "settings.js").read_text(encoding="utf-8")
        self.assertIn("characterLimit(node)", script)
        self.assertIn("background-size:20% 20%", script)
        self.assertIn("role.x", script)
        self.assertIn("添加角色", script)
        self.assertIn("border:0;outline:0", script)
        self.assertIn("let viewportHeight = 420", script)
        self.assertNotIn("Number(size?.[1] || 520) - 120", script)
        self.assertIn(".naiv4vibeBundle", script)
        self.assertIn("/novelai_v2/account", script)

    def test_precise_reference_matches_official_wire_shape(self):
        reference_image = torch.ones((1, 100, 300, 3), dtype=torch.float32)
        pipe, _summary = modular_reference.NAIPreciseReferenceApply().apply(
            modular_models.new_pipe("V4.5 \u5b8c\u6574\u7248"), reference_image,
            "\u89d2\u8272\u4e0e\u98ce\u683c", 0.8, 0.75, True,
        )
        self.assertEqual(pipe["precise_references"][0]["description"], "character&style")
        payload, attachments, _settings = modular_nodes._prepare(
            pipe, CORE, ADVANCED, POSITIVE, NEGATIVE, 1, 1, "generate",
        )
        params = payload["parameters"]
        self.assertNotIn("director_reference_images_cached", params)
        self.assertEqual(params["director_reference_images"], ["director_reference_0"])
        self.assertEqual(set(attachments), {"director_reference_0"})
        self.assertEqual(params["director_reference_descriptions"], [
            {"caption": {"base_caption": "character&style", "char_captions": []}, "legacy_uc": False}
        ])
        self.assertAlmostEqual(params["director_reference_secondary_strength_values"][0], 0.25)
        with Image.open(io.BytesIO(attachments["director_reference_0"])) as prepared:
            self.assertEqual(prepared.size, (1536, 1024))

    def test_inpaint_sampler_always_returns_three_outputs(self):
        sampler = modular_reference.NAIInpaintSampler()
        image = torch.zeros((1, 32, 32, 3), dtype=torch.float32)
        mask = torch.zeros((1, 32, 32), dtype=torch.float32)
        mask[:, 8:24, 8:24] = 1.0
        generated = torch.zeros((1, 32, 32, 3), dtype=torch.float32)
        with patch.object(
            modular_reference, "_generate", return_value=(generated, "[1]", "ok")
        ):
            result = sampler.sample(
                image, mask, modular_models.new_pipe("V4.5 \u5b8c\u6574\u7248"), POSITIVE, NEGATIVE,
                CORE, ADVANCED, 1, 1, 0.0, 1.0, 0.0, True, 4, 3, True,
            )
        self.assertIsInstance(result, tuple)
        self.assertEqual(len(result), 3)
        self.assertEqual(tuple(result[0].shape), (1, 32, 32, 3))

    def test_token_is_not_a_node_input(self):
        for node in PKG.NODE_CLASS_MAPPINGS.values():
            inputs = node.INPUT_TYPES() if hasattr(node, "INPUT_TYPES") else {}
            names = set(inputs.get("required", {})) | set(inputs.get("optional", {}))
            self.assertNotIn("token", names)


if __name__ == "__main__":
    unittest.main()
