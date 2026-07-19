from __future__ import annotations

import copy
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
BASE = json.loads((EXAMPLES / "NovelAI_角色分区文生图.json").read_text(encoding="utf-8"))


def save(name, graph):
    (EXAMPLES / name).write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")


def without_role():
    graph = copy.deepcopy(BASE)
    graph["nodes"] = [node for node in graph["nodes"] if node["id"] != 6]
    graph["links"] = [link for link in graph["links"] if link[1] != 6 and link[3] != 6]
    model = next(node for node in graph["nodes"] if node["id"] == 1)
    model["outputs"][0]["links"] = [9]
    sampler = next(node for node in graph["nodes"] if node["id"] == 7)
    sampler["inputs"][0]["link"] = 9
    graph["links"].append([9, 1, 0, 7, 0, "NAI_PIPE"])
    graph["last_link_id"] = 9
    return graph


vibe = without_role()
model = next(node for node in vibe["nodes"] if node["id"] == 1)
model["outputs"][0]["links"] = [10]
sampler = next(node for node in vibe["nodes"] if node["id"] == 7)
sampler["inputs"][0]["link"] = 11
vibe["links"] = [link for link in vibe["links"] if link[0] != 9]
vibe_node = {
    "id": 9, "type": "NAIVibeFileLoaderV2", "pos": [820, 70], "size": [390, 330],
    "flags": {}, "order": 5, "mode": 0,
    "inputs": [{"name": "nai_pipe", "type": "NAI_PIPE", "link": 10}],
    "outputs": [{"name": "nai_pipe", "type": "NAI_PIPE", "links": [11]}],
    "properties": {"Node name for S&R": "NAIVibeFileLoaderV2"},
    "widgets_values": ["（请点击上传 Vibe 文件）", "全部", 1.0, 0.6, True],
}
vibe["nodes"].append(vibe_node)
vibe["links"].extend([[10, 1, 0, 9, 0, "NAI_PIPE"], [11, 9, 0, 7, 0, "NAI_PIPE"]])
vibe["last_node_id"], vibe["last_link_id"] = 9, 11
save("NovelAI_风格参考文生图.json", vibe)


img = without_role()
sampler = next(node for node in img["nodes"] if node["id"] == 7)
sampler["type"] = "NAIImageToImageSamplerV2"
sampler["properties"]["Node name for S&R"] = "NAIImageToImageSamplerV2"
sampler["inputs"] = [
    {"name": "image", "type": "IMAGE", "link": 10},
    {"name": "nai_pipe", "type": "NAI_PIPE", "link": 9},
    {"name": "positive", "type": "NAI_POSITIVE_PROMPT", "link": 3},
    {"name": "negative", "type": "NAI_NEGATIVE_PROMPT", "link": 4},
    {"name": "core_settings", "type": "NAI_CORE_SETTINGS", "link": 5},
    {"name": "advanced_settings", "type": "NAI_ADVANCED_SETTINGS", "link": 6},
]
sampler["widgets_values"] = [0, 1, 0.0, 0.7, 0.0, "保持输入尺寸"]
load = {
    "id": 9, "type": "LoadImage", "pos": [820, 420], "size": [320, 300],
    "flags": {}, "order": 5, "mode": 0, "inputs": [],
    "outputs": [{"name": "IMAGE", "type": "IMAGE", "links": [10]}, {"name": "MASK", "type": "MASK", "links": None}],
    "properties": {"Node name for S&R": "LoadImage"}, "widgets_values": ["input.png", "image"],
}
img["nodes"].append(load); img["links"].append([10, 9, 0, 7, 0, "IMAGE"])
img["last_node_id"], img["last_link_id"] = 9, 10
save("NovelAI_图生图.json", img)


inpaint = copy.deepcopy(img)
sampler = next(node for node in inpaint["nodes"] if node["id"] == 7)
sampler["type"] = "NAIInpaintSamplerV2"
sampler["properties"]["Node name for S&R"] = "NAIInpaintSamplerV2"
sampler["inputs"] = [sampler["inputs"][0], {"name": "mask", "type": "MASK", "link": 11}] + sampler["inputs"][1:]
sampler["widgets_values"] = [0, 1, 0.0, 1.0, 0.0, True]
load = next(node for node in inpaint["nodes"] if node["id"] == 9)
load["outputs"][1]["links"] = [11]
inpaint["links"].append([11, 9, 1, 7, 1, "MASK"])
inpaint["last_link_id"] = 11
save("NovelAI_局部重绘.json", inpaint)


tiled = without_role()
sampler = next(node for node in tiled["nodes"] if node["id"] == 7)
sampler["type"] = "NAIModularTiledRefineV2"
sampler["properties"]["Node name for S&R"] = "NAIModularTiledRefineV2"
sampler["inputs"] = [
    {"name": "source_image", "type": "IMAGE", "link": 10},
    {"name": "upscaled_image", "type": "IMAGE", "link": 11},
    {"name": "nai_pipe", "type": "NAI_PIPE", "link": 9},
    {"name": "positive", "type": "NAI_POSITIVE_PROMPT", "link": 3},
    {"name": "negative", "type": "NAI_NEGATIVE_PROMPT", "link": 4},
    {"name": "core_settings", "type": "NAI_CORE_SETTINGS", "link": 5},
    {"name": "advanced_settings", "type": "NAI_ADVANCED_SETTINGS", "link": 6},
]
sampler["widgets_values"] = [0, 0, 128, 128, 64, 0.28, 0.0, 0, 0.65, True, 10]
for node_id, x, filename, link_id in [(9, 810, "source.png", 10), (10, 1160, "locally_upscaled.png", 11)]:
    tiled["nodes"].append({
        "id": node_id, "type": "LoadImage", "pos": [x, 760], "size": [300, 280],
        "flags": {}, "order": node_id, "mode": 0, "inputs": [],
        "outputs": [{"name": "IMAGE", "type": "IMAGE", "links": [link_id]}, {"name": "MASK", "type": "MASK", "links": None}],
        "properties": {"Node name for S&R": "LoadImage"}, "widgets_values": [filename, "image"],
    })
tiled["links"].extend([[10, 9, 0, 7, 0, "IMAGE"], [11, 10, 0, 7, 1, "IMAGE"]])
tiled["last_node_id"], tiled["last_link_id"] = 10, 11
save("NovelAI_分块放大.json", tiled)

print("Built modular example workflows")
