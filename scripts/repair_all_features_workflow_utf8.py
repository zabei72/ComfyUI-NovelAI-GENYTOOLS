from __future__ import annotations
import json
from pathlib import Path

GROUP_TITLES = [
    "\u2460 \u4f7f\u7528\u8bf4\u660e\u4e0e\u6a21\u578b",
    "\u2461 \u63d0\u793a\u8bcd\uff1a\u6587\u672c\u6846 \u2192 \u62fc\u63a5 \u2192 \u5904\u7406",
    "\u2462 \u6838\u5fc3\u53c2\u6570\u4e0e\u9ad8\u7ea7\u53c2\u6570",
    "\u2463 \u89d2\u8272\u5206\u533a\u3001Vibe\u3001\u7cbe\u51c6\u53c2\u8003",
    "\u2464 \u56db\u79cd\u6587\u751f\u56fe\u7ba1\u7ebf",
    "\u2465 \u56fe\u751f\u56fe\u4e0e\u5c40\u90e8\u91cd\u7ed8",
    "\u2466 Enhance \u4e0e Variations",
    "\u2467 \u5206\u5757\u653e\u5927",
    "\u2468 Director Tools",
    "\u2469 \u5b98\u65b9\u653e\u5927\u3001\u6807\u7b7e\u5efa\u8bae\u3001\u5143\u6570\u636e",
]

NOTES = [
    ("\u5148\u770b\u8fd9\u91cc", """# NovelAI \u5168\u529f\u80fd\u603b\u89c8

- \u5728\u8bbe\u7f6e \u2192 NovelAI \u4fdd\u5b58 Persistent API \u51ed\u8bc1\u3002
- \u7ea2\u8272\u9884\u89c8\u8282\u70b9\u5168\u90e8\u662f Never\uff0c\u4e0d\u4f1a\u5728\u52a0\u8f7d\u65f6\u8c03\u7528\u4ed8\u8d39 API\u3002
- \u6bcf\u6b21\u53ea\u628a\u4e00\u4e2a\u76ee\u6807\u9884\u89c8\u6539\u6210 Always\uff0c\u518d\u70b9\u51fb\u8fd0\u884c\u3002
- Vibe \u4e0e\u7cbe\u51c6\u53c2\u8003\u4e92\u65a5\u3002
- \u6700\u5927 Anlas \u4e3a 0 \u8868\u793a\u4e0d\u9650\uff0c\u9996\u6b21\u6d4b\u8bd5\u5efa\u8bae\u586b\u5199\u6b63\u6570\u3002
- \u5de5\u4f5c\u6d41\u4e0d\u4f1a\u4fdd\u5b58 API \u51ed\u8bc1\u3002"""),
    ("\u6a21\u578b\u80fd\u529b", """V4.5\uff1a\u89d2\u8272\u5206\u533a\u3001\u7cbe\u51c6\u53c2\u8003
V4\uff1a\u89d2\u8272\u5206\u533a\u3001Vibe
V3\uff1aSMEA\u3001\u52a8\u6001\u9608\u503c

\u52a0\u8f7d\u5668\u8f93\u51fa NAI_PIPE\uff0c\u7c7b\u4f3c Checkpoint Loader\u3002"""),
    ("\u63d0\u793a\u8bcd\u8bf4\u660e", "\u6b63\u8d1f\u63d0\u793a\u8bcd\u4f7f\u7528\u4e0d\u540c\u7aef\u53e3\u7c7b\u578b\u3002\u62fc\u63a5\u540e\u8fdb\u5165\u5904\u7406\u5668\uff0c\u53ef\u4f7f\u7528 Prompt Chunks\u3001\u56fa\u5b9a Seed \u968f\u673a\u5316\u548c\u6587\u5b57\u6e32\u67d3\u3002"),
    ("\u53c2\u6570\u8bf4\u660e", "\u6838\u5fc3\u53c2\u6570\u63a7\u5236\u5c3a\u5bf8\u3001Steps\u3001Guidance\u3001\u91c7\u6837\u5668\u548c\u566a\u58f0\u8ba1\u5212\uff1b\u9ad8\u7ea7\u53c2\u6570\u63a7\u5236 CFG\u3001SMEA\u3001\u8d28\u91cf\u6807\u7b7e\u3001\u4e0d\u826f\u5185\u5bb9\u3001\u6570\u636e\u96c6\u6a21\u5f0f\u4e0e\u683c\u5f0f\u3002"),
    ("\u53c2\u8003\u529f\u80fd\u9650\u5236", """\u89d2\u8272\u5206\u533a\uff1aV4/V4.5\uff0c\u6700\u591a 6 \u4eba\u3002
Vibe \u6587\u4ef6\uff1anaiv4vibe \u6216 naiv4vibeBundle\u3002
\u56fe\u7247 Vibe\uff1a\u7f16\u7801\u7ed3\u679c\u53ef\u7f13\u5b58\u3002
\u7cbe\u51c6\u53c2\u8003\uff1a\u4ec5 V4.5\u3002
Vibe \u4e0e\u7cbe\u51c6\u53c2\u8003\u4e0d\u53ef\u4e32\u8054\u5728\u540c\u4e00\u7ba1\u7ebf\u3002"""),
    ("\u8fd0\u884c\u65b9\u6cd5", "\u9009\u62e9\u4e00\u79cd\u53c2\u8003\u65b9\u5f0f\uff0c\u53ea\u542f\u7528\u8be5\u5206\u652f\u53f3\u4fa7\u7684\u7ea2\u8272\u9884\u89c8\u3002\u751f\u6210\u5f20\u6570\u652f\u6301 1\u20134\uff1b\u4e0d\u8981\u540c\u65f6\u542f\u7528\u591a\u4e2a\u7ec8\u7aef\u3002"),
    ("\u56fe\u751f\u56fe\uff0fInpaint", "\u5171\u7528\u5de6\u4e0a\u8f93\u5165\u56fe\u3002\u767d\u8272 MASK \u4f1a\u91cd\u7ed8\uff0c\u9ed1\u8272\u4fdd\u7559\uff1b\u53ef\u4ece\u900f\u660e\u901a\u9053\u8bfb\u53d6\uff0c\u4e5f\u53ef\u5728 ComfyUI \u906e\u7f69\u7f16\u8f91\u5668\u4e2d\u7ed8\u5236\u3002"),
    ("\u5efa\u8bae", "\u4fee\u8138\u4fee\u624b\u53ef\u7528\u8f83\u9ad8 Strength\uff1b\u8fb9\u7f18\u7559\u5c11\u91cf\u7fbd\u5316\u3002V4.5 Inpaint \u4f1a\u81ea\u52a8\u9009\u62e9\u5bf9\u5e94 Inpainting \u6a21\u578b\u3002"),
    ("\u5206\u5757\u8bf4\u660e", "\u539f\u59cb\u5c0f\u56fe\u63a5 source_image\uff0c\u672c\u5730\u653e\u5927\u56fe\u63a5 upscaled_image\u3002\u9ed8\u8ba4 128px \u91cd\u53e0\u300164px \u4f59\u5f26\u878d\u5408\u3001\u4f4e Noise\u3001\u5f69\u566a\u6e05\u7406\u548c\u65ad\u70b9\u7f13\u5b58\u3002"),
    ("Director \u4f7f\u7528\u65b9\u6cd5", "\u516d\u4e2a\u5de5\u5177\u4e92\u76f8\u72ec\u7acb\u3002\u53ea\u542f\u7528\u76ee\u6807\u5de5\u5177\u53f3\u4fa7\u7ea2\u8272\u9884\u89c8\u3002\u79fb\u9664\u80cc\u666f\u9ed8\u8ba4\u9884\u89c8\u6df7\u5408\u7ed3\u679c\u3002"),
    ("\u5de5\u5177\u8bf4\u660e", "\u5b98\u65b9\u653e\u5927\u652f\u6301 2\u00d7/4\u00d7\u3002\u6807\u7b7e\u5efa\u8bae\u8fd4\u56de\u5019\u9009\u6807\u7b7e\u3002\u5143\u6570\u636e\u8bfb\u53d6\u586b\u5199 NovelAI PNG \u7684\u672c\u5730\u7edd\u5bf9\u8def\u5f84\uff0c\u53ef\u6062\u590d\u6b63\u8d1f\u63d0\u793a\u8bcd\u4e0e\u5b8c\u6574\u53c2\u6570\u3002"),
]

TITLE_MAP = {
    "NAIModelLoaderV2": "\u6a21\u578b\u52a0\u8f7d\u5668\uff0f\u79ef\u5206",
    "NAIPositivePromptJoinV2": "\u6b63\u9762\u63d0\u793a\u8bcd\u62fc\u63a5",
    "NAIPositivePromptProcessorV2": "\u6b63\u9762\u63d0\u793a\u8bcd\u5904\u7406\u5668",
    "NAINegativePromptJoinV2": "\u8d1f\u9762\u63d0\u793a\u8bcd\u62fc\u63a5",
    "NAINegativePromptProcessorV2": "\u8d1f\u9762\u63d0\u793a\u8bcd\u5904\u7406\u5668",
    "NAICoreSettingsV2": "\u6838\u5fc3\u53c2\u6570",
    "NAIAdvancedSettingsV2": "\u9ad8\u7ea7\u53c2\u6570",
    "NAICharacterRegionEditorV2": "\u89d2\u8272\u5206\u533a\u7f16\u8f91\u5668\uff08\u6700\u591a 6 \u4eba\uff09",
    "NAIVibeFileLoaderV2": "Vibe \u6587\u4ef6\u5206\u652f",
    "NAIImageVibeEncoderV2": "\u56fe\u7247 Vibe \u5206\u652f",
    "NAIPreciseReferenceApplyV2": "\u7cbe\u51c6\u53c2\u8003\uff08\u4ec5 V4.5\uff09",
    "NAIImageToImageSamplerV2": "\u56fe\u751f\u56fe\u91c7\u6837\u5668",
    "NAIInpaintSamplerV2": "\u5c40\u90e8\u91cd\u7ed8\u91c7\u6837\u5668",
    "NAIEnhanceModularV2": "Enhance \u589e\u5f3a",
    "NAIVariationsModularV2": "Variations \u56fe\u50cf\u53d8\u4f53",
    "NAIModularTiledRefineV2": "NAI \u5206\u5757\u7cbe\u4fee",
    "NAIRemoveBackgroundV2": "\u79fb\u9664\u80cc\u666f",
    "NAIDeclutterV2": "\u6e05\u7406\u6742\u7269",
    "NAILineArtV2": "\u63d0\u53d6\u7ebf\u7a3f",
    "NAISketchV2": "\u8f6c\u6362\u8349\u56fe",
    "NAIColorizeV2": "\u81ea\u52a8\u4e0a\u8272",
    "NAIEmotionV2": "\u4fee\u6539\u8868\u60c5",
    "NAIOfficialUpscaleV2": "\u5b98\u65b9 2\u00d7/4\u00d7 \u653e\u5927",
    "NAITagSuggestionsV2": "\u5b98\u65b9\u6807\u7b7e\u5efa\u8bae",
    "NAIImageMetadataReaderV2": "PNG \u5143\u6570\u636e\u8bfb\u53d6",
}

TEXT_BRANCH_TITLES = ["\u89d2\u8272\u5206\u533a\u6587\u751f\u56fe", "Vibe \u6587\u4ef6\u6587\u751f\u56fe", "\u56fe\u7247 Vibe \u6587\u751f\u56fe", "\u7cbe\u51c6\u53c2\u8003\u6587\u751f\u56fe"]

ROLES = [
    {"name": "\u89d2\u8272 1", "positive": "girl, black hair, blue eyes", "negative": "blonde hair",
     "enabled": True, "ai_choice": False, "row": 2, "col": 1},
    {"name": "\u89d2\u8272 2", "positive": "girl, blonde hair, green eyes", "negative": "black hair",
     "enabled": True, "ai_choice": False, "row": 2, "col": 3},
]

GUIDE_TEXT = """# NovelAI 2.0.1 \u5168\u529f\u80fd\u603b\u89c8\u5de5\u4f5c\u6d41

## \u5b89\u5168\u8fd0\u884c
- API \u51ed\u8bc1\u53ea\u4ece ComfyUI \u672c\u673a\u8bbe\u7f6e\u8bfb\u53d6\uff0c\u4e0d\u8fdb\u5165\u5de5\u4f5c\u6d41\u3002
- \u6240\u6709\u7ea2\u8272 Preview \u8282\u70b9\u9ed8\u8ba4 Never\u3002
- \u6bcf\u6b21\u53ea\u542f\u7528\u4e00\u4e2a\u76ee\u6807\u9884\u89c8\uff0c\u907f\u514d\u5e76\u53d1\u89e6\u53d1\u591a\u4e2a\u4ed8\u8d39\u8bf7\u6c42\u3002
- \u6700\u5927 Anlas \u4e3a 0 \u8868\u793a\u4e0d\u9650\uff0c\u9996\u6b21\u6d4b\u8bd5\u5efa\u8bae\u586b\u6b63\u6570\u3002

## \u529f\u80fd\u533a
1. \u6a21\u578b\u4e0e\u79ef\u5206\u3002
2. \u6b63\u8d1f\u63d0\u793a\u8bcd\u3001\u62fc\u63a5\u3001Prompt Chunks\u3001\u968f\u673a\u5316\u548c\u6587\u5b57\u6e32\u67d3\u3002
3. \u6838\u5fc3\uff0f\u9ad8\u7ea7\u91c7\u6837\u53c2\u6570\u3002
4. \u89d2\u8272\u5206\u533a\u3001Vibe \u6587\u4ef6\u3001\u56fe\u7247 Vibe\u3001\u7cbe\u51c6\u53c2\u8003\u3002
5. \u56db\u79cd\u6587\u751f\u56fe\u7ba1\u7ebf\u3002
6. \u56fe\u751f\u56fe\u4e0e Inpaint\u3002
7. Enhance \u4e0e Variations\u3002
8. \u5206\u5757\u653e\u5927\u3002
9. Director Tools\u3002
10. \u5b98\u65b9\u653e\u5927\u3001\u6807\u7b7e\u5efa\u8bae\u3001PNG \u5143\u6570\u636e\u8bfb\u53d6\u3002

## \u9650\u5236
- Vibe \u4e0e\u7cbe\u51c6\u53c2\u8003\u4e92\u65a5\u3002
- \u89d2\u8272\u5206\u533a\u4ec5\u652f\u6301 V4/V4.5\uff0c\u6700\u591a\u516d\u4e2a\u89d2\u8272\u3002
- \u7cbe\u51c6\u53c2\u8003\u4ec5\u652f\u6301 V4.5\u3002
- Inpaint \u767d\u8272\u906e\u7f69\u91cd\u7ed8\uff0c\u9ed1\u8272\u4fdd\u7559\u3002
"""

def widget_index(node, input_name):
    names = [item["name"] for item in node.get("inputs", []) if item.get("widget")]
    return names.index(input_name)

def set_widget(node, name, value):
    node["widgets_values"][widget_index(node, name)] = value

def repair(workflow_path: Path, guide_path: Path) -> None:
    graph = json.loads(workflow_path.read_text(encoding="utf-8"))
    for group, title in zip(graph["groups"], GROUP_TITLES):
        group["title"] = title

    notes = [node for node in graph["nodes"] if node["type"] == "MarkdownNote"]
    for node, (title, text) in zip(notes, NOTES):
        node["title"] = title
        node["properties"]["text"] = text
        node["widgets_values"] = [text]

    counters = {"NAIPositivePromptV2": 0, "NAINegativePromptV2": 0, "LoadImage": 0,
                "NAITextToImageSamplerV2": 0}
    for node in graph["nodes"]:
        kind = node["type"]
        if kind == "NAIPositivePromptV2":
            counters[kind] += 1
            node["title"] = "\u6b63\u9762\u63d0\u793a\u8bcd " + ("A" if counters[kind] == 1 else "B")
        elif kind == "NAINegativePromptV2":
            counters[kind] += 1
            node["title"] = "\u8d1f\u9762\u63d0\u793a\u8bcd " + ("A" if counters[kind] == 1 else "B")
        elif kind == "LoadImage":
            counters[kind] += 1
            node["title"] = "\u5171\u7528\u8f93\u5165\u56fe\uff0f\u53c2\u8003\u56fe" if counters[kind] == 1 else "\u672c\u5730\u6a21\u578b\u653e\u5927\u540e\u7684\u5927\u56fe"
        elif kind == "NAITextToImageSamplerV2":
            node["title"] = TEXT_BRANCH_TITLES[counters[kind]]
            counters[kind] += 1
        elif kind in TITLE_MAP:
            node["title"] = TITLE_MAP[kind]

    by_id = {node["id"]: node for node in graph["nodes"]}
    incoming = {link[3]: by_id[link[1]] for link in graph["links"]}
    for node in graph["nodes"]:
        if node["type"] in ("PreviewImage", "PreviewAny"):
            source = incoming.get(node["id"])
            base = source.get("title", "\u7ed3\u679c") if source else "\u7ed3\u679c"
            node["title"] = "\u3010\u9ed8\u8ba4\u505c\u7528\u3011" + base + ("\u7ed3\u679c" if node["type"] == "PreviewAny" else "\u9884\u89c8")

    preferred = {
        "NAIModelLoaderV2": {"model": "V4.5 \u5b8c\u6574\u7248"},
        "NAICoreSettingsV2": {"resolution": "\u666e\u901a\u7ad6\u56fe 832\u00d71216", "sampler": "\u6b27\u62c9\u7956\u5148\u91c7\u6837", "noise_schedule": "\u5361\u62c9\u65af"},
        "NAIAdvancedSettingsV2": {"smea_mode": "\u5173\u95ed", "uc_preset": "\u81ea\u5b9a\u4e49", "model_mode": "\u666e\u901a"},
        "NAIVibeFileLoaderV2": {"vibe_file": "7c5503-2c21b2.naiv4vibe", "bundle_item": "\u5168\u90e8"},
        "NAIPreciseReferenceApplyV2": {"reference_type": "\u89d2\u8272\u4e0e\u98ce\u683c"},
        "NAIImageToImageSamplerV2": {"size_mode": "\u4fdd\u6301\u8f93\u5165\u5c3a\u5bf8"},
        "NAIEnhanceModularV2": {"mode": "\u7b80\u5316\u5f3a\u5ea6"},
        "NAIEmotionV2": {"emotion": "\u5f00\u5fc3"},
        "NAIOfficialUpscaleV2": {"scale": "2\u00d7"},
    }
    for node in graph["nodes"]:
        for name, value in preferred.get(node["type"], {}).items():
            set_widget(node, name, value)
        if node["type"] == "NAICharacterRegionEditorV2":
            set_widget(node, "roles_json", json.dumps(ROLES, ensure_ascii=False, separators=(",", ":")))

    graph["extra"]["workflowInfo"] = {
        "name": "NovelAI 2.0.1 \u5168\u529f\u80fd\u603b\u89c8\uff08\u5e26\u6ce8\u91ca\uff09",
        "description": "\u7ea2\u8272\u7ec8\u7aef\u9ed8\u8ba4 Never\uff1b\u4e00\u6b21\u53ea\u542f\u7528\u4e00\u4e2a\u3002",
    }
    text = json.dumps(graph, ensure_ascii=False, indent=2)
    if "?" in text:
        raise ValueError("\u5de5\u4f5c\u6d41\u4ecd\u5305\u542b\u95ee\u53f7\uff0c\u62d2\u7edd\u5199\u5165\u3002")
    workflow_path.write_text(text, encoding="utf-8")
    guide_path.write_text(GUIDE_TEXT, encoding="utf-8")

if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    repair(root / "examples" / "NovelAI_全功能总览_带注释.json",
           root / "examples" / "NovelAI_全功能总览_使用说明.md")

