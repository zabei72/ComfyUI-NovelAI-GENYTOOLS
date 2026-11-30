// NAI 风格预设（浪白）：在节点上直接显示该风格的预览图，跟软件里一样。
// 数据来自 /nai_style/images?preset=<分组 / 名称>，图片由 /nai_style/file 提供。

import { app } from "../../../scripts/app.js";

const EXT_NAME = "NAIStylePreset.Preview";
const ROUTE = "/nai_style/images";

function hint(text, color) {
  const div = document.createElement("div");
  div.textContent = text;
  div.style.cssText =
    "grid-column:1/-1;padding:6px;font-size:11px;line-height:1.4;opacity:.75;" +
    (color ? `color:${color};` : "");
  return div;
}

async function refresh(node) {
  const box = node.__stylePreview;
  if (!box) return;
  const widget = node.widgets?.find((w) => w.name === "风格");
  const label = widget?.value ?? "";

  if (box.__label === label && box.__loaded) return;
  box.__label = label;
  box.__loaded = false;
  box.innerHTML = "";

  if (!label || label.startsWith("（")) {
    box.appendChild(hint("没有可显示的预览图"));
    return;
  }

  try {
    const response = await fetch(`${ROUTE}?preset=${encodeURIComponent(label)}`);
    const data = await response.json();
    box.__loaded = true;

    if (!data.images || data.images.length === 0) {
      box.appendChild(hint("这条风格还没有预览图\n（在软件里「新增预览图」即可）"));
      return;
    }

    for (const item of data.images) {
      const cell = document.createElement("div");
      cell.style.cssText =
        "position:relative;aspect-ratio:1/1;overflow:hidden;background:#101010;border-radius:5px;";

      const image = document.createElement("img");
      image.src = item.url;
      image.title = `${item.name}\n点击放大`;
      image.loading = "lazy";
      image.style.cssText =
        "width:100%;height:100%;object-fit:cover;display:block;cursor:zoom-in;transition:transform .15s;";
      image.onmouseenter = () => (image.style.transform = "scale(1.06)");
      image.onmouseleave = () => (image.style.transform = "scale(1)");
      image.onclick = (event) => {
        event.stopPropagation();
        window.open(item.url, "_blank");
      };

      cell.appendChild(image);
      box.appendChild(cell);
    }
  } catch (error) {
    box.appendChild(hint("读取预览失败，检查 ComfyUI 控制台", "#ff7b7b"));
    console.warn("[NAI风格] 预览读取失败", error);
  }
}

function attach(node) {
  if (node.__stylePreview) {
    setTimeout(() => refresh(node), 60);
    return;
  }

  const box = document.createElement("div");
  box.style.cssText =
    "display:grid;grid-template-columns:repeat(3,1fr);gap:4px;width:100%;" +
    "padding:4px;box-sizing:border-box;max-height:260px;overflow:auto;";
  node.__stylePreview = box;

  let added = false;
  try {
    if (typeof node.addDOMWidget === "function") {
      node.addDOMWidget("style_preview", "preview", box, { serialize: false });
      added = true;
    }
  } catch (error) {
    console.warn("[NAI风格] addDOMWidget 失败", error);
  }

  if (!added) {
    // 老前端没有 DOM widget：挂到节点下方，仍能看
    box.style.background = "#1b1b1b";
    box.style.borderRadius = "6px";
    box.style.margin = "4px";
    document.body.appendChild(box);
  }

  const widget = node.widgets?.find((w) => w.name === "风格");
  if (widget) {
    const original = widget.callback;
    widget.callback = function (...args) {
      const result = original?.apply(this, args);
      setTimeout(() => refresh(node), 30);
      return result;
    };
  }

  if (typeof node.onWidgetChanged === "function") {
    const originalChanged = node.onWidgetChanged;
    node.onWidgetChanged = function (name, value, ...rest) {
      const result = originalChanged?.apply(this, [name, value, ...rest]);
      if (name === "风格") setTimeout(() => refresh(node), 30);
      return result;
    };
  }

  if (node.size && node.size[1] < 360) node.setSize?.([Math.max(node.size[0], 430), 380]);
  setTimeout(() => refresh(node), 60);
}

app.registerExtension({
  name: EXT_NAME,
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== "NAIStylePreset") return;

    const onCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const result = onCreated?.apply(this, arguments);
      attach(this);
      return result;
    };

    const onConfigure = nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure = function () {
      const result = onConfigure?.apply(this, arguments);
      setTimeout(() => refresh(this), 120);
      return result;
    };
  },
  async nodeCreated(node) {
    if (node.comfyClass !== "NAIStylePreset") return;
    attach(node);
  },
});
