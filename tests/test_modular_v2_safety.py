import importlib.util
import json
import sys
import tempfile
import unittest

import numpy as np
import torch
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("nai_v2_safety_pkg", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)])
PKG = importlib.util.module_from_spec(SPEC)
sys.modules.setdefault("nai_v2_safety_pkg", PKG)
SPEC.loader.exec_module(PKG)

from nai_v2_safety_pkg import account, modular_nodes, nai_client, vibe_files


class ModularV2SafetyTests(unittest.TestCase):
    def test_subscription_balance_fields_and_tier(self):
        result = account.normalize_subscription({
            "tier": 4,
            "trainingStepsLeft": {"fixedTrainingStepsLeft": 123, "purchasedTrainingSteps": 45},
            "usage": {"percent": 100, "timeUntilNextPercent": 6048, "isNegative": False},
        })
        self.assertEqual(result["tier"], "Opus")
        self.assertEqual(result["total_anlas"], 168)
        self.assertIn("总计：168", result["summary"])
        self.assertEqual(result["opus_usage"]["remaining_images"], 1730)
        self.assertEqual(result["opus_usage"]["refill_percent_per_day"], 14.3)
        self.assertEqual(result["opus_usage"]["refill_images_per_day"], 247)

    def test_v5_opus_usage_card_is_conditional(self):
        script = (ROOT / "web/js/settings.js").read_text(encoding="utf-8")
        self.assertIn('startsWith("V5 ")', script)
        self.assertIn('computeSize: width => visible ?', script)
        self.assertIn("node.addCustomWidget(cardWidget)", script)
        self.assertIn("liteGraph.WIDGET_BGCOLOR", script)
        self.assertIn("liteGraph.WIDGET_OUTLINE_COLOR", script)
        self.assertIn("remaining_images", script)
        self.assertIn("refill_percent_per_day", script)
        self.assertNotIn("#21172a", script)
        self.assertNotIn("#c9e51c", script)

    def test_corrupt_or_empty_vibe_upload_is_rejected(self):
        with self.assertRaises(ValueError):
            vibe_files.save_uploaded_vibe("bad.naiv4vibe", b"{}")
        with self.assertRaises(ValueError):
            vibe_files.save_uploaded_vibe("bad.png", b"data")

    def test_all_user_facing_combo_values_are_chinese_where_applicable(self):
        emotion = PKG.NODE_CLASS_MAPPINGS["NAIEmotionV2"].INPUT_TYPES()["required"]["emotion"][0]
        scale = PKG.NODE_CLASS_MAPPINGS["NAIOfficialUpscaleV2"].INPUT_TYPES()["required"]["scale"][0]
        models = PKG.NODE_CLASS_MAPPINGS["NAIModelLoaderV2"].INPUT_TYPES()["required"]["model"][0]
        self.assertIn("开心", emotion)
        self.assertEqual(scale, ["新版固定 2×（按输入像素计费）"])
        self.assertIn("V4.5 完整版", models)

    def test_character_limit_and_disabled_roles(self):
        editor = PKG.NODE_CLASS_MAPPINGS["NAICharacterRegionEditorV2"]()
        pipe = PKG.NODE_CLASS_MAPPINGS["NAIModelLoaderV2"]().load("V4.5 完整版")[0]
        core = {"width": 1216, "height": 832}
        roles = [{"positive": str(i), "enabled": i % 2 == 0, "ai_choice": True} for i in range(6)]
        output, count, summary = editor.apply(pipe, core, json.dumps(roles))
        self.assertEqual(count, 3)
        self.assertIn("1216×832", summary)
        self.assertEqual(len(output["characters"]), 3)
        with self.assertRaises(ValueError):
            editor.apply(pipe, core, json.dumps(roles + [{}]))

    def test_no_token_text_in_workflow_example(self):
        for path in (ROOT / "examples").glob("*.json"):
            self.assertNotIn("token", path.read_text(encoding="utf-8").lower())

    def test_all_features_workflow_has_no_encoding_question_marks(self):
        path = ROOT / "examples" / "NovelAI_全功能总览_带注释.json"
        text = path.read_text(encoding="utf-8")
        self.assertNotIn("?", text)
        graph = json.loads(text)
        self.assertTrue(all(node.get("title") for node in graph["nodes"]))


    def test_inpaint_edge_protection_expands_and_feathers_mask(self):
        mask = np.zeros((32, 32), dtype=np.float32)
        mask[8:24, 8:24] = 1.0
        expanded = modular_nodes.expand_mask(mask, 4)
        self.assertGreater(float(expanded.sum()), float(mask.sum()))
        self.assertEqual(float(expanded[4, 4]), 1.0)
        self.assertEqual(float(expanded[3, 3]), 0.0)

        original = np.zeros((32, 32, 3), dtype=np.float32)
        original[..., 0] = 1.0
        generated = torch.zeros((1, 32, 32, 3), dtype=torch.float32)
        generated[..., 2] = 1.0
        blended = modular_nodes.composite_inpaint_edges(generated, original, mask, 3).numpy()
        self.assertGreater(blended[0, 0, 0, 0], 0.99)
        self.assertLess(blended[0, 0, 0, 2], 0.01)
        self.assertGreater(blended[0, 16, 16, 2], 0.99)
        self.assertGreater(blended[0, 8, 8, 0], 0.1)
        self.assertGreater(blended[0, 8, 8, 2], 0.02)
        self.assertLess(blended[0, 8, 8, 2], 0.25)

        schema = PKG.NODE_CLASS_MAPPINGS["NAIInpaintSamplerV2"].INPUT_TYPES()["required"]
        self.assertTrue({"mask_expand", "mask_feather", "edge_protection"}.issubset(schema))

    def test_inpaint_adaptive_feather_and_colour_matched_seam(self):
        self.assertEqual(modular_nodes.inpaint_feather_radius((1216, 832), 0), 0)
        self.assertGreaterEqual(modular_nodes.inpaint_feather_radius((1216, 832), 8), 29)

        original = np.full((256, 256, 3), 0.5, dtype=np.float32)
        generated = torch.zeros((1, 256, 256, 3), dtype=torch.float32)
        generated[..., 2] = 1.0
        mask = np.zeros((256, 256), dtype=np.float32)
        mask[64:192, 64:192] = 1.0
        output = modular_nodes.composite_inpaint_edges(generated, original, mask, 1).numpy()[0]

        # Untouched pixels remain exact, the centre keeps the generated detail,
        # and the former hard colour jump becomes a gradual transition.
        self.assertTrue(np.allclose(output[0, 0], original[0, 0], atol=1e-6))
        self.assertGreater(float(output[128, 128, 2]), 0.95)
        seam_gradient = np.abs(np.diff(output[:, 128, :], axis=0)).max()
        self.assertLess(float(seam_gradient), 0.08)

    def test_official_inpaint_mask_grid_and_empty_guard(self):
        mask = np.zeros((1216, 832), dtype=np.float32)
        mask[420:620, 310:510] = 1.0
        prepared = modular_nodes.prepare_official_inpaint_mask(mask, (1216, 832), 0)
        self.assertEqual(prepared.shape, (1216, 832))
        self.assertEqual(set(np.unique(prepared)), {0.0, 1.0})
        self.assertGreater(float(prepared.mean()), 0.01)
        with self.assertRaisesRegex(ValueError, "遮罩为空"):
            modular_nodes.prepare_official_inpaint_mask(
                np.zeros((1216, 832), dtype=np.float32), (1216, 832), 0
            )

    def test_official_v45_inpaint_request_strength_and_overlay_mode(self):
        settings = {
            "model": "nai-diffusion-4-5-full", "width": 832, "height": 1216,
            "steps": 23, "scale": 5.0, "seed": 7, "n_samples": 1,
            "sampler": "k_euler_ancestral", "noise_schedule": "karras",
            "quality": True, "uc_preset": "__custom__", "image_format": "png",
            "model_mode": "normal", "normalize_vibes": True,
        }
        payload, _files = nai_client.build_generation_payload(
            "1girl", "bad anatomy", settings, "infill", 0.74, 0.0,
            add_original_image=False,
        )
        params = payload["parameters"]
        self.assertEqual(payload["action"], "infill")
        self.assertEqual(params["request_type"], "NativeInfillingRequest")
        self.assertFalse(params["add_original_image"])
        self.assertAlmostEqual(params["inpaintImg2ImgStrength"], 0.74)
        self.assertEqual(params["img2img"], {"strength": 0.74, "color_correct": True})
        source = (ROOT / "modular_nodes.py").read_text(encoding="utf-8")
        self.assertIn('request_add_original = False if action == "infill"', source)

    def test_official_inpaint_composite_keeps_center_effective(self):
        original = np.zeros((256, 256, 3), dtype=np.float32)
        generated = torch.ones((1, 256, 256, 3), dtype=torch.float32)
        mask = np.zeros((256, 256), dtype=np.float32)
        mask[96:160, 96:160] = 1.0
        output = modular_nodes.composite_official_inpaint(
            generated, original, mask, 20
        ).numpy()[0]
        self.assertGreater(float(output[128, 128].mean()), 0.98)
        self.assertLess(float(output[0, 0].mean()), 0.01)
        seam_gradient = np.abs(np.diff(output[:, 128, :], axis=0)).max()
        self.assertLess(float(seam_gradient), 0.08)
    def test_character_editor_captures_wheel_before_comfy_canvas(self):
        script = (ROOT / "web/js/settings.js").read_text(encoding="utf-8")
        self.assertIn('overflow-y:scroll', script)
        self.assertIn('window.addEventListener("wheel", handleEditorWheel, { capture: true, passive: false })', script)
        self.assertIn('event.composedPath', script)
        self.assertIn('root.scrollTop = Math.max', script)
        self.assertIn('window.removeEventListener("wheel", handleEditorWheel, true)', script)

if __name__ == "__main__":
    unittest.main()
