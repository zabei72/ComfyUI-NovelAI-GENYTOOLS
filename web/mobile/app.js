import { apiFetch, apiJson, appendTokenQuery, comfyViewUrl, postJson, setPinRequiredHandler, setStoredToken } from "./api.js";
import { renderGalleryTab } from "./gallery.js";
import { iconSvg } from "./icons.js";
import { openMetadataSheet } from "./meta_sheet.js";
import { renderMoreTab } from "./more.js";
import { renderNodeTreeTab } from "./node_tree.js";
import { findFirstNode, findNodeById, findNodes, setWidgetValue } from "./widgets_shared.js";
import { renderWorkbenchTab } from "./workbench.js";

const CLIENT_ID = `nai_mobile_${Math.random().toString(36).slice(2, 10)}`;

const BRANCH_NODE_MAP = {
    img2img: [32, 33, 617, 16],
    precise_ref: [20, 16],
    inpaint: [34, 35, 616, 16],
    vibe_img: [19, 16],
    official_up: [58, 59, 614],
    enhance: [37, 38],
};

let draftSaveTimer = null;
let uploadCallback = null;
let activePromptId = null;
let ws = null;
let wsRetryTimer = null;

const state = {
    activeTab: "workbench",
    workflowName: "NovelAI.json",
    workflowList: [],
    workflow: null,
    nodeGroups: {},
    alignedWidgets: {},
    hasDraft: false,
    objectInfo: null,
    stylesCatalog: null,
    recentImages: [],
    pinEnabled: false,
    running: false,
    progressMax: 0,
    progressVal: 0,
    currentExecNode: "",
    galleryMode: "disk",
    galleryPage: 1,
    scheduleDraftSave() {
        state.hasDraft = true;
        if (draftSaveTimer) clearTimeout(draftSaveTimer);
        draftSaveTimer = setTimeout(() => flushDraftSave(), 500);
    },
};

async function flushDraftSave() {
    if (draftSaveTimer) {
        clearTimeout(draftSaveTimer);
        draftSaveTimer = null;
    }
    if (!state.workflow) return;
    try {
        await postJson("/novelai_v2/mobile/workflow/draft", {
            name: state.workflowName,
            workflow: state.workflow,
        });
    } catch (_) {}
}

function showToast(kind, message) {
    const root = document.getElementById("toast-root");
    if (!root) return;
    const item = document.createElement("div");
    item.className = "glass-sheet toast-item";
    const colorMap = {
        ok: "border-color:rgba(34,197,94,0.45);color:#bbf7d0;",
        warn: "border-color:rgba(245,158,11,0.45);color:#fde68a;",
        bad: "border-color:rgba(239,68,68,0.45);color:#fecaca;",
        info: "border-color:rgba(59,130,246,0.45);color:#bfdbfe;",
    };
    item.style.cssText = colorMap[kind] || colorMap.info;
    item.textContent = message;
    root.appendChild(item);
    setTimeout(() => item.remove(), 3400);
}

function updateStatusBar() {
    const dot = document.getElementById("conn-dot");
    const wfTitle = document.getElementById("top-wf-name");
    const sub = document.getElementById("top-status-text");
    const runTrack = document.getElementById("run-progress-track");
    const runFill = document.getElementById("run-progress-fill");
    const runState = document.getElementById("run-state-label");
    const runDetail = document.getElementById("run-detail-text");
    const genBtn = document.getElementById("btn-generate");

    if (wfTitle) wfTitle.textContent = state.workflowName.replace(/\.json$/i, "") || "NovelAI Pro";
    const wsOpen = ws && ws.readyState === WebSocket.OPEN;

    if (dot) {
        dot.className = `status-dot ${state.running ? "busy" : (wsOpen ? "online" : "offline")}`;
    }
    if (sub) {
        if (state.running) {
            sub.textContent = state.currentExecNode ? `正在执行：${state.currentExecNode}` : "正在生成中…";
        } else {
            sub.textContent = wsOpen
                ? `${state.hasDraft ? "已加载手机草稿" : "已同步原版工作流"} · 在线`
                : "连接中 / 等待后端响应…";
        }
    }

    if (runTrack && runFill) {
        if (state.running) {
            runTrack.classList.add("active");
            const pct = state.progressMax > 0 ? Math.min(100, Math.round((state.progressVal / state.progressMax) * 100)) : 20;
            runFill.style.width = `${pct}%`;
        } else {
            runTrack.classList.remove("active");
            runFill.style.width = "0%";
        }
    }
    if (runState) runState.textContent = state.running ? "生成中" : "就绪";
    if (runDetail) {
        runDetail.textContent = state.running
            ? (state.currentExecNode || "正在向 ComfyUI 队列执行…")
            : "独立草稿运行 · 绝不覆盖电脑原版工作流";
    }
    if (genBtn) {
        genBtn.className = `btn-generate${state.running ? " running" : ""}`;
        genBtn.textContent = state.running ? "中断生成" : "开始生成";
    }
}

function showPinLockScreen() {
    const root = document.getElementById("pin-root");
    if (!root) return;
    if (root.childElementCount > 0) return;

    const overlay = document.createElement("div");
    overlay.className = "pin-overlay";
    const card = document.createElement("div");
    card.className = "pin-card";
    card.innerHTML = `<div style="font-size:18px;font-weight:700;">NovelAI Pro 已锁定</div>
      <div style="font-size:13px;color:var(--text-2);">请输入访问 PIN 码继续操作工作台</div>`;

    const input = document.createElement("input");
    input.type = "password";
    input.className = "input";
    input.placeholder = "输入 PIN 码";
    input.style.textAlign = "center";

    const errBox = document.createElement("div");
    errBox.style.cssText = "font-size:12px;color:#fca5a5;min-height:16px;";

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-primary";
    btn.textContent = "解锁";

    const submit = async () => {
        errBox.textContent = "";
        try {
            const res = await postJson("/novelai_v2/mobile/pin/verify", { pin: input.value.trim() });
            if (res.token) setStoredToken(res.token);
            root.innerHTML = "";
            await bootstrap();
        } catch (err) {
            errBox.textContent = err?.message || "PIN 码错误";
        }
    };
    btn.onclick = submit;
    input.onkeydown = (e) => {
        if (e.key === "Enter") submit();
    };

    card.append(input, errBox, btn);
    overlay.appendChild(card);
    root.appendChild(overlay);
    setTimeout(() => input.focus(), 60);
}

function importExtractedMetadataParams(ext) {
    if (!ext) return;
    const posNodes = findNodes(state, (n) => n.type === "NAIPositivePromptV2").sort((a, b) => a.id - b.id);
    const negNodes = findNodes(state, (n) => n.type === "NAINegativePromptV2").sort((a, b) => a.id - b.id);
    const posMain = posNodes.find((n) => (n.title || "").includes("甲")) || posNodes[0];
    const negMain = negNodes.find((n) => (n.title || "").includes("乙")) || negNodes[1] || negNodes[0];
    const coreNode = findFirstNode(state, (n) => n.type === "NAICoreSettingsV2");
    const charNode = findFirstNode(state, (n) => n.type === "NAICharacterRegionEditorV2");

    let count = 0;
    if (ext.prompt && posMain) {
        setWidgetValue(state, posMain, "text", ext.prompt);
        count++;
    }
    if (ext.negative && negMain) {
        setWidgetValue(state, negMain, "text", ext.negative);
        count++;
    }
    if (Array.isArray(ext.characters) && ext.characters.length > 0 && charNode) {
        const mapped = ext.characters.map((c) => ({
            positive: c.positive || "",
            negative: c.negative || "",
            enabled: true,
            ai_choice: c.x === undefined || c.y === undefined,
            x: c.x ?? 0.5,
            y: c.y ?? 0.5,
            row: Math.min(4, Math.max(0, Math.floor((c.y ?? 0.5) * 5))),
            col: Math.min(4, Math.max(0, Math.floor((c.x ?? 0.5) * 5))),
        }));
        setWidgetValue(state, charNode, "roles_json", JSON.stringify(mapped));
        count++;
    }
    if (coreNode) {
        if (ext.steps) setWidgetValue(state, coreNode, "steps", Number(ext.steps));
        if (ext.scale) setWidgetValue(state, coreNode, "guidance", Number(ext.scale));
        if (ext.width && ext.height) {
            setWidgetValue(state, coreNode, "resolution", "自定义");
            setWidgetValue(state, coreNode, "width", Number(ext.width));
            setWidgetValue(state, coreNode, "height", Number(ext.height));
        }
        count++;
    }
    showToast(count ? "ok" : "warn", count ? "已把图片元数据参数填入当前工作台" : "未匹配到可填入节点");
    state.activeTab = "workbench";
    renderActiveTab();
}

async function inspectComfyImage(desc) {
    try {
        showToast("info", "正在全通道扫描图片元数据…");
        const res = await postJson("/novelai_v2/mobile/inspect_meta", {
            source_kind: "comfy",
            filename: desc.filename,
            subfolder: desc.subfolder || "",
            type: desc.type || "temp",
        });
        openMetadataSheet({
            result: res,
            previewUrl: comfyViewUrl(desc),
            onImportParams: importExtractedMetadataParams,
            onToast: showToast,
        });
    } catch (err) {
        showToast("bad", `检测失败：${err?.message || err}`);
    }
}

async function inspectGalleryImage(filename, thumbUrl) {
    try {
        showToast("info", "正在全通道扫描图片元数据…");
        const res = await postJson("/novelai_v2/mobile/inspect_meta", {
            source_kind: "gallery",
            filename,
        });
        openMetadataSheet({
            result: res,
            previewUrl: thumbUrl,
            onImportParams: importExtractedMetadataParams,
            onToast: showToast,
        });
    } catch (err) {
        showToast("bad", `检测失败：${err?.message || err}`);
    }
}

async function inspectLocalFile(file) {
    if (!file) return;
    try {
        showToast("info", "正在原文件全通道解析…");
        const fd = new FormData();
        fd.append("file", file, file.name);
        const res = await apiJson("/novelai_v2/mobile/inspect_meta", {
            method: "POST",
            body: fd,
        });
        const localUrl = URL.createObjectURL(file);
        openMetadataSheet({
            result: res,
            previewUrl: localUrl,
            onImportParams: importExtractedMetadataParams,
            onToast: showToast,
        });
    } catch (err) {
        showToast("bad", `解析失败：${err?.message || err}`);
    }
}

async function transferToBranch(payload, branchKey) {
    try {
        const res = await postJson("/novelai_v2/mobile/transfer", payload);
        const loadImg16 = findNodeById(state, 16) || findFirstNode(state, (n) => n.type === "LoadImage");
        if (loadImg16) {
            setWidgetValue(state, loadImg16, "image", res.name);
        }
        const ids = BRANCH_NODE_MAP[branchKey] || [];
        for (const nid of ids) {
            const node = findNodeById(state, nid);
            if (node) node.mode = 0;
        }
        state.scheduleDraftSave();
        showToast("ok", `已将图片送入输入节点并开启目标分支`);
        state.activeTab = "workbench";
        renderActiveTab();
    } catch (err) {
        showToast("bad", `转送图片失败：${err?.message || err}`);
    }
}

async function pullHistoryOutputs(promptId) {
    if (!promptId) return;
    try {
        const res = await fetch(`/history/${encodeURIComponent(promptId)}`);
        if (!res.ok) return;
        const data = await res.json().catch(() => ({}));
        const entry = data?.[promptId];
        if (!entry?.outputs) return;
        const collected = [];
        for (const out of Object.values(entry.outputs)) {
            if (Array.isArray(out?.images)) {
                for (const img of out.images) {
                    if (img?.filename) collected.push(img);
                }
            }
        }
        if (collected.length) {
            for (const item of collected.reverse()) {
                const exists = state.recentImages.some(
                    (x) => x.filename === item.filename && x.subfolder === item.subfolder && x.type === item.type
                );
                if (!exists) state.recentImages.unshift(item);
            }
            if (state.recentImages.length > 40) state.recentImages.length = 40;
            renderActiveTab();
        }
    } catch (_) {}
}

function connectWebSocket() {
    if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const url = `${proto}//${window.location.host}/ws?clientId=${encodeURIComponent(CLIENT_ID)}`;
    ws = new WebSocket(url);

    ws.onopen = () => updateStatusBar();
    ws.onclose = () => {
        updateStatusBar();
        if (wsRetryTimer) clearTimeout(wsRetryTimer);
        wsRetryTimer = setTimeout(connectWebSocket, 3000);
    };
    ws.onerror = () => updateStatusBar();

    ws.onmessage = (event) => {
        if (typeof event.data !== "string") return;
        let msg;
        try {
            msg = JSON.parse(event.data);
        } catch (_) {
            return;
        }
        const { type, data } = msg || {};
        if (!data) return;

        if (type === "executing") {
            if (data.node === null && (!activePromptId || data.prompt_id === activePromptId)) {
                state.running = false;
                state.currentExecNode = "";
                const doneId = activePromptId || data.prompt_id;
                activePromptId = null;
                updateStatusBar();
                pullHistoryOutputs(doneId);
            } else if (data.node) {
                state.running = true;
                const nodeObj = findNodeById(state, data.node);
                state.currentExecNode = nodeObj ? (nodeObj.title || nodeObj.type) : `节点 #${data.node}`;
                updateStatusBar();
            }
        } else if (type === "progress") {
            state.running = true;
            state.progressVal = Number(data.value || 0);
            state.progressMax = Number(data.max || 0);
            updateStatusBar();
        } else if (type === "executed" && Array.isArray(data.output?.images)) {
            for (const img of data.output.images) {
                if (!img?.filename) continue;
                const exists = state.recentImages.some(
                    (x) => x.filename === img.filename && x.subfolder === img.subfolder && x.type === img.type
                );
                if (!exists) state.recentImages.unshift(img);
            }
            if (state.recentImages.length > 40) state.recentImages.length = 40;
            renderActiveTab();
        } else if (type === "execution_error") {
            state.running = false;
            state.currentExecNode = "";
            activePromptId = null;
            updateStatusBar();
            showToast("bad", `执行出错：${data.exception_message || "请检查节点参数或积分"}`);
        }
    };
}

async function handleGenerateOrInterrupt() {
    if (state.running) {
        try {
            await fetch("/interrupt", { method: "POST" });
            showToast("warn", "已发送中断信号");
        } catch (err) {
            showToast("bad", `中断失败：${err?.message || err}`);
        }
        return;
    }

    if (!state.workflow) {
        showToast("warn", "工作流尚未加载完成");
        return;
    }

    await flushDraftSave();
    try {
        state.running = true;
        state.progressVal = 0;
        state.progressMax = 0;
        state.currentExecNode = "正在编译工作流…";
        updateStatusBar();

        const compiled = await postJson("/novelai_v2/mobile/workflow/compile", {
            workflow: state.workflow,
        });

        const promptRes = await fetch("/prompt", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                prompt: compiled.prompt,
                client_id: CLIENT_ID,
            }),
        });
        const promptData = await promptRes.json().catch(() => ({}));
        if (!promptRes.ok || promptData.error || Object.keys(promptData.node_errors || {}).length > 0) {
            const firstErr = Object.values(promptData.node_errors || {})[0]?.errors?.[0]?.message;
            throw new Error(promptData.error?.message || firstErr || `队列提交失败 (HTTP ${promptRes.status})`);
        }

        activePromptId = promptData.prompt_id;
        state.currentExecNode = "已加入队列，等待出图…";
        updateStatusBar();
        showToast("info", `已入队（共 ${compiled.node_count} 个活跃节点）`);
    } catch (err) {
        state.running = false;
        state.currentExecNode = "";
        updateStatusBar();
        showToast("bad", err?.message || String(err));
    }
}

async function loadWorkflow(name) {
    const res = await apiJson(`/novelai_v2/mobile/workflow?name=${encodeURIComponent(name)}`);
    state.workflowName = res.name;
    state.workflow = res.workflow;
    state.nodeGroups = res.node_groups || {};
    state.alignedWidgets = res.aligned_widgets || {};
    state.hasDraft = Boolean(res.has_draft);
    await postJson("/novelai_v2/mobile/prefs", { active_workflow: res.name }).catch(() => {});
    updateStatusBar();
    renderActiveTab();
}

function renderActiveTab() {
    const host = document.getElementById("main-content");
    if (!host) return;

    document.querySelectorAll(".tab-btn").forEach((btn) => {
        const active = btn.dataset.tab === state.activeTab;
        btn.classList.toggle("active", active);
        btn.setAttribute("aria-selected", active ? "true" : "false");
    });

    const ctx = {
        state,
        rerender: renderActiveTab,
        onToast: showToast,
        onSwitchTab: (tab) => {
            state.activeTab = tab;
            renderActiveTab();
        },
        onOpenRecipe: () => {
            state.activeTab = "more";
            renderActiveTab();
        },
        onInspectComfy: inspectComfyImage,
        onInspectGallery: inspectGalleryImage,
        onInspectUploadedFile: () => document.getElementById("global-meta-file")?.click(),
        onTransferComfy: (desc, branch) =>
            transferToBranch(
                { source_kind: "comfy", filename: desc.filename, subfolder: desc.subfolder || "", type: desc.type || "temp" },
                branch
            ),
        onTransferGallery: (filename, branch) =>
            transferToBranch({ source_kind: "gallery", filename }, branch),
        onRequestUpload: (cb) => {
            uploadCallback = cb;
            document.getElementById("global-upload-file")?.click();
        },
        onReloadWorkflow: loadWorkflow,
    };

    if (state.activeTab === "workbench") renderWorkbenchTab(host, ctx);
    else if (state.activeTab === "nodes") renderNodeTreeTab(host, ctx);
    else if (state.activeTab === "gallery") renderGalleryTab(host, ctx);
    else renderMoreTab(host, ctx);
}

function bindStaticChrome() {
    const topRecipe = document.getElementById("btn-top-recipe");
    const topInspect = document.getElementById("btn-top-inspect");
    if (topRecipe) {
        topRecipe.innerHTML = iconSvg("recipe", 19);
        topRecipe.onclick = () => {
            state.activeTab = "more";
            renderActiveTab();
        };
    }
    if (topInspect) {
        topInspect.innerHTML = iconSvg("shield", 19);
        topInspect.onclick = () => document.getElementById("global-meta-file")?.click();
    }

    document.querySelectorAll(".tab-btn").forEach((btn) => {
        const iconSpan = btn.querySelector("[data-icon]");
        if (iconSpan) iconSpan.innerHTML = iconSvg(iconSpan.dataset.icon, 20);
        btn.onclick = () => {
            if (state.activeTab !== btn.dataset.tab) {
                state.activeTab = btn.dataset.tab;
                window.scrollTo({ top: 0, behavior: "instant" });
            }
            renderActiveTab();
        };
    });

    const genBtn = document.getElementById("btn-generate");
    if (genBtn) genBtn.onclick = handleGenerateOrInterrupt;

    const metaInput = document.getElementById("global-meta-file");
    if (metaInput) {
        metaInput.onchange = async () => {
            const f = metaInput.files?.[0];
            metaInput.value = "";
            if (f) await inspectLocalFile(f);
        };
    }

    const upInput = document.getElementById("global-upload-file");
    if (upInput) {
        upInput.onchange = async () => {
            const f = upInput.files?.[0];
            upInput.value = "";
            if (f && uploadCallback) {
                try {
                    await uploadCallback(f);
                } catch (err) {
                    showToast("bad", `上传失败：${err?.message || err}`);
                }
            }
        };
    }

    document.addEventListener("visibilitychange", () => {
        if (!document.hidden && activePromptId) {
            pullHistoryOutputs(activePromptId);
        }
        if (!document.hidden) connectWebSocket();
    });
}

async function bootstrap() {
    setPinRequiredHandler(showPinLockScreen);
    try {
        const pinStatus = await apiFetch("/novelai_v2/mobile/pin/status").then((r) => r.json());
        state.pinEnabled = Boolean(pinStatus.pin_enabled);
        if (pinStatus.pin_enabled && !pinStatus.authenticated) {
            showPinLockScreen();
            return;
        }
    } catch (_) {}

    try {
        const [wfListRes, objInfoRes, stylesRes] = await Promise.all([
            apiJson("/novelai_v2/mobile/workflows"),
            fetch("/object_info").then((r) => (r.ok ? r.json() : null)).catch(() => null),
            apiJson("/novelai_v2/mobile/styles").catch(() => null),
        ]);
        state.workflowList = wfListRes.items || [];
        state.objectInfo = objInfoRes;
        state.stylesCatalog = stylesRes;

        const targetWf = wfListRes.active || state.workflowList[0]?.name || "NovelAI.json";
        await loadWorkflow(targetWf);
        connectWebSocket();
    } catch (err) {
        showToast("bad", `初始化失败：${err?.message || err}`);
    }
}

bindStaticChrome();
bootstrap();
