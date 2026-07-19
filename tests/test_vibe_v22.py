import base64
import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("nai_v22_test_pkg", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)])
PKG = importlib.util.module_from_spec(SPEC)
sys.modules.setdefault("nai_v22_test_pkg", PKG)
SPEC.loader.exec_module(PKG)
from nai_v22_test_pkg import modular_models, modular_reference, vibe_authorization, vibe_export, vibe_files


class FakeVibeClient:
    def __init__(self): self.calls = 0
    def encode_vibe(self, _image, _information, _model, _mask=None):
        self.calls += 1
        return base64.b64encode(b"encoded-vibe-payload").decode("ascii")


class VibeV22Tests(unittest.TestCase):
    def test_new_node_registered_and_defaults_are_point_seven(self):
        self.assertIn("NAIImageToVibeFileV2", PKG.NODE_CLASS_MAPPINGS)
        for node in (modular_reference.NAIVibeFileLoader, modular_reference.NAIImageVibeEncoder,
                     modular_reference.NAIImageToVibeFile):
            self.assertEqual(node.INPUT_TYPES()["required"]["information_extracted"][1]["default"], 0.7)

    def test_official_parameter_hash_matches_production_client(self):
        self.assertEqual(vibe_export.official_params_key(0.7),
                         "d372c4a472b7a68c80b56a646c3a98ac2eaf3c7bf9c97a6f38fc7a78f1020ced")

    def test_official_vibe_round_trip_preview_and_merge(self):
        image = np.zeros((12, 18, 3), dtype=np.float32); image[..., 0] = 1.0
        encoding_a = base64.b64encode(b"encoding-a").decode("ascii")
        encoding_b = base64.b64encode(b"encoding-b").decode("ascii")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(vibe_export, "vibe_directory", return_value=root):
                filename, _ = vibe_export.save_encoded_vibe("test-vibe", "nai-diffusion-4-5-full", encoding_a, image, 0.7, 0.6)
                second, _ = vibe_export.save_encoded_vibe("test-vibe", "nai-diffusion-4-5-full", encoding_b, image, 0.5, 0.4)
            self.assertEqual(filename, second)
            path = root / filename
            document = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(document["id"], hashlib.sha256(document["image"].encode("utf-8")).hexdigest())
            self.assertEqual(document["type"], "image")
            self.assertIsInstance(document["createdAt"], int)
            self.assertTrue(document["thumbnail"].startswith("data:image/jpeg;base64,"))
            self.assertEqual(len(document["encodings"]["v4-5full"]), 2)
            parsed = vibe_files.parse_vibe_file(path)
            self.assertEqual({round(item["information_extracted"], 2) for item in parsed}, {0.5, 0.7})
            self.assertEqual(len(vibe_export.extract_vibe_previews(path)), 1)

    def test_paid_action_stops_before_api_without_authorization(self):
        node, client = modular_reference.NAIImageToVibeFile(), FakeVibeClient()
        image = torch.zeros((1, 16, 16, 3), dtype=torch.float32)
        pipe = modular_models.new_pipe("V4.5 完整版")
        with patch.object(modular_reference, "get_vibe", return_value=None), patch.object(modular_reference, "_client", return_value=client):
            with self.assertRaisesRegex(ValueError, "编码并加载"):
                node.convert(pipe, image, "auto", 0.7, 0.6, True, False, False)
        self.assertEqual(client.calls, 0)

    def test_paid_action_calls_once_and_returns_download_preview(self):
        node, client = modular_reference.NAIImageToVibeFile(), FakeVibeClient()
        image = torch.zeros((1, 16, 16, 3), dtype=torch.float32)
        pipe = modular_models.new_pipe("V4.5 完整版")
        fake_image = {"filename": "preview.png", "subfolder": "", "type": "temp"}
        with patch.object(modular_reference, "get_vibe", return_value=None), patch.object(modular_reference, "put_vibe"), \
             patch.object(modular_reference, "_client", return_value=client), \
             patch.object(modular_reference, "save_encoded_vibe", return_value=("test.naiv4vibe", 123)), \
             patch.object(modular_reference, "save_comfy_preview", return_value=[fake_image]), \
             patch.object(modular_reference, "_download_descriptor", return_value={"filename": "test.naiv4vibe", "url": "/download", "size": 123}):
            output = node.convert(pipe, image, "test", 0.7, 0.6, True, True, False)
        self.assertEqual(client.calls, 1)
        self.assertEqual(output["ui"]["images"], [fake_image])
        self.assertEqual(output["ui"]["vibe_files"][0]["filename"], "test.naiv4vibe")
        self.assertIn("2 Anlas", output["result"][2])

    def test_cache_hit_never_calls_paid_api(self):
        node, client = modular_reference.NAIImageToVibeFile(), FakeVibeClient()
        image = torch.zeros((1, 16, 16, 3), dtype=torch.float32)
        cached = base64.b64encode(b"cached").decode("ascii")
        with patch.object(modular_reference, "get_vibe", return_value=cached), patch.object(modular_reference, "_client", return_value=client), \
             patch.object(modular_reference, "save_encoded_vibe", return_value=("cached.naiv4vibe", 99)), \
             patch.object(modular_reference, "_vibe_ui", return_value={"images": [], "vibe_files": []}):
            output = node.convert(modular_models.new_pipe("V4.5 完整版"), image, "cached", 0.7, 0.6, True, False, False)
        self.assertEqual(client.calls, 0)
        self.assertIn("0 Anlas", output["result"][2])

    def test_multiple_vibes_and_precise_references_chain_in_order(self):
        loader = modular_reference.NAIVibeFileLoader()
        pipe = modular_models.new_pipe("V4.5 完整版")
        first = {"name": "first", "encoding": "YQ==", "information_extracted": 0.7, "strength": 0.6, "enabled": True}
        second = {"name": "second", "encoding": "Yg==", "information_extracted": 0.7, "strength": 0.5, "enabled": True}
        with patch.object(modular_reference, "select_vibes", side_effect=[[first], [second]]), \
             patch.object(modular_reference, "extract_vibe_previews", return_value=[]), \
             patch.object(modular_reference, "_vibe_ui", return_value={"images": []}):
            pipe = loader.load(pipe, "first.naiv4vibe", "all", 0.7, 0.6, True)["result"][0]
            pipe = loader.load(pipe, "second.naiv4vibe", "all", 0.7, 0.5, True)["result"][0]
        self.assertEqual([item["name"] for item in pipe["vibes"]], ["first", "second"])
        precise = modular_reference.NAIPreciseReferenceApply()
        pipe = modular_models.new_pipe("V4.5 完整版")
        pipe, _ = precise.apply(pipe, torch.zeros((1, 8, 8, 3)), "角色", 0.8, 0.9, True)
        pipe, _ = precise.apply(pipe, torch.ones((1, 8, 8, 3)), "风格", 0.7, 0.6, True)
        self.assertEqual([item["description"] for item in pipe["precise_references"]], ["character", "style"])

    def test_frontend_paid_and_download_controls(self):
        script = (ROOT / "web" / "js" / "settings.js").read_text(encoding="utf-8")
        for text in ("编码并加载 Vibe（预计 2 Anlas）", "强制重新编码（再次消耗 Anlas）", "下载本次 Vibe 文件", "app.queuePrompt(0, 1, [String(node.id)])"):
            self.assertIn(text, script)
        routes = (ROOT / "routes_v2.py").read_text(encoding="utf-8")
        self.assertIn('/novelai_v2/vibes/download', routes)
        self.assertIn('/novelai_v2/vibes/preview', routes)


if __name__ == "__main__": unittest.main()
