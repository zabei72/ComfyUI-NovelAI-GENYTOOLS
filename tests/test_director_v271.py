import base64
import importlib.util
import io
import json
import sys
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "nai_director_test_pkg", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
)
PKG = importlib.util.module_from_spec(SPEC)
sys.modules.setdefault("nai_director_test_pkg", PKG)
SPEC.loader.exec_module(PKG)

from nai_director_test_pkg import modular_tools, nai_client


def zip_image() -> bytes:
    buffer = io.BytesIO()
    image_buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(image_buffer, format="PNG")
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("image_0.png", image_buffer.getvalue())
    return buffer.getvalue()


class FakeResponse:
    ok = True
    status_code = 200
    text = ""
    content = zip_image()


class RecordingSession:
    def __init__(self):
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeResponse()


class DirectorV271Tests(unittest.TestCase):
    def test_official_json_shape_and_standard_size(self):
        session = RecordingSession()
        client = nai_client.NovelAIClient(lambda: "test-token", session=session)
        result = client.director("lineart", np.zeros((1216, 832, 3), np.float32))
        self.assertEqual(len(result), 1)
        url, request = session.calls[0]
        self.assertEqual(url, nai_client.DIRECTOR_ENDPOINT)
        self.assertNotIn("files", request)
        payload = request["json"]
        self.assertEqual(payload["req_type"], "lineart")
        self.assertEqual((payload["width"], payload["height"]), (832, 1216))
        self.assertTrue(payload["use_new_shared_trial"])
        raw = base64.b64decode(payload["image"], validate=True)
        with Image.open(io.BytesIO(raw)) as prepared:
            self.assertEqual(prepared.size, (832, 1216))
            self.assertEqual(prepared.format, "PNG")

    def test_small_and_large_images_follow_official_pixel_budget(self):
        _encoded, small_width, small_height = nai_client.prepare_director_image(
            np.zeros((32, 64, 3), np.float32)
        )
        self.assertEqual(small_width / small_height, 2.0)
        self.assertLessEqual(
            abs(small_width * small_height - nai_client.DIRECTOR_TARGET_PIXELS), small_width + small_height
        )

        _encoded, large_width, large_height = nai_client.prepare_director_image(
            np.zeros((2000, 3000, 3), np.float32)
        )
        self.assertLessEqual(large_width * large_height, nai_client.DIRECTOR_MAX_PIXELS)
        self.assertAlmostEqual(large_width / large_height, 1.5, places=2)

    def test_colorize_parameters_remain_in_json(self):
        session = RecordingSession()
        client = nai_client.NovelAIClient(lambda: "test-token", session=session)
        client.director("colorize", np.zeros((1024, 1024, 3), np.float32), prompt="red hair", defry=3)
        payload = session.calls[0][1]["json"]
        self.assertEqual(payload["prompt"], "red hair")
        self.assertEqual(payload["defry"], 3)

    def test_emotion_uses_current_defry_parameter(self):
        node = modular_tools.NAIEmotionV2()
        with patch.object(modular_tools, "_director_one", return_value=(None, "ok")) as call:
            node.run(object(), "开心", 4, "red eyes")
        kwargs = call.call_args.kwargs
        self.assertEqual(kwargs["prompt"], "happy;;red eyes")
        self.assertEqual(kwargs["defry"], 4)
        self.assertNotIn("emotion_strength", kwargs)


class UpscaleV272Tests(unittest.TestCase):
    def test_current_upscale_uses_v5_fixed_2x_multipart_protocol(self):
        session = RecordingSession()
        client = nai_client.NovelAIClient(lambda: "test-token", session=session)
        client.upscale(np.zeros((1216, 832, 3), np.float32))
        url, request = session.calls[0]
        self.assertEqual(url, nai_client.UPSCALE_ENDPOINT)
        self.assertEqual(url, "https://image.novelai.net/ai/upscale")
        payload = json.loads(request["files"]["request"][1])
        self.assertEqual(payload, {
            "image": "image",
            "model": "nai-diffusion-5-curated",
            "declared_blur_sigma": 0,
        })
        self.assertIn("image", request["files"])
        self.assertEqual(nai_client.upscale_price(832, 1216), 1)

    def test_upscale_price_uses_current_pixel_tiers(self):
        session = RecordingSession()
        client = nai_client.NovelAIClient(lambda: "test-token", session=session)
        client.upscale(np.zeros((2048, 512, 3), np.float32))
        self.assertEqual(len(session.calls), 1)
        self.assertEqual(nai_client.upscale_price(1024, 1025), 2)
        self.assertEqual(nai_client.upscale_price(1200, 1800), 3)
        self.assertEqual(nai_client.upscale_price(1536, 2048), 4)
        with self.assertRaisesRegex(nai_client.NovelAIError, "3,145,728"):
            client.upscale(np.zeros((1537, 2048, 3), np.float32))
        self.assertEqual(len(session.calls), 1)
if __name__ == "__main__":
    unittest.main()
