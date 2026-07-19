from __future__ import annotations
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "examples" / "NovelAI_全功能总览_带注释.json"
GUIDE = ROOT / "examples" / "NovelAI_全功能总览_使用说明.md"

spec = importlib.util.spec_from_file_location(
    "nai_all_features_builder", ROOT / "__init__.py",
    submodule_search_locations=[str(ROOT)])
pkg = importlib.util.module_from_spec(spec)
sys.modules["nai_all_features_builder"] = pkg
spec.loader.exec_module(pkg)

nodes, links, groups = [], [], []
next_id, next_link = 1, 1

def new_id():
    global next_id
    value = next_id
    next_id += 1
    return value

def default(spec):
    desc = spec[0] if isinstance(spec, tuple) else spec
    opts = spec[1] if isinstance(spec, tuple) and len(spec) > 1 and isinstance(spec[1], dict) else {}
    if "default" in opts:
        return opts["default"]
    if isinstance(desc, (list, tuple)):
        return desc[0] if desc else ""
    return {"STRING": "", "INT": 0, "FLOAT": 0.0, "BOOLEAN": False}.get(desc)

def custom(kind, x, y, title, values=None, size=(370, None)):
    cls = pkg.NODE_CLASS_MAPPINGS[kind]
    schema = cls.INPUT_TYPES()
    ins, widgets, widget_names = [], [], []
    for section in ("required", "optional"):
        for name, spec_value in schema.get(section, {}).items():
            desc = spec_value[0] if isinstance(spec_value, tuple) else spec_value
            if isinstance(desc, (list, tuple)):
                ins.append({"name": name, "localized_name": name, "type": "COMBO",
                            "widget": {"name": name}, "link": None})
                widgets.append(default(spec_value)); widget_names.append(name)
            elif desc in ("STRING", "INT", "FLOAT", "BOOLEAN"):
                ins.append({"name": name, "localized_name": name, "type": desc,
                            "widget": {"name": name}, "link": None})
                widgets.append(default(spec_value)); widget_names.append(name)
            else:
                item = {"name": name, "localized_name": name, "type": desc, "link": None}
                if section == "optional":
                    item["shape"] = 7
                ins.append(item)
    for name, value in (values or {}).items():
        widgets[widget_names.index(name)] = value
    types = list(getattr(cls, "RETURN_TYPES", ()))
    names = list(getattr(cls, "RETURN_NAMES", ()))
    outs = [{"name": names[i] if i < len(names) else t,
             "localized_name": names[i] if i < len(names) else t,
             "type": t, "links": None, "slot_index": i} for i, t in enumerate(types)]
    node = {"id": new_id(), "type": kind, "pos": [x, y],
            "size": [size[0], size[1] or max(100, 60 + len(ins) * 30)],
            "flags": {}, "order": len(nodes), "mode": 0,
            "inputs": ins, "outputs": outs, "title": title,
            "properties": {"Node name for S&R": kind, "codex_all_features": True},
            "widgets_values": widgets}
    nodes.append(node)
    return node

def note(x, y, w, h, title, text):
    node = {"id": new_id(), "type": "MarkdownNote", "pos": [x, y],
            "size": [w, h], "flags": {}, "order": len(nodes), "mode": 0,
            "inputs": [], "outputs": [], "title": title,
            "properties": {"text": text, "codex_all_features": True},
            "widgets_values": [text], "color": "#49371f", "bgcolor": "#21190f"}
    nodes.append(node)
    return node

def load_image(x, y, title, filename="input.png"):
    node = {"id": new_id(), "type": "LoadImage", "pos": [x, y],
            "size": [330, 330], "flags": {}, "order": len(nodes), "mode": 0,
            "inputs": [
                {"name": "image", "type": "COMBO", "widget": {"name": "image"}, "link": None},
                {"name": "upload", "type": "IMAGEUPLOAD", "widget": {"name": "upload"}, "link": None}],
            "outputs": [
                {"name": "IMAGE", "type": "IMAGE", "links": None, "slot_index": 0},
                {"name": "MASK", "type": "MASK", "links": None, "slot_index": 1}],
            "title": title, "properties": {"Node name for S&R": "LoadImage"},
            "widgets_values": [filename, "image"]}
    nodes.append(node)
    return node

def terminal(x, y, title, text=False):
    kind, input_name, input_type = ("PreviewAny", "source", "*") if text else ("PreviewImage", "images", "IMAGE")
    node = {"id": new_id(), "type": kind, "pos": [x, y],
            "size": [320, 130 if text else 230], "flags": {}, "order": len(nodes),
            "mode": 2, "inputs": [{"name": input_name, "type": input_type, "link": None}],
            "outputs": [], "title": "??????" + title,
            "properties": {"Node name for S&R": kind, "codex_all_features": True},
            "widgets_values": [], "color": "#682d38", "bgcolor": "#2b171b"}
    nodes.append(node)
    return node

def idx(items, name):
    for i, item in enumerate(items):
        if item["name"] == name:
            return i
    raise KeyError(name)

def connect(a, out_index, b, input_name):
    global next_link
    i = idx(b["inputs"], input_name)
    b["inputs"][i]["link"] = next_link
    output = a["outputs"][out_index]
    output["links"] = (output.get("links") or []) + [next_link]
    links.append([next_link, a["id"], out_index, b["id"], i, output["type"]])
    next_link += 1

def group(number, title, box, color):
    groups.append({"id": number, "title": title, "bounding": box,
                   "color": color, "font_size": 24, "flags": {}})

def common(sampler, pipe_node, pipe_output=0):
    connect(pipe_node, pipe_output, sampler, "nai_pipe")
    connect(pos_proc, 0, sampler, "positive")
    connect(neg_proc, 0, sampler, "negative")
    connect(core, 0, sampler, "core_settings")
    connect(advanced, 0, sampler, "advanced_settings")

group(1, "? ???????", [0, 0, 760, 900], "#4f6f8f")
note(25, 25, 710, 330, "????", """# NovelAI ?????

- ??? ? NovelAI ?? Persistent API API 凭证?
- ????????? Never??????????? API?
- ???????????? Always???????
- Vibe ????????
- ?? Anlas ? 0 ????????????????
- ??????? API 凭证?""")
model = custom("NAIModelLoaderV2", 40, 400, "????????", {"model": "V4.5 ???"}, (360, 190))
note(420, 400, 300, 280, "????", """V4.5??????????
V4??????Vibe
V3?SMEA?????

????? NAI_PIPE??? Checkpoint Loader?""")

group(2, "? ??????? ? ?? ? ??", [790, 0, 1480, 900], "#4d7b64")
note(815, 25, 1420, 130, "?????", "?????????????????????????? Prompt Chunks??? Seed ?????????")
pa = custom("NAIPositivePromptV2", 820, 190, "????? A", {"text": "2girls, outdoors, detailed eyes"}, (350, 180))
pb = custom("NAIPositivePromptV2", 820, 410, "????? B", {"text": "detailed background, cinematic lighting"}, (350, 180))
pj = custom("NAIPositivePromptJoinV2", 1200, 230, "????", {"separator": ", "}, (330, 180))
pos_proc = custom("NAIPositivePromptProcessorV2", 1570, 220, "?????", {"chunks_json": "{}", "seed": 0, "render_text": ""}, (350, 270))
connect(pa, 0, pj, "a"); connect(pb, 0, pj, "b"); connect(pj, 0, pos_proc, "prompt")
na = custom("NAINegativePromptV2", 1200, 500, "????? A", {"text": "bad anatomy, bad hands, extra fingers"}, (330, 170))
nb = custom("NAINegativePromptV2", 1200, 700, "????? B", {"text": "text, watermark, lowres"}, (330, 150))
nj = custom("NAINegativePromptJoinV2", 1570, 560, "????", {"separator": ", "}, (340, 180))
neg_proc = custom("NAINegativePromptProcessorV2", 1940, 530, "?????", {"chunks_json": "{}", "seed": 0, "render_text": ""}, (300, 270))
connect(na, 0, nj, "a"); connect(nb, 0, nj, "b"); connect(nj, 0, neg_proc, "prompt")

group(3, "? ?????????", [2300, 0, 820, 900], "#777142")
note(2325, 25, 770, 150, "????", "?????????Steps?Guidance???????????????? CFG?SMEA????????????????????")
core = custom("NAICoreSettingsV2", 2330, 210, "????",
              {"resolution": "???? 832?1216", "width": 832, "height": 1216,
               "steps": 23, "guidance": 5.0, "sampler": "??????",
               "noise_schedule": "???"}, (350, 340))
advanced = custom("NAIAdvancedSettingsV2", 2720, 210, "????",
                  {"cfg_rescale": 0.0, "cfg_delay": 0.0, "decrisper": False,
                   "smea_mode": "??", "dynamic_thresholding": False,
                   "add_quality_tags": True, "uc_preset": "???",
                   "model_mode": "??", "normalize_vibes": True, "image_format": "png"},
                  (350, 420))

group(4, "? ?????Vibe?????", [3150, 0, 2100, 900], "#755486")
image = load_image(3180, 25, "?????????")
roles_data = json.dumps([
    {"name": "?? 1", "positive": "girl, black hair, blue eyes", "negative": "blonde hair", "enabled": True, "ai_choice": False, "row": 2, "col": 1},
    {"name": "?? 2", "positive": "girl, blonde hair, green eyes", "negative": "black hair", "enabled": True, "ai_choice": False, "row": 2, "col": 3}], ensure_ascii=False, separators=(",", ":"))
roles = custom("NAICharacterRegionEditorV2", 3550, 25, "?????????? 6 ??", {"roles_json": roles_data}, (500, 650))
connect(model, 0, roles, "nai_pipe"); connect(core, 0, roles, "core_settings")
vibe_file = custom("NAIVibeFileLoaderV2", 4080, 25, "Vibe ????", {"bundle_item": "??", "information_extracted": 1.0, "strength": 0.6, "enabled": True}, (380, 320))
connect(model, 0, vibe_file, "nai_pipe")
image_vibe = custom("NAIImageVibeEncoderV2", 4080, 390, "?? Vibe ??", {"information_extracted": 1.0, "strength": 0.6, "use_cache": True}, (380, 260))
connect(model, 0, image_vibe, "nai_pipe"); connect(image, 0, image_vibe, "image"); connect(image, 1, image_vibe, "mask")
precise = custom("NAIPreciseReferenceApplyV2", 4500, 25, "?????? V4.5?", {"reference_type": "?????", "strength": 1.0, "fidelity": 1.0, "enabled": True}, (390, 270))
connect(model, 0, precise, "nai_pipe"); connect(image, 0, precise, "image")
note(4500, 340, 700, 310, "??????", """?????V4/V4.5??? 6 ??
Vibe ???naiv4vibe ? naiv4vibeBundle?
?? Vibe?????????
?????? V4.5?
Vibe ???????????????""")

group(5, "? ???????", [0, 940, 5250, 820], "#4f687f")
note(25, 970, 1130, 120, "????", "????????????????????????????? 1?6????????????")
branches = [("???????", roles, 40), ("Vibe ?????", vibe_file, 1330),
            ("?? Vibe ???", image_vibe, 2620), ("???????", precise, 3910)]
for label, pipe, x in branches:
    sampler = custom("NAITextToImageSamplerV2", x, 1140, label,
                     {"seed": 0, "image_count": 1, "max_anlas": 0.0}, (390, 330))
    common(sampler, pipe)
    preview = terminal(x + 430, 1140, label + "??")
    connect(sampler, 0, preview, "images")

group(6, "? ????????", [0, 1800, 2500, 900], "#49738a")
note(25, 1830, 1150, 150, "????Inpaint", "?????????? MASK ????????????????????? ComfyUI ?????????")
img2img = custom("NAIImageToImageSamplerV2", 40, 2030, "??????",
                 {"seed": 0, "image_count": 1, "max_anlas": 0.0, "strength": 0.7,
                  "noise": 0.0, "size_mode": "??????"}, (410, 430))
common(img2img, model); connect(image, 0, img2img, "image")
p = terminal(490, 2030, "?????"); connect(img2img, 0, p, "images")
inpaint = custom("NAIInpaintSamplerV2", 900, 2030, "???????",
                 {"seed": 0, "image_count": 1, "max_anlas": 0.0,
                  "strength": 1.0, "noise": 0.0, "add_original_image": True,
                   "mask_expand": 0, "mask_feather": 20, "edge_protection": True}, (410, 430))
common(inpaint, model); connect(image, 0, inpaint, "image"); connect(image, 1, inpaint, "mask")
p = terminal(1350, 2030, "??????"); connect(inpaint, 0, p, "images")
note(1730, 2030, 700, 360, "??", "???????? Strength?????????V4.5 Inpaint ??????? Inpainting ???")

group(7, "? Enhance ? Variations", [2530, 1800, 1260, 900], "#7b653d")
enhance = custom("NAIEnhanceModularV2", 2570, 1900, "Enhance ??",
                 {"mode": "????", "magnitude": 2, "strength": 0.5, "noise": 0.0,
                  "upscale_percent": 100, "seed": 0, "max_anlas": 0.0}, (420, 470))
common(enhance, model); connect(image, 0, enhance, "image")
p = terminal(3030, 1900, "Enhance ??"); connect(enhance, 0, p, "images")
variations = custom("NAIVariationsModularV2", 2570, 2420, "Variations ????",
                    {"variation_count": 2, "strength": 0.7, "noise": 0.0,
                     "seed": 0, "max_anlas": 0.0}, (420, 350))
common(variations, model); connect(image, 0, variations, "image")
p = terminal(3030, 2420, "Variations ??"); connect(variations, 0, p, "images")

group(8, "? ????", [3820, 1800, 1430, 900], "#755a45")
large = load_image(3850, 1870, "??????????", "locally_upscaled.png")
tiled = custom("NAIModularTiledRefineV2", 4220, 1870, "NAI ????",
               {"tile_width": 0, "tile_height": 0, "overlap_x": 128, "overlap_y": 128,
                "blend_width": 64, "strength": 0.28, "noise": 0.0, "seed": 0,
                "chroma_cleanup": 0.65, "use_cache": True, "cache_max_gb": 10}, (430, 590))
connect(image, 0, tiled, "source_image"); connect(large, 0, tiled, "upscaled_image")
connect(roles, 0, tiled, "nai_pipe"); connect(pos_proc, 0, tiled, "positive")
connect(neg_proc, 0, tiled, "negative"); connect(core, 0, tiled, "core_settings")
connect(advanced, 0, tiled, "advanced_settings")
p = terminal(4690, 1870, "??????"); connect(tiled, 0, p, "images")
note(3850, 2470, 1340, 180, "????", "????? source_image??????? upscaled_image??? 128px ???64px ?????? Noise???????????")

group(9, "? Director Tools", [0, 2750, 3320, 1080], "#765052")
note(25, 2780, 3240, 130, "Director ????", "????????????????????????????????????")
directors = [
    ("NAIRemoveBackgroundV2", "????", {}, 40, 2960, 2),
    ("NAIDeclutterV2", "????", {"keep_text_bubbles": False}, 840, 2960, 0),
    ("NAILineArtV2", "????", {}, 1640, 2960, 0),
    ("NAISketchV2", "????", {}, 2440, 2960, 0),
    ("NAIColorizeV2", "????", {"prompt": "soft anime colors", "defry": 0}, 440, 3370, 0),
    ("NAIEmotionV2", "????", {"emotion": "??", "emotion_level": 2, "extra_prompt": ""}, 1240, 3370, 0)]
for kind, label, vals, x, y, out_slot in directors:
    tool = custom(kind, x, y, label, vals, (360, 260))
    connect(image, 0, tool, "image")
    p = terminal(x + 390, y, label + "??")
    connect(tool, out_slot, p, "images")

group(10, "? ?????????????", [3350, 2750, 1900, 1080], "#4c6875")
upscale = custom("NAIOfficialUpscaleV2", 3380, 2960, "?? 2?/4? ??", {"scale": "2?"}, (390, 180))
connect(image, 0, upscale, "image"); p = terminal(3810, 2960, "??????"); connect(upscale, 0, p, "images")
tags = custom("NAITagSuggestionsV2", 3380, 3270, "??????", {"prompt": "1girl", "limit": 20}, (390, 220))
connect(model, 0, tags, "nai_pipe"); p = terminal(3810, 3270, "??????", True); connect(tags, 0, p, "source")
meta = custom("NAIImageMetadataReaderV2", 4260, 2960, "PNG ?????", {"image_path": ""}, (420, 180))
p = terminal(4720, 2960, "??? JSON", True); connect(meta, 2, p, "source")
note(4260, 3270, 930, 350, "????", "?????? 2?/4???????????????????? NovelAI PNG ??????????????????????")

graph = {"id": "novelai-2-0-1-all-features-annotated", "revision": 0,
         "last_node_id": next_id - 1, "last_link_id": next_link - 1,
         "nodes": nodes, "links": links, "groups": groups, "config": {},
         "extra": {"ds": {"scale": 0.25, "offset": [80, 60]},
                   "workflowInfo": {"name": "NovelAI 2.0.1 ??????????",
                                    "description": "?????? Never?????????"},
                   "frontendVersion": "1.45.20"}, "version": 0.4}
OUT.write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")

GUIDE.write_text("""# NovelAI 2.0.1 ????????

## ????
- API 凭证 ?? ComfyUI ??????????????
- ???? Preview ???? Never?
- ?????????????????????????
- ?? Anlas ? 0 ???????????????

## ???
1. ??????
2. ?????????Prompt Chunks??????????
3. ??/???????
4. ?????Vibe ????? Vibe??????
5. ????????
6. ???? Inpaint?
7. Enhance ? Variations?
8. ?????
9. Director Tools?
10. ??????????PNG ??????

## ??
- Vibe ????????
- ??????? V4/V4.5????????
- ??????? V4.5?
- Inpaint ????????????
""", encoding="utf-8")
print("workflow", OUT)
print("guide", GUIDE)
print("nodes", len(nodes), "links", len(links), "groups", len(groups))
from repair_all_features_workflow_utf8 import repair

repair(OUT, GUIDE)
