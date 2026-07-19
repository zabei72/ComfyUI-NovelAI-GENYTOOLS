from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Sequence, Tuple

import numpy as np


@dataclass(frozen=True)
class TileSpec:
    index: int
    row: int
    column: int
    x: int
    y: int
    width: int
    height: int
    valid_width: int
    valid_height: int


@dataclass
class TilePlan:
    canvas: np.ndarray
    source_size: Tuple[int, int]
    tile_width: int
    tile_height: int
    overlap_x: int
    overlap_y: int
    blend_width: int
    x_positions: List[int]
    y_positions: List[int]
    specs: List[TileSpec]
    tiles: List[np.ndarray]

    @property
    def canvas_size(self) -> Tuple[int, int]:
        return int(self.canvas.shape[1]), int(self.canvas.shape[0])

    def summary(self) -> str:
        canvas_w, canvas_h = self.canvas_size
        return (
            f"画布 {canvas_w}×{canvas_h}；单块 {self.tile_width}×{self.tile_height}；"
            f"网格 {len(self.x_positions)}×{len(self.y_positions)}；共 {len(self.specs)} 次基础调用；"
            f"重叠 {self.overlap_x}×{self.overlap_y}；融合带 {self.blend_width}px"
        )


@dataclass
class ProcessedTiles:
    plan: TilePlan
    tiles: List[np.ndarray]
    api_calls: int
    cache_hits: int


def round_to_multiple(value: int, multiple: int = 64) -> int:
    if value <= 0:
        return multiple
    return max(multiple, int(round(value / multiple)) * multiple)


def compute_positions(length: int, tile: int, overlap: int) -> List[int]:
    """Evenly distribute the minimum tile count while preserving the requested overlap."""
    if length <= 0 or tile <= 0:
        raise ValueError("画布和图块尺寸必须大于 0。")
    if length <= tile:
        return [0]
    overlap = max(0, min(int(overlap), tile - 1))
    max_stride = tile - overlap
    last = length - tile
    interval_count = max(1, (last + max_stride - 1) // max_stride)
    return [int(round(index * last / interval_count)) for index in range(interval_count + 1)]


def extract_tile(canvas: np.ndarray, spec: TileSpec) -> np.ndarray:
    crop = canvas[
        spec.y : spec.y + spec.valid_height,
        spec.x : spec.x + spec.valid_width,
    ]
    pad_y = spec.height - crop.shape[0]
    pad_x = spec.width - crop.shape[1]
    if pad_x <= 0 and pad_y <= 0:
        return np.ascontiguousarray(crop[: spec.height, : spec.width])
    mode = "reflect" if crop.shape[0] > 1 and crop.shape[1] > 1 else "edge"
    padded = np.pad(crop, ((0, max(0, pad_y)), (0, max(0, pad_x)), (0, 0)), mode=mode)
    return np.ascontiguousarray(padded[: spec.height, : spec.width])


def create_tile_plan(
    source_image: np.ndarray,
    upscaled_image: np.ndarray,
    tile_width: int,
    tile_height: int,
    overlap_x: int,
    overlap_y: int,
    blend_width: int,
) -> TilePlan:
    if source_image.ndim != 3 or upscaled_image.ndim != 3:
        raise ValueError("只支持单张 H×W×C 图片。")
    source_h, source_w = source_image.shape[:2]
    canvas_h, canvas_w = upscaled_image.shape[:2]
    if source_w <= 0 or source_h <= 0 or canvas_w <= 0 or canvas_h <= 0:
        raise ValueError("图片尺寸无效。")
    source_ratio = source_w / source_h
    canvas_ratio = canvas_w / canvas_h
    if abs(source_ratio - canvas_ratio) / source_ratio > 0.02:
        raise ValueError("原图与放大图的宽高比相差超过 2%，无法可靠对齐分块。")

    tile_width = round_to_multiple(tile_width or source_w)
    tile_height = round_to_multiple(tile_height or source_h)
    overlap_x = max(0, min(int(overlap_x), tile_width - 1))
    overlap_y = max(0, min(int(overlap_y), tile_height - 1))
    blend_width = max(0, min(int(blend_width), max(overlap_x, overlap_y)))

    x_positions = compute_positions(canvas_w, tile_width, overlap_x)
    y_positions = compute_positions(canvas_h, tile_height, overlap_y)
    specs: List[TileSpec] = []
    tiles: List[np.ndarray] = []
    index = 0
    for row, y in enumerate(y_positions):
        for column, x in enumerate(x_positions):
            spec = TileSpec(
                index=index,
                row=row,
                column=column,
                x=x,
                y=y,
                width=tile_width,
                height=tile_height,
                valid_width=min(tile_width, canvas_w - x),
                valid_height=min(tile_height, canvas_h - y),
            )
            specs.append(spec)
            tiles.append(extract_tile(upscaled_image, spec))
            index += 1
    return TilePlan(
        canvas=np.ascontiguousarray(upscaled_image.astype(np.float32)),
        source_size=(source_w, source_h),
        tile_width=tile_width,
        tile_height=tile_height,
        overlap_x=overlap_x,
        overlap_y=overlap_y,
        blend_width=blend_width,
        x_positions=x_positions,
        y_positions=y_positions,
        specs=specs,
        tiles=tiles,
    )


def _smooth_ramp(size: int, rising: bool) -> np.ndarray:
    if size <= 0:
        return np.empty((0,), dtype=np.float32)
    t = np.linspace(0.0, 1.0, size, dtype=np.float32)
    ramp = np.sin(t * np.pi / 2.0) ** 2
    return ramp if rising else ramp[::-1]


def axis_ownership_weight(
    position_index: int,
    positions: Sequence[int],
    tile_size: int,
    blend_width: int,
) -> np.ndarray:
    """Build a narrow complementary ownership mask for one tile axis."""
    weight = np.ones(tile_size, dtype=np.float32)
    position = positions[position_index]
    blend_width = max(0, int(blend_width))

    if position_index > 0:
        previous = positions[position_index - 1]
        seam = ((previous + tile_size) + position) / 2.0 - position
        half = blend_width / 2.0
        start = max(0, min(tile_size, int(np.floor(seam - half))))
        end = max(start, min(tile_size, int(np.ceil(seam + half))))
        weight[:start] = 0.0
        if end > start:
            weight[start:end] = _smooth_ramp(end - start, True)

    if position_index < len(positions) - 1:
        following = positions[position_index + 1]
        seam = ((position + tile_size) + following) / 2.0 - position
        half = blend_width / 2.0
        start = max(0, min(tile_size, int(np.floor(seam - half))))
        end = max(start, min(tile_size, int(np.ceil(seam + half))))
        if end > start:
            weight[start:end] *= _smooth_ramp(end - start, False)
        weight[end:] = 0.0
    return weight


def tile_weight(plan: TilePlan, spec: TileSpec) -> np.ndarray:
    wx = axis_ownership_weight(spec.column, plan.x_positions, spec.width, plan.blend_width)
    wy = axis_ownership_weight(spec.row, plan.y_positions, spec.height, plan.blend_width)
    return wy[:, None] * wx[None, :]


def merge_processed(processed: ProcessedTiles) -> np.ndarray:
    plan = processed.plan
    canvas_h, canvas_w = plan.canvas.shape[:2]
    color_sum = np.zeros((canvas_h, canvas_w, 3), dtype=np.float32)
    weight_sum = np.zeros((canvas_h, canvas_w, 1), dtype=np.float32)
    if len(processed.tiles) != len(plan.specs):
        raise ValueError("已处理图块数量与切块计划不一致。")

    for spec, tile in zip(plan.specs, processed.tiles):
        if tile.shape[:2] != (spec.height, spec.width):
            raise ValueError(f"图块 {spec.index} 的返回尺寸不正确。")
        valid_h, valid_w = spec.valid_height, spec.valid_width
        weight = tile_weight(plan, spec)[:valid_h, :valid_w, None]
        color_sum[spec.y : spec.y + valid_h, spec.x : spec.x + valid_w] += (
            tile[:valid_h, :valid_w, :3].astype(np.float32) * weight
        )
        weight_sum[spec.y : spec.y + valid_h, spec.x : spec.x + valid_w] += weight

    if np.any(weight_sum <= 1e-8):
        raise RuntimeError("融合权重出现未覆盖像素，请减小图块间距或融合带。")
    return np.clip(color_sum / weight_sum, 0.0, 1.0).astype(np.float32)


def seam_coordinates(positions: Sequence[int], tile_size: int) -> List[int]:
    return [int(round(((left + tile_size) + right) / 2.0)) for left, right in zip(positions, positions[1:])]


def centered_start(center: int, tile_size: int, canvas_size: int) -> int:
    if canvas_size <= tile_size:
        return 0
    return max(0, min(canvas_size - tile_size, int(round(center - tile_size / 2.0))))


def seam_patch_specs(plan: TilePlan) -> List[Tuple[str, int, TileSpec]]:
    """Return vertical and horizontal seam-centered patches."""
    canvas_w, canvas_h = plan.canvas_size
    patches: List[Tuple[str, int, TileSpec]] = []
    index = 0
    for seam_x in seam_coordinates(plan.x_positions, plan.tile_width):
        x = centered_start(seam_x, plan.tile_width, canvas_w)
        for row, y in enumerate(plan.y_positions):
            patches.append(("vertical", seam_x, TileSpec(index, row, 0, x, y, plan.tile_width, plan.tile_height,
                min(plan.tile_width, canvas_w - x), min(plan.tile_height, canvas_h - y))))
            index += 1
    for seam_y in seam_coordinates(plan.y_positions, plan.tile_height):
        y = centered_start(seam_y, plan.tile_height, canvas_h)
        for column, x in enumerate(plan.x_positions):
            patches.append(("horizontal", seam_y, TileSpec(index, 0, column, x, y, plan.tile_width, plan.tile_height,
                min(plan.tile_width, canvas_w - x), min(plan.tile_height, canvas_h - y))))
            index += 1
    return patches


def seam_band_mask(
    orientation: str,
    seam_coordinate: int,
    spec: TileSpec,
    band_width: int,
) -> np.ndarray:
    band_width = max(2, int(band_width))
    if orientation == "vertical":
        coords = np.arange(spec.width, dtype=np.float32) + spec.x
        distance = np.abs(coords - seam_coordinate)
        axis = np.cos(np.clip(distance / (band_width / 2.0), 0.0, 1.0) * np.pi / 2.0) ** 2
        tangential = np.ones(spec.height, dtype=np.float32)
        edge = min(max(8, band_width), spec.height // 4)
        tangential[:edge] = _smooth_ramp(edge, True)
        tangential[-edge:] = _smooth_ramp(edge, False)
        axis2 = tangential[:, None] * axis[None, :]
    elif orientation == "horizontal":
        coords = np.arange(spec.height, dtype=np.float32) + spec.y
        distance = np.abs(coords - seam_coordinate)
        axis = np.cos(np.clip(distance / (band_width / 2.0), 0.0, 1.0) * np.pi / 2.0) ** 2
        tangential = np.ones(spec.width, dtype=np.float32)
        edge = min(max(8, band_width), spec.width // 4)
        tangential[:edge] = _smooth_ramp(edge, True)
        tangential[-edge:] = _smooth_ramp(edge, False)
        axis2 = axis[:, None] * tangential[None, :]
    else:
        raise ValueError(f"未知接缝方向：{orientation}")
    return axis2.astype(np.float32)


