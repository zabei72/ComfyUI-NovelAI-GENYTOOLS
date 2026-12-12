import { app } from "../../../scripts/app.js";
import { api } from "../../../scripts/api.js";

const RECIPE_FILE_SETTING = "NovelAI.Recipe.FilePath";
const CMD_OPEN_RECIPE = "NovelAI.RecipeLoader.Open";
const LS_SEEN_FP = "nai_recipe_seen_fp";
const LS_TARGET_PREFIX = "nai_recipe_target_";
const LS_MODE_PREFIX = "nai_recipe_mode_";
const LS_CHECKED_PREFIX = "nai_recipe_checked_";

const STYLE_ELEMENT_ID = "nai-recipe-loader-styles";
const MODAL_OVERLAY_ID = "nai-recipe-modal-overlay";

let syncingPrefs = false;
let currentModalState = null;
let latestPollTimer = null;

function readSetting(id, fallback) {
    if (app.extensionManager?.setting) {
        const val = app.extensionManager.setting.get(id);
        return val === undefined ? fallback : val;
    }
    return app.ui?.settings?.getSettingValue(id, fallback) ?? fallback;
}

async function writeSetting(id, value) {
    if (app.extensionManager?.setting?.set) {
        await app.extensionManager.setting.set(id, value);
        return;
    }
    app.ui?.settings?.setSettingValue?.(id, value);
}

function notifyToast(severity, summary, detail) {
    if (app.extensionManager?.toast?.add) {
        try {
            app.extensionManager.toast.add({
                severity: severity || "info",
                summary: summary || "NovelAI 配方",
                detail: detail || "",
                life: 3600,
            });
            return;
        } catch (_) {}
    }
    console.log(`[NovelAI Recipe] [${severity}] ${summary}: ${detail}`);
}

function ensureStyles() {
    if (typeof document === "undefined") return;
    if (document.getElementById(STYLE_ELEMENT_ID)) return;
    const style = document.createElement("style");
    style.id = STYLE_ELEMENT_ID;
    style.textContent = `
        .nai-recipe-topbar-btn {
            position: relative !important;
        }
        .nai-recipe-topbar-btn[data-has-new="1"]::after {
            content: "";
            position: absolute;
            top: 3px;
            right: 4px;
            width: 7px;
            height: 7px;
            border-radius: 999px;
            background: #3b82f6;
            box-shadow: 0 0 0 2px #18181b;
            pointer-events: none;
        }
        #${MODAL_OVERLAY_ID} {
            position: fixed;
            inset: 0;
            z-index: 10050;
            background: rgba(8, 10, 14, 0.72);
            backdrop-filter: blur(4px);
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 18px;
            font: 13px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            color: #e4e4e7;
        }
        .nai-recipe-card {
            width: min(760px, 95vw);
            max-height: 88vh;
            background: #18181b;
            border: 1px solid #33343d;
            border-radius: 12px;
            box-shadow: 0 24px 64px rgba(0, 0, 0, 0.65);
            display: flex;
            flex-direction: column;
            overflow: hidden;
        }
        .nai-recipe-header {
            padding: 14px 18px;
            border-bottom: 1px solid #2b2c34;
            display: flex;
            flex-wrap: wrap;
            gap: 10px;
            align-items: center;
            justify-content: space-between;
            background: #1e1f26;
        }
        .nai-recipe-toolbar {
            padding: 10px 18px;
            border-bottom: 1px solid #272830;
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
            align-items: center;
            background: #14151a;
        }
        .nai-recipe-body {
            padding: 14px 18px;
            overflow-y: auto;
            display: flex;
            flex-direction: column;
            gap: 10px;
            overscroll-behavior: contain;
        }
        .nai-recipe-section {
            border: 1px solid #2b2c35;
            border-radius: 8px;
            background: #202128;
            padding: 10px 12px;
        }
        .nai-recipe-section-head {
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
            align-items: center;
            justify-content: space-between;
            margin-bottom: 6px;
        }
        .nai-recipe-check-label {
            display: inline-flex;
            align-items: center;
            gap: 8px;
            font-weight: 600;
            color: #f4f4f5;
            cursor: pointer;
            user-select: none;
        }
        .nai-recipe-preview-box {
            background: #13141a;
            border: 1px solid #2a2b34;
            border-radius: 6px;
            padding: 8px 10px;
            font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
            font-size: 12px;
            color: #d4d4d8;
            white-space: pre-wrap;
            word-break: break-word;
            max-height: 120px;
            overflow-y: auto;
        }
        .nai-recipe-select, .nai-recipe-btn {
            background: #272932;
            color: #e4e4e7;
            border: 1px solid #3c3e4a;
            border-radius: 6px;
            padding: 5px 10px;
            font-size: 12px;
            cursor: pointer;
        }
        .nai-recipe-btn:hover {
            background: #323440;
        }
        .nai-recipe-btn-primary {
            background: #2563eb;
            border-color: #3b82f6;
            color: #ffffff;
            font-weight: 600;
            padding: 7px 16px;
        }
        .nai-recipe-btn-primary:hover {
            background: #1d4ed8;
        }
        .nai-recipe-footer {
            padding: 12px 18px;
            border-top: 1px solid #2b2c34;
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 10px;
            background: #1a1b22;
        }
        .nai-recipe-badge {
            display: inline-block;
            padding: 2px 7px;
            border-radius: 999px;
            font-size: 11px;
            background: #26334d;
            color: #93c5fd;
            border: 1px solid #374b73;
        }
        .nai-recipe-warn {
            color: #fbbf24;
            font-size: 11px;
            margin-top: 4px;
        }
        .nai-recipe-kv-grid {
            display: flex;
            flex-wrap: wrap;
            gap: 6px 12px;
            font-size: 12px;
            color: #d4d4d8;
        }
        .nai-recipe-kv-item {
            background: #13141a;
            border: 1px solid #2a2b34;
            border-radius: 5px;
            padding: 3px 8px;
        }
    `;
    document.head.appendChild(style);
}

function updateTopbarBadge(hasNew) {
    if (typeof document === "undefined") return;
    const buttons = document.querySelectorAll(".nai-recipe-topbar-btn");
    for (const btn of buttons) {
        if (hasNew) {
            btn.setAttribute("data-has-new", "1");
        } else {
            btn.removeAttribute("data-has-new");
        }
    }
}

function markFingerprintSeen(fp) {
    if (!fp) return;
    try {
        localStorage.setItem(LS_SEEN_FP, String(fp));
    } catch (_) {}
    updateTopbarBadge(false);
}

async function pollRecipeStatus() {
    if (typeof document !== "undefined" && document.hidden) return;
    try {
        const res = await api.fetchApi("/novelai_v2/recipe/status");
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.exists || !data.fingerprint) {
            updateTopbarBadge(false);
            return;
        }
        let seen = "";
        try {
            seen = localStorage.getItem(LS_SEEN_FP) || "";
        } catch (_) {}
        if (!seen) {
            // 首次启动时以当前文件为基准，避免旧文件一上来亮红点
            markFingerprintSeen(data.fingerprint);
            return;
        }
        updateTopbarBadge(seen !== data.fingerprint);
    } catch (_) {}
}

async function postRecipePathPref(rawPath) {
    if (syncingPrefs) return;
    try {
        const res = await api.fetchApi("/novelai_v2/prefs", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ recipe_file_path: String(rawPath ?? "").trim() }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.ok) {
            notifyToast("error", "保存配方路径失败", data.error || `HTTP ${res.status}`);
        }
    } catch (err) {
        notifyToast("error", "保存配方路径失败", err?.message || String(err));
    }
}

async function syncPrefsOnSetup() {
    try {
        const res = await api.fetchApi("/novelai_v2/prefs");
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.ok) return;
        syncingPrefs = true;
        try {
            const serverPath = String(data.recipe_file_path || "");
            const localPath = String(readSetting(RECIPE_FILE_SETTING, "") || "");
            if (localPath !== serverPath) {
                await writeSetting(RECIPE_FILE_SETTING, serverPath);
            }
        } finally {
            syncingPrefs = false;
        }
    } catch (_) {
        syncingPrefs = false;
    }
}

function getAllGraphNodes() {
    const graph = app.graph;
    if (!graph) return [];
    return Array.isArray(graph._nodes) ? graph._nodes : [];
}

function getNodeType(node) {
    return node?.type || node?.comfyClass || node?.constructor?.comfyClass || "";
}

function getNodeDisplayLabel(node) {
    const title = (node?.title || getNodeType(node) || "未命名节点").trim();
    return `${title} (#${node.id})`;
}

function findNodesByTypes(typeNames) {
    const typeSet = new Set(Array.isArray(typeNames) ? typeNames : [typeNames]);
    return getAllGraphNodes()
        .filter((n) => typeSet.has(getNodeType(n)))
        .sort((a, b) => Number(a.id) - Number(b.id));
}

function pickDefaultPromptNode(nodes, sectionKey) {
    if (!nodes.length) return null;
    try {
        const savedId = localStorage.getItem(`${LS_TARGET_PREFIX}${sectionKey}`);
        if (savedId) {
            const matched = nodes.find((n) => String(n.id) === String(savedId));
            if (matched) return matched;
        }
    } catch (_) {}

    if (sectionKey === "positive") {
        return nodes.find((n) => (n.title || "").includes("甲")) || nodes[0];
    }
    if (sectionKey === "positive_extra") {
        return nodes.find((n) => (n.title || "").includes("乙")) || nodes[1] || nodes[0];
    }
    if (sectionKey === "negative") {
        // 负面默认优先保护「甲」里的通用底料，填入「乙」
        return nodes.find((n) => (n.title || "").includes("乙")) || nodes[1] || nodes[0];
    }
    if (sectionKey === "negative_extra") {
        return nodes.find((n) => (n.title || "").includes("甲")) || nodes[0];
    }
    return nodes[0];
}

function rememberPromptTarget(sectionKey, nodeId) {
    try {
        localStorage.setItem(`${LS_TARGET_PREFIX}${sectionKey}`, String(nodeId));
    } catch (_) {}
}

function getSavedPromptMode(sectionKey) {
    try {
        const saved = localStorage.getItem(`${LS_MODE_PREFIX}${sectionKey}`);
        if (saved === "replace" || saved === "append" || saved === "prepend") {
            return saved;
        }
    } catch (_) {}
    return "replace";
}

function rememberPromptMode(sectionKey, mode) {
    try {
        localStorage.setItem(`${LS_MODE_PREFIX}${sectionKey}`, String(mode || "replace"));
    } catch (_) {}
}

function getSavedSectionChecked(sectionKey, defaultVal = true) {
    try {
        const saved = localStorage.getItem(`${LS_CHECKED_PREFIX}${sectionKey}`);
        if (saved === "1") return true;
        if (saved === "0") return false;
    } catch (_) {}
    return Boolean(defaultVal);
}

function rememberSectionChecked(sectionKey, checked) {
    try {
        localStorage.setItem(`${LS_CHECKED_PREFIX}${sectionKey}`, checked ? "1" : "0");
    } catch (_) {}
}

function mergePromptText(existing, incoming, mode) {
    const nextRaw = String(incoming ?? "");
    if (mode !== "append" && mode !== "prepend") {
        return nextRaw;
    }
    const prevRaw = String(existing ?? "");
    if (!prevRaw.trim()) return nextRaw;
    if (!nextRaw.trim()) return prevRaw;

    if (mode === "append") {
        const left = prevRaw.trimEnd();
        const right = nextRaw.trimStart().replace(/^[,，]\s*/, "");
        if (!right) return prevRaw;
        const joiner = /[,，]$/.test(left) ? " " : ", ";
        return `${left}${joiner}${right}`;
    }

    const head = nextRaw.trimEnd();
    const tail = prevRaw.trimStart().replace(/^[,，]\s*/, "");
    if (!tail) return nextRaw;
    const joiner = /[,，]$/.test(head) ? " " : ", ";
    return `${head}${joiner}${tail}`;
}

function findSeedTargetNode() {
    const samplers = findNodesByTypes([
        "NAITextToImageSamplerV2",
        "NAIImageToImageSamplerV2",
        "NAIInpaintSamplerV2",
    ]);
    const graph = app.graph;
    for (const sampler of samplers) {
        const seedInput = (sampler.inputs || []).find((inp) => inp?.name === "seed");
        if (seedInput?.link != null && graph?.links) {
            const linkObj = graph.links[seedInput.link];
            const originId = linkObj?.origin_id;
            if (originId != null) {
                const upstream = graph.getNodeById ? graph.getNodeById(originId) : getAllGraphNodes().find((n) => n.id === originId);
                if (upstream && (upstream.widgets || []).some((w) => w?.name === "seed")) {
                    return { node: upstream, widgetName: "seed", label: getNodeDisplayLabel(upstream) };
                }
            }
        }
    }
    if (samplers.length > 0 && (samplers[0].widgets || []).some((w) => w?.name === "seed")) {
        return { node: samplers[0], widgetName: "seed", label: getNodeDisplayLabel(samplers[0]) };
    }
    const seedNodes = getAllGraphNodes().filter((n) =>
        getNodeType(n).toLowerCase().includes("seed") && (n.widgets || []).some((w) => w?.name === "seed")
    );
    if (seedNodes.length > 0) {
        return { node: seedNodes[0], widgetName: "seed", label: getNodeDisplayLabel(seedNodes[0]) };
    }
    return null;
}

function setWidgetValue(node, widgetName, value) {
    if (!node || !Array.isArray(node.widgets)) return false;
    const w = node.widgets.find((item) => item?.name === widgetName);
    if (!w) return false;
    const oldValue = w.value;
    w.value = value;
    try {
        w.callback?.(value, app.canvas, node);
    } catch (_) {}
    try {
        node.onWidgetChanged?.(w.name, value, oldValue, w);
    } catch (_) {}
    try {
        node.setDirtyCanvas?.(true, true);
    } catch (_) {}
    return true;
}

function applySelectedSections(recipe, selections) {
    const applied = [];

    for (const [secKey, label] of [
        ["positive", "正面提示词"],
        ["positive_extra", "正面补充词"],
        ["negative", "负面提示词"],
        ["negative_extra", "负面补充词"],
    ]) {
        const cfg = selections[secKey];
        if (!cfg?.checked || recipe[secKey] === undefined) continue;
        const targetNode = getAllGraphNodes().find((n) => String(n.id) === String(cfg.targetNodeId));
        if (!targetNode) continue;
        const textWidget = (targetNode.widgets || []).find((w) => w?.name === "text");
        const mode = cfg.mode || "replace";
        const mergedText = mergePromptText(textWidget?.value ?? "", String(recipe[secKey]), mode);
        if (setWidgetValue(targetNode, "text", mergedText)) {
            rememberPromptTarget(secKey, targetNode.id);
            rememberPromptMode(secKey, mode);
            const modeTag = mode === "append" ? "（追加到末尾）" : (mode === "prepend" ? "（插入到开头）" : "");
            applied.push(`${label}${modeTag} → ${getNodeDisplayLabel(targetNode)}`);
        }
    }

    if (selections.characters?.checked && Array.isArray(recipe.characters)) {
        const charNodes = findNodesByTypes("NAICharacterRegionEditorV2");
        if (charNodes.length > 0) {
            const node = charNodes[0];
            const ok = setWidgetValue(node, "roles_json", JSON.stringify(recipe.characters));
            try {
                node._naiReloadRoles?.();
            } catch (_) {}
            if (ok) {
                applied.push(
                    recipe.characters.length > 0
                        ? `角色分区 (${recipe.characters.length} 个)`
                        : "角色分区 (已清空)"
                );
            }
        }
    }

    if (selections.core_settings?.checked && recipe.core_settings) {
        const coreNodes = findNodesByTypes("NAICoreSettingsV2");
        if (coreNodes.length > 0) {
            const node = coreNodes[0];
            const core = recipe.core_settings;
            const order = ["resolution", "width", "height", "steps", "guidance", "sampler", "noise_schedule"];
            let changed = 0;
            for (const key of order) {
                if (core[key] !== undefined && setWidgetValue(node, key, core[key])) {
                    changed += 1;
                }
            }
            if (changed > 0) applied.push("核心参数");
        }
    }

    if (selections.advanced_settings?.checked && recipe.advanced_settings) {
        const advNodes = findNodesByTypes("NAIAdvancedSettingsV2");
        if (advNodes.length > 0) {
            const node = advNodes[0];
            const adv = recipe.advanced_settings;
            let changed = 0;
            for (const [key, val] of Object.entries(adv)) {
                if (val !== undefined && setWidgetValue(node, key, val)) {
                    changed += 1;
                }
            }
            if (changed > 0) applied.push("高级参数");
        }
    }

    if (selections.style_preset?.checked && recipe.style_preset) {
        const styleNodes = findNodesByTypes("NAIStylePreset");
        if (styleNodes.length > 0) {
            const node = styleNodes[0];
            const sp = recipe.style_preset;
            let changed = 0;
            if (sp.name && setWidgetValue(node, "风格", sp.name)) changed += 1;
            if (sp.weight !== undefined && setWidgetValue(node, "整体权重", sp.weight)) changed += 1;
            if (sp.separator !== undefined && setWidgetValue(node, "分隔符", sp.separator)) changed += 1;
            if (changed > 0) applied.push(`画风预设 (${sp.name})`);
        }
    }

    if (selections.seed?.checked && recipe.seed !== undefined) {
        const target = findSeedTargetNode();
        if (target && setWidgetValue(target.node, target.widgetName, Number(recipe.seed))) {
            applied.push(`随机种子 (${recipe.seed})`);
        }
    }

    try {
        app.graph?.setDirtyCanvas?.(true, true);
    } catch (_) {}

    return applied;
}

function closeRecipeModal() {
    const existing = document.getElementById(MODAL_OVERLAY_ID);
    if (existing) existing.remove();
    currentModalState = null;
}

async function fetchLatestRecipe() {
    const res = await api.fetchApi("/novelai_v2/recipe/latest");
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) {
        throw new Error(data.error || `读取最新配方失败 (HTTP ${res.status})`);
    }
    return data;
}

async function fetchHistoryList() {
    const res = await api.fetchApi("/novelai_v2/recipe/history");
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) return [];
    return Array.isArray(data.items) ? data.items : [];
}

async function fetchHistoryItem(itemId) {
    const res = await api.fetchApi(`/novelai_v2/recipe/history/${encodeURIComponent(itemId)}`);
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) {
        throw new Error(data.error || `读取历史配方失败 (HTTP ${res.status})`);
    }
    return data;
}

async function parseRecipeJsonViaServer(rawObj) {
    const res = await api.fetchApi("/novelai_v2/recipe/parse", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(rawObj),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) {
        throw new Error(data.error || `配方校验失败 (HTTP ${res.status})`);
    }
    return data.recipe;
}

function formatCoreSummary(core) {
    const pairs = [];
    if (core.width && core.height) pairs.push(["尺寸", `${core.width} × ${core.height}`]);
    if (core.resolution) pairs.push(["画幅预设", core.resolution]);
    if (core.steps !== undefined) pairs.push(["步数", String(core.steps)]);
    if (core.guidance !== undefined) pairs.push(["CFG", String(core.guidance)]);
    if (core.sampler) pairs.push(["采样器", core.sampler]);
    if (core.noise_schedule) pairs.push(["调度器", core.noise_schedule]);
    return pairs;
}

function formatAdvSummary(adv) {
    const labels = {
        cfg_rescale: "CFG Rescale",
        cfg_delay: "Variety+ 延迟",
        decrisper: "Decrisper",
        smea_mode: "SMEA",
        dynamic_thresholding: "动态阈值",
        add_quality_tags: "自动质量词",
        uc_preset: "内置负面预设",
        model_mode: "数据集模式",
        normalize_vibes: "Vibe 归一化",
        image_format: "输出格式",
        quality_preset: "质量预设",
        transparent_background: "透明背景",
    };
    return Object.entries(adv).map(([k, v]) => [labels[k] || k, String(v)]);
}

function renderRecipeModal({ recipe, sourceLabel, filePath, historyItems, selectedHistoryId = "" }) {
    ensureStyles();
    closeRecipeModal();

    const posNodes = findNodesByTypes("NAIPositivePromptV2");
    const negNodes = findNodesByTypes("NAINegativePromptV2");
    const charNodes = findNodesByTypes("NAICharacterRegionEditorV2");
    const coreNodes = findNodesByTypes("NAICoreSettingsV2");
    const advNodes = findNodesByTypes("NAIAdvancedSettingsV2");
    const styleNodes = findNodesByTypes("NAIStylePreset");
    const seedTarget = findSeedTargetNode();

    const overlay = document.createElement("div");
    overlay.id = MODAL_OVERLAY_ID;
    overlay.onclick = (e) => {
        if (e.target === overlay) closeRecipeModal();
    };

    const card = document.createElement("div");
    card.className = "nai-recipe-card";
    for (const evt of ["wheel", "keydown", "keyup", "keypress"]) {
        card.addEventListener(evt, (e) => {
            if (evt === "keydown" && e.key === "Escape") {
                e.preventDefault();
                closeRecipeModal();
                return;
            }
            e.stopPropagation();
        });
    }

    // Header
    const header = document.createElement("div");
    header.className = "nai-recipe-header";
    const titleWrap = document.createElement("div");
    const titleEl = document.createElement("div");
    titleEl.style.cssText = "font-size:15px;font-weight:700;color:#fff;display:flex;align-items:center;gap:8px;flex-wrap:wrap;";
    const titleText = document.createElement("span");
    titleText.textContent = recipe ? recipe.title : "暂无配方文件";
    const badge = document.createElement("span");
    badge.className = "nai-recipe-badge";
    badge.textContent = sourceLabel || "最新配方";
    titleEl.append(titleText, badge);

    const metaEl = document.createElement("div");
    metaEl.style.cssText = "font-size:11px;color:#a1a1aa;margin-top:3px;";
    metaEl.textContent = recipe
        ? `更新时间：${recipe.updated_at}${recipe.notes ? ` ｜ 备注：${recipe.notes}` : ""}`
        : `主文件路径：${filePath || "默认路径"}（先让反重力写入配方，或拖入 / 选择 .naicard.json 文件）`;
    titleWrap.append(titleEl, metaEl);

    const closeBtn = document.createElement("button");
    closeBtn.className = "nai-recipe-btn";
    closeBtn.textContent = "✕";
    closeBtn.title = "关闭 (Esc)";
    closeBtn.onclick = closeRecipeModal;
    header.append(titleWrap, closeBtn);

    // Toolbar
    const toolbar = document.createElement("div");
    toolbar.className = "nai-recipe-toolbar";

    const refreshBtn = document.createElement("button");
    refreshBtn.className = "nai-recipe-btn";
    refreshBtn.textContent = "⟳ 读取最新配方";
    refreshBtn.onclick = () => openRecipeModal("latest");

    const historySelect = document.createElement("select");
    historySelect.className = "nai-recipe-select";
    const defaultHistOpt = document.createElement("option");
    defaultHistOpt.value = "";
    defaultHistOpt.textContent = `历史快照 (${(historyItems || []).length}/20)…`;
    historySelect.appendChild(defaultHistOpt);
    for (const item of historyItems || []) {
        const opt = document.createElement("option");
        opt.value = item.id;
        const shortTime = String(item.updated_at || "").replace("T", " ").slice(0, 19);
        opt.textContent = `${item.title} (${shortTime})`;
        if (item.id === selectedHistoryId) opt.selected = true;
        historySelect.appendChild(opt);
    }
    historySelect.onchange = async () => {
        const id = historySelect.value;
        if (!id) return;
        try {
            const [itemData, histList] = await Promise.all([fetchHistoryItem(id), fetchHistoryList()]);
            renderRecipeModal({
                recipe: itemData.recipe,
                sourceLabel: "历史快照",
                filePath: itemData.path,
                historyItems: histList,
                selectedHistoryId: id,
            });
        } catch (err) {
            notifyToast("error", "读取历史快照失败", err?.message || String(err));
        }
    };

    const fileInput = document.createElement("input");
    fileInput.type = "file";
    fileInput.accept = ".naicard.json,.nai.json,.json";
    fileInput.style.display = "none";
    fileInput.onchange = async () => {
        const file = fileInput.files?.[0];
        if (!file) return;
        await handleLocalRecipeFile(file, "本地选择");
    };

    const pickFileBtn = document.createElement("button");
    pickFileBtn.className = "nai-recipe-btn";
    pickFileBtn.textContent = "📂 选择本地文件";
    pickFileBtn.onclick = () => fileInput.click();

    const tipSpan = document.createElement("span");
    tipSpan.style.cssText = "margin-left:auto;font-size:11px;color:#71717a;";
    tipSpan.textContent = "快捷键 Alt+L · 支持直接拖入 .naicard.json";

    toolbar.append(refreshBtn, historySelect, pickFileBtn, fileInput, tipSpan);

    // Body
    const body = document.createElement("div");
    body.className = "nai-recipe-body";

    const sectionControls = {};

    if (!recipe) {
        const emptyBox = document.createElement("div");
        emptyBox.style.cssText = "padding:32px 16px;text-align:center;color:#a1a1aa;border:1px dashed #33343d;border-radius:8px;";
        emptyBox.innerHTML = `<div style="font-size:14px;color:#e4e4e7;margin-bottom:6px;">还没有读取到主配方文件</div>
            <div style="font-size:12px;">请对反重力说「把提示词写入配方」，然后点击上方「读取最新配方」；或直接把 <code>.naicard.json</code> 文件拖进 ComfyUI 窗口。</div>`;
        body.appendChild(emptyBox);
    } else {
        const createSectionCheckLabel = (secKey, titleText, available) => {
            const label = document.createElement("label");
            label.className = "nai-recipe-check-label";
            const cb = document.createElement("input");
            cb.type = "checkbox";
            cb.disabled = !available;
            cb.checked = available ? getSavedSectionChecked(secKey, true) : false;
            cb.onchange = () => rememberSectionChecked(secKey, cb.checked);
            const span = document.createElement("span");
            span.textContent = titleText;
            label.append(cb, span);
            return {
                label,
                cb,
                setChecked: (v) => {
                    if (cb.disabled) return;
                    cb.checked = Boolean(v);
                    rememberSectionChecked(secKey, cb.checked);
                },
            };
        };

        const addPromptSection = (secKey, titleStr, candidates, previewText) => {
            if (recipe[secKey] === undefined) return;
            const sec = document.createElement("div");
            sec.className = "nai-recipe-section";
            const head = document.createElement("div");
            head.className = "nai-recipe-section-head";

            const { label: checkLabel, cb, setChecked } = createSectionCheckLabel(
                secKey,
                titleStr,
                candidates.length > 0
            );

            const targetWrap = document.createElement("div");
            targetWrap.style.cssText = "display:flex;align-items:center;gap:6px;flex-wrap:wrap;font-size:12px;color:#a1a1aa;";
            const targetText = document.createElement("span");
            targetText.textContent = "目标：";
            const select = document.createElement("select");
            select.className = "nai-recipe-select";

            if (candidates.length === 0) {
                const opt = document.createElement("option");
                opt.value = "";
                opt.textContent = "（当前画布未找到对应节点）";
                select.appendChild(opt);
                select.disabled = true;
            } else {
                const defaultNode = pickDefaultPromptNode(candidates, secKey);
                for (const n of candidates) {
                    const opt = document.createElement("option");
                    opt.value = String(n.id);
                    opt.textContent = getNodeDisplayLabel(n);
                    if (defaultNode && n.id === defaultNode.id) opt.selected = true;
                    select.appendChild(opt);
                }
                select.onchange = () => rememberPromptTarget(secKey, select.value);
            }

            const modeSelect = document.createElement("select");
            modeSelect.className = "nai-recipe-select";
            modeSelect.title = "选择是直接替换原提示词，还是在原有提示词基础上追加/前置";
            const savedMode = getSavedPromptMode(secKey);
            for (const [mVal, mLabel] of [
                ["replace", "直接替换"],
                ["append", "在原有后追加"],
                ["prepend", "在原有前插入"],
            ]) {
                const opt = document.createElement("option");
                opt.value = mVal;
                opt.textContent = mLabel;
                if (mVal === savedMode) opt.selected = true;
                modeSelect.appendChild(opt);
            }
            if (candidates.length === 0) {
                modeSelect.disabled = true;
            } else {
                modeSelect.onchange = () => rememberPromptMode(secKey, modeSelect.value);
            }

            targetWrap.append(targetText, select, modeSelect);
            head.append(checkLabel, targetWrap);

            const pre = document.createElement("div");
            pre.className = "nai-recipe-preview-box";
            pre.textContent = previewText === "" ? "（空字符串 — 勾选后在「直接替换」模式下将清空目标输入框）" : previewText;

            sec.append(head, pre);
            body.appendChild(sec);
            sectionControls[secKey] = {
                getState: () => ({ checked: cb.checked, targetNodeId: select.value, mode: modeSelect.value }),
                setChecked,
            };
        };

        addPromptSection("positive", "正面提示词（主）", posNodes, recipe.positive);
        addPromptSection("positive_extra", "正面提示词（补充）", posNodes, recipe.positive_extra);
        addPromptSection("negative", "负面提示词（主）", negNodes, recipe.negative);
        addPromptSection("negative_extra", "负面提示词（补充）", negNodes, recipe.negative_extra);

        if (Array.isArray(recipe.characters)) {
            const sec = document.createElement("div");
            sec.className = "nai-recipe-section";
            const head = document.createElement("div");
            head.className = "nai-recipe-section-head";
            const charTitle = recipe.characters.length > 0
                ? `角色分区（共 ${recipe.characters.length} 个角色）`
                : "角色分区（清空为 0 个角色 · 防单人图串角色）";
            const { label, cb, setChecked } = createSectionCheckLabel(
                "characters",
                charTitle,
                charNodes.length > 0
            );

            const targetSpan = document.createElement("span");
            targetSpan.style.cssText = "font-size:12px;color:#a1a1aa;";
            targetSpan.textContent = charNodes.length > 0
                ? `目标：${getNodeDisplayLabel(charNodes[0])}`
                : "（画布中未找到角色分区编辑器）";
            head.append(label, targetSpan);

            const pre = document.createElement("div");
            pre.className = "nai-recipe-preview-box";
            if (recipe.characters.length === 0) {
                pre.textContent = "勾选后将清空「角色分区编辑器」，确保生成单人图时不受旧角色分区残留影响。";
            } else {
                pre.textContent = recipe.characters
                    .map((c, idx) => {
                        const posStr = c.ai_choice ? "AI 决定位置" : `x=${Number(c.x).toFixed(3)}, y=${Number(c.y).toFixed(3)}`;
                        return `[角色 ${idx + 1}] (${posStr}${c.enabled ? "" : " · 已停用"})\n  正: ${c.positive || "（空）"}${c.negative ? `\n  负: ${c.negative}` : ""}`;
                    })
                    .join("\n\n");
            }
            sec.append(head, pre);
            body.appendChild(sec);
            sectionControls.characters = {
                getState: () => ({ checked: cb.checked }),
                setChecked,
            };
        }

        if (recipe.core_settings) {
            const sec = document.createElement("div");
            sec.className = "nai-recipe-section";
            const head = document.createElement("div");
            head.className = "nai-recipe-section-head";
            const { label, cb, setChecked } = createSectionCheckLabel(
                "core_settings",
                "核心参数（分辨率 / 步数 / CFG / 采样器 / 调度器）",
                coreNodes.length > 0
            );
            const targetSpan = document.createElement("span");
            targetSpan.style.cssText = "font-size:12px;color:#a1a1aa;";
            targetSpan.textContent = coreNodes.length > 0 ? `目标：${getNodeDisplayLabel(coreNodes[0])}` : "（未找到核心参数节点）";
            head.append(label, targetSpan);

            const grid = document.createElement("div");
            grid.className = "nai-recipe-kv-grid";
            for (const [k, v] of formatCoreSummary(recipe.core_settings)) {
                const chip = document.createElement("span");
                chip.className = "nai-recipe-kv-item";
                chip.textContent = `${k}: ${v}`;
                grid.appendChild(chip);
            }
            sec.append(head, grid);
            body.appendChild(sec);
            sectionControls.core_settings = {
                getState: () => ({ checked: cb.checked }),
                setChecked,
            };
        }

        if (recipe.advanced_settings) {
            const sec = document.createElement("div");
            sec.className = "nai-recipe-section";
            const head = document.createElement("div");
            head.className = "nai-recipe-section-head";
            const { label, cb, setChecked } = createSectionCheckLabel(
                "advanced_settings",
                "高级参数（Variety+ / Rescale / SMEA 等）",
                advNodes.length > 0
            );
            const targetSpan = document.createElement("span");
            targetSpan.style.cssText = "font-size:12px;color:#a1a1aa;";
            targetSpan.textContent = advNodes.length > 0 ? `目标：${getNodeDisplayLabel(advNodes[0])}` : "（未找到高级参数节点）";
            head.append(label, targetSpan);

            const grid = document.createElement("div");
            grid.className = "nai-recipe-kv-grid";
            for (const [k, v] of formatAdvSummary(recipe.advanced_settings)) {
                const chip = document.createElement("span");
                chip.className = "nai-recipe-kv-item";
                chip.textContent = `${k}: ${v}`;
                grid.appendChild(chip);
            }
            sec.append(head, grid);
            body.appendChild(sec);
            sectionControls.advanced_settings = {
                getState: () => ({ checked: cb.checked }),
                setChecked,
            };
        }

        if (recipe.style_preset) {
            const sec = document.createElement("div");
            sec.className = "nai-recipe-section";
            const head = document.createElement("div");
            head.className = "nai-recipe-section-head";
            const { label, cb, setChecked } = createSectionCheckLabel(
                "style_preset",
                "画风预设（浪白）",
                styleNodes.length > 0
            );
            const targetSpan = document.createElement("span");
            targetSpan.style.cssText = "font-size:12px;color:#a1a1aa;";
            targetSpan.textContent = styleNodes.length > 0 ? `目标：${getNodeDisplayLabel(styleNodes[0])}` : "（未找到画风预设节点）";
            head.append(label, targetSpan);

            const grid = document.createElement("div");
            grid.className = "nai-recipe-kv-grid";
            const sp = recipe.style_preset;
            const itemName = document.createElement("span");
            itemName.className = "nai-recipe-kv-item";
            itemName.textContent = `预设: ${sp.name}`;
            grid.appendChild(itemName);
            if (sp.weight !== undefined) {
                const wChip = document.createElement("span");
                wChip.className = "nai-recipe-kv-item";
                wChip.textContent = `整体权重: ${sp.weight}`;
                grid.appendChild(wChip);
            }
            sec.append(head, grid);

            if (styleNodes.length > 0) {
                const combo = (styleNodes[0].widgets || []).find((w) => w?.name === "风格");
                const values = combo?.options?.values;
                if (Array.isArray(values) && !values.includes(sp.name)) {
                    const warn = document.createElement("div");
                    warn.className = "nai-recipe-warn";
                    warn.textContent = `提示：当前节点风格列表里未找到「${sp.name}」，如需保留你当前画风可取消勾选此项。`;
                    sec.appendChild(warn);
                }
            }
            body.appendChild(sec);
            sectionControls.style_preset = {
                getState: () => ({ checked: cb.checked }),
                setChecked,
            };
        }

        if (recipe.seed !== undefined) {
            const sec = document.createElement("div");
            sec.className = "nai-recipe-section";
            const head = document.createElement("div");
            head.className = "nai-recipe-section-head";
            const { label, cb, setChecked } = createSectionCheckLabel(
                "seed",
                `随机种子（Seed: ${recipe.seed}）`,
                Boolean(seedTarget)
            );
            const targetSpan = document.createElement("span");
            targetSpan.style.cssText = "font-size:12px;color:#a1a1aa;";
            targetSpan.textContent = seedTarget ? `目标：${seedTarget.label}` : "（未找到 Seed 节点）";
            head.append(label, targetSpan);
            sec.appendChild(head);
            body.appendChild(sec);
            sectionControls.seed = {
                getState: () => ({ checked: cb.checked }),
                setChecked,
            };
        }
    }

    // Footer
    const footer = document.createElement("div");
    footer.className = "nai-recipe-footer";

    const leftOps = document.createElement("div");
    leftOps.style.cssText = "display:flex;gap:8px;align-items:center;";
    if (recipe && Object.keys(sectionControls).length > 0) {
        const allBtn = document.createElement("button");
        allBtn.className = "nai-recipe-btn";
        allBtn.textContent = "全选";
        allBtn.onclick = () => Object.values(sectionControls).forEach((c) => c.setChecked(true));

        const noneBtn = document.createElement("button");
        noneBtn.className = "nai-recipe-btn";
        noneBtn.textContent = "全不选";
        noneBtn.onclick = () => Object.values(sectionControls).forEach((c) => c.setChecked(false));

        leftOps.append(allBtn, noneBtn);
    }

    const rightOps = document.createElement("div");
    rightOps.style.cssText = "display:flex;gap:10px;align-items:center;margin-left:auto;";
    const cancelBtn = document.createElement("button");
    cancelBtn.className = "nai-recipe-btn";
    cancelBtn.textContent = "取消";
    cancelBtn.onclick = closeRecipeModal;

    const applyBtn = document.createElement("button");
    applyBtn.className = "nai-recipe-btn nai-recipe-btn-primary";
    applyBtn.textContent = "填入画布（不自动生图）";
    applyBtn.disabled = !recipe;
    if (!recipe) applyBtn.style.opacity = "0.5";
    applyBtn.onclick = () => {
        if (!recipe) return;
        const selections = {};
        for (const [k, ctrl] of Object.entries(sectionControls)) {
            selections[k] = ctrl.getState();
        }
        const applied = applySelectedSections(recipe, selections);
        if (applied.length === 0) {
            notifyToast("warn", "未填入任何内容", "请至少勾选一个模块并确认画布中存在对应节点。");
            return;
        }
        notifyToast("success", "配方已填入画布", applied.join("；"));
        closeRecipeModal();
    };

    rightOps.append(cancelBtn, applyBtn);
    footer.append(leftOps, rightOps);

    card.append(header, toolbar, body, footer);
    overlay.appendChild(card);
    document.body.appendChild(overlay);
    currentModalState = { overlay };
}

async function openRecipeModal(mode = "latest") {
    try {
        const [latestRes, histList] = await Promise.all([
            fetchLatestRecipe(),
            fetchHistoryList(),
        ]);
        if (latestRes.fingerprint) {
            markFingerprintSeen(latestRes.fingerprint);
        }
        renderRecipeModal({
            recipe: latestRes.recipe,
            sourceLabel: latestRes.exists ? "最新主文件" : "尚未创建",
            filePath: latestRes.path,
            historyItems: histList,
        });
    } catch (err) {
        notifyToast("error", "打开配方弹窗失败", err?.message || String(err));
    }
}

async function handleLocalRecipeFile(file, sourceLabel) {
    try {
        const text = await file.text();
        let parsed;
        try {
            parsed = JSON.parse(text);
        } catch (err) {
            throw new Error(`文件「${file.name}」不是有效的 JSON：${err?.message || err}`);
        }
        const normalized = await parseRecipeJsonViaServer(parsed);
        const histList = await fetchHistoryList().catch(() => []);
        renderRecipeModal({
            recipe: normalized,
            sourceLabel: `${sourceLabel} · ${file.name}`,
            filePath: file.name,
            historyItems: histList,
        });
    } catch (err) {
        notifyToast("error", "加载配方文件失败", err?.message || String(err));
    }
}

function isRecipeFileName(name) {
    const low = String(name || "").trim().toLowerCase();
    return low.endsWith(".naicard.json") || low.endsWith(".nai.json");
}

function findDroppedRecipeFile(dataTransfer) {
    const files = dataTransfer?.files;
    if (files && files.length > 0) {
        for (const f of files) {
            if (isRecipeFileName(f?.name)) return f;
        }
    }
    return null;
}

function hasDraggedRecipeHint(dataTransfer) {
    if (findDroppedRecipeFile(dataTransfer)) return true;
    // 部分浏览器在 dragover 时不暴露 files 内容，items 可能无 filename，只在 drop 阶段精准识别也安全；
    // 若拖放过程中有 files 列表，已在上面提前识别。
    return false;
}

function installGlobalListeners() {
    if (typeof window === "undefined" || window.__naiRecipeListenersInstalled) return;
    window.__naiRecipeListenersInstalled = true;

    window.addEventListener(
        "keydown",
        (event) => {
            if (event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey && event.key.toLowerCase() === "l") {
                const tag = (document.activeElement?.tagName || "").toUpperCase();
                const isEditing =
                    tag === "INPUT" ||
                    tag === "TEXTAREA" ||
                    tag === "SELECT" ||
                    Boolean(document.activeElement?.isContentEditable);
                if (isEditing) return;
                event.preventDefault();
                event.stopPropagation();
                if (currentModalState) {
                    closeRecipeModal();
                } else {
                    openRecipeModal("latest");
                }
            }
        },
        true
    );

    window.addEventListener(
        "dragover",
        (event) => {
            if (hasDraggedRecipeHint(event.dataTransfer)) {
                event.preventDefault();
                event.stopPropagation();
                event.stopImmediatePropagation?.();
                if (event.dataTransfer) {
                    event.dataTransfer.dropEffect = "copy";
                }
            }
        },
        true
    );

    window.addEventListener(
        "drop",
        (event) => {
            const recipeFile = findDroppedRecipeFile(event.dataTransfer);
            if (!recipeFile) return;
            event.preventDefault();
            event.stopPropagation();
            event.stopImmediatePropagation?.();
            handleLocalRecipeFile(recipeFile, "拖拽导入");
        },
        true
    );
}

app.registerExtension({
    name: "NovelAI.RecipeLoader",
    settings: [
        {
            id: RECIPE_FILE_SETTING,
            name: "NovelAI：配方主文件路径（留空使用默认 ComfyUI 用户目录）",
            type: "text",
            defaultValue: "",
            attrs: { spellcheck: false },
            onChange: (value) => {
                postRecipePathPref(value);
            },
        },
    ],
    commands: [
        {
            id: CMD_OPEN_RECIPE,
            label: "NovelAI：加载提示词配方（Alt+L）",
            icon: "icon-[lucide--download]",
            function: () => openRecipeModal("latest"),
        },
    ],
    actionBarButtons: [
        {
            icon: "icon-[lucide--download]",
            label: "加载配方",
            tooltip: "加载反重力提示词与参数配方（快捷键 Alt+L · 支持拖入 .naicard.json）",
            class: "nai-recipe-topbar-btn",
            onClick: () => openRecipeModal("latest"),
        },
    ],
    async setup() {
        ensureStyles();
        installGlobalListeners();
        await syncPrefsOnSetup();
        await pollRecipeStatus();
        if (latestPollTimer) clearInterval(latestPollTimer);
        latestPollTimer = setInterval(pollRecipeStatus, 5000);
    },
});
