from __future__ import annotations

import base64
import importlib.util
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "nai_vibe_multipart_test_pkg",
    ROOT / "__init__.py",
    submodule_search_locations=[str(ROOT)],
)
PKG = importlib.util.module_from_spec(SPEC)
sys.modules.setdefault("nai_vibe_multipart_test_pkg", PKG)
SPEC.loader.exec_module(PKG)

from nai_vibe_multipart_test_pkg import client_patch, nai_client, nai_models


class VibeMultipartTests(unittest.TestCase):
    def _settings(self):
        settings = nai_models.default_settings()
        settings.update({
            "model": nai_models.MODEL_V45_FULL,
            "quality": False,
            "normalize_vibes": True,
        })
        return settings

    def test_encoded_vibe_uses_official_cached_multipart_shape(self):
        raw = b"encoded-vibe-binary"
        encoding = base64.b64encode(raw).decode("ascii")
        payload, attachments = nai_client.build_generation_payload(
            "1girl",
            "",
            self._settings(),
            vibes=[{
                "encoding": encoding,
                "information_extracted": 0.8,
                "strength": 0.7,
                "enabled": True,
            }],
        )

        params = payload["parameters"]
        self.assertNotIn("reference_image_multiple", params)
        self.assertEqual(len(params["reference_image_multiple_cached"]), 1)
        cached = params["reference_image_multiple_cached"][0]
        self.assertEqual(cached["data"], "ref_multiple_0")
        self.assertEqual(len(cached["cache_secret_key"]), 64)
        self.assertEqual(attachments["ref_multiple_0"], raw)
        self.assertNotIn(encoding, str(payload))

    def test_missing_base64_padding_is_supported(self):
        encoding = base64.b64encode(b"abcde").decode("ascii").rstrip("=")
        normalized, raw = nai_client._decode_vibe_encoding(encoding)
        self.assertEqual(normalized, encoding)
        self.assertEqual(raw, b"abcde")

    def test_invalid_vibe_is_rejected_before_network(self):
        with self.assertRaisesRegex(nai_client.NovelAIError, "Vibe"):
            nai_client.build_generation_payload(
                "1girl",
                "",
                self._settings(),
                vibes=[{"encoding": "not base64 !!!", "enabled": True}],
            )

    def test_error_message_redacts_long_encoding(self):
        secret = "A" * 500
        message = client_patch.safe_error(400, '{"message":"' + secret + '"}')
        self.assertNotIn(secret, message)
        self.assertIn("<encoded-data-redacted>", message)
        self.assertIn("\u62d2\u7edd\u4e86\u8bf7\u6c42\u53c2\u6570", message)


if __name__ == "__main__":
    unittest.main()
