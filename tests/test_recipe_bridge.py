import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG_NAME = "nai_recipe_test_pkg"
if PKG_NAME not in sys.modules:
    SPEC = importlib.util.spec_from_file_location(
        PKG_NAME, ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
    )
    PKG = importlib.util.module_from_spec(SPEC)
    sys.modules[PKG_NAME] = PKG
    SPEC.loader.exec_module(PKG)

preview_ps_bridge = sys.modules[f"{PKG_NAME}.preview_ps_bridge"]
recipe_bridge = sys.modules[f"{PKG_NAME}.recipe_bridge"]

SCHEMA = recipe_bridge.RECIPE_SCHEMA


class TestRecipeNormalization(unittest.TestCase):
    def test_rejects_non_recipe_workflow_json(self):
        with self.assertRaises(recipe_bridge.RecipeError):
            recipe_bridge.normalize_recipe({"nodes": [], "links": []})
        with self.assertRaises(recipe_bridge.RecipeError):
            recipe_bridge.normalize_recipe({"schema": "other", "positive": "1girl"})
        with self.assertRaises(recipe_bridge.RecipeError):
            recipe_bridge.normalize_recipe({"schema": SCHEMA, "title": "empty"})

    def test_normalizes_english_aliases_and_resolution_presets(self):
        # 匹配预设尺寸 832x1216 -> 普通竖图 832×1216
        preset_norm = recipe_bridge.normalize_recipe({
            "schema": SCHEMA,
            "title": "测试预设尺寸",
            "positive": "1girl, solo",
            "core_settings": {
                "width": 832,
                "height": 1216,
                "steps": 28,
                "scale": 5.3,
                "sampler": "k_euler_ancestral",
                "scheduler": "karras",
            },
            "advanced_settings": {
                "variety_plus": True,
                "smea_mode": "off",
                "model_mode": "normal",
                "quality_preset": "standard",
            },
            "style_preset": "Default / 黑白线稿",
            "seed": 123456,
        })
        self.assertEqual(preset_norm["core_settings"]["resolution"], "普通竖图 832×1216")
        self.assertEqual(preset_norm["core_settings"]["sampler"], "欧拉祖先采样")
        self.assertEqual(preset_norm["core_settings"]["noise_schedule"], "卡拉斯")
        self.assertEqual(preset_norm["core_settings"]["guidance"], 5.3)
        self.assertEqual(preset_norm["advanced_settings"]["cfg_delay"], 2.0)
        self.assertEqual(preset_norm["advanced_settings"]["smea_mode"], "关闭")
        self.assertEqual(preset_norm["advanced_settings"]["model_mode"], "普通")
        self.assertEqual(preset_norm["advanced_settings"]["quality_preset"], "标准")
        self.assertEqual(preset_norm["style_preset"], {"name": "Default / 黑白线稿"})
        self.assertEqual(preset_norm["seed"], 123456)

        # 非预设尺寸 1344x768 -> 强制设为 "自定义"
        custom_norm = recipe_bridge.normalize_recipe({
            "schema": SCHEMA,
            "core_settings": {
                "resolution": "普通竖图 832×1216",
                "width": 1344,
                "height": 768,
                "sampler": "dpm++ 2m",
            },
        })
        self.assertEqual(custom_norm["core_settings"]["resolution"], "自定义")
        self.assertEqual(custom_norm["core_settings"]["width"], 1344)
        self.assertEqual(custom_norm["core_settings"]["height"], 768)
        self.assertEqual(custom_norm["core_settings"]["sampler"], "DPM++ 2M")

    def test_normalizes_characters_coordinates_and_empty_list(self):
        # 显式空数组保留，供单人图清空旧角色分区
        empty_chars = recipe_bridge.normalize_recipe({
            "schema": SCHEMA,
            "positive": "1girl",
            "characters": [],
        })
        self.assertEqual(empty_chars["characters"], [])
        self.assertIn("characters", empty_chars["present_sections"])

        # x/y 与 row/col 换算及 ai_choice 自动推导
        chars_norm = recipe_bridge.normalize_recipe({
            "schema": SCHEMA,
            "characters": [
                {"prompt": "girl A", "negative_prompt": "bad", "x": 0.25, "y": 0.6},
                {"positive": "girl B", "col": 4, "row": 1},
                {"positive": "girl C"},
            ],
        })
        c0, c1, c2 = chars_norm["characters"]
        self.assertEqual(c0["positive"], "girl A")
        self.assertEqual(c0["negative"], "bad")
        self.assertFalse(c0["ai_choice"])
        self.assertEqual((c0["x"], c0["y"]), (0.25, 0.6))
        self.assertEqual((c0["col"], c0["row"]), (1, 3))

        self.assertFalse(c1["ai_choice"])
        self.assertAlmostEqual(c1["x"], 0.9, places=3)
        self.assertAlmostEqual(c1["y"], 0.3, places=3)

        self.assertTrue(c2["ai_choice"])


class TestRecipeStoreAndHistory(unittest.TestCase):
    def test_history_cap_20_and_dedupe_and_external_write_sync(self):
        with tempfile.TemporaryDirectory() as tmp:
            latest_path = Path(tmp) / "nai_recipe_latest.naicard.json"
            store = recipe_bridge.RecipeStore(path_provider=lambda: str(latest_path), max_history=20)

            # 未创建前读取
            initial = store.read_latest()
            self.assertFalse(initial["exists"])
            self.assertIsNone(initial["recipe"])

            # 连续写入 25 条不同配方 -> 历史只保留最新 20 条
            for i in range(25):
                store.save_recipe({
                    "schema": SCHEMA,
                    "title": f"配方 #{i}",
                    "positive": f"1girl, variant_{i}",
                })

            history = store.list_history()
            self.assertEqual(len(history), 20)
            self.assertEqual(history[0]["title"], "配方 #24")
            self.assertEqual(history[-1]["title"], "配方 #5")

            # 重复写入相同内容（仅 updated_at 不同）不会新增重复快照
            first_id = history[0]["id"]
            store.save_recipe({
                "schema": SCHEMA,
                "title": "配方 #24",
                "positive": "1girl, variant_24",
                "updated_at": "2099-01-01T00:00:00+08:00",
            })
            self.assertEqual(store.list_history()[0]["id"], first_id)

            # 外部直接覆写主文件 -> read_latest() 应自动补档一条新历史快照
            latest_path.write_text(
                json.dumps({
                    "schema": SCHEMA,
                    "title": "外部反重力直接写入",
                    "positive": "1girl, direct_file_write",
                    "characters": [],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            loaded = store.read_latest()
            self.assertTrue(loaded["exists"])
            self.assertEqual(loaded["recipe"]["title"], "外部反重力直接写入")

            updated_history = store.list_history()
            self.assertEqual(len(updated_history), 20)
            self.assertEqual(updated_history[0]["title"], "外部反重力直接写入")

            # 读取单条历史 & 路径穿越防护
            item = store.read_history_item(updated_history[1]["id"])
            self.assertEqual(item["recipe"]["title"], "配方 #24")
            with self.assertRaises(recipe_bridge.RecipeError):
                store.read_history_item("../nai_recipe_latest.naicard.json")
            with self.assertRaises(recipe_bridge.RecipeError):
                store.read_history_item("not_exist.naicard.json")


class TestPrefsRecipePath(unittest.TestCase):
    def test_prefs_store_recipe_file_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefs = preview_ps_bridge.PrefsStore(Path(tmp) / "prefs.json")
            initial = prefs.get()
            self.assertEqual(initial["recipe_file_path"], "")
            self.assertTrue(initial["resolved_recipe_file_path"].endswith(".naicard.json"))

            custom = str(Path(tmp) / "custom_recipe.naicard.json")
            updated = prefs.update({"recipe_file_path": custom})
            self.assertEqual(updated["recipe_file_path"], custom)
            self.assertEqual(updated["resolved_recipe_file_path"], custom)

            # 不允许填成已存在目录
            with self.assertRaises(preview_ps_bridge.BridgeError):
                prefs.update({"recipe_file_path": tmp})

            # 清空恢复默认
            reset = prefs.update({"recipe_file_path": ""})
            self.assertEqual(reset["recipe_file_path"], "")


if __name__ == "__main__":
    unittest.main()
