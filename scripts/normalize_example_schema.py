from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path


root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("nai_example_schema", root / "__init__.py", submodule_search_locations=[str(root)])
package = importlib.util.module_from_spec(spec)
sys.modules["nai_example_schema"] = package
spec.loader.exec_module(package)

for path in (root / "examples").glob("*.json"):
    graph = json.loads(path.read_text(encoding="utf-8"))
    for node in graph["nodes"]:
        cls = package.NODE_CLASS_MAPPINGS.get(node["type"])
        if cls is None:
            continue
        types = list(getattr(cls, "RETURN_TYPES", ()))
        names = list(getattr(cls, "RETURN_NAMES", types))
        outputs = []
        for slot, output_type in enumerate(types):
            links = [link[0] for link in graph["links"] if link[1] == node["id"] and link[2] == slot]
            outputs.append({"name": names[slot], "type": output_type, "links": links or None, "slot_index": slot})
        node["outputs"] = outputs
        node.setdefault("properties", {})["Node name for S&R"] = node["type"]
    path.write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
print("Normalized example node outputs")
