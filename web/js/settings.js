import { app } from "../../../scripts/app.js";
import { api } from "../../../scripts/api.js";

const TOKEN_SETTING = "NovelAI.ModularV2.PersistentToken";
let syncing = false;
const modelNodeRefreshers = new Set();

function refreshAllModelNodes() {
    for (const refresh of Array.from(modelNodeRefreshers)) {
        try {
            refresh();
        } catch (_) {}
    }
}

async function syncToken(value) {
    if (syncing) return;
    syncing = true;
    try {
        await api.fetchApi("/novelai_tiled_upscale/token", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ token: typeof value === "string" ? value.trim() : "" }),
        });
        refreshAllModelNodes();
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

async function refreshBalance(node, statusWidget, renderOpusUsage = () => {}) {
    statusWidget.value = "正在刷新积分…";
    node.setDirtyCanvas(true, true);
    try {
        const response = await api.fetchApi("/novelai_v2/account");
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "读取失败");
        statusWidget.value = data.summary || "积分信息不可用";
        renderOpusUsage(data.opus_usage);
    } catch (error) {
        statusWidget.value = `积分读取失败：${error.message}`;
        renderOpusUsage(null, error.message);
    }
    node.setDirtyCanvas(true, true);
}

function methodLabel(item) {
    if (item.method === "official-login") return "官方账号";
    if (item.method === "token") return "官方 Token";
    if (item.relay_protocol === "openai-images") return "OpenAI 兼容";
    if (item.relay_protocol === "models") return "Models 中转";
    return "原生中转站";
}

function accountSubtitle(item) {
    if (item.method === "official-login") return item.email_hint ? `官网账号：${item.email_hint}` : "https://image.novelai.net";
    if (item.method === "token") return "https://image.novelai.net";
    const base = item.image_base_url || item.api_base_url || "";
    return item.relay_protocol === "openai-images" && item.relay_model ? `${base} · 模型 ${item.relay_model}` : base;
}

function stopCanvasEvents(el) {
    for (const evt of ["keydown", "keyup", "keypress", "pointerdown", "mousedown", "wheel"]) {
        el.addEventListener(evt, (event) => event.stopPropagation());
    }
}

async function apiJson(url, options = {}) {
    const response = await api.fetchApi(url, options);
    const data = await response.json().catch(() => ({}));
    return { ok: response.ok, status: response.status, data };
}

function openAuthManagerDialog() {
    if (typeof document === "undefined") return;
    const existing = document.getElementById("nai-auth-manager-overlay");
    if (existing) existing.remove();

    const overlay = document.createElement("div");
    overlay.id = "nai-auth-manager-overlay";
    overlay.style.cssText = "position:fixed;inset:0;z-index:10050;background:rgba(0,0,0,0.62);display:flex;align-items:center;justify-content:center;padding:16px;font:13px/1.45 sans-serif;color:#e5e7eb;";
    stopCanvasEvents(overlay);

    const dialog = document.createElement("div");
    dialog.style.cssText = "width:min(680px,96vw);max-height:90vh;display:flex;flex-direction:column;background:#1b1d22;border:1px solid #3c424e;border-radius:10px;box-shadow:0 18px 48px rgba(0,0,0,0.55);overflow:hidden;";
    dialog.onclick = (e) => e.stopPropagation();

    const header = document.createElement("div");
    header.style.cssText = "display:flex;align-items:center;justify-content:space-between;padding:12px 16px;background:#22262e;border-bottom:1px solid #353b47;";
    const hTitle = document.createElement("div");
    hTitle.innerHTML = "<strong style='font-size:15px'>NovelAI 账号与第三方中转站</strong><div style='font-size:11px;color:#9ca3af;margin-top:2px'>凭据仅保存在本机 ComfyUI 用户目录，绝不会写入工作流 JSON</div>";
    const closeBtn = document.createElement("button");
    closeBtn.textContent = "✕ 关闭";
    closeBtn.style.cssText = "background:#2c323d;color:#e5e7eb;border:1px solid #485060;border-radius:6px;padding:4px 10px;cursor:pointer;";
    closeBtn.onclick = () => overlay.remove();
    header.append(hTitle, closeBtn);

    const body = document.createElement("div");
    body.style.cssText = "padding:14px 16px;overflow-y:auto;display:flex;flex-direction:column;gap:12px;";

    const statusBox = document.createElement("div");
    statusBox.style.cssText = "display:none;padding:8px 10px;border-radius:6px;font-size:12px;word-break:break-word;";
    function setBanner(type, text) {
        if (!text) {
            statusBox.style.display = "none";
            return;
        }
        statusBox.style.display = "block";
        const palette = {
            ok: "background:#143325;border:1px solid #26734d;color:#a7f3d0;",
            warn: "background:#382b12;border:1px solid #8a641c;color:#fde68a;",
            err: "background:#3b181b;border:1px solid #8c2d34;color:#fecaca;",
            info: "background:#1c293a;border:1px solid #365780;color:#bfdbfe;",
        };
        statusBox.style.cssText = `display:block;padding:8px 10px;border-radius:6px;font-size:12px;word-break:break-word;${palette[type] || palette.info}`;
        statusBox.textContent = text;
    }

    const listTitle = document.createElement("div");
    listTitle.style.cssText = "display:flex;align-items:center;justify-content:space-between;font-weight:600;font-size:12px;color:#cbd5e1;";
    listTitle.textContent = "已保存账号 / 中转站（一键切换）";
    const listWrap = document.createElement("div");
    listWrap.style.cssText = "display:flex;flex-direction:column;gap:6px;";

    const formCard = document.createElement("div");
    formCard.style.cssText = "border:1px solid #353b47;border-radius:8px;padding:12px;background:#16181d;display:flex;flex-direction:column;gap:10px;";

    const formHead = document.createElement("div");
    formHead.style.cssText = "display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;";
    const formTitle = document.createElement("b");
    formTitle.textContent = "添加账号 / 中转站";
    const tabBar = document.createElement("div");
    tabBar.style.cssText = "display:flex;gap:6px;flex-wrap:wrap;";
    formHead.append(formTitle, tabBar);

    let activeTab = "relay";
    let editingId = "";
    let currentState = { accounts: [], active_id: "", legacy_token_configured: false, using_legacy_fallback: false };

    const inputStyle = "width:100%;box-sizing:border-box;background:#101216;color:#f3f4f6;border:1px solid #3b4250;border-radius:6px;padding:6px 8px;font:12px sans-serif;";
    const btnStyle = "background:#2a303b;color:#e5e7eb;border:1px solid #475062;border-radius:6px;padding:5px 10px;cursor:pointer;font:12px sans-serif;";
    const primaryBtnStyle = "background:#2563eb;color:#fff;border:1px solid #3b82f6;border-radius:6px;padding:6px 12px;cursor:pointer;font:600 12px sans-serif;";

    function labeledField(labelText, inputEl, hintText = "") {
        const row = document.createElement("div");
        row.style.cssText = "display:flex;flex-direction:column;gap:4px;";
        const lbl = document.createElement("label");
        lbl.style.cssText = "font-size:12px;color:#cbd5e1;";
        lbl.textContent = labelText;
        row.append(lbl, inputEl);
        if (hintText) {
            const hint = document.createElement("div");
            hint.style.cssText = "font-size:11px;color:#9ca3af;";
            hint.textContent = hintText;
            row.appendChild(hint);
        }
        return row;
    }

    const nameInput = document.createElement("input");
    nameInput.placeholder = "例如：我的自建中转 / 官方主号";
    nameInput.style.cssText = inputStyle;

    // Tab 1: Official Persistent Token
    const tokenInput = document.createElement("input");
    tokenInput.type = "password";
    tokenInput.autocomplete = "off";
    tokenInput.placeholder = "输入官网 Persistent API Token（pst-...）";
    tokenInput.style.cssText = inputStyle;

    // Tab 2: Official Email + Password Login
    const emailInput = document.createElement("input");
    emailInput.type = "email";
    emailInput.autocomplete = "off";
    emailInput.placeholder = "NovelAI 官方登录邮箱";
    emailInput.style.cssText = inputStyle;

    const passInput = document.createElement("input");
    passInput.type = "password";
    passInput.autocomplete = "off";
    passInput.placeholder = "NovelAI 官方登录密码（仅本机派生，绝不保存明文）";
    passInput.style.cssText = inputStyle;

    // Tab 3: Third-party Relay
    const presetRow = document.createElement("div");
    presetRow.style.cssText = "display:flex;gap:6px;flex-wrap:wrap;align-items:center;";
    const presetLbl = document.createElement("span");
    presetLbl.style.cssText = "font-size:11px;color:#9ca3af;";
    presetLbl.textContent = "快速模板：";
    presetRow.appendChild(presetLbl);

    const protocolSelect = document.createElement("select");
    protocolSelect.style.cssText = inputStyle;
    [
        ["native", "NovelAI 原生协议（推荐：完整支持 V5 / 角色 / Vibe / 放大）"],
        ["models", "原生协议 + /v1/models 校验（常见商业中转）"],
        ["openai-images", "OpenAI /v1/images/generations 兼容（仅基础文生图）"],
    ].forEach(([val, text]) => {
        const opt = document.createElement("option");
        opt.value = val;
        opt.textContent = text;
        protocolSelect.appendChild(opt);
    });

    const relayImageUrlInput = document.createElement("input");
    relayImageUrlInput.placeholder = "例如：https://nai.langbai.cc 或 http://127.0.0.1:8080";
    relayImageUrlInput.style.cssText = inputStyle;

    const relayApiUrlInput = document.createElement("input");
    relayApiUrlInput.placeholder = "可选，留空自动与上方中转站地址一致";
    relayApiUrlInput.style.cssText = inputStyle;

    const relayKeyInput = document.createElement("input");
    relayKeyInput.type = "password";
    relayKeyInput.autocomplete = "off";
    relayKeyInput.placeholder = "输入中转站 API Key / Token";
    relayKeyInput.style.cssText = inputStyle;

    const relayModelInput = document.createElement("input");
    relayModelInput.placeholder = "例如：nai-diffusion-5-full 或中转站提供的模型名";
    relayModelInput.style.cssText = inputStyle;
    const relayModelWrap = labeledField("OpenAI 兼容生图模型名（relay_model）", relayModelInput, "仅在使用 OpenAI Images 兼容接口时需要填写。");

    function addPreset(text, applyFn) {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = text;
        b.style.cssText = "background:#252a34;color:#93c5fd;border:1px solid #3b4a64;border-radius:4px;padding:3px 8px;cursor:pointer;font-size:11px;";
        b.onclick = () => {
            applyFn();
            syncVisibility();
        };
        presetRow.appendChild(b);
    }
    addPreset("浪白中转", () => {
        if (!nameInput.value.trim()) nameInput.value = "浪白中转";
        protocolSelect.value = "native";
        relayImageUrlInput.value = "https://nai.langbai.cc";
        relayApiUrlInput.value = "";
    });
    addPreset("本机自建 (http)", () => {
        if (!nameInput.value.trim()) nameInput.value = "本机自建中转";
        protocolSelect.value = "native";
        relayImageUrlInput.value = "http://127.0.0.1:8080";
        relayApiUrlInput.value = "";
    });
    addPreset("公益 / OpenAI 兼容", () => {
        if (!nameInput.value.trim()) nameInput.value = "公益中转站";
        protocolSelect.value = "openai-images";
        relayApiUrlInput.value = "";
        if (!relayModelInput.value.trim()) relayModelInput.value = "nai-diffusion-5-full";
    });

    const tabFields = document.createElement("div");
    tabFields.style.cssText = "display:flex;flex-direction:column;gap:8px;";

    const tokenPanel = document.createElement("div");
    tokenPanel.style.cssText = "display:flex;flex-direction:column;gap:8px;";
    tokenPanel.append(labeledField("Persistent API Token", tokenInput, "在 NovelAI 官网 User Settings -> Account -> Get Persistent API Token 获取。"));

    const loginPanel = document.createElement("div");
    loginPanel.style.cssText = "display:flex;flex-direction:column;gap:8px;";
    loginPanel.append(
        labeledField("官方邮箱", emailInput),
        labeledField("官方密码", passInput, "密码仅在本机按 BLAKE2b + Argon2id 派生后直连官方 https://image.novelai.net/user/login 换取 Token；若开了 2FA 请用官方 Token 模式。"),
    );

    const relayPanel = document.createElement("div");
    relayPanel.style.cssText = "display:flex;flex-direction:column;gap:8px;";
    relayPanel.append(
        presetRow,
        labeledField("中转站协议", protocolSelect),
        labeledField("中转站地址（Image / 主地址）", relayImageUrlInput, "支持 https:// 商业/公益中转，或 http://127.0.0.1:... 自建中转；误贴了 /ai/generate-image 后缀会自动修正。"),
        labeledField("中转站 API / 模型列表地址（可选）", relayApiUrlInput),
        labeledField("中转站 Key", relayKeyInput),
        relayModelWrap,
    );

    const nameRow = labeledField("显示名称", nameInput);
    tabFields.append(nameRow, tokenPanel, loginPanel, relayPanel);

    const actionRow = document.createElement("div");
    actionRow.style.cssText = "display:flex;gap:8px;flex-wrap:wrap;align-items:center;padding-top:4px;";
    const testBtn = document.createElement("button");
    testBtn.type = "button";
    testBtn.textContent = "测试连接";
    testBtn.style.cssText = btnStyle;
    const saveBtn = document.createElement("button");
    saveBtn.type = "button";
    saveBtn.textContent = "保存并启用";
    saveBtn.style.cssText = primaryBtnStyle;
    const cancelEditBtn = document.createElement("button");
    cancelEditBtn.type = "button";
    cancelEditBtn.textContent = "取消编辑";
    cancelEditBtn.style.cssText = btnStyle;
    cancelEditBtn.style.display = "none";
    actionRow.append(testBtn, saveBtn, cancelEditBtn);

    const tabButtons = {};
    [
        ["relay", "第三方中转站"],
        ["official-login", "官方账号登录"],
        ["token", "官方 Token"],
    ].forEach(([key, label]) => {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = label;
        b.onclick = () => {
            activeTab = key;
            syncVisibility();
        };
        tabButtons[key] = b;
        tabBar.appendChild(b);
    });

    function syncVisibility() {
        for (const [k, b] of Object.entries(tabButtons)) {
            const on = k === activeTab;
            b.style.cssText = on
                ? "background:#2563eb;color:#fff;border:1px solid #3b82f6;border-radius:6px;padding:4px 10px;cursor:pointer;font:600 12px sans-serif;"
                : "background:#252a34;color:#cbd5e1;border:1px solid #3c424e;border-radius:6px;padding:4px 10px;cursor:pointer;font:12px sans-serif;";
        }
        tokenPanel.style.display = activeTab === "token" ? "flex" : "none";
        loginPanel.style.display = activeTab === "official-login" ? "flex" : "none";
        relayPanel.style.display = activeTab === "relay" ? "flex" : "none";
        relayModelWrap.style.display = activeTab === "relay" && protocolSelect.value === "openai-images" ? "flex" : "none";
        testBtn.style.display = activeTab === "official-login" ? "none" : "inline-block";
        saveBtn.textContent = activeTab === "official-login"
            ? "登录官方账号并启用"
            : (editingId ? "更新并启用" : "保存并启用");
        formTitle.textContent = editingId ? "编辑已有配置" : "添加账号 / 中转站";
        cancelEditBtn.style.display = editingId ? "inline-block" : "none";
        tokenInput.placeholder = editingId ? "留空保持当前已保存的 Token 不变" : "输入官网 Persistent API Token（pst-...）";
        relayKeyInput.placeholder = editingId ? "留空保持当前已保存的中转 Key 不变" : "输入中转站 API Key / Token";
    }
    protocolSelect.onchange = syncVisibility;

    function resetForm(tab = activeTab) {
        editingId = "";
        activeTab = tab;
        nameInput.value = "";
        tokenInput.value = "";
        emailInput.value = "";
        passInput.value = "";
        protocolSelect.value = "native";
        relayImageUrlInput.value = "";
        relayApiUrlInput.value = "";
        relayKeyInput.value = "";
        relayModelInput.value = "";
        syncVisibility();
    }
    cancelEditBtn.onclick = () => resetForm(activeTab);

    function collectPayload() {
        if (activeTab === "token") {
            return {
                id: editingId || undefined,
                label: nameInput.value.trim() || "官方 Token",
                method: "token",
                token: tokenInput.value.trim(),
                activate: true,
            };
        }
        return {
            id: editingId || undefined,
            label: nameInput.value.trim(),
            method: "relay",
            relay_protocol: protocolSelect.value,
            image_base_url: relayImageUrlInput.value.trim(),
            api_base_url: relayApiUrlInput.value.trim(),
            token: relayKeyInput.value.trim(),
            relay_model: protocolSelect.value === "openai-images" ? relayModelInput.value.trim() : "",
            activate: true,
        };
    }

    function renderList() {
        listWrap.innerHTML = "";
        const accounts = currentState.accounts || [];
        if (currentState.using_legacy_fallback) {
            const note = document.createElement("div");
            note.style.cssText = "padding:8px 10px;border-radius:6px;background:#1e2633;border:1px solid #364a66;font-size:12px;color:#bfdbfe;";
            note.textContent = `当前正在使用 ComfyUI 设置中的旧版 Persistent Token 兜底（${currentState.legacy_token_masked || "已配置"}）。新增或切换下方任意账号后将优先使用多账号配置。`;
            listWrap.appendChild(note);
        }
        if (!accounts.length) {
            const empty = document.createElement("div");
            empty.style.cssText = "padding:10px;border-radius:6px;border:1px dashed #3c424e;color:#9ca3af;font-size:12px;text-align:center;";
            empty.textContent = "暂未保存任何多账号或中转站配置，可在下方添加后一键切换。";
            listWrap.appendChild(empty);
            return;
        }
        for (const item of accounts) {
            const row = document.createElement("div");
            row.style.cssText = item.active
                ? "display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 10px;border-radius:7px;background:#15251f;border:1px solid #2c7a57;"
                : "display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 10px;border-radius:7px;background:#16181d;border:1px solid #323743;";
            const info = document.createElement("div");
            info.style.cssText = "min-width:0;flex:1;";
            const top = document.createElement("div");
            top.style.cssText = "display:flex;align-items:center;gap:6px;flex-wrap:wrap;";
            const lbl = document.createElement("strong");
            lbl.textContent = item.label || "未命名";
            const badge = document.createElement("span");
            badge.style.cssText = "font-size:11px;padding:1px 6px;border-radius:4px;background:#262b36;color:#93c5fd;border:1px solid #394457;";
            badge.textContent = methodLabel(item);
            top.append(lbl, badge);
            if (item.active) {
                const activeBadge = document.createElement("span");
                activeBadge.style.cssText = "font-size:11px;padding:1px 6px;border-radius:4px;background:#14532d;color:#86efac;border:1px solid #22c55e;";
                activeBadge.textContent = "使用中";
                top.appendChild(activeBadge);
            }
            const sub = document.createElement("div");
            sub.style.cssText = "font-size:11px;color:#9ca3af;margin-top:2px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;";
            sub.textContent = `${accountSubtitle(item)} · Key: ${item.token_masked || "已保存"}`;
            info.append(top, sub);

            const btns = document.createElement("div");
            btns.style.cssText = "display:flex;gap:5px;flex-shrink:0;";
            if (!item.active) {
                const useBtn = document.createElement("button");
                useBtn.type = "button";
                useBtn.textContent = "切换";
                useBtn.style.cssText = primaryBtnStyle;
                useBtn.style.padding = "4px 9px";
                useBtn.onclick = async () => {
                    setBanner("info", `正在切换至「${item.label}」…`);
                    const res = await apiJson("/novelai_v2/auth/accounts/activate", {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({ id: item.id }),
                    });
                    if (!res.ok) {
                        setBanner("err", res.data.error || "切换失败");
                        return;
                    }
                    currentState = res.data.state;
                    renderList();
                    refreshAllModelNodes();
                    setBanner("ok", `已一键切换为「${item.label}」。`);
                };
                btns.appendChild(useBtn);
            }
            const probeBtn = document.createElement("button");
            probeBtn.type = "button";
            probeBtn.textContent = "测试";
            probeBtn.style.cssText = btnStyle;
            probeBtn.onclick = async () => {
                setBanner("info", `正在测试「${item.label}」连通性…`);
                const res = await apiJson("/novelai_v2/auth/accounts/test", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ id: item.id }),
                });
                setBanner(res.data.ok ? (res.data.partial ? "warn" : "ok") : "err", res.data.message || res.data.error || "测试完成");
            };
            const editBtn = document.createElement("button");
            editBtn.type = "button";
            editBtn.textContent = "编辑";
            editBtn.style.cssText = btnStyle;
            editBtn.onclick = () => {
                editingId = item.id;
                nameInput.value = item.label || "";
                if (item.method === "relay") {
                    activeTab = "relay";
                    protocolSelect.value = item.relay_protocol || "native";
                    relayImageUrlInput.value = item.image_base_url || "";
                    relayApiUrlInput.value = item.api_base_url && item.api_base_url !== item.image_base_url ? item.api_base_url : "";
                    relayKeyInput.value = "";
                    relayModelInput.value = item.relay_model || "";
                } else {
                    activeTab = "token";
                    tokenInput.value = "";
                }
                syncVisibility();
                setBanner("info", `正在编辑「${item.label}」，若不修改密钥可直接留空。`);
            };
            const delBtn = document.createElement("button");
            delBtn.type = "button";
            delBtn.textContent = "删除";
            delBtn.style.cssText = "background:#381c20;color:#fca5a5;border:1px solid #7f2f38;border-radius:6px;padding:4px 8px;cursor:pointer;font:12px sans-serif;";
            delBtn.onclick = async () => {
                const res = await apiJson("/novelai_v2/auth/accounts/delete", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ id: item.id }),
                });
                if (!res.ok) {
                    setBanner("err", res.data.error || "删除失败");
                    return;
                }
                if (editingId === item.id) resetForm();
                currentState = res.data.state;
                renderList();
                refreshAllModelNodes();
                setBanner("ok", `已删除「${item.label}」。`);
            };
            btns.append(probeBtn, editBtn, delBtn);
            row.append(info, btns);
            listWrap.appendChild(row);
        }
    }

    testBtn.onclick = async () => {
        setBanner("info", "正在探测接口连通性…");
        const res = await apiJson("/novelai_v2/auth/accounts/test", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(collectPayload()),
        });
        setBanner(res.data.ok ? (res.data.partial ? "warn" : "ok") : "err", res.data.message || res.data.error || "探测失败");
    };

    saveBtn.onclick = async () => {
        if (activeTab === "official-login") {
            setBanner("info", "正在本机派生登录密钥并向 NovelAI 官方换取 Token…");
            const res = await apiJson("/novelai_v2/auth/accounts/official-login", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    id: editingId || undefined,
                    label: nameInput.value.trim(),
                    email: emailInput.value.trim(),
                    password: passInput.value,
                    activate: true,
                }),
            });
            passInput.value = "";
            if (!res.ok) {
                setBanner("err", res.data.error || "官方登录失败");
                return;
            }
            currentState = res.data.state;
            resetForm("official-login");
            renderList();
            refreshAllModelNodes();
            setBanner("ok", `官方登录成功！已保存并切换为「${res.data.account?.label || "官方账号"}」。`);
            return;
        }
        setBanner("info", "正在保存配置…");
        const res = await apiJson("/novelai_v2/auth/accounts/save", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(collectPayload()),
        });
        if (!res.ok) {
            setBanner("err", res.data.error || "保存失败");
            return;
        }
        currentState = res.data.state;
        resetForm(activeTab);
        renderList();
        refreshAllModelNodes();
        setBanner("ok", `已保存并启用「${res.data.account?.label || "配置"}」。`);
    };

    formCard.append(formHead, tabFields, actionRow);
    body.append(statusBox, listTitle, listWrap, formCard);
    dialog.append(header, body);
    overlay.appendChild(dialog);
    overlay.onclick = () => overlay.remove();
    document.body.appendChild(overlay);
    syncVisibility();

    apiJson("/novelai_v2/auth/accounts").then((res) => {
        if (!res.ok) {
            setBanner("err", res.data.error || "无法加载已保存账号列表");
            return;
        }
        currentState = res.data;
        renderList();
    });
}

function setupModelCard(node) {
    const status = node.addWidget("text", "积分与订阅", "点击刷新", () => {}, { serialize: false });
    status.disabled = true;
    const usageCard = setupOpusUsageCard(node);
    const refresh = () => refreshBalance(node, status, usageCard.render);
    modelNodeRefreshers.add(refresh);
    const originalRemoved = node.onRemoved;
    node.onRemoved = function() {
        modelNodeRefreshers.delete(refresh);
        return originalRemoved?.apply(this, arguments);
    };
    node.addWidget("button", "刷新积分", null, refresh, { serialize: false });
    node.addWidget("button", "账号 / 中转站", null, () => openAuthManagerDialog(), { serialize: false });
    setTimeout(refresh, 100);
}

function setupOpusUsageCard(node) {
    if (!node.addCustomWidget) return { render: () => {} };
    let visible = false;
    let latestUsage = null;
    let latestError = "";

    function roundedRect(ctx, x, y, width, height, radius) {
        ctx.beginPath();
        if (ctx.roundRect) ctx.roundRect(x, y, width, height, radius);
        else ctx.rect(x, y, width, height);
    }

    function clippedText(ctx, value, maxWidth) {
        const text = String(value || "");
        if (ctx.measureText(text).width <= maxWidth) return text;
        let result = text;
        while (result && ctx.measureText(`${result}…`).width > maxWidth) result = result.slice(0, -1);
        return `${result}…`;
    }

    const cardWidget = {
        name: "V5 Opus 免费额度",
        type: "customCanvas",
        value: "",
        serialize: false,
        computeSize: width => visible ? [width, 82] : [0, -4],
        draw(ctx, _node, width, y) {
            if (!visible) return;
            const liteGraph = globalThis.LiteGraph ?? {};
            const background = liteGraph.WIDGET_BGCOLOR || "#222";
            const border = liteGraph.WIDGET_OUTLINE_COLOR || "#555";
            const text = liteGraph.WIDGET_TEXT_COLOR || "#ddd";
            const secondary = liteGraph.WIDGET_SECONDARY_TEXT_COLOR || text;
            const cssPrimary = typeof document === "undefined" ? "" : getComputedStyle(document.documentElement)
                .getPropertyValue("--p-primary-color").trim();
            const accent = cssPrimary || text;
            const x = 10;
            const cardY = y + 2;
            const cardWidth = Math.max(40, width - 20);
            const usage = latestUsage;
            let amount = "—";
            let detail = latestError ? "额度读取失败" : "当前订阅未返回 Opus V5 免费额度";
            let refill = latestError || "非 Opus 订阅通常不会提供此额度。";
            let progress = 0;
            if (usage?.available) {
                const percent = Math.max(0, Number(usage.percent || 0));
                const displayPercent = Math.min(100, Math.round(percent * 10) / 10);
                amount = `${displayPercent}%`;
                detail = usage.is_negative
                    ? "免费额度已用完，生成将消耗 Anlas"
                    : `${displayPercent}% 剩余（约 ${Number(usage.remaining_images || 0)} 张）`;
                refill = `每日恢复 ${Number(usage.refill_percent_per_day || 0)}%（约 ${Number(usage.refill_images_per_day || 0)} 张）`;
                progress = Math.min(100, percent) / 100;
            }

            ctx.save();
            roundedRect(ctx, x, cardY, cardWidth, 76, 8);
            ctx.fillStyle = background;
            ctx.fill();
            ctx.strokeStyle = border;
            ctx.lineWidth = 1;
            ctx.stroke();
            ctx.textBaseline = "middle";
            ctx.font = `600 ${liteGraph.NODE_TEXT_SIZE || 14}px sans-serif`;
            ctx.fillStyle = text;
            ctx.fillText("V5 Opus 免费生成额度", x + 10, cardY + 16);
            ctx.textAlign = "right";
            ctx.fillText(amount, x + cardWidth - 10, cardY + 16);
            ctx.textAlign = "left";
            ctx.font = `500 ${Math.max(11, (liteGraph.NODE_TEXT_SIZE || 14) - 1)}px sans-serif`;
            ctx.fillText(clippedText(ctx, detail, cardWidth - 20), x + 10, cardY + 34);
            roundedRect(ctx, x + 10, cardY + 44, cardWidth - 20, 7, 4);
            ctx.fillStyle = border;
            ctx.fill();
            if (progress > 0) {
                roundedRect(ctx, x + 10, cardY + 44, (cardWidth - 20) * progress, 7, 4);
                ctx.fillStyle = accent;
                ctx.fill();
            }
            ctx.font = `500 ${Math.max(10, (liteGraph.NODE_TEXT_SIZE || 14) - 2)}px sans-serif`;
            ctx.fillStyle = secondary;
            ctx.fillText(clippedText(ctx, refill, cardWidth - 20), x + 10, cardY + 65);
            ctx.restore();
        },
    };
    node.addCustomWidget(cardWidget);

    function isV5Selected() {
        return String(widget(node, "model")?.value || "").startsWith("V5 ");
    }

    function resizeNode() {
        node._naiReloadRoles = () => {
        try {
            const parsed = JSON.parse(storage.value || "[]");
            roles = Array.isArray(parsed) ? parsed : [];
        } catch (_) {
            roles = [];
        }
        render();
        node.setDirtyCanvas(true, true);
    };

    setTimeout(() => {
            const size = node.computeSize?.();
            if (size) node.setSize([Math.max(320, Number(node.size?.[0] || size[0])), size[1]]);
            node.setDirtyCanvas(true, true);
        }, 0);
    }

    function paint() {
        const nextVisible = isV5Selected();
        if (visible !== nextVisible) {
            visible = nextVisible;
            resizeNode();
        }
        node.setDirtyCanvas(true, true);
    }

    const modelWidget = widget(node, "model");
    if (modelWidget) {
        const originalCallback = modelWidget.callback;
        modelWidget.callback = function(value, ...args) {
            const result = originalCallback?.call(this, value, ...args);
            paint();
            return result;
        };
    }
    setTimeout(paint, 0);
    return {
        render(usage, error = "") {
            latestUsage = usage;
            latestError = error;
            paint();
        },
    };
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

function linkedModel(node) {
    const input = (node.inputs ?? []).find((item) => item.name === "nai_pipe");
    if (!input?.link) return null;
    const link = app.graph?.links?.[input.link];
    const origin = link ? app.graph.getNodeById(link.origin_id) : null;
    return origin ? String(widget(origin, "model")?.value || "") : null;
}

function characterLimit(node) {
    const model = linkedModel(node);
    return model?.includes("V5") ? 32 : 6;
}

function defaultRole(index) {
    return { name: `角色 ${index + 1}`, positive: "", negative: "", enabled: true,
             ai_choice: true, row: 2, col: 2, x: 0.5, y: 0.5 };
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

    function positionPad(role, aiCheckboxInput) {
        const container = document.createElement("div");
        container.style.cssText = "display:flex;gap:10px;align-items:center;justify-content:center;flex-wrap:wrap;margin-top:8px;";

        const wrap = document.createElement("div");
        wrap.style.cssText = "position:relative;flex:1 1 160px;max-width:210px;margin:0;border:1px solid #777;border-radius:4px;background-color:#111;background-image:linear-gradient(#ffffff18 1px,transparent 1px),linear-gradient(90deg,#ffffff18 1px,transparent 1px);background-size:20% 20%;cursor:crosshair;touch-action:none;";
        const size = linkedCoreSize(node) || [1, 1];
        wrap.style.aspectRatio = `${size[0]} / ${size[1]}`;
        const x = Math.max(0, Math.min(1, Number(role.x ?? ((Number(role.col ?? 2) + .5) / 5))));
        const y = Math.max(0, Math.min(1, Number(role.y ?? ((Number(role.row ?? 2) + .5) / 5))));
        role.x = x; role.y = y;
        const marker = document.createElement("div");
        marker.style.cssText = `position:absolute;left:${x * 100}%;top:${y * 100}%;width:14px;height:14px;border:2px solid white;border-radius:50%;background:#4f8cff;box-shadow:0 1px 5px #000;transform:translate(-50%,-50%);pointer-events:none;`;
        const coordinates = document.createElement("span");
        coordinates.textContent = `x ${x.toFixed(3)} · y ${y.toFixed(3)}`;
        coordinates.style.cssText = "position:absolute;right:4px;bottom:3px;padding:2px 4px;border-radius:3px;background:#000a;color:#ddd;font:10px monospace;pointer-events:none;";
        wrap.title = "在画布任意位置点击或拖动；也可以在右侧直接手输数值";
        wrap.append(marker, coordinates);

        // 右侧空白区域：直接手动输入 X / Y 坐标参数 + 快捷位置按钮
        const panel = document.createElement("div");
        panel.style.cssText = "flex:0 0 132px;display:flex;flex-direction:column;gap:6px;padding:7px;border:1px solid #3c3c3c;border-radius:5px;background:#1b1b1b;";

        const panelTitle = document.createElement("div");
        panelTitle.textContent = "手动坐标 (0~1 / 百分比)";
        panelTitle.style.cssText = "font-size:10.5px;color:#aaa;line-height:1.2;";
        panel.append(panelTitle);

        function stopKeys(el) {
            for (const evName of ["keydown", "keyup", "keypress", "pointerdown", "mousedown", "click"]) {
                el.addEventListener(evName, ev => ev.stopPropagation());
            }
        }

        function buildCoordField(axisLabel, initialVal) {
            const row = document.createElement("label");
            row.style.cssText = "display:flex;align-items:center;justify-content:space-between;gap:6px;font-size:11.5px;color:#ddd;";
            const span = document.createElement("span");
            span.textContent = axisLabel;
            span.style.cssText = "font-weight:bold;color:#8ab4f8;min-width:12px;";
            const input = document.createElement("input");
            input.type = "number";
            input.min = "0";
            input.max = "100";
            input.step = "0.01";
            input.value = initialVal.toFixed(3);
            input.title = "输入 0~1 小数（如 0.35），或直接输入 0~100 百分比（如 35 自动转为 0.350）";
            input.style.cssText = "box-sizing:border-box;width:88px;padding:3px 5px;background:#111;color:#eee;border:1px solid #555;border-radius:3px;font:11.5px monospace;";
            stopKeys(input);
            row.append(span, input);
            return { row, input };
        }

        const xField = buildCoordField("X", x);
        const yField = buildCoordField("Y", y);
        panel.append(xField.row, yField.row);

        const quickRow = document.createElement("div");
        quickRow.style.cssText = "display:flex;gap:4px;margin-top:2px;";
        for (const [label, qx, qy] of [["左", 0.25, null], ["中", 0.5, 0.5], ["右", 0.75, null]]) {
            const qBtn = document.createElement("button");
            qBtn.textContent = label;
            qBtn.title = qy === null ? `将 X 设为 ${qx}` : `居中 (${qx}, ${qy})`;
            qBtn.style.cssText = "flex:1;padding:2px 0;font-size:11px;background:#2c2c2c;color:#ddd;border:1px solid #555;border-radius:3px;cursor:pointer;";
            stopKeys(qBtn);
            qBtn.onclick = ev => {
                ev.preventDefault();
                applyCoords(qx, qy === null ? role.y : qy, null);
            };
            quickRow.append(qBtn);
        }
        panel.append(quickRow);

        function normalizeManualCoord(raw) {
            let num = Number(raw);
            if (!Number.isFinite(num)) return null;
            if (num > 1 && num <= 100) num = num / 100;
            return Math.max(0, Math.min(1, Math.round(num * 1000) / 1000));
        }

        function applyCoords(nextX, nextY, typingAxis) {
            if (typingAxis !== null && role.ai_choice !== false) {
                role.ai_choice = false;
                if (aiCheckboxInput) aiCheckboxInput.checked = false;
                wrap.style.opacity = "1";
            }
            role.x = Math.max(0, Math.min(1, nextX));
            role.y = Math.max(0, Math.min(1, nextY));
            role.col = Math.max(0, Math.min(4, Math.floor(role.x * 5)));
            role.row = Math.max(0, Math.min(4, Math.floor(role.y * 5)));
            marker.style.left = `${role.x * 100}%`;
            marker.style.top = `${role.y * 100}%`;
            coordinates.textContent = `x ${role.x.toFixed(3)} · y ${role.y.toFixed(3)}`;
            if (typingAxis !== "x") xField.input.value = role.x.toFixed(3);
            if (typingAxis !== "y") yField.input.value = role.y.toFixed(3);
            persist();
        }

        xField.input.oninput = () => {
            const v = normalizeManualCoord(xField.input.value);
            if (v !== null) applyCoords(v, role.y, "x");
        };
        xField.input.onchange = () => {
            const v = normalizeManualCoord(xField.input.value);
            applyCoords(v !== null ? v : role.x, role.y, "done");
        };
        yField.input.oninput = () => {
            const v = normalizeManualCoord(yField.input.value);
            if (v !== null) applyCoords(role.x, v, "y");
        };
        yField.input.onchange = () => {
            const v = normalizeManualCoord(yField.input.value);
            applyCoords(role.x, v !== null ? v : role.y, "done");
        };

        const setPosition = event => {
            if (role.ai_choice) return;
            const bounds = wrap.getBoundingClientRect();
            const nx = Math.max(0, Math.min(1, (event.clientX - bounds.left) / bounds.width));
            const ny = Math.max(0, Math.min(1, (event.clientY - bounds.top) / bounds.height));
            applyCoords(nx, ny, null);
        };
        wrap.onpointerdown = event => {
            if (role.ai_choice) return;
            wrap.setPointerCapture?.(event.pointerId); setPosition(event);
        };
        wrap.onpointermove = event => { if (wrap.hasPointerCapture?.(event.pointerId)) setPosition(event); };
        wrap.style.opacity = role.ai_choice ? "0.45" : "1";

        container.append(wrap, panel);
        return container;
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
        const limit = characterLimit(node);
        title.textContent = `角色分区（${roles.length}/${limit}）`;
        add.disabled = roles.length >= limit;
        cards.replaceChildren();
        roles.forEach((role, index) => {
            const card = document.createElement("section");
            card.style.cssText = "padding:7px;margin-top:7px;border:1px solid #4b4b4b;border-radius:6px;background:#242424;";
            const bar = document.createElement("div");
            bar.style.cssText = "display:flex;gap:4px;align-items:center;";
            const name = document.createElement("b"); name.textContent = role.name || `角色 ${index + 1}`; name.style.flex = "1";
            for (const [text, action] of [["↑", () => move(index, -1)], ["↓", () => move(index, 1)],
                ["复制", () => { if (roles.length < characterLimit(node)) { roles.splice(index + 1, 0, JSON.parse(JSON.stringify(role))); render(); persist(); } }],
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
            const aiChoiceHolder = checkbox("由 AI 决定位置", role.ai_choice !== false, value => { role.ai_choice = value; render(); persist(); });
            toggles.append(
                checkbox("启用", role.enabled !== false, value => { role.enabled = value; persist(); }),
                aiChoiceHolder,
            );
            const aiChoiceInput = aiChoiceHolder.querySelector("input");
            card.append(pos, neg, toggles, positionPad(role, aiChoiceInput)); cards.append(card);
        });
        const size = linkedCoreSize(node);
        if (!roles.length) {
            const empty = document.createElement("div");
            empty.textContent = "点击“添加角色”开始；V5 最多 32 个，V4/V4.5 最多 6 个。";
            empty.style.cssText = "padding:12px;color:#aaa;text-align:center;"; cards.append(empty);
        }
        requestAnimationFrame(() => { root.scrollTop = Math.min(scrollTop, Math.max(0, root.scrollHeight - root.clientHeight)); });
    }

    add.onclick = () => { if (roles.length < characterLimit(node)) { roles.push(defaultRole(roles.length)); render(); persist(); } };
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
        const marker = `${size ? size.join("x") : "none"}:${linkedModel(node) || "none"}`;
        if (marker !== previousSize) { previousSize = marker; render(); }
    };
    node._naiReloadRoles = () => {
        try {
            const parsed = JSON.parse(storage.value || "[]");
            roles = Array.isArray(parsed) ? parsed : [];
        } catch (_) {
            roles = [];
        }
        render();
        node.setDirtyCanvas(true, true);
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
        name: "NovelAI 2.0：Persistent API Token（旧版兜底；多账号/官方登录/中转站请在「模型加载器」点「账号 / 中转站」）",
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
