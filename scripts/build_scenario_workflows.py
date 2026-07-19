from __future__ import annotations

import importlib.util
import json
import sys
from copy import deepcopy
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "examples" / "scenarios"
GALLERY = ROOT / "examples" / "NovelAI_按场景分类总工作流.json"
GUIDE = ROOT / "examples" / "NovelAI_按场景分类_使用说明.md"

spec = importlib.util.spec_from_file_location(
    "nai_scenario_builder", ROOT / "__init__.py",
    submodule_search_locations=[str(ROOT)],
)
pkg = importlib.util.module_from_spec(spec)
sys.modules["nai_scenario_builder"] = pkg
spec.loader.exec_module(pkg)


def widget_default(value):
    desc = value[0] if isinstance(value, tuple) else value
    opts = value[1] if isinstance(value, tuple) and len(value) > 1 and isinstance(value[1], dict) else {}
    if "default" in opts:
        return opts["default"]
    if isinstance(desc, (list, tuple)):
        return desc[0] if desc else ""
    return {"STRING": "", "INT": 0, "FLOAT": 0.0, "BOOLEAN": False}.get(desc)


class Graph:
    def __init__(self, name, description, terminal_mode=0):
        self.name = name
        self.description = description
        self.terminal_mode = terminal_mode
        self.nodes = []
        self.links = []
        self.groups = []
        self.next_id = 1
        self.next_link = 1

    def node_id(self):
        result = self.next_id
        self.next_id += 1
        return result

    def custom(self, kind, x, y, title, values=None, size=(360, None)):
        cls = pkg.NODE_CLASS_MAPPINGS[kind]
        schema = cls.INPUT_TYPES()
        inputs, widgets, widget_names = [], [], []
        for section in ("required", "optional"):
            for name, spec_value in schema.get(section, {}).items():
                desc = spec_value[0] if isinstance(spec_value, tuple) else spec_value
                if isinstance(desc, (list, tuple)):
                    inputs.append({"name": name, "localized_name": name, "type": "COMBO",
                                   "widget": {"name": name}, "link": None})
                    widgets.append(widget_default(spec_value))
                    widget_names.append(name)
                elif desc in ("STRING", "INT", "FLOAT", "BOOLEAN"):
                    inputs.append({"name": name, "localized_name": name, "type": desc,
                                   "widget": {"name": name}, "link": None})
                    widgets.append(widget_default(spec_value))
                    widget_names.append(name)
                else:
                    item = {"name": name, "localized_name": name, "type": desc, "link": None}
                    if section == "optional":
                        item["shape"] = 7
                    inputs.append(item)
        for name, value in (values or {}).items():
            if name in widget_names:
                widgets[widget_names.index(name)] = value
        output_types = list(getattr(cls, "RETURN_TYPES", ()))
        output_names = list(getattr(cls, "RETURN_NAMES", ()))
        outputs = [{"name": output_names[i] if i < len(output_names) else out_type,
                    "localized_name": output_names[i] if i < len(output_names) else out_type,
                    "type": out_type, "links": None, "slot_index": i}
                   for i, out_type in enumerate(output_types)]
        node = {
            "id": self.node_id(), "type": kind, "pos": [x, y],
            "size": [size[0], size[1] or max(100, 60 + len(inputs) * 30)],
            "flags": {}, "order": len(self.nodes), "mode": 0,
            "inputs": inputs, "outputs": outputs, "title": title,
            "properties": {"Node name for S&R": kind, "scenario_workflow": True},
            "widgets_values": widgets,
        }
        self.nodes.append(node)
        return node

    def note(self, x, y, w, h, title, text):
        node = {
            "id": self.node_id(), "type": "MarkdownNote", "pos": [x, y],
            "size": [w, h], "flags": {}, "order": len(self.nodes), "mode": 0,
            "inputs": [], "outputs": [], "title": title,
            "properties": {"text": text, "scenario_workflow": True},
            "widgets_values": [text], "color": "#49371f", "bgcolor": "#21190f",
        }
        self.nodes.append(node)
        return node

    def load_image(self, x, y, title, filename="input.png"):
        node = {
            "id": self.node_id(), "type": "LoadImage", "pos": [x, y],
            "size": [330, 330], "flags": {}, "order": len(self.nodes), "mode": 0,
            "inputs": [
                {"name": "image", "type": "COMBO", "widget": {"name": "image"}, "link": None},
                {"name": "upload", "type": "IMAGEUPLOAD", "widget": {"name": "upload"}, "link": None},
            ],
            "outputs": [
                {"name": "IMAGE", "type": "IMAGE", "links": None, "slot_index": 0},
                {"name": "MASK", "type": "MASK", "links": None, "slot_index": 1},
            ],
            "title": title, "properties": {"Node name for S&R": "LoadImage"},
            "widgets_values": [filename, "image"],
        }
        self.nodes.append(node)
        return node

    def preview(self, x, y, title):
        node = {
            "id": self.node_id(), "type": "PreviewImage", "pos": [x, y],
            "size": [330, 280], "flags": {}, "order": len(self.nodes),
            "mode": self.terminal_mode,
            "inputs": [{"name": "images", "type": "IMAGE", "link": None}],
            "outputs": [], "title": title,
            "properties": {"Node name for S&R": "PreviewImage", "scenario_workflow": True},
            "widgets_values": [],
        }
        if self.terminal_mode == 2:
            node.update({"color": "#682d38", "bgcolor": "#2b171b"})
        self.nodes.append(node)
        return node

    @staticmethod
    def input_index(node, name):
        for index, item in enumerate(node["inputs"]):
            if item["name"] == name:
                return index
        raise KeyError(name)

    def connect(self, source, output_index, target, input_name):
        input_index = self.input_index(target, input_name)
        target["inputs"][input_index]["link"] = self.next_link
        output = source["outputs"][output_index]
        output["links"] = (output.get("links") or []) + [self.next_link]
        self.links.append([self.next_link, source["id"], output_index,
                           target["id"], input_index, output["type"]])
        self.next_link += 1

    def add_group(self, title, bounding, color="#4f6f8f"):
        self.groups.append({"id": len(self.groups) + 1, "title": title,
                            "bounding": bounding, "color": color,
                            "font_size": 24, "flags": {}})

    def data(self):
        return {
            "id": "novelai-scenario-" + self.name,
            "revision": 0,
            "last_node_id": self.next_id - 1,
            "last_link_id": self.next_link - 1,
            "nodes": self.nodes, "links": self.links, "groups": self.groups,
            "config": {},
            "extra": {
                "ds": {"scale": 0.55, "offset": [70, 70]},
                "workflowInfo": {"name": self.name, "description": self.description},
                "frontendVersion": "1.45.20",
            },
            "version": 0.4,
        }


def add_common(graph, y=0):
    model = graph.custom("NAIModelLoaderV2", 40, y + 190, "① NAI 模型加载器",
                         {"model": "V4.5 完整版"}, (350, 180))
    positive = graph.custom("NAIPositivePromptV2", 430, y + 60, "② 正面提示词",
                            {"text": "1girl, solo, detailed eyes, cinematic lighting"}, (350, 190))
    negative = graph.custom("NAINegativePromptV2", 430, y + 300, "③ 负面提示词",
                            {"text": "bad anatomy, bad hands, extra fingers, text, watermark"}, (350, 190))
    core = graph.custom("NAICoreSettingsV2", 820, y + 40, "④ 核心参数",
                        {"resolution": "普通竖图 832×1216", "width": 832, "height": 1216,
                         "steps": 23, "guidance": 5.0, "sampler": "欧拉祖先采样",
                         "noise_schedule": "卡拉斯"}, (360, 340))
    advanced = graph.custom("NAIAdvancedSettingsV2", 820, y + 420, "⑤ 高级参数",
                            {"cfg_rescale": 0.0, "cfg_delay": 0.0, "decrisper": False,
                             "smea_mode": "关闭", "dynamic_thresholding": False,
                             "add_quality_tags": True, "uc_preset": "自定义",
                             "model_mode": "普通", "normalize_vibes": True,
                             "image_format": "png"}, (360, 400))
    return model, positive, negative, core, advanced


def connect_sampler(graph, sampler, pipe, positive, negative, core, advanced):
    graph.connect(pipe, 0, sampler, "nai_pipe")
    graph.connect(positive, 0, sampler, "positive")
    graph.connect(negative, 0, sampler, "negative")
    graph.connect(core, 0, sampler, "core_settings")
    graph.connect(advanced, 0, sampler, "advanced_settings")


def base_graph(name, description, terminal_mode):
    graph = Graph(name, description, terminal_mode)
    graph.add_group(name, [0, 0, 2550, 900])
    graph.note(40, 20, 740, 120, "使用说明", description)
    return graph


def make_text_to_image(terminal_mode=0):
    graph = base_graph("01_基础文生图", "只使用模型、正负提示词和采样参数。调整生成张数后，一次输出 IMAGE 批次。", terminal_mode)
    model, pos, neg, core, adv = add_common(graph)
    sampler = graph.custom("NAITextToImageSamplerV2", 1320, 190, "⑥ 文生图采样器",
                           {"seed": 0, "image_count": 1, "max_anlas": 0.0}, (390, 330))
    connect_sampler(graph, sampler, model, pos, neg, core, adv)
    preview = graph.preview(1760, 190, "⑦ 文生图结果")
    graph.connect(sampler, 0, preview, "images")
    return graph


def make_image_to_image(terminal_mode=0):
    graph = base_graph("02_基础图生图", "先选择输入图片；Strength 控制重绘幅度，Noise 建议从 0 开始。", terminal_mode)
    model, pos, neg, core, adv = add_common(graph)
    image = graph.load_image(40, 490, "⑥ 选择图生图原图")
    sampler = graph.custom("NAIImageToImageSamplerV2", 1320, 190, "⑦ 图生图采样器",
                           {"seed": 0, "image_count": 1, "max_anlas": 0.0,
                            "strength": 0.55, "noise": 0.0, "size_mode": "保持输入尺寸"}, (400, 430))
    connect_sampler(graph, sampler, model, pos, neg, core, adv)
    graph.connect(image, 0, sampler, "image")
    preview = graph.preview(1760, 190, "⑧ 图生图结果")
    graph.connect(sampler, 0, preview, "images")
    return graph


def add_file_vibe(graph, model, x=1230, y=80):
    vibe = graph.custom("NAIVibeFileLoaderV2", x, y, "⑥ 加载本地风格参考",
                        {"vibe_file": "7c5503-2c21b2.naiv4vibe", "bundle_item": "全部",
                         "information_extracted": 1.0, "strength": 0.6, "enabled": True}, (410, 330))
    graph.connect(model, 0, vibe, "nai_pipe")
    return vibe


def make_vibe_text(terminal_mode=0):
    graph = base_graph("03_风格参考文生图", "本地 Vibe 像 LoRA 一样接在模型与文生图采样器之间；可继续串联多个 Vibe。", terminal_mode)
    model, pos, neg, core, adv = add_common(graph)
    vibe = add_file_vibe(graph, model)
    sampler = graph.custom("NAITextToImageSamplerV2", 1690, 190, "⑦ 风格参考文生图采样器",
                           {"seed": 0, "image_count": 1, "max_anlas": 0.0}, (390, 330))
    connect_sampler(graph, sampler, vibe, pos, neg, core, adv)
    preview = graph.preview(2130, 190, "⑧ 风格参考文生图结果")
    graph.connect(sampler, 0, preview, "images")
    return graph


def add_roles(graph, model, core, x=1230, y=80):
    roles = [
        {"name": "角色 1", "positive": "girl, black hair, blue eyes", "negative": "blonde hair",
         "enabled": True, "ai_choice": False, "row": 2, "col": 1},
        {"name": "角色 2", "positive": "girl, blonde hair, green eyes", "negative": "black hair",
         "enabled": True, "ai_choice": False, "row": 2, "col": 3},
    ]
    editor = graph.custom("NAICharacterRegionEditorV2", x, y, "⑥ 角色分区编辑器",
                          {"roles_json": json.dumps(roles, ensure_ascii=False, separators=(",", ":"))},
                          (470, 600))
    graph.connect(model, 0, editor, "nai_pipe")
    graph.connect(core, 0, editor, "core_settings")
    return editor


def make_role_text(terminal_mode=0):
    graph = base_graph("04_角色分区文生图", "V4/V4.5 多角色场景。点击角色分区节点中的角色卡片，设置正负提示词及 AI/5×5 网格位置。", terminal_mode)
    model, pos, neg, core, adv = add_common(graph)
    roles = add_roles(graph, model, core)
    sampler = graph.custom("NAITextToImageSamplerV2", 1750, 190, "⑦ 角色文生图采样器",
                           {"seed": 0, "image_count": 1, "max_anlas": 0.0}, (390, 330))
    connect_sampler(graph, sampler, roles, pos, neg, core, adv)
    preview = graph.preview(2190, 190, "⑧ 角色文生图结果")
    graph.connect(sampler, 0, preview, "images")
    return graph


def make_vibe_image(terminal_mode=0):
    graph = base_graph("05_风格参考图生图", "输入图片控制构图，本地 Vibe 控制风格或特征；Vibe 接在模型和图生图采样器之间。", terminal_mode)
    model, pos, neg, core, adv = add_common(graph)
    image = graph.load_image(40, 490, "⑥ 选择图生图原图")
    vibe = add_file_vibe(graph, model, 1230, 40)
    sampler = graph.custom("NAIImageToImageSamplerV2", 1690, 170, "⑦ 风格参考图生图采样器",
                           {"seed": 0, "image_count": 1, "max_anlas": 0.0,
                            "strength": 0.55, "noise": 0.0, "size_mode": "保持输入尺寸"}, (410, 430))
    connect_sampler(graph, sampler, vibe, pos, neg, core, adv)
    graph.connect(image, 0, sampler, "image")
    preview = graph.preview(2150, 190, "⑧ 风格参考图生图结果")
    graph.connect(sampler, 0, preview, "images")
    return graph


def make_role_image(terminal_mode=0):
    graph = base_graph("06_角色分区图生图", "输入图片提供构图，同时使用 V4/V4.5 角色分区约束每个角色的特征和位置。", terminal_mode)
    model, pos, neg, core, adv = add_common(graph)
    image = graph.load_image(40, 490, "⑥ 选择图生图原图")
    roles = add_roles(graph, model, core)
    sampler = graph.custom("NAIImageToImageSamplerV2", 1750, 170, "⑦ 角色图生图采样器",
                           {"seed": 0, "image_count": 1, "max_anlas": 0.0,
                            "strength": 0.55, "noise": 0.0, "size_mode": "保持输入尺寸"}, (410, 430))
    connect_sampler(graph, sampler, roles, pos, neg, core, adv)
    graph.connect(image, 0, sampler, "image")
    preview = graph.preview(2210, 190, "⑧ 角色图生图结果")
    graph.connect(sampler, 0, preview, "images")
    return graph


def make_inpaint(terminal_mode=0):
    graph = base_graph("07_局部重绘", "Load Image 的 MASK 接入局部重绘采样器。白色区域重绘；可先在 ComfyUI 遮罩编辑器中绘制遮罩。", terminal_mode)
    model, pos, neg, core, adv = add_common(graph)
    image = graph.load_image(40, 490, "⑥ 选择图片并绘制遮罩")
    sampler = graph.custom("NAIInpaintSamplerV2", 1320, 170, "⑦ 局部重绘采样器",
                           {"seed": 0, "image_count": 1, "max_anlas": 0.0,
                            "strength": 1.0, "noise": 0.0, "add_original_image": True,
                             "mask_expand": 0, "mask_feather": 20, "edge_protection": True}, (410, 430))
    connect_sampler(graph, sampler, model, pos, neg, core, adv)
    graph.connect(image, 0, sampler, "image")
    graph.connect(image, 1, sampler, "mask")
    preview = graph.preview(1780, 190, "⑧ 局部重绘结果")
    graph.connect(sampler, 0, preview, "images")
    return graph


def make_precise_text(terminal_mode=0):
    graph = base_graph("08_精准参考文生图", "仅 V4.5。精准参考图片接在模型与文生图采样器之间，且不能与 Vibe 同时使用。", terminal_mode)
    model, pos, neg, core, adv = add_common(graph)
    image = graph.load_image(40, 490, "⑥ 选择精准参考图")
    reference = graph.custom("NAIPreciseReferenceApplyV2", 1230, 100, "⑦ 应用精准参考",
                             {"reference_type": "角色与风格", "strength": 1.0,
                              "fidelity": 1.0, "enabled": True}, (410, 280))
    graph.connect(model, 0, reference, "nai_pipe")
    graph.connect(image, 0, reference, "image")
    sampler = graph.custom("NAITextToImageSamplerV2", 1690, 190, "⑧ 精准参考文生图",
                           {"seed": 0, "image_count": 1, "max_anlas": 0.0}, (390, 330))
    connect_sampler(graph, sampler, reference, pos, neg, core, adv)
    preview = graph.preview(2130, 190, "⑨ 精准参考结果")
    graph.connect(sampler, 0, preview, "images")
    return graph


BUILDERS = [
    make_text_to_image,
    make_image_to_image,
    make_vibe_text,
    make_role_text,
    make_vibe_image,
    make_role_image,
    make_inpaint,
    make_precise_text,
]


def write_graph(path, graph):
    text = json.dumps(graph.data(), ensure_ascii=False, indent=2)
    if "?" in text or "\ufffd" in text:
        raise RuntimeError(f"工作流含编码损坏字符：{path}")
    path.write_text(text, encoding="utf-8")


def combine(graphs):
    result = Graph("00_按场景分类总工作流", "八种生成场景完全独立；只启用准备运行的那个红色预览节点。", 2)
    result.nodes = []
    result.links = []
    result.groups = []
    next_node_id = 1
    next_link_id = 1
    for index, source in enumerate(graphs):
        column = index % 2
        row = index // 2
        dx, dy = column * 2700, row * 980
        node_map, link_map = {}, {}
        for node in source.nodes:
            copied = deepcopy(node)
            node_map[node["id"]] = next_node_id
            copied["id"] = next_node_id
            copied["pos"] = [node["pos"][0] + dx, node["pos"][1] + dy]
            if copied["type"] == "PreviewImage":
                copied["mode"] = 2
                copied["title"] += "（默认禁用，运行此区时启用）"
                copied["color"] = "#682d38"
                copied["bgcolor"] = "#2b171b"
            result.nodes.append(copied)
            next_node_id += 1
        for link in source.links:
            link_map[link[0]] = next_link_id
            next_link_id += 1
        for node in result.nodes[-len(source.nodes):]:
            for item in node.get("inputs", []):
                if item.get("link") in link_map:
                    item["link"] = link_map[item["link"]]
            for output in node.get("outputs", []):
                if output.get("links"):
                    output["links"] = [link_map[value] for value in output["links"]]
        for link in source.links:
            result.links.append([link_map[link[0]], node_map[link[1]], link[2],
                                 node_map[link[3]], link[4], link[5]])
        result.groups.append({
            "id": index + 1, "title": source.name,
            "bounding": [dx, dy, 2550, 900],
            "color": ["#4f6f8f", "#4d7b64", "#755486", "#777142"][index % 4],
            "font_size": 26, "flags": {},
        })
    result.next_id = next_node_id
    result.next_link = next_link_id
    return result


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    standalone = [builder(0) for builder in BUILDERS]
    for graph in standalone:
        write_graph(OUT_DIR / f"{graph.name}.json", graph)
    gallery = combine(standalone)
    write_graph(GALLERY, gallery)
    guide = """# NovelAI GENYTOOLS 按场景分类工作流

## 文件说明

- `00_按场景分类总工作流`：八个独立区域放在同一画布中，红色预览节点默认禁用，避免一次运行多个付费请求。
- `01_基础文生图`：模型 → 正负提示词 → 参数 → 文生图采样器。
- `02_基础图生图`：在基础管线中增加输入图片、Strength、Noise 和尺寸策略。
- `03_风格参考文生图`：本地 Vibe 像 LoRA 一样串在模型与文生图采样器之间。
- `04_角色分区文生图`：V4/V4.5 角色卡、正负提示词及 5×5/AI 自动位置。
- `05_风格参考图生图`：输入图片与本地 Vibe 同时控制生成。
- `06_角色分区图生图`：输入图片与角色分区同时控制生成。
- `07_局部重绘`：IMAGE + MASK，白色遮罩区域重绘。
- `08_精准参考文生图`：V4.5 精准参考；不能与 Vibe 同时使用。

## 安全运行

独立工作流可以直接排队。总工作流中请只启用一个红色 Preview Image 节点，再运行队列。`最大Anlas=0` 表示不限额；需要费用保护时填写正数。

## 风格参考文件

示例预选本机已有的 `7c5503-2c21b2.naiv4vibe`。也可以在 Vibe 节点上传或改选其他 `.naiv4vibe/.naiv4vibeBundle`。
"""
    if "?" in guide or "\ufffd" in guide:
        raise RuntimeError("说明文件含编码损坏字符")
    GUIDE.write_text(guide, encoding="utf-8")
    print(f"standalone={len(standalone)} gallery_nodes={len(gallery.nodes)} gallery_links={len(gallery.links)}")


if __name__ == "__main__":
    main()
