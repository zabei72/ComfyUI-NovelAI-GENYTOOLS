import { app } from "../../../scripts/app.js";
import { api } from "../../../scripts/api.js";

const PREVIEW_STRIP_SETTING = "NovelAI.Preview.StripMetadata";
const PS_EXE_SETTING = "NovelAI.Photoshop.ExecutablePath";
const CMD_SEND_NEW_DOC = "NovelAI.SendToPhotoshop.NewDocument";
const CMD_SEND_PLACE_LAYER = "NovelAI.SendToPhotoshop.PlaceLayer";
const IMAGE_NODE_TYPES = new Set([
    "PreviewImage",
    "SaveImage",
    "LoadImage",
    "ImageCompare",
    "SaveToFolderNAI",
]);

let syncingFromServer = false;
let lastToolboxNode = null;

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

function showFallbackToast(severity, summary, detail) {
    if (typeof document === "undefined") return;
    let container = document.getElementById("nai-ps-toast-container");
    if (!container) {
        container = document.createElement("div");
        container.id = "nai-ps-toast-container";
        container.style.cssText =
            "position:fixed;top:16px;right:16px;z-index:10080;display:flex;flex-direction:column;gap:8px;max-width:360px;pointer-events:none;font:12px/1.45 sans-serif;";
        document.body.appendChild(container);
    }

    const palette = {
        success: "background:#143325;border:1px solid #26734d;color:#a7f3d0;",
        info: "background:#1c293a;border:1px solid #365780;color:#bfdbfe;",
        warn: "background:#382b12;border:1px solid #8a641c;color:#fde68a;",
        error: "background:#3b181b;border:1px solid #8c2d34;color:#fecaca;",
    };

    const card = document.createElement("div");
    card.style.cssText =
        `padding:10px 12px;border-radius:8px;box-shadow:0 8px 24px rgba(0,0,0,0.45);word-break:break-word;${palette[severity] || palette.info}`;
    const title = document.createElement("div");
    title.style.cssText = "font-weight:600;margin-bottom:2px;";
    title.textContent = summary || "提示";
    const msg = document.createElement("div");
    msg.textContent = detail || "";
    card.append(title, msg);
    container.appendChild(card);

    setTimeout(() => {
        card.remove();
        if (!container.childElementCount) {
            container.remove();
        }
    }, 3600);
}

function notifyToast(severity, summary, detail) {
    if (app.extensionManager?.toast?.add) {
        try {
            app.extensionManager.toast.add({
                severity: severity || "info",
                summary: summary || "NovelAI Bridge",
                detail: detail || "",
                life: 3500,
            });
            return;
        } catch (_) {}
    }
    showFallbackToast(severity, summary, detail);
}

async function postPrefs(patch) {
    if (syncingFromServer) return;
    try {
        const response = await api.fetchApi("/novelai_v2/prefs", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(patch),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            notifyToast("error", "保存设置失败", data.error || `HTTP ${response.status}`);
        }
    } catch (error) {
        notifyToast("error", "保存设置失败", error?.message || String(error));
    }
}

async function syncPrefsOnSetup() {
    try {
        const response = await api.fetchApi("/novelai_v2/prefs");
        const data = await response.json().catch(() => ({}));
        if (!response.ok || !data.ok) return;

        syncingFromServer = true;
        try {
            const serverStrip = Boolean(data.preview_strip_metadata);
            const localStrip = readSetting(PREVIEW_STRIP_SETTING, serverStrip);
            if (Boolean(localStrip) !== serverStrip) {
                await writeSetting(PREVIEW_STRIP_SETTING, serverStrip);
            }

            const serverExe = String(data.photoshop_exe || "");
            const localExe = String(readSetting(PS_EXE_SETTING, "") || "");
            if (localExe !== serverExe) {
                await writeSetting(PS_EXE_SETTING, serverExe);
            }
        } finally {
            syncingFromServer = false;
        }
    } catch (_) {
        syncingFromServer = false;
    }
}

function parseViewUrl(src) {
    if (!src || typeof src !== "string") return null;
    try {
        const url = new URL(src, window.location.origin);
        const filename = url.searchParams.get("filename");
        if (!filename) return null;
        return {
            filename,
            subfolder: url.searchParams.get("subfolder") || "",
            type: url.searchParams.get("type") || "temp",
        };
    } catch (_) {
        return null;
    }
}

function pickImageIndex(node, length) {
    if (!length || length <= 1) return 0;
    const raw = node?.overIndex ?? node?.imageIndex ?? 0;
    const idx = Number.isInteger(raw) ? raw : 0;
    return idx >= 0 && idx < length ? idx : 0;
}

function extractNodeImageDescriptor(node) {
    if (!node) return null;

    const outputImages = app.nodeOutputs?.[String(node.id)]?.images;
    if (Array.isArray(outputImages) && outputImages.length > 0) {
        const chosen = outputImages[pickImageIndex(node, outputImages.length)] || outputImages[0];
        if (chosen?.filename) {
            return {
                filename: String(chosen.filename),
                subfolder: String(chosen.subfolder || ""),
                type: String(chosen.type || "temp"),
            };
        }
    }

    if (Array.isArray(node.images) && node.images.length > 0) {
        const chosen = node.images[pickImageIndex(node, node.images.length)] || node.images[0];
        if (chosen?.filename) {
            return {
                filename: String(chosen.filename),
                subfolder: String(chosen.subfolder || ""),
                type: String(chosen.type || "temp"),
            };
        }
    }

    if (Array.isArray(node.imgs) && node.imgs.length > 0) {
        const imgEl = node.imgs[pickImageIndex(node, node.imgs.length)] || node.imgs[0];
        const parsed = parseViewUrl(imgEl?.src || imgEl?.currentSrc || "");
        if (parsed) return parsed;
    }

    const imgWidget = (node.widgets || []).find((w) => w?.name === "image" && typeof w.value === "string");
    if (imgWidget && imgWidget.value.trim()) {
        const raw = imgWidget.value.trim();
        const match = raw.match(/^(.*?)(?:\s+\[(input|temp|output)\])?$/i);
        const rel = (match ? match[1] : raw).replace(/\\/g, "/").trim();
        const imgType = (match && match[2] ? match[2] : "input").toLowerCase();
        if (rel) {
            const parts = rel.split("/");
            const filename = parts.pop() || "";
            const subfolder = parts.join("/");
            if (filename) {
                return { filename, subfolder, type: imgType };
            }
        }
    }

    return null;
}

function isPsBridgeEligibleNode(item) {
    if (!item || item.id === undefined || item.id === null) return false;
    if (extractNodeImageDescriptor(item)) return true;
    const nodeType = item.comfyClass || item.type || item.constructor?.comfyClass || "";
    return IMAGE_NODE_TYPES.has(nodeType);
}

function resolveSelectedImageNode() {
    const selected = Object.values(app.canvas?.selected_nodes || {});
    const withImage = selected.find((n) => extractNodeImageDescriptor(n));
    if (withImage) return withImage;
    const eligible = selected.find((n) => isPsBridgeEligibleNode(n));
    if (eligible) return eligible;
    return lastToolboxNode;
}

function buildPsBridgeMenuItems(node, descriptor) {
    return [
        {
            _naiPsBridgeItem: true,
            content: "发送到 PS（无数据 · 新建文档）",
            callback: () => {
                sendToPhotoshop(descriptor, "new_document", node);
            },
        },
        {
            _naiPsBridgeItem: true,
            content: "发送到 PS（无数据 · 插入当前画布新图层）",
            callback: () => {
                sendToPhotoshop(descriptor, "place_layer", node);
            },
        },
    ];
}

async function triggerSendFromSelectedNode(mode) {
    const node = resolveSelectedImageNode();
    const descriptor = extractNodeImageDescriptor(node);
    if (!descriptor) {
        notifyToast("warn", "暂无可发送的图片", "请先运行生成一张预览图，再点击发送到 Photoshop。");
        return;
    }
    await sendToPhotoshop(descriptor, mode, node);
}

async function sendToPhotoshop(descriptor, mode, node) {
    const layerName = descriptor.filename.replace(/\.[^/.]+$/, "");
    notifyToast("info", "正在发送到 Photoshop", "已自动清除元数据与隐写，正在传输…");
    try {
        const response = await api.fetchApi("/novelai_v2/send_to_photoshop", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                filename: descriptor.filename,
                subfolder: descriptor.subfolder || "",
                type: descriptor.type || "temp",
                mode,
                layer_name: node?.title ? `${node.title}_${layerName}` : layerName,
            }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok || !data.ok) {
            notifyToast("error", "发送到 Photoshop 失败", data.error || `HTTP ${response.status}`);
            return;
        }
        notifyToast("success", "已发送到 Photoshop", data.message || "发送成功");
    } catch (error) {
        notifyToast("error", "发送到 Photoshop 失败", error?.message || String(error));
    }
}

app.registerExtension({
    name: "NovelAI.PreviewAndPhotoshopBridge",
    settings: [
        {
            id: PREVIEW_STRIP_SETTING,
            name: "NovelAI：预览节点强制无数据（清除 PNG 元数据与 NovelAI 像素隐写，不影响原图保存）",
            type: "boolean",
            defaultValue: true,
            onChange: (value) => {
                postPrefs({ preview_strip_metadata: Boolean(value) });
            },
        },
        {
            id: PS_EXE_SETTING,
            name: "NovelAI：Photoshop.exe 路径（留空自动识别）",
            type: "text",
            defaultValue: "",
            attrs: { spellcheck: false },
            onChange: (value) => {
                postPrefs({ photoshop_exe: String(value ?? "").trim() });
            },
        },
    ],
    commands: [
        {
            id: CMD_SEND_NEW_DOC,
            label: "发送到 PS（无数据 · 新建文档）",
            icon: "icon-[lucide--image-up]",
            function: () => triggerSendFromSelectedNode("new_document"),
        },
        {
            id: CMD_SEND_PLACE_LAYER,
            label: "发送到 PS（无数据 · 插入当前画布新图层）",
            icon: "icon-[lucide--layers]",
            function: () => triggerSendFromSelectedNode("place_layer"),
        },
    ],
    getSelectionToolboxCommands(selectedItem) {
        if (!isPsBridgeEligibleNode(selectedItem)) return [];
        lastToolboxNode = selectedItem;
        return [CMD_SEND_NEW_DOC, CMD_SEND_PLACE_LAYER];
    },
    getNodeMenuItems(node) {
        const descriptor = extractNodeImageDescriptor(node);
        if (!descriptor) return [];
        return buildPsBridgeMenuItems(node, descriptor);
    },
    beforeRegisterNodeDef(nodeType) {
        const original = nodeType?.prototype?.getExtraMenuOptions;
        if (original?._naiPsBridgeMenuPatched) return;

        const wrapped = function (_, options) {
            const result = original ? original.apply(this, arguments) : undefined;
            const targetOptions = Array.isArray(options) ? options : (Array.isArray(result) ? result : null);
            const descriptor = extractNodeImageDescriptor(this);
            if (
                targetOptions &&
                descriptor &&
                !targetOptions.some((item) => item && item._naiPsBridgeItem)
            ) {
                if (targetOptions.length > 0 && targetOptions[targetOptions.length - 1] !== null) {
                    targetOptions.push(null);
                }
                targetOptions.push(...buildPsBridgeMenuItems(this, descriptor));
            }
            return result;
        };
        wrapped._naiPsBridgeMenuPatched = true;
        nodeType.prototype.getExtraMenuOptions = wrapped;
    },
    async setup() {
        await syncPrefsOnSetup();
    },
});
