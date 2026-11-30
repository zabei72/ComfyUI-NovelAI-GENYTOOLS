import { app } from "../../../scripts/app.js";


const LABELS = {
    nai_pipe: "NAI 模型管线", model: "NovelAI 模型", text: "文本",
    positive: "正面提示词", negative: "负面提示词", prompt: "提示词",
    a: "提示词 A", b: "提示词 B", separator: "连接符",
    chunks_json: "本地 Prompt Chunks（JSON）", render_text: "需要绘制的文字",
    core_settings: "核心参数", advanced_settings: "高级参数",
    resolution: "分辨率预设", width: "宽度", height: "高度", steps: "采样步数",
    guidance: "提示词引导强度", sampler: "采样器", noise_schedule: "噪声调度",
    cfg_rescale: "CFG 引导修正", cfg_delay: "CFG 延迟", decrisper: "Decrisper 去锐化",
    smea_mode: "SMEA 模式", dynamic_thresholding: "动态阈值",
    add_quality_tags: "自动添加质量标签", quality_preset: "质量标签预设",
    transparent_background: "V5 原生 Alpha 透明背景", uc_preset: "不良内容预设",
    model_mode: "模型数据模式", normalize_vibes: "自动归一化 Vibe 强度",
    image_format: "返回图片格式", roles_json: "角色分区数据",
    vibe_file: "Vibe 历史文件", bundle_item: "Bundle 项目（全部/名称/序号）",
    information_extracted: "信息提取量", strength: "强度", enabled: "启用",
    vibe_name: "Vibe 名称", save_vibe_file: "保存为 Vibe 文件",
    include_disabled: "同时保存已禁用 Vibe",
    paid_encode: "允许本次付费编码", force_reencode: "强制重新编码",
    use_cache: "使用缓存", image: "图像", mask: "遮罩",
    reference_type: "精准参考类型", fidelity: "忠实度（仅 V4.5）", seed: "随机种子",
    image_count: "一次生成张数", max_anlas: "本次最大 Anlas（0=不限）",
    noise: "附加噪声", size_mode: "尺寸策略", add_original_image: "按官网方式回贴原图未遮罩区域",
    mode: "参数模式", magnitude: "增强幅度", upscale_percent: "旧版自定义 Enhance 缩放百分比",
    enhance_scale: "Enhance 模式",
    variation_count: "变体数量", source_image: "原始小图", upscaled_image: "本地放大图",
    tile_width: "图块宽度（0=跟随原图）", tile_height: "图块高度（0=跟随原图）",
    overlap_x: "横向重叠", overlap_y: "纵向重叠", blend_width: "融合带宽度",
    chroma_cleanup: "彩色噪点抑制", cache_max_gb: "缓存上限（GB）",
    keep_text_bubbles: "保留文字气泡", defry: "降噪着色等级",
    emotion: "表情", emotion_level: "表情强度", extra_prompt: "附加提示词",
    scale: "放大倍率", limit: "建议数量", image_path: "NovelAI PNG 路径",
    mask_expand: "遮罩向外扩张（px，官网默认0）",
    mask_feather: "官网回贴软化（px，默认20）",
    edge_protection: "启用官网软遮罩回贴",
    seed_list: "实际 Seed 列表", request_kind: "生成类型",
    filename_prefix: "文件名前缀", format_mode: "保存格式",
    webp_quality: "WebP 质量", webp_lossless: "WebP 无损保存",
    include_comfy_workflow: "附加 ComfyUI 工作流元数据",
    base_positive: "基础正面提示词", base_negative: "基础负面提示词",
    task_lines: "任务提示词（每行一项）", positive_template: "正面提示词模板",
    negative_lines: "逐任务负面提示词（可留空）", batch_tasks: "批量任务",
    start_seed: "起始 Seed", seed_mode: "Seed 规则", start_task: "从第几项开始",
    max_tasks: "本次最多执行项（0=全部）", max_total_anlas: "任务总 Anlas 上限（0=不限）",
    request_delay: "每次请求间隔（秒）", parameter: "XY 参数", values: "XY 参数值列表",
    axis_label: "轴标题", x_axis: "X 轴", y_axis: "Y 轴", base_seed: "XY 基础 Seed",
    cell_gap: "单元格间距", label_height: "标签区高度", preview_max_edge: "单元格预览最大边长",
};


function localize(node) {
    for (const input of node.inputs ?? []) input.label = LABELS[input.name] ?? input.label;
    for (const output of node.outputs ?? []) output.label = LABELS[output.name] ?? output.label;
    for (const item of node.widgets ?? []) item.label = LABELS[item.name] ?? item.label;
}


function upstreamModel(node) {
    let current = node;
    const visited = new Set();
    while (current && !visited.has(current.id)) {
        visited.add(current.id);
        if ((current.comfyClass ?? current.type) === "NAIModelLoaderV2") {
            return (current.widgets ?? []).find(item => item.name === "model")?.value ?? null;
        }
        const input = (current.inputs ?? []).find(item => item.name === "nai_pipe");
        const link = input?.link ? app.graph?.links?.[input.link] : null;
        current = link ? app.graph.getNodeById(link.origin_id) : null;
    }
    return null;
}


function capabilityBadge(node) {
    const type = node.comfyClass ?? node.type;
    if (!["NAICharacterRegionEditorV2", "NAIPreciseReferenceApplyV2", "NAIVibeFileLoaderV2"].includes(type)) return;
    const badge = node.addWidget("text", "模型兼容状态", "等待连接模型", () => {}, { serialize: false });
    badge.disabled = true;
    const original = node.onDrawForeground;
    node.onDrawForeground = function(ctx) {
        original?.call(this, ctx);
        const model = upstreamModel(this);
        let value = model ? `兼容：${model}` : "等待连接模型";
        let bad = false;
        if (type === "NAICharacterRegionEditorV2" && model && /V3/.test(model)) {
            value = "不兼容：角色分区需要 V4/V4.5/V5"; bad = true;
        }
        if (type === "NAIPreciseReferenceApplyV2" && model && !/V4\.5|V5/.test(model)) {
            value = "不兼容：精准参考需要 V4.5 或 V5"; bad = true;
        }
        if (type === "NAIVibeFileLoaderV2" && model && /V5/.test(model)) {
            value = "不兼容：V5 首发尚无 Vibe Transfer"; bad = true;
        }
        badge.value = value;
        this.color = bad ? "#8b2f2f" : undefined;
    };
}


app.registerExtension({
    name: "NovelAI.ModularV2.Labels",
    nodeCreated(node) {
        const type = node.comfyClass ?? node.type;
        if (typeof type === "string" && type.startsWith("NAI") && type.endsWith("V2")) {
            localize(node);
            capabilityBadge(node);
        }
    },
});
