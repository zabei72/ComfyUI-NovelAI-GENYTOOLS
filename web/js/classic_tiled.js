import { app } from "../../../scripts/app.js";

const CLASSIC_TILED_NODE_TYPES = new Set([
    "NAITilePlanner",
    "NAIV45TileRefine",
    "NAITileMerge",
    "NAISeamFix",
    "NAITiledRefineAllInOne",
]);

const FIELD_LABELS = {
    source_image: "原始小图",
    upscaled_image: "本地放大图",
    tile_width: "图块宽度（0=跟随原图）",
    tile_height: "图块高度（0=跟随原图）",
    overlap_x: "横向重叠",
    overlap_y: "纵向重叠",
    blend_width: "融合带宽度",
    tile_plan: "分块规划",
    planned_calls: "预计调用次数",
    summary: "规划摘要",
    prompt: "正面提示词",
    negative_prompt: "负面提示词",
    model: "NovelAI 模型",
    strength: "重绘强度",
    noise: "附加噪声",
    steps: "采样步数",
    guidance: "提示词引导强度",
    sampler: "采样器",
    noise_schedule: "噪声调度",
    add_quality_tags: "自动添加质量标签",
    seed: "随机种子",
    use_cache: "使用缓存",
    cache_max_gb: "缓存上限（GB）",
    processed_tiles: "已处理图块",
    stats: "运行统计",
    image: "图像",
    enable_seam_fix: "启用二次接缝修复",
    seam_strength: "接缝重绘强度",
    seam_noise: "接缝附加噪声",
    seam_band_width: "接缝修复带宽度",
};

function localizeNode(node) {
    for (const input of node.inputs ?? []) input.label = FIELD_LABELS[input.name] ?? input.label;
    for (const output of node.outputs ?? []) output.label = FIELD_LABELS[output.name] ?? output.label;
    for (const item of node.widgets ?? []) item.label = FIELD_LABELS[item.name] ?? item.label;
}

app.registerExtension({
    name: "NovelAI.ClassicTiledUpscale",
    nodeCreated(node) {
        const type = node.comfyClass ?? node.type;
        if (CLASSIC_TILED_NODE_TYPES.has(type)) localizeNode(node);
    },
});
