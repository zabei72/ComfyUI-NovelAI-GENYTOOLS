import asyncio
import importlib.util
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image, PngImagePlugin

ROOT = Path(__file__).resolve().parents[1]
PKG_NAME = "nai_preview_ps_test_pkg"
if PKG_NAME not in sys.modules:
    SPEC = importlib.util.spec_from_file_location(
        PKG_NAME, ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
    )
    PKG = importlib.util.module_from_spec(SPEC)
    sys.modules[PKG_NAME] = PKG
    SPEC.loader.exec_module(PKG)

preview_ps_bridge = sys.modules[f"{PKG_NAME}.preview_ps_bridge"]
routes_v2 = sys.modules[f"{PKG_NAME}.routes_v2"]
_has_rgb_stealth_magic = sys.modules[f"{PKG_NAME}.save_to_folder"]._has_rgb_stealth_magic


class _FakeTensor:
    def __init__(self, arr: np.ndarray):
        self._arr = arr
        self.shape = arr.shape

    def cpu(self):
        return self

    def numpy(self):
        return self._arr


class _FakeFolderPaths:
    def __init__(self, base: Path):
        self.temp_dir = base / "temp"
        self.output_dir = base / "output"
        self.input_dir = base / "input"
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.input_dir.mkdir(parents=True, exist_ok=True)

    def get_temp_directory(self) -> str:
        return str(self.temp_dir)

    def get_output_directory(self) -> str:
        return str(self.output_dir)

    def get_input_directory(self) -> str:
        return str(self.input_dir)

    def get_save_image_path(self, filename_prefix: str, output_dir: str, image_width=0, image_height=0):
        return output_dir, os.path.basename(filename_prefix), 1, "", filename_prefix


def _make_fake_nodes_module(fp: _FakeFolderPaths):
    class FakeSaveImage:
        def __init__(self):
            self.output_dir = fp.get_output_directory()
            self.type = "output"
            self.prefix_append = ""
            self.compress_level = 4

        def save_images(self, images, filename_prefix="ComfyUI", prompt=None, extra_pnginfo=None):
            full_output_folder, filename, counter, subfolder, _ = fp.get_save_image_path(
                filename_prefix + self.prefix_append, self.output_dir
            )
            results = []
            for batch_number, image in enumerate(images):
                arr = np.clip(255.0 * image.cpu().numpy(), 0, 255).astype(np.uint8)
                mode = "RGBA" if arr.shape[2] == 4 else "RGB"
                img = Image.fromarray(arr, mode=mode)
                metadata = PngImagePlugin.PngInfo()
                if prompt is not None:
                    metadata.add_text("prompt", json.dumps(prompt))
                if extra_pnginfo is not None:
                    for k, v in extra_pnginfo.items():
                        metadata.add_text(k, json.dumps(v))
                file = f"{filename.replace('%batch_num%', str(batch_number))}_{counter:05}_.png"
                img.save(os.path.join(full_output_folder, file), pnginfo=metadata, compress_level=self.compress_level)
                results.append({"filename": file, "subfolder": subfolder, "type": self.type})
                counter += 1
            return {"ui": {"images": results}, "result": (images,)}

    class FakePreviewImage(FakeSaveImage):
        def __init__(self):
            self.output_dir = fp.get_temp_directory()
            self.type = "temp"
            self.prefix_append = "_temp_abcde"
            self.compress_level = 1

    return types.SimpleNamespace(SaveImage=FakeSaveImage, PreviewImage=FakePreviewImage)


def _embed_rgb_stealth_magic(rgb: np.ndarray) -> np.ndarray:
    out = rgb.copy()
    magic = b"stealth_rgbinfo"
    bits = []
    for byte in magic:
        for b in range(7, -1, -1):
            bits.append((byte >> b) & 1)
    h, _w = out.shape[:2]
    for p in range(40):
        x = p // h
        y = p % h
        for c in range(3):
            out[y, x, c] = (out[y, x, c] & 0xFE) | bits[p * 3 + c]
    return out


class PreviewAndPsBridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.fp = _FakeFolderPaths(self.root)
        self.fake_nodes = _make_fake_nodes_module(self.fp)

        self.orig_store = preview_ps_bridge.PREFS_STORE
        self.test_store = preview_ps_bridge.PrefsStore(self.root / "prefs.json")
        preview_ps_bridge.PREFS_STORE = self.test_store
        self.addCleanup(setattr, preview_ps_bridge, "PREFS_STORE", self.orig_store)

    def test_prefs_store_defaults_and_persistence(self):
        initial = self.test_store.get()
        self.assertTrue(initial["preview_strip_metadata"])
        self.assertEqual(initial["photoshop_exe"], "")

        dummy_exe = self.root / "Photoshop.exe"
        dummy_exe.write_text("dummy", encoding="utf-8")

        updated = self.test_store.update({
            "preview_strip_metadata": False,
            "photoshop_exe": str(dummy_exe),
        })
        self.assertFalse(updated["preview_strip_metadata"])
        self.assertEqual(updated["photoshop_exe"], str(dummy_exe))
        self.assertEqual(updated["detected_photoshop_exe"], str(dummy_exe))

        reloaded = preview_ps_bridge.PrefsStore(self.root / "prefs.json").get()
        self.assertFalse(reloaded["preview_strip_metadata"])
        self.assertEqual(reloaded["photoshop_exe"], str(dummy_exe))

        with self.assertRaises(preview_ps_bridge.BridgeError):
            self.test_store.update({"photoshop_exe": str(self.root / "missing.exe")})

    def test_preview_patch_toggle_and_save_image_isolation(self):
        self.assertTrue(
            preview_ps_bridge.install_preview_patch(
                comfy_nodes_module=self.fake_nodes,
                folder_paths_module=self.fp,
            )
        )
        # Idempotent second install
        self.assertTrue(
            preview_ps_bridge.install_preview_patch(
                comfy_nodes_module=self.fake_nodes,
                folder_paths_module=self.fp,
            )
        )

        # Build RGBA image with 254/255 stealth alpha + RGB stealth magic
        rgb = np.full((16, 16, 3), 120, dtype=np.uint8)
        rgb = _embed_rgb_stealth_magic(rgb)
        alpha = np.full((16, 16, 1), 254, dtype=np.uint8)
        alpha[0, 0, 0] = 255
        rgba_stealth = np.concatenate([rgb, alpha], axis=2).astype(np.float32) / 255.0

        # Build true transparent RGBA image (alpha < 254 present)
        rgba_trans = np.zeros((16, 16, 4), dtype=np.uint8)
        rgba_trans[:, :, :3] = 200
        rgba_trans[:, :, 3] = 254
        rgba_trans[2, 2, 3] = 65  # odd LSB should be cleared to 64
        rgba_trans[3, 3, 3] = 0
        rgba_trans_f = rgba_trans.astype(np.float32) / 255.0

        preview_node = self.fake_nodes.PreviewImage()
        save_node = self.fake_nodes.SaveImage()
        prompt_meta = {"1": {"class_type": "NAITextToImageSamplerV2"}}
        extra_meta = {"workflow": {"nodes": [{"id": 1}]}}

        # 1. Default ON: PreviewImage strips PNG metadata + alpha/RGB stealth
        res_preview = preview_node.save_images(
            [_FakeTensor(rgba_stealth), _FakeTensor(rgba_trans_f)],
            filename_prefix="ComfyUI",
            prompt=prompt_meta,
            extra_pnginfo=extra_meta,
        )
        items = res_preview["ui"]["images"]
        self.assertEqual(len(items), 2)

        clean_path_1 = self.fp.temp_dir / items[0]["filename"]
        with Image.open(clean_path_1) as im1:
            self.assertNotIn("prompt", im1.info)
            self.assertNotIn("workflow", im1.info)
            self.assertEqual(im1.mode, "RGB")  # 254/255 pseudo-alpha dropped cleanly
            self.assertFalse(_has_rgb_stealth_magic(np.asarray(im1)))

        clean_path_2 = self.fp.temp_dir / items[1]["filename"]
        with Image.open(clean_path_2) as im2:
            self.assertNotIn("prompt", im2.info)
            self.assertNotIn("workflow", im2.info)
            self.assertEqual(im2.mode, "RGBA")  # true transparency preserved
            arr2 = np.asarray(im2)
            self.assertEqual(arr2[2, 2, 3], 64)
            self.assertEqual(arr2[3, 3, 3], 0)
            self.assertEqual(arr2[0, 0, 3], 255)

        # SaveImage remains completely untouched while strip setting is ON
        res_save = save_node.save_images(
            [_FakeTensor(rgba_stealth)],
            filename_prefix="OrigSave",
            prompt=prompt_meta,
            extra_pnginfo=extra_meta,
        )
        orig_path = self.fp.output_dir / res_save["ui"]["images"][0]["filename"]
        with Image.open(orig_path) as im_save:
            self.assertIn("prompt", im_save.info)
            self.assertIn("workflow", im_save.info)

        # 2. Switch OFF: PreviewImage restores original metadata behavior
        self.test_store.update({"preview_strip_metadata": False})
        res_raw_preview = preview_node.save_images(
            [_FakeTensor(rgba_stealth)],
            filename_prefix="RawPreview",
            prompt=prompt_meta,
            extra_pnginfo=extra_meta,
        )
        raw_path = self.fp.temp_dir / res_raw_preview["ui"]["images"][0]["filename"]
        with Image.open(raw_path) as im_raw:
            self.assertIn("prompt", im_raw.info)
            self.assertIn("workflow", im_raw.info)

    def test_resolve_and_prepare_clean_bridge_png(self):
        sub_dir = self.fp.temp_dir / "nested"
        sub_dir.mkdir(parents=True, exist_ok=True)
        dirty_file = sub_dir / "dirty_preview.png"

        rgb = _embed_rgb_stealth_magic(np.full((16, 16, 3), 90, dtype=np.uint8))
        alpha = np.full((16, 16, 1), 255, dtype=np.uint8)
        alpha[1, 1, 0] = 254
        arr = np.concatenate([rgb, alpha], axis=2)

        info = PngImagePlugin.PngInfo()
        info.add_text("prompt", '{"1":{}}')
        info.add_text("workflow", '{"nodes":[]}')
        Image.fromarray(arr, mode="RGBA").save(dirty_file, pnginfo=info)

        resolved = preview_ps_bridge.resolve_comfy_image_path(
            "dirty_preview.png",
            subfolder="nested",
            image_type="temp",
            folder_paths_module=self.fp,
        )
        self.assertEqual(resolved, dirty_file.resolve())

        clean_png = preview_ps_bridge.prepare_clean_bridge_png(
            resolved,
            folder_paths_module=self.fp,
        )
        self.assertTrue(clean_png.is_file())
        with Image.open(clean_png) as cleaned:
            self.assertNotIn("prompt", cleaned.info)
            self.assertNotIn("workflow", cleaned.info)
            self.assertEqual(cleaned.mode, "RGB")
            self.assertFalse(_has_rgb_stealth_magic(np.asarray(cleaned)))

        # Path traversal & invalid type rejection
        for bad_name in ["../secret.png", r"..\..\secret.png", r"C:\Windows\win.ini", ""]:
            with self.assertRaises(preview_ps_bridge.BridgeError):
                preview_ps_bridge.resolve_comfy_image_path(
                    bad_name, image_type="temp", folder_paths_module=self.fp
                )
        with self.assertRaises(preview_ps_bridge.BridgeError):
            preview_ps_bridge.resolve_comfy_image_path(
                "dirty_preview.png", subfolder="../outside", image_type="temp", folder_paths_module=self.fp
            )
        with self.assertRaises(preview_ps_bridge.BridgeError):
            preview_ps_bridge.resolve_comfy_image_path(
                "dirty_preview.png", image_type="evil", folder_paths_module=self.fp
            )

    def test_build_photoshop_jsx_modes_and_unicode_paths(self):
        png_path = Path(r"F:\AI 临时目录\nai_ps_bridge\中文 图像.png")

        jsx_new = preview_ps_bridge.build_photoshop_jsx(png_path, mode="new_document")
        self.assertIn("#target photoshop", jsx_new)
        self.assertIn("F:/AI 临时目录/nai_ps_bridge/中文 图像.png", jsx_new)
        self.assertIn("app.open(f)", jsx_new)

        jsx_layer = preview_ps_bridge.build_photoshop_jsx(
            png_path, mode="place_layer", layer_name='层 "A"'
        )
        self.assertIn("app.documents.length === 0", jsx_layer)
        self.assertIn("ElementPlacement.PLACEATBEGINNING", jsx_layer)
        self.assertIn('dupLayer.name = "层 \\"A\\"";', jsx_layer)
        self.assertIn("srcDoc.close(SaveOptions.DONOTSAVECHANGES)", jsx_layer)

        with self.assertRaises(preview_ps_bridge.BridgeError):
            preview_ps_bridge.build_photoshop_jsx(png_path, mode="invalid")

    def test_send_image_to_photoshop_com_and_fallback(self):
        img_path = self.fp.temp_dir / "sample.png"
        Image.new("RGB", (8, 8), (12, 34, 56)).save(img_path)

        with mock.patch.object(
            preview_ps_bridge, "_execute_jsx_via_com", return_value="ok:placed_layer"
        ) as m_com, mock.patch.object(sys, "platform", "win32"):
            res = preview_ps_bridge.send_image_to_photoshop(
                "sample.png",
                image_type="temp",
                mode="place_layer",
                layer_name="测试图层",
                folder_paths_module=self.fp,
            )
        self.assertTrue(res["ok"])
        self.assertEqual(res["action"], "ok:placed_layer")
        self.assertTrue(Path(res["clean_path"]).is_file())
        m_com.assert_called_once()

        # Fallback to subprocess when COM fails
        dummy_exe = self.root / "Photoshop.exe"
        dummy_exe.write_text("exe", encoding="utf-8")
        self.test_store.update({"photoshop_exe": str(dummy_exe)})
        with mock.patch.object(
            preview_ps_bridge, "_is_photoshop_process_running", return_value=True
        ), mock.patch.object(
            preview_ps_bridge, "_execute_jsx_via_com", side_effect=RuntimeError("RPC failed")
        ), mock.patch.object(
            preview_ps_bridge, "_execute_jsx_via_subprocess", return_value="ok:launched_jsx"
        ) as m_sub, mock.patch.object(sys, "platform", "win32"):
            res2 = preview_ps_bridge.send_image_to_photoshop(
                "sample.png",
                image_type="temp",
                mode="new_document",
                folder_paths_module=self.fp,
            )
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["action"], "ok:launched_jsx")
        m_sub.assert_called_once()

    def test_routes_v2_prefs_and_send_to_photoshop(self):
        from aiohttp import web

        route_table = web.RouteTableDef()
        fake_server_mod = types.SimpleNamespace(
            PromptServer=types.SimpleNamespace(
                instance=types.SimpleNamespace(routes=route_table)
            )
        )

        with mock.patch.dict(sys.modules, {"server": fake_server_mod}):
            routes_v2.register_routes()

        handlers = {(r.method, r.path): r.handler for r in route_table}
        self.assertIn(("GET", "/novelai_v2/prefs"), handlers)
        self.assertIn(("POST", "/novelai_v2/prefs"), handlers)
        self.assertIn(("POST", "/novelai_v2/send_to_photoshop"), handlers)

        # GET prefs
        req_get = types.SimpleNamespace()
        resp_get = asyncio.run(handlers[("GET", "/novelai_v2/prefs")](req_get))
        data_get = json.loads(resp_get.text)
        self.assertTrue(data_get["ok"])
        self.assertTrue(data_get["preview_strip_metadata"])

        # POST prefs
        req_post = types.SimpleNamespace(json=mock.AsyncMock(return_value={"preview_strip_metadata": False}))
        resp_post = asyncio.run(handlers[("POST", "/novelai_v2/prefs")](req_post))
        data_post = json.loads(resp_post.text)
        self.assertTrue(data_post["ok"])
        self.assertFalse(data_post["preview_strip_metadata"])

        # POST send_to_photoshop
        with mock.patch.object(
            routes_v2,
            "send_image_to_photoshop",
            return_value={"ok": True, "mode": "new_document", "action": "ok:opened_new", "message": "ok"},
        ) as m_send:
            req_ps = types.SimpleNamespace(
                json=mock.AsyncMock(
                    return_value={
                        "filename": "a.png",
                        "subfolder": "",
                        "type": "temp",
                        "mode": "new_document",
                        "layer_name": "L1",
                    }
                )
            )
            resp_ps = asyncio.run(handlers[("POST", "/novelai_v2/send_to_photoshop")](req_ps))
        self.assertEqual(resp_ps.status, 200)
        self.assertTrue(json.loads(resp_ps.text)["ok"])
        m_send.assert_called_once()


if __name__ == "__main__":
    unittest.main()
