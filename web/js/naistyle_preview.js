// NAI 风格预设（浪白）：在节点上直接显示该风格的预览图，跟软件里一样。
// 数据来自 /nai_style/images?preset=<分组 / 名称>，图片由 /nai_style/file 提供。

import { app } from "../../../scripts/app.js";
import { api } from "../../../scripts/api.js";

const EXT_NAME = "NAIStylePreset.Preview";
const ROUTE = "/nai_style/images";

function hint(text, color) {
  const div = document.createElement("div");
  div.textContent = text;
  div.style.cssText =
    "grid-column:1/-1;padding:6px;font-size:11px;line-height:1.4;opacity:.78;white-space:pre-line;" +
    (color ? `color:${color};` : "");
  return div;
}

function getCurrentStyleLabel(node) {
  const widget = node?.widgets?.find((w) => w?.name === "风格");
  if (!widget) return "";
  return typeof widget.value === "string" ? widget.value : String(widget.value ?? "");
}

function ensureState(node) {
  if (!node.__stylePreviewState) {
    node.__stylePreviewState = {
      seq: 0,
      controller: null,
      renderedLabel: null,
      inFlightLabel: null,
      timer: null,
      pollId: null,
    };
  }
  return node.__stylePreviewState;
}

function scheduleRefresh(node, delay = 40, force = false) {
  if (!node) return;
  const state = ensureState(node);
  if (state.timer !== null) {
    clearTimeout(state.timer);
  }
  state.timer = setTimeout(() => {
    state.timer = null;
    refresh(node, force);
  }, delay);
}

async function refresh(node, force = false) {
  const box = node?.__stylePreview;
  if (!box) return;

  const state = ensureState(node);
  const label = getCurrentStyleLabel(node);

  if (!force && (state.renderedLabel === label || state.inFlightLabel === label)) {
    return;
  }

  state.seq += 1;
  const seq = state.seq;
  if (state.controller) {
    try {
      state.controller.abort();
    } catch (_) {}
    state.controller = null;
  }

  if (!label || label.startsWith("（")) {
    state.inFlightLabel = "";
    state.renderedLabel = label;
    box.style.gridTemplateColumns = "1fr";
    box.replaceChildren(hint("没有可显示的预览图"));
    return;
  }

  const controller = new AbortController();
  state.controller = controller;
  state.inFlightLabel = label;

  try {
    const response = await api.fetchApi(`${ROUTE}?preset=${encodeURIComponent(label)}`, {
      signal: controller.signal,
      cache: "no-store",
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }
    const data = await response.json();

    if (seq !== state.seq) return;
    if (getCurrentStyleLabel(node) !== label) return;

    const images = Array.isArray(data?.images) ? data.images : [];
    if (images.length === 0) {
      state.renderedLabel = label;
      state.inFlightLabel = "";
      state.controller = null;
      box.style.gridTemplateColumns = "1fr";
      box.replaceChildren(hint("这条风格还没有预览图\n（在软件里「新增预览图」即可）"));
      return;
    }

    const cols = Math.min(3, Math.max(1, images.length));
    box.style.gridTemplateColumns = `repeat(${cols}, minmax(0, 1fr))`;

    const cells = [];
    for (const item of images) {
      const cell = document.createElement("div");
      const singleStyle =
        images.length === 1 ? "max-width:132px;max-height:132px;margin:0 auto;width:100%;" : "width:100%;";
      cell.style.cssText =
        `position:relative;aspect-ratio:1/1;overflow:hidden;background:#101010;border-radius:5px;${singleStyle}`;

      const rawUrl = String(item?.url || "");
      const imgUrl = api.apiURL ? api.apiURL(rawUrl) : rawUrl;
      const image = document.createElement("img");
      image.loading = "eager";
      image.decoding = "async";
      image.src = imgUrl;
      image.title = `${item?.name || "preview"}\n点击放大`;
      image.style.cssText =
        "width:100%;height:100%;object-fit:cover;display:block;cursor:zoom-in;transition:transform .15s;";
      image.onmouseenter = () => (image.style.transform = "scale(1.06)");
      image.onmouseleave = () => (image.style.transform = "scale(1)");
      image.onclick = (event) => {
        event.stopPropagation();
        window.open(imgUrl, "_blank");
      };
      image.onerror = () => {
        const errHint = hint("图片加载失败", "#ff7b7b");
        errHint.style.fontSize = "10px";
        errHint.style.textAlign = "center";
        cell.replaceChildren(errHint);
      };

      cell.appendChild(image);
      cells.push(cell);
    }

    box.replaceChildren(...cells);
    state.renderedLabel = label;
    state.inFlightLabel = "";
    state.controller = null;
  } catch (error) {
    if (error?.name === "AbortError") {
      return;
    }
    if (seq !== state.seq) return;
    state.inFlightLabel = "";
    state.renderedLabel = null;
    state.controller = null;
    box.style.gridTemplateColumns = "1fr";
    box.replaceChildren(hint("读取预览失败，检查 ComfyUI 控制台", "#ff7b7b"));
    console.warn("[NAI风格] 预览读取失败", error);
  }
}

function attach(node) {
  if (!node) return;
  const state = ensureState(node);

  if (node.__stylePreview) {
    scheduleRefresh(node, 40);
    return;
  }

  const box = document.createElement("div");
  box.style.cssText =
    "display:grid;grid-template-columns:1fr;gap:4px;width:100%;min-height:96px;max-height:260px;" +
    "padding:4px;box-sizing:border-box;overflow:auto;";
  node.__stylePreview = box;

  let added = false;
  try {
    if (typeof node.addDOMWidget === "function") {
      node.addDOMWidget("style_preview", "div", box, {
        serialize: false,
        hideOnZoom: false,
        getMinHeight: () => 130,
      });
      added = true;
    }
  } catch (error) {
    console.warn("[NAI风格] addDOMWidget 失败", error);
  }

  if (!added && typeof document !== "undefined") {
    // 老前端没有 DOM widget：挂到节点下方，仍能看
    box.style.background = "#1b1b1b";
    box.style.borderRadius = "6px";
    box.style.margin = "4px";
    document.body.appendChild(box);
  }

  const widget = node.widgets?.find((w) => w?.name === "风格");
  if (widget && !widget._naiStyleWrapped) {
    const original = widget.callback;
    widget.callback = function (...args) {
      const result = original?.apply(this, args);
      scheduleRefresh(node, 20);
      return result;
    };
    widget._naiStyleWrapped = true;
  }

  if (!node._naiStyleWidgetChangedWrapped) {
    const originalChanged = typeof node.onWidgetChanged === "function" ? node.onWidgetChanged : null;
    node.onWidgetChanged = function (name, value, ...rest) {
      const result = originalChanged?.apply(this, [name, value, ...rest]);
      if (name === "风格") {
        scheduleRefresh(this, 20);
      }
      return result;
    };
    node._naiStyleWidgetChangedWrapped = true;
  }

  // Vue Nodes 2.0 切换下拉项可能绕过 widget.callback，轻量轮询值变化做最终兜底
  if (state.pollId === null) {
    state.pollId = setInterval(() => {
      if (!node.__stylePreview) return;
      const cur = getCurrentStyleLabel(node);
      if (cur !== state.renderedLabel && cur !== state.inFlightLabel) {
        scheduleRefresh(node, 20);
      }
    }, 250);
  }

  if (!node._naiStyleRemovedWrapped) {
    const originalRemoved = typeof node.onRemoved === "function" ? node.onRemoved : null;
    node.onRemoved = function (...args) {
      const st = this.__stylePreviewState;
      if (st) {
        if (st.pollId !== null) {
          clearInterval(st.pollId);
          st.pollId = null;
        }
        if (st.timer !== null) {
          clearTimeout(st.timer);
          st.timer = null;
        }
        if (st.controller) {
          try {
            st.controller.abort();
          } catch (_) {}
          st.controller = null;
        }
      }
      return originalRemoved?.apply(this, args);
    };
    node._naiStyleRemovedWrapped = true;
  }

  if (node.size && node.size[1] < 360) {
    node.setSize?.([Math.max(node.size[0], 430), 380]);
  }
  scheduleRefresh(node, 40);
}

app.registerExtension({
  name: EXT_NAME,
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== "NAIStylePreset") return;

    const onCreated = nodeType.prototype.onNodeCreated;
    if (!onCreated?._naiStyleCreatedWrapped) {
      const wrappedCreated = function () {
        const result = onCreated?.apply(this, arguments);
        attach(this);
        return result;
      };
      wrappedCreated._naiStyleCreatedWrapped = true;
      nodeType.prototype.onNodeCreated = wrappedCreated;
    }

    const onConfigure = nodeType.prototype.onConfigure;
    if (!onConfigure?._naiStyleConfiguredWrapped) {
      const wrappedConfigure = function () {
        const result = onConfigure?.apply(this, arguments);
        scheduleRefresh(this, 60);
        return result;
      };
      wrappedConfigure._naiStyleConfiguredWrapped = true;
      nodeType.prototype.onConfigure = wrappedConfigure;
    }
  },
  async nodeCreated(node) {
    if ((node.comfyClass ?? node.type) !== "NAIStylePreset") return;
    attach(node);
  },
});
