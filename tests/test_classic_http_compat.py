import importlib.util
import io
import json
import sys
import unittest
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "nai_classic_http_test_pkg", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
)
PKG = importlib.util.module_from_spec(SPEC)
sys.modules.setdefault("nai_classic_http_test_pkg", PKG)
SPEC.loader.exec_module(PKG)

from nai_classic_http_test_pkg.nai_client import (
    MODEL_FULL,
    NovelAIClient,
    NovelAIError,
    build_payload,
    decode_zip_image,
)


def zip_image_bytes():
    image_buffer = io.BytesIO()
    Image.new("RGB", (64, 64), (12, 34, 56)).save(image_buffer, format="PNG")
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w") as archive:
        archive.writestr("image_0.png", image_buffer.getvalue())
    return zip_buffer.getvalue()


class FakeResponse:
    def __init__(self, status, content=b"", text=""):
        self.status_code = status
        self.content = content
        self.text = text
        self.ok = 200 <= status < 300


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)


def request_payload():
    return build_payload(
        "1girl", "lowres", MODEL_FULL, 64, 64, 0.2, 0.0, 8, 5.0,
        "k_euler_ancestral", "karras", 123, True,
    )


class ClassicHttpCompatibilityTests(unittest.TestCase):
    def test_multipart_zip_and_429_retry(self):
        session = FakeSession([
            FakeResponse(429, text="slow"),
            FakeResponse(201, content=zip_image_bytes()),
        ])
        client = NovelAIClient(lambda: "secret-token", session=session, sleep=lambda _seconds: None)
        result = client.img2img(np.zeros((64, 64, 3), np.float32), request_payload())
        self.assertEqual(result.shape, (64, 64, 3))
        self.assertEqual(len(session.calls), 2)
        last = session.calls[-1][1]
        self.assertRegex(last["headers"]["x-correlation-id"], r"^[0-9a-f]{6}$")
        sent = json.loads(last["files"]["request"][1])
        self.assertEqual(sent["action"], "img2img")
        self.assertIn("image", last["files"])

    def test_auth_error_does_not_leak_token(self):
        session = FakeSession([FakeResponse(401, text="bad")])
        client = NovelAIClient(lambda: "do-not-leak", session=session, sleep=lambda _seconds: None)
        with self.assertRaises(NovelAIError) as caught:
            client.img2img(np.zeros((64, 64, 3), np.float32), request_payload())
        self.assertNotIn("do-not-leak", str(caught.exception))
        self.assertEqual(len(session.calls), 1)

    def test_corrupt_zip_is_rejected(self):
        with self.assertRaises(NovelAIError):
            decode_zip_image(b"not-a-zip")


if __name__ == "__main__":
    unittest.main()
