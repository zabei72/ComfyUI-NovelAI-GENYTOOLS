import asyncio
import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
PKG_NAME = "nai_style_preset_test_pkg"
if PKG_NAME not in sys.modules:
    SPEC = importlib.util.spec_from_file_location(
        PKG_NAME, ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
    )
    PKG = importlib.util.module_from_spec(SPEC)
    sys.modules[PKG_NAME] = PKG
    SPEC.loader.exec_module(PKG)

style_preset = sys.modules[f"{PKG_NAME}.style_preset"]


class StylePresetRoutesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

        self.settings_path = self.root / "novelai-image-desktop.json"
        self.preview_root = self.root / "style-prompt-previews"
        self.preview_root.mkdir(parents=True, exist_ok=True)

        self.preset_id = "preset-abc-123"
        preset_dir = self.preview_root / self.preset_id
        preset_dir.mkdir(parents=True, exist_ok=True)

        self.special_name = "图 #1 & 预览.png"
        Image.new("RGB", (16, 16), (50, 100, 150)).save(preset_dir / self.special_name)
        (preset_dir / "manifest.json").write_text(
            json.dumps({"version": 1, "images": [{"filePath": str(preset_dir / self.special_name)}]}),
            encoding="utf-8",
        )
        self.settings_path.write_text(
            json.dumps(
                {
                    "settings": {
                        "stylePromptPresets": [
                            {
                                "id": self.preset_id,
                                "name": "测试画风",
                                "group": "Default",
                                "prompt": "artist:foo, masterpiece",
                            }
                        ]
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        self.orig_settings = style_preset.STUDIO_SETTINGS
        self.orig_preview_root = style_preset.PREVIEW_ROOT
        self.orig_cache = dict(style_preset._cache)

        style_preset.STUDIO_SETTINGS = str(self.settings_path)
        style_preset.PREVIEW_ROOT = str(self.preview_root)
        style_preset._cache.update({"mtime": None, "options": None, "entries": {}})

        def _restore():
            style_preset.STUDIO_SETTINGS = self.orig_settings
            style_preset.PREVIEW_ROOT = self.orig_preview_root
            style_preset._cache.update(self.orig_cache)

        self.addCleanup(_restore)

    def test_routes_registration_quoting_and_no_store_headers(self):
        from aiohttp import web

        route_table = web.RouteTableDef()
        fake_server_mod = types.SimpleNamespace(
            PromptServer=types.SimpleNamespace(
                instance=types.SimpleNamespace(routes=route_table)
            )
        )

        with mock.patch.dict(sys.modules, {"server": fake_server_mod}):
            style_preset.register_routes()

        handlers = {(r.method, r.path): r.handler for r in route_table}
        self.assertIn(("GET", "/nai_style/images"), handlers)
        self.assertIn(("GET", "/nai_style/file"), handlers)

        # Known preset with special filename characters
        req_ok = types.SimpleNamespace(query={"preset": "Default / 测试画风"})
        resp_ok = asyncio.run(handlers[("GET", "/nai_style/images")](req_ok))
        self.assertEqual(resp_ok.headers.get("Cache-Control"), "no-store")
        payload = json.loads(resp_ok.text)
        self.assertEqual(len(payload["images"]), 1)
        img_url = payload["images"][0]["url"]
        self.assertIn("preset=preset-abc-123&name=", img_url)
        self.assertNotIn("#", img_url)
        self.assertNotIn(" ", img_url)
        self.assertIn("%23", img_url)
        self.assertIn("%26", img_url)

        # Unknown preset
        req_missing = types.SimpleNamespace(query={"preset": "Default / NotExist"})
        resp_missing = asyncio.run(handlers[("GET", "/nai_style/images")](req_missing))
        self.assertEqual(resp_missing.headers.get("Cache-Control"), "no-store")
        self.assertEqual(json.loads(resp_missing.text)["images"], [])

        # Valid file response carries Cache-Control: no-store
        req_file = types.SimpleNamespace(
            query={"preset": self.preset_id, "name": self.special_name}
        )
        resp_file = asyncio.run(handlers[("GET", "/nai_style/file")](req_file))
        self.assertIsInstance(resp_file, web.FileResponse)
        self.assertEqual(resp_file.headers.get("Cache-Control"), "no-store")

        # Invalid path raises HTTPNotFound
        req_bad = types.SimpleNamespace(query={"preset": "../bad", "name": "a.png"})
        with self.assertRaises(web.HTTPNotFound):
            asyncio.run(handlers[("GET", "/nai_style/file")](req_bad))

    def _write_settings(self, presets, sort_mode="custom", groups=None):
        payload = {
            "settings": {
                "stylePromptPresetSort": sort_mode,
                "stylePromptPresetGroups": groups if groups is not None else ["Default", "自定义组"],
                "stylePromptPresets": presets,
            }
        }
        self.settings_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        style_preset._cache.update({"mtime": None, "options": None, "entries": {}})

    def test_custom_sort_follows_groups_and_sort_order(self):
        self._write_settings(
            sort_mode="custom",
            groups=["Default", "二组"],
            presets=[
                {"id": "1", "name": "D-后", "group": "Default", "prompt": "p1", "sortOrder": 4},
                {"id": "2", "name": "G2-先", "group": "二组", "prompt": "p2", "sortOrder": 10},
                {"id": "3", "name": "D-无序兜底", "group": "Default", "prompt": "p3"},
                {"id": "4", "name": "D-先", "group": "Default", "prompt": "p4", "sortOrder": 1},
                {"id": "5", "name": "未知组", "group": "其他", "prompt": "p5", "sortOrder": 0},
            ],
        )
        options = style_preset._read_presets()
        self.assertEqual(
            options,
            [
                "Default / D-先",
                "Default / D-后",
                "Default / D-无序兜底",
                "二组 / G2-先",
                "其他 / 未知组",
            ],
        )
        list_text, = style_preset.NAIStylePresetList().dump("只看名称")
        self.assertEqual(list_text.splitlines(), options)

    def test_other_sort_modes_handle_none_values(self):
        sample = [
            {"id": "a", "name": "Beta", "group": "Default", "prompt": "pa", "usageCount": None, "rating": None, "createdAt": "2026-10-01T00:00:00Z"},
            {"id": "b", "name": "Alpha", "group": "Default", "prompt": "pb", "usageCount": 12, "rating": 3, "createdAt": "2026-12-01T00:00:00Z"},
            {"id": "c", "name": "Gamma", "group": "Default", "prompt": "pc", "usageCount": 5, "rating": 5, "createdAt": "2026-11-01T00:00:00Z"},
        ]

        self._write_settings(sample, sort_mode="usage", groups=["Default"])
        self.assertEqual(style_preset._read_presets(), ["Default / Alpha", "Default / Gamma", "Default / Beta"])

        self._write_settings(sample, sort_mode="rating", groups=["Default"])
        self.assertEqual(style_preset._read_presets(), ["Default / Gamma", "Default / Alpha", "Default / Beta"])

        self._write_settings(sample, sort_mode="name", groups=["Default"])
        self.assertEqual(style_preset._read_presets(), ["Default / Alpha", "Default / Beta", "Default / Gamma"])

        self._write_settings(sample, sort_mode="newest", groups=["Default"])
        self.assertEqual(style_preset._read_presets(), ["Default / Alpha", "Default / Gamma", "Default / Beta"])


if __name__ == "__main__":
    unittest.main()
