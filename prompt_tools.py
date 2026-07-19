from __future__ import annotations

import json
import random
import re
from typing import Dict, Tuple


RANDOMIZER = re.compile(r"\|\|([^|]*(?:\|[^|]+)*)\|\|")
MACRO = re.compile(r"!macro:([^!]+)!")


def _load_macros(value: str) -> Dict[str, str]:
    if not value.strip():
        return {}
    parsed = json.loads(value)
    if not isinstance(parsed, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in parsed.items()):
        raise ValueError("Prompt Chunks 必须是名称到提示词的 JSON 对象。")
    return parsed


def expand_macros(text: str, macros: Dict[str, str], depth: int = 0) -> str:
    if depth > 16:
        raise ValueError("Prompt Chunks 嵌套超过 16 层，可能存在循环引用。")
    changed = False

    def replace(match):
        nonlocal changed
        name = match.group(1)
        if name not in macros:
            raise ValueError(f"找不到 Prompt Chunk：{name}")
        changed = True
        return macros[name]

    output = MACRO.sub(replace, text)
    return expand_macros(output, macros, depth + 1) if changed else output


def randomize_prompt(text: str, rng: random.Random) -> Tuple[str, int]:
    count = 0
    while True:
        match = RANDOMIZER.search(text)
        if not match:
            return text, count
        choices = match.group(1).split("|")
        text = text[:match.start()] + rng.choice(choices) + text[match.end():]
        count += 1
        if count > 1000:
            raise ValueError("Prompt Randomizer 项目过多。")


def process_prompt(prompt: str, chunks_json: str, seed: int, render_text: str = "") -> Tuple[str, str]:
    macros = _load_macros(chunks_json)
    expanded = expand_macros(prompt, macros)
    resolved, random_count = randomize_prompt(expanded, random.Random(int(seed) & 0xFFFFFFFF))
    if render_text.strip():
        escaped = render_text.replace('"', "'").strip()
        resolved = f'{resolved.rstrip()}, text: "{escaped}"'
    summary = f"展开 Chunk {len(macros)} 个；随机选择 {random_count} 处；Seed {int(seed) & 0xFFFFFFFF}"
    return resolved, summary
