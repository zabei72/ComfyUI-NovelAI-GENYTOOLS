import { app } from "../../../scripts/app.js";
import { api } from "../../../scripts/api.js";

const TOKEN_SETTING = "NovelAI.ModularV2.PersistentToken";
let syncing = false;

async function syncToken(value) {
    if (syncing) return;
    syncing = true;
    try {
        await api.fetchApi("/novelai_tiled_upscale/token", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ token: typeof value === "string" ? value.trim() : "" }),
        });
    } finally {
        syncing = false;
    }
}

function readTokenSetting() {
    if (app.extensionManager?.setting) return app.extensionManager.setting.get(TOKEN_SETTING) ?? "";
    return app.ui?.settings?.getSettingValue(TOKEN_SETTING, "") ?? "";
}

function widget(node, name) {
    return (node.widgets ?? []).find((item) => item.name === name);
}

function hideWidget(item) {
    if (!item) return;
    item.type = "hidden";
    item.computeSize = () => [0, -4];
    item.draw = () => {};
}

async function refreshBalance(node, statusWidget) {
    statusWidget.value = "正在刷新积分…";
    node.setDirtyCanvas(true, true);
    try {
        const response = await api.fetchApi("/novelai_v2/account");
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "读取失败");
        statusWidget.value = data.summary || "积分信息不可用";
    } catch (error) {
        statusWidget.value = `积分读取失败：${error.message}`;
    }
    node.setDirtyCanvas(true, true);
}

function setupModelCard(node) {
    const status = node.addWidget("text", "积分与订阅", "点击刷新", () => {}, { serialize: false });
    status.disabled = true;
    node.addWidget("button", "刷新积分", null, () => refreshBalance(node, status), { serialize: false });
    setTimeout(() => refreshBalance(node, status), 100);
}

const PRESET_SIZES = {
    "小型竖图 512×768": [512, 768], "小型横图 768×512": [768, 512],
    "普通竖图 832×1216": [832, 1216], "普通横图 1216×832": [1216, 832],
    "普通方图 1024×1024": [1024, 1024], "大型竖图 1024×1536": [1024, 1536],
    "大型横图 1536×1024": [1536, 1024],
};

function linkedCoreSize(node) {
    const input = (node.inputs ?? []).find((item) => item.name === "core_settings");
    if (!input?.link) return null;
    const link = app.graph?.links?.[input.link];
    const origin = link ? app.graph.getNodeById(link.origin_id) : null;
    if (!origin) return null;
    const resolution = widget(origin, "resolution")?.value;
    if (PRESET_SIZES[resolution]) return PRESET_SIZES[resolution];
    return [Number(widget(origin, "width")?.value || 1024), Number(widget(origin, "height")?.value || 1024)];
}

function defaultRole(index) {
    return { name: `角色 ${index + 1}`, positive: "", negative: "", enabled: true,
             ai_choice: true, row: 2, col: 2 };
}

function setupCharacterEditor(node) {
    const storage = widget(node, "roles_json");
    if (!storage || typeof document === "undefined" || !node.addDOMWidget) return;
    hideWidget(storage);
    let roles = [];
    try { roles = JSON.parse(storage.value || "[]"); } catch (_) { roles = []; }

    const root = document.createElement("div");
    root.className = "nai-role-editor";
    root.style.cssText = "box-sizing:border-box;height:420px;min-height:260px;max-height:740px;padding:8px;background:#191919;border:0;outline:0;border-radius:7px;color:#ddd;font:12px sans-serif;overflow-y:scroll;overflow-x:hidden;overscroll-behavior:contain;touch-action:pan-y;scrollbar-gutter:stable;pointer-events:auto;";
    root.tabIndex = 0;
    const header = document.createElement("div");
    header.style.cssText = "position:sticky;top:-8px;z-index:3;display:flex;gap:6px;align-items:center;margin:-8px -8px 6px;padding:8px;background:#191919;border-bottom:1px solid #444;";
    const title = document.createElement("b");
    const add = document.createElement("button");
    add.textContent = "＋ 添加角色";
    let editorScale = 1;
    const controls = document.createElement("span");
    let viewportHeight = 420;
    controls.style.cssText = "display:inline-flex;gap:3px;align-items:center;margin-left:auto;";
    function control(text, tooltip, action) {
        const button = document.createElement("button");
        button.textContent = text; button.title = tooltip;
        button.onclick = event => { event.stopPropagation(); action(); };
        return button;
    }
    const zoomLabel = document.createElement("span");
    zoomLabel.style.cssText = "min-width:36px;text-align:center;color:#aaa;";
    const frameDown = control("\u6846\u2212", "\u7f29\u5c0f\u7f16\u8f91\u5668\u53ef\u89c6\u9ad8\u5ea6", () => resizeFrame(-120));
    const frameUp = control("\u6846+", "\u653e\u5927\u7f16\u8f91\u5668\u53ef\u89c6\u9ad8\u5ea6", () => resizeFrame(120));
    const zoomDown = control("\u2212", "\u7f29\u5c0f\u89d2\u8272\u5361\u5185\u5bb9", () => setEditorScale(editorScale - 0.1));
    const zoomUp = control("+", "\u653e\u5927\u89d2\u8272\u5361\u5185\u5bb9", () => setEditorScale(editorScale + 0.1));
    controls.append(frameDown, frameUp, zoomDown, zoomLabel, zoomUp);
    header.append(title, controls, add);
    const cards = document.createElement("div");
    root.append(header, cards);
    node.addDOMWidget("角色分区", "div", root, { serialize: false, hideOnZoom: false });

    function setEditorScale(value) {
        editorScale = Math.max(0.6, Math.min(1.6, Math.round(value * 10) / 10));
        cards.style.zoom = String(editorScale);
        zoomLabel.textContent = `${Math.round(editorScale * 100)}%`;
    }

    function updateViewport() {
        viewportHeight = Math.max(260, Math.min(740, viewportHeight));
        root.style.height = `${viewportHeight}px`;
    }

    function resizeFrame(delta) {
        const width = Math.max(390, Number(node.size?.[0] || 390));
        const previous = viewportHeight;
        viewportHeight = Math.max(260, Math.min(740, viewportHeight + delta));
        const applied = viewportHeight - previous;
        const height = Math.max(380, Number(node.size?.[1] || 500) + applied);
        node.setSize([width, height]);
        updateViewport();
    }

for (const eventName of ["pointerdown", "mousedown", "mouseup", "click", "dblclick"]) {
        root.addEventListener(eventName, event => event.stopPropagation());
    }

    function handleEditorWheel(event) {
        const path = typeof event.composedPath === "function" ? event.composedPath() : [];
        if (!path.includes(root) && !root.contains(event.target)) return;
        event.preventDefault();
        event.stopPropagation();
        event.stopImmediatePropagation?.();
        if (event.ctrlKey) {
            setEditorScale(editorScale + (event.deltaY < 0 ? 0.1 : -0.1));
            return;
        }
        const multiplier = event.deltaMode === 1 ? 24 : (event.deltaMode === 2 ? root.clientHeight : 1);
        const maximum = Math.max(0, root.scrollHeight - root.clientHeight);
        root.scrollTop = Math.max(0, Math.min(maximum, root.scrollTop + event.deltaY * multiplier));
    }
    // ComfyUI's modern canvas consumes wheel events in its capture phase for
    // graph zooming. Capture first at window level, but only for this editor.
    window.addEventListener("wheel", handleEditorWheel, { capture: true, passive: false });
    root.addEventListener("keydown", event => {
        if (event.target !== root) return;
        const amount = event.key === "PageDown" ? root.clientHeight * 0.8
            : event.key === "PageUp" ? -root.clientHeight * 0.8
            : event.key === "ArrowDown" ? 36
            : event.key === "ArrowUp" ? -36 : 0;
        if (!amount) return;
        event.preventDefault();
        root.scrollTop += amount;
    });
    setEditorScale(1);

    function persist() {
        storage.value = JSON.stringify(roles);
        storage.callback?.(storage.value);
        node.setDirtyCanvas(true, true);
    }

    function move(index, delta) {
        const target = index + delta;
        if (target < 0 || target >= roles.length) return;
        [roles[index], roles[target]] = [roles[target], roles[index]];
        render(); persist();
    }

    function gridFor(role) {
        const wrap = document.createElement("div");
        wrap.style.cssText = "margin:6px auto;display:grid;grid-template-columns:repeat(5,1fr);grid-template-rows:repeat(5,1fr);gap:2px;border:1px solid #777;padding:3px;background:#111;max-width:230px;";
        const size = linkedCoreSize(node) || [1, 1];
        wrap.style.aspectRatio = `${size[0]} / ${size[1]}`;
        wrap.title = linkedCoreSize(node) ? `目标画布 ${size[0]}×${size[1]}` : "等待连接核心参数，当前使用1:1预览";
        for (let row = 0; row < 5; row++) for (let col = 0; col < 5; col++) {
            const cell = document.createElement("button");
            const selected = row === Number(role.row) && col === Number(role.col);
            cell.style.cssText = `min-width:0;min-height:12px;border:1px solid #555;border-radius:2px;background:${selected ? "#4f8cff" : "#292929"};cursor:pointer;`;
            cell.disabled = !!role.ai_choice;
            cell.title = `第${row + 1}行，第${col + 1}列；坐标 (${((col + .5) / 5).toFixed(1)}, ${((row + .5) / 5).toFixed(1)})`;
            cell.onclick = () => { role.row = row; role.col = col; render(); persist(); };
            wrap.append(cell);
        }
        return wrap;
    }

    function checkbox(label, checked, callback) {
        const holder = document.createElement("label");
        holder.style.cssText = "display:inline-flex;gap:5px;align-items:center;margin-right:12px;";
        const input = document.createElement("input");
        input.type = "checkbox"; input.checked = !!checked;
        input.onchange = () => callback(input.checked);
        holder.append(input, document.createTextNode(label));
        return holder;
    }

    function render() {
        const scrollTop = root.scrollTop;
        title.textContent = `角色分区（${roles.length}/6）`;
        add.disabled = roles.length >= 6;
        cards.replaceChildren();
        roles.forEach((role, index) => {
            const card = document.createElement("section");
            card.style.cssText = "padding:7px;margin-top:7px;border:1px solid #4b4b4b;border-radius:6px;background:#242424;";
            const bar = document.createElement("div");
            bar.style.cssText = "display:flex;gap:4px;align-items:center;";
            const name = document.createElement("b"); name.textContent = role.name || `角色 ${index + 1}`; name.style.flex = "1";
            for (const [text, action] of [["↑", () => move(index, -1)], ["↓", () => move(index, 1)],
                ["复制", () => { if (roles.length < 6) { roles.splice(index + 1, 0, JSON.parse(JSON.stringify(role))); render(); persist(); } }],
                ["删除", () => { roles.splice(index, 1); render(); persist(); }]]) {
                const button = document.createElement("button"); button.textContent = text; button.onclick = action; bar.append(button);
            }
            bar.prepend(name); card.append(bar);
            const pos = document.createElement("textarea");
            pos.placeholder = "角色正面提示词"; pos.value = role.positive || "";
            pos.style.cssText = "box-sizing:border-box;width:100%;min-height:54px;margin-top:6px;resize:vertical;background:#151515;color:#eee;border:1px solid #555;";
            pos.oninput = () => { role.positive = pos.value; persist(); };
            const neg = document.createElement("textarea");
            neg.placeholder = "角色负面提示词"; neg.value = role.negative || "";
            neg.style.cssText = pos.style.cssText;
            neg.oninput = () => { role.negative = neg.value; persist(); };
            const toggles = document.createElement("div"); toggles.style.marginTop = "5px";
            toggles.append(
                checkbox("启用", role.enabled !== false, value => { role.enabled = value; persist(); }),
                checkbox("由 AI 决定位置", role.ai_choice !== false, value => { role.ai_choice = value; render(); persist(); }),
            );
            card.append(pos, neg, toggles, gridFor(role)); cards.append(card);
        });
        const size = linkedCoreSize(node);
        if (!roles.length) {
            const empty = document.createElement("div");
            empty.textContent = "点击“添加角色”开始；V4/V4.5 最多支持 6 个角色。";
            empty.style.cssText = "padding:12px;color:#aaa;text-align:center;"; cards.append(empty);
        }
        requestAnimationFrame(() => { root.scrollTop = Math.min(scrollTop, Math.max(0, root.scrollHeight - root.clientHeight)); });
    }

    add.onclick = () => { if (roles.length < 6) { roles.push(defaultRole(roles.length)); render(); persist(); } };
    const originalResize = node.onResize;
    node.onResize = function(size) {
        originalResize?.call(this, size); updateViewport();
    };
    const originalRemoved = node.onRemoved;
    node.onRemoved = function(...args) {
        window.removeEventListener("wheel", handleEditorWheel, true);
        originalRemoved?.apply(this, args);
    };
    const originalDraw = node.onDrawForeground;
    let previousSize = "";
    node.onDrawForeground = function(ctx) {
        originalDraw?.call(this, ctx);
        const size = linkedCoreSize(node);
        const marker = size ? size.join("x") : "none";
        if (marker !== previousSize) { previousSize = marker; render(); }
    };
    setTimeout(() => {
        try { roles = JSON.parse(storage.value || "[]"); } catch (_) {}
        if (!node.__naiRoleEditorSized) {
            node.__naiRoleEditorSized = true;
            node.setSize([Math.max(node.size[0], 430), Math.max(node.size[1], 620)]);
        }
        updateViewport();
        render();
    }, 50);
}

async function refreshVibeFiles(node, selected = null) {
    const response = await api.fetchApi("/novelai_v2/vibes");
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "读取Vibe历史失败");
    const combo = widget(node, "vibe_file");
    const values = (data.files ?? []).map(item => item.name);
    if (!values.length) values.push("（请点击上传 Vibe 文件）");
    combo.options.values = values;
    combo.value = selected && values.includes(selected) ? selected : (values.includes(combo.value) ? combo.value : values[0]);
    node.setDirtyCanvas(true, true);
}

async function downloadVibe(url, filename) {
    const response = await api.fetchApi(url);
    if (!response.ok) {
        let message = "下载 Vibe 失败";
        try { message = (await response.json()).error || message; } catch (_) {}
        throw new Error(message);
    }
    const objectUrl = URL.createObjectURL(await response.blob());
    const anchor = document.createElement("a");
    anchor.href = objectUrl;
    anchor.download = filename || "vibe.naiv4vibe";
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}

function lastVibeDescriptor(node) {
    const output = node._naiLastVibeOutput ?? app.nodeOutputs?.[String(node.id)];
    return output?.vibe_files?.at?.(-1) ?? output?.vibe_files?.[output.vibe_files.length - 1] ?? null;
}

function setupVibeResultControls(node, paidAction = false) {
    if (node._naiVibeControlsInstalled) return;
    node._naiVibeControlsInstalled = true;
    const resetPaidState = () => {
        node._naiVibeBusy = false;
        const paid = widget(node, "paid_encode");
        const force = widget(node, "force_reencode");
        if (paid) paid.value = false;
        if (force) force.value = false;
        node.setDirtyCanvas(true, true);
    };
    const originalExecuted = node.onExecuted;
    node.onExecuted = function(output) {
        const result = originalExecuted?.apply(this, arguments);
        this._naiLastVibeOutput = output;
        resetPaidState();
        return result;
    };
    const errorHandler = event => {
        const detail = event?.detail ?? {};
        const failed = detail.node_id ?? detail.node ?? detail.display_node;
        if (event?.type === "execution_interrupted" || String(failed) === String(node.id)) resetPaidState();
    };
    api.addEventListener("execution_error", errorHandler);
    api.addEventListener("execution_interrupted", errorHandler);
    const originalRemoved = node.onRemoved;
    node.onRemoved = function() {
        api.removeEventListener("execution_error", errorHandler);
        api.removeEventListener("execution_interrupted", errorHandler);
        return originalRemoved?.apply(this, arguments);
    };
    if (paidAction) {
        const run = async force => {
            if (node._naiVibeBusy) return;
            node._naiVibeBusy = true;
            const paid = widget(node, "paid_encode");
            const forceWidget = widget(node, "force_reencode");
            try {
                const authorization = await api.fetchApi("/novelai_v2/vibes/authorize", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ node_id: String(node.id), force: Boolean(force) }),
                });
                const payload = await authorization.json();
                if (!authorization.ok) throw new Error(payload.error || "无法取得一次性付费授权");
                if (paid) paid.value = true;
                if (forceWidget) forceWidget.value = Boolean(force);
                node.setDirtyCanvas(true, true);
                // Newer ComfyUI resolves queuePrompt() with undefined on success.
                // A rejected promise is the only reliable queue failure signal.
                await app.queuePrompt(0, 1, [String(node.id)]);
            } catch (error) {
                api.fetchApi("/novelai_v2/vibes/authorize", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ node_id: String(node.id), action: "revoke" }),
                }).catch(() => {});

                resetPaidState();
                alert(`Vibe 编码未启动：${error.message || error}`);
            }
        };
        node.addWidget("button", "编码并加载 Vibe（预计 2 Anlas）", null, () => run(false), { serialize: false });
        node.addWidget("button", "强制重新编码（再次消耗 Anlas）", null, () => run(true), { serialize: false });
    }
    node.addWidget("button", "下载本次 Vibe 文件", null, () => {
        const descriptor = lastVibeDescriptor(node);
        if (!descriptor) { alert("请先成功编码或运行一次 Vibe 节点。"); return; }
        downloadVibe(descriptor.url, descriptor.filename).catch(error => alert(error.message));
    }, { serialize: false });
}

function setupVibeUpload(node) {
    node.addWidget("button", "上传 Vibe 文件", null, () => {
        const input = document.createElement("input");
        input.type = "file"; input.accept = ".naiv4vibe,.naiv4vibeBundle";
        input.onchange = async () => {
            const file = input.files?.[0]; if (!file) return;
            const form = new FormData(); form.append("file", file, file.name);
            const response = await api.fetchApi("/novelai_v2/vibes/upload", { method: "POST", body: form });
            const data = await response.json();
            if (!response.ok) { alert(`Vibe上传失败：${data.error || "未知错误"}`); return; }
            await refreshVibeFiles(node, data.name);
        };
        input.click();
    }, { serialize: false });
    node.addWidget("button", "刷新 Vibe 历史", null, () => refreshVibeFiles(node).catch(error => alert(error.message)), { serialize: false });
    node.addWidget("button", "下载所选 Vibe 文件", null, () => {
        const selected = widget(node, "vibe_file")?.value;
        if (!selected || selected.startsWith("（")) { alert("请先选择一个 Vibe 文件。"); return; }
        downloadVibe(`/novelai_v2/vibes/download?name=${encodeURIComponent(selected)}`, selected).catch(error => alert(error.message));
    }, { serialize: false });
}

app.registerExtension({
    name: "NovelAI.ModularV2",
    settings: [{
        id: TOKEN_SETTING,
        name: "NovelAI 2.0：Persistent API Token（仅保存在本机，不进入工作流）",
        type: "text", defaultValue: "",
        attrs: { type: "password", autocomplete: "off", spellcheck: false },
        onChange: value => syncToken(value),
    }],
    nodeCreated(node) {
        const type = node.comfyClass ?? node.type;
        if (type === "NAIModelLoaderV2") setupModelCard(node);
        if (type === "NAICharacterRegionEditorV2") setupCharacterEditor(node);
        if (type === "NAIVibeFileLoaderV2") setupVibeUpload(node);
        if (type === "NAIImageVibeEncoderV2") setupVibeResultControls(node, true);
        if (type === "NAIImageToVibeFileV2") setupVibeResultControls(node, true);
        if (type === "NAIVibeFileSaverV2") setupVibeResultControls(node, false);
    },
    async setup() { await syncToken(readTokenSetting()); },
});
