from __future__ import annotations

import json
from pathlib import Path


root = Path(__file__).resolve().parents[1] / "examples"
tools = [
    (2, "NAIRemoveBackgroundV2", ["image"], []),
    (3, "NAIDeclutterV2", ["image"], [False]),
    (4, "NAILineArtV2", ["image"], []),
    (5, "NAISketchV2", ["image"], []),
    (6, "NAIColorizeV2", ["image"], ["soft colors", 0]),
    (7, "NAIEmotionV2", ["image"], ["开心", 2, ""]),
    (8, "NAIOfficialUpscaleV2", ["image"], ["2×"]),
]
nodes = [{
    "id": 1, "type": "LoadImage", "pos": [40, 260], "size": [300, 300],
    "flags": {}, "order": 0, "mode": 0, "inputs": [],
    "outputs": [{"name": "IMAGE", "type": "IMAGE", "links": list(range(1, 8))},
                {"name": "MASK", "type": "MASK", "links": None}],
    "properties": {"Node name for S&R": "LoadImage"}, "widgets_values": ["input.png", "image"],
}]
links = []
for index, (node_id, node_type, inputs, widgets) in enumerate(tools):
    x = 420 + ((index % 3) * 390)
    y = 40 + ((index // 3) * 300)
    nodes.append({
        "id": node_id, "type": node_type, "pos": [x, y], "size": [330, 240],
        "flags": {}, "order": index + 1, "mode": 0,
        "inputs": [{"name": "image", "type": "IMAGE", "link": index + 1}],
        "outputs": [], "properties": {"Node name for S&R": node_type}, "widgets_values": widgets,
    })
    links.append([index + 1, 1, 0, node_id, 0, "IMAGE"])
graph = {"last_node_id": 8, "last_link_id": 7, "nodes": nodes, "links": links,
         "groups": [], "config": {}, "extra": {}, "version": 0.4}
(root / "NovelAI_导演工具.json").write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
print("Built Director Tools example")
