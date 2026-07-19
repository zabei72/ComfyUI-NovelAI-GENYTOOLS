from __future__ import annotations

import json
from pathlib import Path


root = Path(__file__).resolve().parents[1] / "examples"
for path in root.glob("*.json"):
    graph = json.loads(path.read_text(encoding="utf-8"))
    nodes = {node["id"]: node for node in graph["nodes"]}
    for link in graph["links"]:
        target = nodes[link[3]]
        for index, input_item in enumerate(target.get("inputs", [])):
            if input_item.get("link") == link[0]:
                link[4] = index
                break
    path.write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
print("Fixed workflow link slots")
