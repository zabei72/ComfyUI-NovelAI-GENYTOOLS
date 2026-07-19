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
    "nai_v22_safety_pkg", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)],
)
PKG = importlib.util.module_from_spec(SPEC)
sys.modules.setdefault("nai_v22_safety_pkg", PKG)
SPEC.loader.exec_module(PKG)
from nai_v22_safety_pkg import modular_models, modular_reference, vibe_authorization, vibe_files


class FakeVibeClient:
    def __init__(self):
        self.calls = 0

    def encode_vibe(self, _image, _information, _model, _mask=None):
        self.calls += 1
        return base64.b64encode(f"encoding-{self.calls}".encode()).decode("ascii")


class VibeV22SafetyTests(unittest.TestCase):
    def test_loader_selects_current_model_and_keeps_same_name_items(self):
        enc_v4_a = base64.b64encode(b"v4-a").decode("ascii")
        enc_v4_b = base64.b64encode(b"v4-b").decode("ascii")
        enc_v45_a = base64.b64encode(b"v45-a").decode("ascii")
        enc_v45_b = base64.b64encode(b"v45-b").decode("ascii")

        def item(identifier, v4_encoding, v45_encoding):
            return {
                "id": identifier,
                "name": "同名 Vibe",
                "encodings": {
                    "v4full": {"variant": {
                        "encoding": v4_encoding, "params": {"information_extracted": 0.7},
                    }},
                    "v4-5full": {"variant": {
                        "encoding": v45_encoding, "params": {"information_extracted": 0.7},
                    }},
                },
            }

        document = {
            "identifier": "novelai-vibe-transfer-bundle",
            "version": 1,
            "vibes": [
                item("image-a", enc_v4_a, enc_v45_a),
                item("image-b", enc_v4_b, enc_v45_b),
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "models.naiv4vibebundle"
            path.write_text(json.dumps(document), encoding="utf-8")
            with patch.object(vibe_files, "vibe_directory", return_value=root):
                selected = vibe_files.select_vibes(
                    path.name, "全部", 0.7, 0.6, "nai-diffusion-4-5-full",
                )
                selected_v4 = vibe_files.select_vibes(
                    path.name, "全部", 0.7, 0.6, "nai-diffusion-4-full",
                )
                with self.assertRaisesRegex(ValueError, "没有当前模型对应的编码"):
                    vibe_files.select_vibes(
                        path.name, "全部", 0.7, 0.6, "nai-diffusion-3",
                    )
        self.assertEqual([item["encoding"] for item in selected], [enc_v45_a, enc_v45_b])
        self.assertEqual([item["encoding"] for item in selected_v4], [enc_v4_a, enc_v4_b])

    def test_paid_authorization_is_one_use_and_legacy_encoder_is_gated(self):
        image = torch.zeros((1, 16, 16, 3), dtype=torch.float32)
        pipe = modular_models.new_pipe("V4.5 完整版")
        node = modular_reference.NAIImageToVibeFile()
        client = FakeVibeClient()
        with patch.object(modular_reference, "get_vibe", return_value=None), \
             patch.object(modular_reference, "put_vibe"), \
             patch.object(modular_reference, "_client", return_value=client), \
             patch.object(modular_reference, "save_encoded_vibe", return_value=("test.naiv4vibe", 10)), \
             patch.object(modular_reference, "_vibe_ui", return_value={"images": [], "vibe_files": []}):
            vibe_authorization.authorize_vibe_encode("node-77")
            node.convert(pipe, image, "test", 0.7, 0.6, True, True, False, unique_id="node-77")
            self.assertEqual(client.calls, 1)
            with self.assertRaisesRegex(ValueError, "编码并加载"):
                node.convert(pipe, image, "test", 0.7, 0.6, True, True, True, unique_id="node-77")
        self.assertEqual(client.calls, 1)

        legacy = modular_reference.NAIImageVibeEncoder()
        with patch.object(modular_reference, "get_vibe", return_value=None), \
             patch.object(modular_reference, "_client", return_value=client):
            with self.assertRaisesRegex(ValueError, "付费编码按钮"):
                legacy.encode(pipe, image, 0.7, 0.6, True, paid_encode=False)
        self.assertEqual(client.calls, 1)

    def test_invalid_json_upload_is_not_saved(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(vibe_files, "vibe_directory", return_value=root):
                with self.assertRaisesRegex(ValueError, "没有找到可用"):
                    vibe_files.save_uploaded_vibe("broken.naiv4vibe", b"{}")
            self.assertFalse((root / "broken.naiv4vibe").exists())


if __name__ == "__main__":
    unittest.main()
