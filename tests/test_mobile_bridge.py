import gzip
import importlib.util
import io
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, PngImagePlugin

ROOT = Path(__file__).resolve().parents[1]
PKG_NAME = "nai_mobile_test_pkg"
if PKG_NAME not in sys.modules:
    SPEC = importlib.util.spec_from_file_location(
        PKG_NAME, ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
    )
    PKG = importlib.util.module_from_spec(SPEC)
    sys.modules[PKG_NAME] = PKG
    SPEC.loader.exec_module(PKG)

meta_inspector = sys.modules[f"{PKG_NAME}.metadata_inspector"]
mobile_bridge = sys.modules[f"{PKG_NAME}.mobile_bridge"]


def _encode_stealth_rgba(payload_obj: dict, mode: str = "alpha", size=(64, 64)) -> bytes:
    """按 NovelAI 列优先 LSB 规范生成带 stealth_pngcomp / stealth_rgbcomp 的 PNG 字节。"""
    w, h = size
    raw_json = json.dumps(payload_obj, ensure_ascii=False).encode("utf-8")
    gz = gzip.compress(raw_json)
    magic = b"stealth_pngcomp" if mode == "alpha" else b"stealth_rgbcomp"
    header = magic + struct.pack(">I", len(gz) * 8)
    full = header + gz
    bits = np.unpackbits(np.frombuffer(full, dtype=np.uint8))

    arr = np.full((h, w, 4), 255, dtype=np.uint8)
    arr[:, :, :3] = 128

    if mode == "alpha":
        flat = arr[:, :, 3].T.reshape(-1)
        flat &= 0xFE
        flat[: len(bits)] |= bits
        arr[:, :, 3] = flat.reshape((w, h)).T
    else:
        flat = arr[:, :, :3].transpose(1, 0, 2).reshape(-1)
        flat &= 0xFE
        flat[: len(bits)] |= bits
        arr[:, :, :3] = flat.reshape((w, h, 3)).transpose(1, 0, 2)

    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGBA").save(buf, format="PNG")
    return buf.getvalue()


class TestMetadataInspector(unittest.TestCase):
    def test_clean_png_returns_clean_verdict(self):
        buf = io.BytesIO()
        Image.new("RGB", (32, 32), (100, 140, 200)).save(buf, format="PNG")
        res = meta_inspector.inspect_image_bytes(buf.getvalue(), "clean.png")
        self.assertEqual(res["verdict"], "clean")
        self.assertTrue(res["is_clean"])
        self.assertFalse(res["has_ai_params"])
        self.assertIsNone(res["extracted"])

    def test_novelai_png_text_and_characters_extraction(self):
        info = PngImagePlugin.PngInfo()
        info.add_text("Software", "NovelAI")
        comment = {
            "prompt": "1girl, masterpiece",
            "uc": "lowres, bad hands",
            "steps": 28,
            "scale": 5.3,
            "seed": 424242,
            "sampler": "k_euler_ancestral",
            "noise_schedule": "karras",
            "width": 832,
            "height": 1216,
            "v4_prompt": {
                "caption": {
                    "base_caption": "1girl, masterpiece",
                    "char_captions": [
                        {"char_caption": "blonde hair", "centers": [{"x": 0.3, "y": 0.5}]},
                    ],
                }
            },
            "v4_negative_prompt": {
                "caption": {
                    "base_caption": "lowres",
                    "char_captions": [{"char_caption": "extra fingers"}],
                }
            },
        }
        info.add_text("Comment", json.dumps(comment, ensure_ascii=False))
        buf = io.BytesIO()
        Image.new("RGB", (32, 32), (10, 20, 30)).save(buf, format="PNG", pnginfo=info)

        res = meta_inspector.inspect_image_bytes(buf.getvalue(), "nai.png")
        self.assertEqual(res["verdict"], "novelai")
        self.assertFalse(res["is_clean"])
        self.assertTrue(res["has_ai_params"])
        self.assertEqual(res["extracted"]["seed"], 424242)
        self.assertEqual(len(res["extracted"]["characters"]), 1)
        self.assertEqual(res["extracted"]["characters"][0]["positive"], "blonde hair")

    def test_comfyui_png_text_detection(self):
        info = PngImagePlugin.PngInfo()
        info.add_text("prompt", json.dumps({"1": {"class_type": "KSampler", "inputs": {"steps": 25, "cfg": 7.0, "seed": 99}}}))
        info.add_text("workflow", json.dumps({"nodes": [{"id": 1}], "links": []}))
        buf = io.BytesIO()
        Image.new("RGB", (24, 24), (0, 0, 0)).save(buf, format="PNG", pnginfo=info)

        res = meta_inspector.inspect_image_bytes(buf.getvalue(), "comfy.png")
        self.assertEqual(res["verdict"], "comfyui")
        self.assertEqual(res["extracted"]["steps"], 25)

    def test_stealth_alpha_and_rgb_channels(self):
        payload = {
            "Software": "NovelAI",
            "Comment": json.dumps({
                "prompt": "stealth_girl, anime",
                "uc": "bad",
                "steps": 23,
                "seed": 777,
                "v4_prompt": {"caption": {"base_caption": "stealth_girl", "char_captions": []}},
            }),
        }
        alpha_png = _encode_stealth_rgba(payload, mode="alpha")
        res_a = meta_inspector.inspect_image_bytes(alpha_png, "alpha.png")
        self.assertEqual(res_a["verdict"], "novelai")
        self.assertEqual(res_a["extracted"]["seed"], 777)
        ch_a = next(c for c in res_a["channels"] if c["id"] == "stealth_alpha")
        self.assertTrue(ch_a["present"])
        self.assertEqual(ch_a["magic"], "stealth_pngcomp")

        rgb_png = _encode_stealth_rgba(payload, mode="rgb")
        res_r = meta_inspector.inspect_image_bytes(rgb_png, "rgb.png")
        self.assertEqual(res_r["verdict"], "novelai_unreadable")
        ch_r = next(c for c in res_r["channels"] if c["id"] == "stealth_rgb")
        self.assertTrue(ch_r["present"])
        self.assertEqual(ch_r["magic"], "stealth_rgbcomp")

    def test_ztxt_only_marks_novelai_unreadable(self):
        info = PngImagePlugin.PngInfo()
        info.add_text("Software", "NovelAI", zip=True)
        info.add_text("Comment", json.dumps({"prompt": "1girl", "steps": 20, "v4_prompt": {}}), zip=True)
        buf = io.BytesIO()
        Image.new("RGB", (24, 24), (20, 20, 20)).save(buf, format="PNG", pnginfo=info)

        res = meta_inspector.inspect_image_bytes(buf.getvalue(), "ztxt.png")
        self.assertEqual(res["verdict"], "novelai_unreadable")
        ch_z = next(c for c in res["channels"] if c["id"] == "png_ztxt")
        self.assertTrue(ch_z["present"])

    def test_jpeg_exif_user_comment_and_non_ai_meta(self):
        # 构造带 EXIF UserComment (ASCII + A1111) 的 JPEG
        exif = Image.Exif()
        exif[0x9286] = b"ASCII\x00\x00\x001girl\nNegative prompt: ugly\nSteps: 20, Sampler: Euler, CFG scale: 7, Seed: 123, Size: 512x512"
        buf = io.BytesIO()
        Image.new("RGB", (24, 24), (30, 40, 50)).save(buf, format="JPEG", exif=exif)
        res = meta_inspector.inspect_image_bytes(buf.getvalue(), "a1111.jpg")
        self.assertEqual(res["verdict"], "other_ai")
        self.assertEqual(res["extracted"]["seed"], "123")

        # 仅含普通 Software EXIF，不含生成参数 -> non_ai_meta
        exif2 = Image.Exif()
        exif2[0x0131] = "Adobe Photoshop"
        buf2 = io.BytesIO()
        Image.new("RGB", (24, 24), (30, 40, 50)).save(buf2, format="JPEG", exif=exif2)
        res2 = meta_inspector.inspect_image_bytes(buf2.getvalue(), "ps.jpg")
        self.assertEqual(res2["verdict"], "non_ai_meta")
        self.assertFalse(res2["has_ai_params"])
        self.assertFalse(res2["is_clean"])


class TestMobileBridgeAndCompiler(unittest.TestCase):
    def test_real_novelai_workflow_compile_branches_and_overrides(self):
        real_wf = mobile_bridge.workflows_directory() / "NovelAI.json"
        if not real_wf.is_file():
            self.skipTest("NovelAI.json not present in current environment")

        orig_bytes = real_wf.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["NAI_GENYTOOLS_MOBILE_DRAFTS_DIR"] = tmp
            try:
                state = mobile_bridge.load_workflow_state("NovelAI.json")
                compiled = mobile_bridge.compile_ui_workflow_to_api(state["workflow"], random_seed_fn=lambda: 556677)
                prompt = compiled["prompt"]
                self.assertIn("23", prompt)
                self.assertIn("500", prompt)
                self.assertNotIn("32", prompt)  # img2img 默认旁路
                self.assertNotIn("34", prompt)  # inpaint 默认旁路
                self.assertEqual(prompt["23"]["inputs"]["max_anlas"], 0.0)
                self.assertEqual(prompt["23"]["inputs"]["seed"], 556677)
                self.assertEqual(prompt["500"]["inputs"]["seed"], 556677)

                # 开启 #20 精准参考 & mobile_widgets 覆盖正面词
                wf_mod = json.loads(json.dumps(state["workflow"]))
                for n in wf_mod["nodes"]:
                    if n["id"] in (16, 20):
                        n["mode"] = 0
                    if n["id"] == 603:
                        n["mobile_widgets"] = {"text": "custom_mobile_prompt"}
                compiled2 = mobile_bridge.compile_ui_workflow_to_api(wf_mod, random_seed_fn=lambda: 8899)
                self.assertEqual(compiled2["prompt"]["603"]["inputs"]["text"], "custom_mobile_prompt")
                self.assertEqual(compiled2["prompt"]["23"]["inputs"]["nai_pipe"], ["20", 0])
                self.assertEqual(compiled2["prompt"]["20"]["inputs"]["image"], ["16", 0])

                # 草稿保存/重置不改原工作流
                mobile_bridge.save_workflow_draft("NovelAI.json", wf_mod)
                self.assertTrue(mobile_bridge.load_workflow_state("NovelAI.json")["has_draft"])
                reset_state = mobile_bridge.reset_workflow_draft("NovelAI.json")
                self.assertFalse(reset_state["has_draft"])
                self.assertEqual(real_wf.read_bytes(), orig_bytes)
            finally:
                os.environ.pop("NAI_GENYTOOLS_MOBILE_DRAFTS_DIR", None)

    def test_mask_compositing_upload_and_gallery_safety(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            input_dir = root / "input"
            gallery_dir = root / "gallery"
            gallery_dir.mkdir(parents=True, exist_ok=True)

            # 创建 16x16 原图和右半部分涂抹的蒙版
            base_buf = io.BytesIO()
            Image.new("RGBA", (16, 16), (200, 100, 50, 255)).save(base_buf, format="PNG")
            mask_arr = np.zeros((16, 16, 4), dtype=np.uint8)
            mask_arr[:, 8:, :] = [59, 130, 246, 180]  # 右半部分被涂抹
            mask_buf = io.BytesIO()
            Image.fromarray(mask_arr, mode="RGBA").save(mask_buf, format="PNG")

            up_res = mobile_bridge.save_uploaded_image_or_mask(
                "sketch.png", base_buf.getvalue(), mask_buf.getvalue(), input_dir=input_dir
            )
            saved_path = input_dir / up_res["name"]
            self.assertTrue(saved_path.is_file())
            with Image.open(saved_path) as out_img:
                out_arr = np.array(out_img.convert("RGBA"))
                self.assertTrue(np.all(out_arr[:, :8, 3] == 255))  # 未涂抹区不透明
                self.assertTrue(np.all(out_arr[:, 8:, 3] == 0))    # 涂抹区透明（LoadImage MASK=1）

            # 图库分页与路径穿越拦截
            Image.new("RGB", (32, 32), (1, 2, 3)).save(gallery_dir / "one.png")
            g_res = mobile_bridge.list_gallery_images(page=1, page_size=12, gallery_dir=gallery_dir)
            self.assertEqual(g_res["total"], 1)
            self.assertEqual(g_res["items"][0]["name"], "one.png")

            with self.assertRaises(mobile_bridge.MobileBridgeError):
                mobile_bridge.resolve_gallery_file("../secret.png", gallery_dir=gallery_dir)

    def test_pin_lock_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = mobile_bridge.MobileConfigStore(Path(tmp) / "mobile.json")
            self.assertFalse(store.is_auth_required())
            self.assertTrue(store.is_token_valid(""))

            res = store.set_pin("2580")
            self.assertTrue(res["pin_enabled"])
            self.assertTrue(store.is_token_valid(res["token"]))
            self.assertFalse(store.is_token_valid("wrong"))

            with self.assertRaises(mobile_bridge.MobileBridgeError):
                store.verify_pin("0000")
            ok = store.verify_pin("2580")
            self.assertTrue(store.is_token_valid(ok["token"]))

            store.set_pin("")
            self.assertFalse(store.is_auth_required())


if __name__ == "__main__":
    unittest.main()
