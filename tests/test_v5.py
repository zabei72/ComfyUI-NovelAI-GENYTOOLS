import io
import json
import unittest

import numpy as np
import torch
from PIL import Image

from test_modular_v2 import ADVANCED, CORE, NEGATIVE, PKG, POSITIVE
from nai_v2_test_pkg import modular_models, modular_nodes, modular_reference, nai_client


class NovelAIV5Tests(unittest.TestCase):
    def test_v5_models_and_official_defaults(self):
        models = PKG.NODE_CLASS_MAPPINGS["NAIModelLoaderV2"].INPUT_TYPES()["required"]["model"]
        self.assertEqual(models[1]["default"], "V5 精选版")
        self.assertEqual(modular_models.MODELS["V5 精选版"], "nai-diffusion-5-curated")
        self.assertEqual(modular_models.MODELS["V5 完整版"], "nai-diffusion-5-full")
        core = PKG.NODE_CLASS_MAPPINGS["NAICoreSettingsV2"].INPUT_TYPES()["required"]
        self.assertEqual(core["guidance"][1]["default"], 7.0)

    def test_v5_payload_quality_and_transparency(self):
        advanced = dict(ADVANCED, quality_preset="轻量", transparent_background=True)
        payload, attachments, _settings = modular_nodes._prepare(
            modular_models.new_pipe("V5 精选版"), CORE, advanced,
            POSITIVE, NEGATIVE, 123, 1, "generate",
        )
        params = payload["parameters"]
        self.assertEqual(payload["model"], "nai-diffusion-5-curated")
        self.assertEqual(params["params_version"], 4)
        self.assertTrue(params["tag_hint_transparent_background"])
        self.assertTrue(params["straight_alpha"])
        self.assertEqual(params["image_format"], "png")
        self.assertIn("very aesthetic, amazing quality, no text", payload["input"])

    def test_v5_capabilities_and_launch_restrictions(self):
        caps = modular_models.capabilities("V5 完整版")
        self.assertEqual(caps["max_characters"], 32)
        self.assertTrue(caps["freeform_character_position"])
        self.assertTrue(caps["transparency"])
        self.assertTrue(caps["max_enhance"])
        self.assertFalse(caps["vibes"])
        self.assertTrue(caps["precise"])
        pipe = modular_models.new_pipe("V5 完整版")
        pipe["vibes"] = [{"enabled": True}]
        with self.assertRaisesRegex(ValueError, "V5"):
            modular_models.validate_configuration(pipe, CORE, ADVANCED, "generate")

    def test_precise_reference_sampler_inputs(self):
        apply = PKG.NODE_CLASS_MAPPINGS["NAIPreciseReferenceApplyV2"]().apply
        image = torch.ones((1, 64, 64, 3))
        for model in ("V5 精选版", "V5 完整版"):
            with self.subTest(model=model):
                pipe, _ = apply(modular_models.new_pipe(model), image, "角色", 2.5, 0.25, True)
                pipe, _ = apply(pipe, image, "服装（V5）", 1.0, 0.5, True)
                payload, files, _ = modular_nodes._prepare(pipe, CORE, ADVANCED, POSITIVE, NEGATIVE, 3, 1, "generate")
                params = payload["parameters"]
                self.assertEqual(payload["model"], modular_models.MODELS[model])
                self.assertEqual([x["caption"]["base_caption"] for x in params["director_reference_descriptions"]],
                                 ["character", "costume"])
                self.assertEqual(params["director_reference_strength_values"], [2.5, 1.0])
                self.assertEqual(params["director_reference_secondary_strength_values"], [0.0, 0.0])
                self.assertNotIn("director_reference_images", params)
                self.assertEqual(list(files), ["director_ref_0", "director_ref_1"])
                for ref in params["director_reference_images_cached"]:
                    self.assertEqual(len(ref["cache_secret_key"]), 64)
                    with Image.open(io.BytesIO(files[ref["data"]])) as prepared:
                        self.assertEqual(prepared.size, (1024, 1024))
                with self.assertRaisesRegex(ValueError, "局部重绘"):
                    modular_nodes._prepare(pipe, CORE, ADVANCED, POSITIVE, NEGATIVE, 3, 1, "infill")
        with self.assertRaisesRegex(ValueError, "V5"):
            apply(modular_models.new_pipe("V4.5 完整版"), image, "服装（V5）", 1, 1, True)

    def test_v5_free_coordinates_and_32_character_limit(self):
        editor = modular_reference.NAICharacterRegionEditor()
        roles = [
            {"positive": str(index), "enabled": True, "ai_choice": False,
             "x": index / 31, "y": 1 - index / 31}
            for index in range(32)
        ]
        pipe, count, summary = editor.apply(
            modular_models.new_pipe("V5 完整版"), CORE, json.dumps(roles)
        )
        self.assertEqual(count, 32)
        self.assertIn("自由坐标", summary)
        self.assertAlmostEqual(pipe["characters"][7]["x"], 7 / 31)
        payload, _attachments, _settings = modular_nodes._prepare(
            pipe, CORE, ADVANCED, POSITIVE, NEGATIVE, 42, 1, "generate"
        )
        self.assertEqual(len(payload["parameters"]["v4_prompt"]["caption"]["char_captions"]), 32)
        self.assertAlmostEqual(
            payload["parameters"]["v4_prompt"]["caption"]["char_captions"][7]["centers"][0]["x"],
            7 / 31,
        )
        with self.assertRaisesRegex(ValueError, "32"):
            editor.apply(modular_models.new_pipe("V5 完整版"), CORE, json.dumps(roles + [{}]))

    def test_v5_inpaint_routing_matches_launch_behavior(self):
        curated, _attachments, _settings = modular_nodes._prepare(
            modular_models.new_pipe("V5 精选版"), CORE, ADVANCED,
            POSITIVE, NEGATIVE, 1, 1, "infill", 1.0, 0.0,
        )
        full, _attachments, _settings = modular_nodes._prepare(
            modular_models.new_pipe("V5 完整版"), CORE, ADVANCED,
            POSITIVE, NEGATIVE, 1, 1, "infill", 1.0, 0.0,
        )
        self.assertEqual(curated["model"], "nai-diffusion-4-5-curated-inpainting")
        self.assertEqual(full["model"], "nai-diffusion-5-full-inpainting")

    def test_alpha_decoder_preserves_transparency(self):
        image = Image.new("RGBA", (2, 2), (12, 34, 56, 255))
        image.putpixel((0, 0), (12, 34, 56, 0))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        decoded = nai_client.decode_image_bytes(buffer.getvalue())
        self.assertEqual(decoded.shape, (2, 2, 4))
        self.assertEqual(float(decoded[0, 0, 3]), 0.0)

    def test_v5_quoted_text_is_prepared_like_the_official_frontend(self):
        pipe = modular_models.new_pipe("V5 完整版")
        pipe["characters"] = [
            {"prompt": 'girl holding a sign "Second"', "x": 0.8, "y": 0.8, "enabled": True},
            {"prompt": 'boy saying "First"', "x": 0.2, "y": 0.2, "enabled": True},
        ]
        payload, _attachments, _settings = modular_nodes._prepare(
            pipe, CORE, ADVANCED,
            {"polarity": "positive", "text": 'a poster titled "Header"'},
            NEGATIVE, 7, 1, "generate",
        )
        self.assertIn("teXt: Header\n\nFirst\n\nSecond", payload["input"])
        manual, _attachments, _settings = modular_nodes._prepare(
            pipe, CORE, ADVANCED,
            {"polarity": "positive", "text": 'a poster, text: "Manual"'},
            NEGATIVE, 7, 1, "generate",
        )
        self.assertNotIn("teXt:", manual["input"])

    def test_regular_and_max_enhance_follow_current_frontend(self):
        regular = dict(ADVANCED, enhance_request=True)
        payload, _attachments, _settings = modular_nodes._prepare(
            modular_models.new_pipe("V5 精选版"), CORE, regular,
            POSITIVE, NEGATIVE, 11, 1, "img2img", 0.4, 0.0,
        )
        self.assertIn("-2::upscaled, blurry::", payload["input"])
        maximum = dict(regular, upscaled_enhance=True)
        payload, _attachments, _settings = modular_nodes._prepare(
            modular_models.new_pipe("V5 精选版"), CORE, maximum,
            POSITIVE, NEGATIVE, 11, 1, "img2img", 0.4, 0.0,
        )
        self.assertTrue(payload["parameters"]["upscaled_enhance"])
        self.assertNotIn("-2::upscaled, blurry::", payload["input"])


if __name__ == "__main__":
    unittest.main()
