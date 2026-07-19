from __future__ import annotations

import hashlib
import json
import time
from copy import deepcopy
from typing import Any

import numpy as np
import torch
from PIL import Image, ImageDraw, ImageFont

from .cache import TileCache
from .modular_models import MODELS, SAMPLERS, SCHEDULES, clone_pipe, resolve_model
from .modular_nodes import (
    ACCOUNT,
    CATEGORY_GENERATE,
    _client,
    _images_tensor,
    _prepare,
    _price_value,
    _prompt_text,
)
from .nodes import _check_interrupted, _progress


CATEGORY_BATCH = CATEGORY_GENERATE + "/批量任务与XY图"


def _join_prompt(base: str, item: str, template: str) -> str:
    return str(template).replace("{base}", base).replace("{item}", item).strip(" ,")


def _task_lines(text: str) -> list[tuple[str, str]]:
    result = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "::" in line:
            name, prompt = line.split("::", 1)
            result.append((name.strip() or f"任务 {len(result) + 1}", prompt.strip()))
        else:
            result.append((f"任务 {len(result) + 1}", line))
    return result


def _safe_request(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _safe_request(item)
            for key, item in value.items()
            if key not in {"cache_secret_key"}
        }
    if isinstance(value, list):
        return [_safe_request(item) for item in value]
    return value


def _cache_key(cache: TileCache, payload: dict, attachments: dict[str, bytes], namespace: str) -> str:
    metadata = {
        "schema": 1,
        "namespace": namespace,
        "request": _safe_request(payload),
        "attachments": {
            name: hashlib.sha256(data).hexdigest() for name, data in sorted(attachments.items())
        },
    }
    return cache.make_key(np.zeros((1, 1, 3), dtype=np.float32), metadata)


def _stable_seed(start_seed: int, index: int, text: str, mode: str) -> int:
    start = int(start_seed) & 0xFFFFFFFF
    if mode == "固定":
        return start
    if mode == "根据任务文本稳定派生":
        digest = hashlib.sha256(f"{start}|{text}".encode("utf-8")).digest()
        return int.from_bytes(digest[:4], "big")
    return (start + index) & 0xFFFFFFFF


def _run_jobs(jobs: list[dict], nai_pipe: dict, core: dict, advanced: dict,
              max_total_anlas: float, request_delay: float, use_cache: bool,
              cache_max_gb: int, namespace: str):
    if not jobs:
        raise ValueError("批量任务列表为空。")
    client = _client()
    cache = TileCache(max_bytes=int(cache_max_gb) * 1024 ** 3)
    images, report = [], []
    calls = hits = 0
    estimated_total = 0.0
    unknown_prices = 0
    progress = _progress(len(jobs))
    for index, job in enumerate(jobs):
        _check_interrupted()
        positive = {"polarity": "positive", "text": job["positive"]}
        negative = {"polarity": "negative", "text": job["negative"]}
        payload, attachments, _settings = _prepare(
            job.get("pipe", nai_pipe), job.get("core", core), job.get("advanced", advanced),
            positive, negative, int(job["seed"]), 1, "generate",
        )
        key = _cache_key(cache, payload, attachments, namespace)
        image = cache.get(key) if use_cache else None
        was_cached = image is not None
        price = None
        if image is None:
            try:
                price = _price_value(client.price(payload))
            except Exception:
                unknown_prices += 1
                if float(max_total_anlas) > 0:
                    raise RuntimeError(
                        f"任务 {index + 1} 无法取得官方价格；由于设置了总费用上限，已在生图前停止。"
                    )
            if price is not None and float(max_total_anlas) > 0:
                if estimated_total + price > float(max_total_anlas):
                    raise RuntimeError(
                        f"执行到任务 {index + 1} 前预计累计 {estimated_total + price:g} Anlas，"
                        f"超过总上限 {float(max_total_anlas):g}；该任务尚未发送。"
                    )
            if price is not None:
                estimated_total += price
            image = client.generate(payload, attachments)[0][1]
            calls += 1
            if use_cache:
                cache.put(key, image)
            if request_delay > 0 and index + 1 < len(jobs):
                time.sleep(min(10.0, float(request_delay)))
        else:
            hits += 1
        images.append(image)
        report.append({
            "index": index + 1, "name": job["name"], "positive": job["positive"],
            "negative": job["negative"], "seed": int(job["seed"]),
            "cache_hit": was_cached,
            "estimated_anlas": price,
        })
        progress.update(1)
    ACCOUNT.clear()
    stats = (
        f"任务 {len(jobs)}｜真实API调用 {calls}｜缓存命中 {hits}｜"
        f"已知预计费用 {estimated_total:g} Anlas"
    )
    if unknown_prices:
        stats += f"｜{unknown_prices} 项价格未知"
    return images, report, stats


class NAIBatchPromptTasks:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "base_positive": ("NAI_POSITIVE_PROMPT",),
            "base_negative": ("NAI_NEGATIVE_PROMPT",),
            "task_lines": ("STRING", {
                "default": "角色1::1girl, red hair\n角色2::1girl, blue hair",
                "multiline": True,
            }),
            "positive_template": ("STRING", {"default": "{base}, {item}", "multiline": True}),
            "negative_lines": ("STRING", {"default": "", "multiline": True}),
        }}

    RETURN_TYPES = ("NAI_BATCH_TASKS", "INT", "STRING")
    RETURN_NAMES = ("批量任务", "任务数量", "任务摘要")
    FUNCTION = "build"
    CATEGORY = CATEGORY_BATCH

    def build(self, base_positive, base_negative, task_lines, positive_template, negative_lines):
        base_pos = _prompt_text(base_positive, "positive")
        base_neg = _prompt_text(base_negative, "negative")
        items = _task_lines(task_lines)
        if not items:
            raise ValueError("请至少填写一行批量提示词任务。")
        if len(items) > 100:
            raise ValueError("单个批量任务节点最多允许 100 项，防止意外产生大量付费请求。")
        negative_items = [line.strip() for line in str(negative_lines or "").splitlines() if line.strip()]
        tasks = []
        for index, (name, item) in enumerate(items):
            negative = negative_items[index] if index < len(negative_items) else base_neg
            tasks.append({
                "name": name,
                "positive": _join_prompt(base_pos, item, positive_template),
                "negative": negative,
            })
        summary = "｜".join(f"{index + 1}.{task['name']}" for index, task in enumerate(tasks[:12]))
        if len(tasks) > 12:
            summary += f"｜其余 {len(tasks) - 12} 项"
        return {"schema": 1, "tasks": tasks}, len(tasks), summary


class NAIBatchTextToImageTask:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "nai_pipe": ("NAI_PIPE",),
            "core_settings": ("NAI_CORE_SETTINGS",),
            "advanced_settings": ("NAI_ADVANCED_SETTINGS",),
            "batch_tasks": ("NAI_BATCH_TASKS",),
            "start_seed": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFF}),
            "seed_mode": (["递增", "固定", "根据任务文本稳定派生"], {"default": "递增"}),
            "start_task": ("INT", {"default": 1, "min": 1, "max": 100}),
            "max_tasks": ("INT", {"default": 0, "min": 0, "max": 100}),
            "max_total_anlas": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 100000.0}),
            "request_delay": ("FLOAT", {"default": 0.5, "min": 0.0, "max": 10.0, "step": 0.1}),
            "use_cache": ("BOOLEAN", {"default": True}),
            "cache_max_gb": ("INT", {"default": 10, "min": 1, "max": 100}),
        }}

    RETURN_TYPES = ("IMAGE", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("图像批次", "实际Seed列表", "任务报告JSON", "费用与统计")
    FUNCTION = "run"
    CATEGORY = CATEGORY_BATCH

    @classmethod
    def IS_CHANGED(cls, **_kwargs):
        return float("nan")

    def run(self, nai_pipe, core_settings, advanced_settings, batch_tasks, start_seed,
            seed_mode, start_task, max_tasks, max_total_anlas, request_delay,
            use_cache, cache_max_gb):
        tasks = list((batch_tasks or {}).get("tasks", []))
        offset = max(0, int(start_task) - 1)
        selected = tasks[offset:]
        if int(max_tasks) > 0:
            selected = selected[:int(max_tasks)]
        jobs = []
        for local_index, task in enumerate(selected):
            original_index = offset + local_index
            seed = _stable_seed(start_seed, original_index, task.get("positive", ""), seed_mode)
            jobs.append({**task, "seed": seed})
        images, report, stats = _run_jobs(
            jobs, nai_pipe, core_settings, advanced_settings, max_total_anlas,
            request_delay, use_cache, cache_max_gb, "batch-text2img-v1",
        )
        seeds = [item["seed"] for item in report]
        return (
            _images_tensor(images), json.dumps(seeds, ensure_ascii=False),
            json.dumps(report, ensure_ascii=False), stats,
        )


XY_PARAMETERS = [
    "Seed", "采样步数", "Guidance", "CFG Rescale", "CFG Delay",
    "采样器", "噪声调度", "模型", "宽度", "高度",
    "正面提示词后缀", "负面提示词后缀", "全部Vibe强度",
    "全部Vibe信息提取量", "全部精准参考强度", "全部精准参考忠实度",
]


def _axis_values(text: str) -> list[Any]:
    raw = str(text or "").strip()
    if not raw:
        raise ValueError("XY 轴值列表不能为空。")
    try:
        value = json.loads(raw)
        values = value if isinstance(value, list) else [value]
    except Exception:
        values = [part.strip() for part in raw.replace(",", "\n").splitlines() if part.strip()]
    if not 1 <= len(values) <= 6:
        raise ValueError("每条 XY 轴必须包含 1–6 个值；完整图表最多为 6×6。")
    return values


class NAIXYAxis:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "parameter": (XY_PARAMETERS, {"default": "Guidance"}),
            "values": ("STRING", {"default": "4.0\n5.0\n6.0", "multiline": True}),
            "axis_label": ("STRING", {"default": ""}),
        }}

    RETURN_TYPES = ("NAI_XY_AXIS", "INT", "STRING")
    RETURN_NAMES = ("XY轴", "值数量", "轴摘要")
    FUNCTION = "build"
    CATEGORY = CATEGORY_BATCH

    def build(self, parameter, values, axis_label):
        parsed = _axis_values(values)
        axis = {"schema": 1, "parameter": parameter, "values": parsed,
                "label": axis_label.strip() or parameter}
        return axis, len(parsed), f"{axis['label']}：" + " / ".join(map(str, parsed))


def _number(value: Any, kind=float):
    try:
        return kind(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"XY 参数值 {value!r} 不是有效数字。") from exc


def _apply_axis(job: dict, axis: dict, value: Any) -> None:
    parameter = axis["parameter"]
    pipe, core, advanced = job["pipe"], job["core"], job["advanced"]
    if parameter == "Seed": job["seed"] = _number(value, int) & 0xFFFFFFFF
    elif parameter == "采样步数": core["steps"] = max(1, min(50, _number(value, int)))
    elif parameter == "Guidance": core["scale"] = _number(value)
    elif parameter == "CFG Rescale": advanced["cfg_rescale"] = _number(value)
    elif parameter == "CFG Delay": advanced["skip_cfg_above_sigma"] = _number(value) or None
    elif parameter == "采样器": core["sampler"] = SAMPLERS.get(str(value), str(value))
    elif parameter == "噪声调度": core["noise_schedule"] = SCHEDULES.get(str(value), str(value))
    elif parameter == "模型": pipe["model"] = resolve_model(str(value))
    elif parameter == "宽度": core["width"] = max(64, min(4096, round(_number(value, int) / 64) * 64))
    elif parameter == "高度": core["height"] = max(64, min(4096, round(_number(value, int) / 64) * 64))
    elif parameter == "正面提示词后缀": job["positive"] = f"{job['positive']}, {value}".strip(" ,")
    elif parameter == "负面提示词后缀": job["negative"] = f"{job['negative']}, {value}".strip(" ,")
    elif parameter == "全部Vibe强度":
        for item in pipe.get("vibes", []): item["strength"] = _number(value)
    elif parameter == "全部Vibe信息提取量":
        for item in pipe.get("vibes", []): item["information_extracted"] = _number(value)
    elif parameter == "全部精准参考强度":
        for item in pipe.get("precise_references", []): item["strength"] = _number(value)
    elif parameter == "全部精准参考忠实度":
        for item in pipe.get("precise_references", []): item["fidelity"] = _number(value)


def _font(size: int):
    for path in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf"):
        try:
            return ImageFont.truetype(path, size=size)
        except Exception:
            pass
    return ImageFont.load_default()


def _make_xy_grid(images: list[np.ndarray], x_axis: dict, y_axis: dict,
                  gap: int, label_height: int, preview_max_edge: int) -> tuple[np.ndarray, list[np.ndarray]]:
    x_values, y_values = x_axis["values"], y_axis["values"]
    source_w = max(image.shape[1] for image in images)
    source_h = max(image.shape[0] for image in images)
    scale = min(1.0, float(preview_max_edge) / max(source_w, source_h))
    cell_w = max(1, int(round(source_w * scale)))
    cell_h = max(1, int(round(source_h * scale)))
    left = max(120, int(label_height) * 3)
    top = max(48, int(label_height))
    canvas_w = left + len(x_values) * cell_w + (len(x_values) + 1) * gap
    canvas_h = top + len(y_values) * cell_h + (len(y_values) + 1) * gap
    canvas = Image.new("RGB", (canvas_w, canvas_h), (28, 28, 32))
    draw = ImageDraw.Draw(canvas)
    font = _font(max(12, int(label_height) // 3))
    normalized = []
    for row, y_value in enumerate(y_values):
        draw.text((6, top + gap + row * (cell_h + gap) + 8),
                  f"{y_axis['label']}\n{y_value}", fill="white", font=font)
        for col, x_value in enumerate(x_values):
            index = row * len(x_values) + col
            source = Image.fromarray(np.uint8(np.clip(images[index], 0, 1) * 255), mode="RGB")
            if source.size != (cell_w, cell_h):
                source.thumbnail((cell_w, cell_h), Image.Resampling.LANCZOS)
                cell = Image.new("RGB", (cell_w, cell_h), "black")
                cell.paste(source, ((cell_w - source.width) // 2, (cell_h - source.height) // 2))
            else:
                cell = source
            normalized.append(np.asarray(cell, dtype=np.float32) / 255.0)
            x = left + gap + col * (cell_w + gap)
            y = top + gap + row * (cell_h + gap)
            canvas.paste(cell, (x, y))
            if row == 0:
                draw.text((x + 5, 5), f"{x_axis['label']}: {x_value}", fill="white", font=font)
    return np.asarray(canvas, dtype=np.float32) / 255.0, normalized


class NAIXYPlot:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "nai_pipe": ("NAI_PIPE",),
            "positive": ("NAI_POSITIVE_PROMPT",),
            "negative": ("NAI_NEGATIVE_PROMPT",),
            "core_settings": ("NAI_CORE_SETTINGS",),
            "advanced_settings": ("NAI_ADVANCED_SETTINGS",),
            "x_axis": ("NAI_XY_AXIS",),
            "y_axis": ("NAI_XY_AXIS",),
            "base_seed": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFF}),
            "max_total_anlas": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 100000.0}),
            "request_delay": ("FLOAT", {"default": 0.5, "min": 0.0, "max": 10.0, "step": 0.1}),
            "use_cache": ("BOOLEAN", {"default": True}),
            "cache_max_gb": ("INT", {"default": 10, "min": 1, "max": 100}),
            "cell_gap": ("INT", {"default": 8, "min": 0, "max": 64}),
            "label_height": ("INT", {"default": 72, "min": 36, "max": 160}),
            "preview_max_edge": ("INT", {"default": 512, "min": 256, "max": 1024, "step": 64}),
        }}

    RETURN_TYPES = ("IMAGE", "IMAGE", "STRING", "STRING")
    RETURN_NAMES = ("XY对比大图", "单元格图像批次", "单元格报告JSON", "费用与统计")
    FUNCTION = "run"
    CATEGORY = CATEGORY_BATCH

    @classmethod
    def IS_CHANGED(cls, **_kwargs):
        return float("nan")

    def run(self, nai_pipe, positive, negative, core_settings, advanced_settings,
            x_axis, y_axis, base_seed, max_total_anlas, request_delay,
            use_cache, cache_max_gb, cell_gap, label_height, preview_max_edge):
        x_values, y_values = x_axis.get("values", []), y_axis.get("values", [])
        if not x_values or not y_values or len(x_values) > 6 or len(y_values) > 6:
            raise ValueError("XY 图的横纵轴必须各含 1–6 个值。")
        if x_axis.get("parameter") == y_axis.get("parameter"):
            raise ValueError("XY 图横轴和纵轴不能选择同一个参数。")
        base_positive = _prompt_text(positive, "positive")
        base_negative = _prompt_text(negative, "negative")
        jobs = []
        for row, y_value in enumerate(y_values):
            for col, x_value in enumerate(x_values):
                index = row * len(x_values) + col
                job = {
                    "name": f"Y{row + 1}-X{col + 1}", "positive": base_positive,
                    "negative": base_negative, "seed": (int(base_seed) + index) & 0xFFFFFFFF,
                    "pipe": clone_pipe(nai_pipe), "core": deepcopy(core_settings),
                    "advanced": deepcopy(advanced_settings),
                }
                _apply_axis(job, x_axis, x_value)
                _apply_axis(job, y_axis, y_value)
                job["x_value"], job["y_value"] = x_value, y_value
                jobs.append(job)
        images, report, stats = _run_jobs(
            jobs, nai_pipe, core_settings, advanced_settings, max_total_anlas,
            request_delay, use_cache, cache_max_gb, "xy-plot-v1",
        )
        for item, job in zip(report, jobs):
            item["x_parameter"], item["x_value"] = x_axis["parameter"], job["x_value"]
            item["y_parameter"], item["y_value"] = y_axis["parameter"], job["y_value"]
        grid, normalized = _make_xy_grid(
            images, x_axis, y_axis, int(cell_gap), int(label_height), int(preview_max_edge)
        )
        return (
            _images_tensor([grid]), _images_tensor(normalized),
            json.dumps(report, ensure_ascii=False), stats + f"｜网格 {len(x_values)}×{len(y_values)}",
        )


__all__ = ["NAIBatchPromptTasks", "NAIBatchTextToImageTask", "NAIXYAxis", "NAIXYPlot"]
