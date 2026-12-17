import { apiJson, postJson, setStoredToken } from "./api.js";
import { findFirstNode, findNodes, getWidgetValue, setWidgetValue } from "./widgets_shared.js";

function mergePromptText(existing, incoming, mode) {
    const nextRaw = String(incoming ?? "");
    if (mode !== "append" && mode !== "prepend") return nextRaw;
    const prevRaw = String(existing ?? "");
    if (!prevRaw.trim()) return nextRaw;
    if (!nextRaw.trim()) return prevRaw;
    if (mode === "append") {
        const left = prevRaw.trimEnd();
        const right = nextRaw.trimStart().replace(/^[,，]\s*/, "");
        if (!right) return prevRaw;
        return `${left}${/[,，]$/.test(left) ? " " : ", "}${right}`;
    }
    const head = nextRaw.trimEnd();
    const tail = prevRaw.trimStart().replace(/^[,，]\s*/, "");
    if (!tail) return nextRaw;
    return `${head}${/[,，]$/.test(head) ? " " : ", "}${tail}`;
}

export function applyRecipeToMobileDraft(state, recipe, opts) {
    const applied = [];
    const posNodes = findNodes(state, (n) => n.type === "NAIPositivePromptV2");
    const negNodes = findNodes(state, (n) => n.type === "NAINegativePromptV2");

    for (const [key, label] of [
        ["positive", "正面主"],
        ["positive_extra", "正面补"],
        ["negative", "负面主"],
        ["negative_extra", "负面补"],
    ]) {
        if (!opts[key]?.checked || recipe[key] === undefined) continue;
        const pool = key.startsWith("positive") ? posNodes : negNodes;
        const node = pool.find((n) => String(n.id) === String(opts[key].targetId)) || pool[0];
        if (!node) continue;
        const cur = String(getWidgetValue(state, node, "text", "") || "");
        const merged = mergePromptText(cur, recipe[key], opts[key].mode || "replace");
        setWidgetValue(state, node, "text", merged);
        applied.push(label);
    }

    if (opts.characters?.checked && Array.isArray(recipe.characters)) {
        const charNode = findFirstNode(state, (n) => n.type === "NAICharacterRegionEditorV2");
        if (charNode) {
            setWidgetValue(state, charNode, "roles_json", JSON.stringify(recipe.characters));
            applied.push("角色分区");
        }
    }

    if (opts.core_settings?.checked && recipe.core_settings) {
        const coreNode = findFirstNode(state, (n) => n.type === "NAICoreSettingsV2");
        if (coreNode) {
            for (const k of ["resolution", "width", "height", "steps", "guidance", "sampler", "noise_schedule"]) {
                if (recipe.core_settings[k] !== undefined) setWidgetValue(state, coreNode, k, recipe.core_settings[k]);
            }
            applied.push("核心参数");
        }
    }

    if (opts.advanced_settings?.checked && recipe.advanced_settings) {
        const advNode = findFirstNode(state, (n) => n.type === "NAIAdvancedSettingsV2");
        if (advNode) {
            for (const [k, v] of Object.entries(recipe.advanced_settings)) {
                setWidgetValue(state, advNode, k, v);
            }
            applied.push("高级参数");
        }
    }

    if (opts.style_preset?.checked && recipe.style_preset) {
        const styleNode = findFirstNode(state, (n) => n.type === "NAIStylePreset");
        if (styleNode) {
            if (recipe.style_preset.name) setWidgetValue(state, styleNode, "风格", recipe.style_preset.name);
            if (recipe.style_preset.weight !== undefined) setWidgetValue(state, styleNode, "整体权重", recipe.style_preset.weight);
            applied.push("画风预设");
        }
    }

    if (opts.seed?.checked && recipe.seed !== undefined) {
        const seedNode = findFirstNode(state, (n) => n.type === "Seed (rgthree)")
            || findFirstNode(state, (n) => n.type === "NAITextToImageSamplerV2");
        if (seedNode) {
            setWidgetValue(state, seedNode, "seed", Number(recipe.seed));
            applied.push("Seed");
        }
    }
    return applied;
}

export function renderMoreTab(container, ctx) {
    const { state, onToast, onReloadWorkflow, onSwitchTab } = ctx;
    container.innerHTML = "";

    // 1. 多账号 & 中转站一键切换
    const authCard = document.createElement("div");
    authCard.className = "card";
    authCard.innerHTML = `<div class="card-head"><div class="card-title">账号与第三方中转站</div><span class="card-sub">一键切换与实时额度</span></div>`;
    const authBody = document.createElement("div");
    authBody.style.cssText = "display:flex;flex-direction:column;gap:8px;";
    authBody.innerHTML = `<div style="color:var(--text-2);font-size:13px;">正在读取账号列表…</div>`;
    authCard.appendChild(authBody);
    container.appendChild(authCard);

    (async () => {
        try {
            const [accountsData, statusData] = await Promise.all([
                apiJson("/novelai_v2/auth/accounts"),
                apiJson("/novelai_v2/account").catch((e) => ({ error: e.message })),
            ]);
            authBody.innerHTML = "";

            const statusBox = document.createElement("div");
            statusBox.style.cssText = "padding:10px;border-radius:10px;background:var(--surface-2);font-size:13px;";
            if (statusData?.error) {
                statusBox.innerHTML = `<span class="badge badge-warn">查询余额提示</span> <span style="color:var(--text-2);">${statusData.error}</span>`;
            } else {
                statusBox.innerHTML = `<div style="font-weight:600;">${statusData.summary || "已连接"}</div>
                  <div style="font-size:12px;color:var(--text-2);margin-top:3px;">${statusData.opus_summary || ""}</div>`;
            }
            authBody.appendChild(statusBox);

            const list = accountsData.accounts || [];
            const activeId = accountsData.active_id || "";
            if (!list.length) {
                const hint = document.createElement("div");
                hint.style.cssText = "font-size:12px;color:var(--text-3);";
                hint.textContent = "暂无额外保存账号，可在电脑端账号管理器添加中转站/官方账号。";
                authBody.appendChild(hint);
            } else {
                for (const acc of list) {
                    const row = document.createElement("button");
                    row.type = "button";
                    row.className = "style-picker-row";
                    row.style.borderColor = acc.id === activeId ? "var(--accent)" : "var(--border)";
                    row.innerHTML = `<div style="flex:1;min-width:0;">
                      <div style="font-size:14px;font-weight:600;">${acc.label}</div>
                      <div style="font-size:12px;color:var(--text-2);">${acc.method_label || acc.method}${acc.base_url ? ` · ${acc.base_url}` : ""}</div>
                    </div>
                    <span class="badge ${acc.id === activeId ? "badge-accent" : "badge-muted"}">${acc.id === activeId ? "当前使用" : "切换"}</span>`;
                    row.onclick = async () => {
                        if (acc.id === activeId) return;
                        try {
                            await postJson("/novelai_v2/auth/accounts/activate", { id: acc.id });
                            onToast("ok", `已切换到：${acc.label}`);
                            renderMoreTab(container, ctx);
                        } catch (err) {
                            onToast("bad", err?.message || String(err));
                        }
                    };
                    authBody.appendChild(row);
                }
            }
        } catch (err) {
            authBody.innerHTML = `<div style="color:#fca5a5;font-size:13px;">加载账号失败：${err?.message || err}</div>`;
        }
    })();

    // 2. 反重力配方桥
    const recipeCard = document.createElement("div");
    recipeCard.className = "card";
    recipeCard.innerHTML = `<div class="card-head"><div class="card-title">反重力配方收件箱</div><span class="card-sub">最新 + 最近 20 条快照</span></div>`;
    const recipeBody = document.createElement("div");
    recipeBody.style.cssText = "display:flex;flex-direction:column;gap:8px;";
    recipeBody.innerHTML = `<div style="color:var(--text-2);font-size:13px;">正在读取配方…</div>`;
    recipeCard.appendChild(recipeBody);
    container.appendChild(recipeCard);

    const loadRecipeIntoPanel = async (historyId = "") => {
        try {
            const [res, hist] = await Promise.all([
                historyId ? apiJson(`/novelai_v2/recipe/history/${encodeURIComponent(historyId)}`) : apiJson("/novelai_v2/recipe/latest"),
                apiJson("/novelai_v2/recipe/history").catch(() => ({ items: [] })),
            ]);
            recipeBody.innerHTML = "";

            const histSel = document.createElement("select");
            histSel.className = "select";
            const topOpt = document.createElement("option");
            topOpt.value = "";
            topOpt.textContent = "最新主配方文件";
            histSel.appendChild(topOpt);
            for (const item of hist.items || []) {
                const op = document.createElement("option");
                op.value = item.id;
                op.textContent = `${item.title} (${String(item.updated_at || "").slice(5, 16).replace("T", " ")})`;
                if (item.id === historyId) op.selected = true;
                histSel.appendChild(op);
            }
            histSel.onchange = () => loadRecipeIntoPanel(histSel.value);
            recipeBody.appendChild(histSel);

            const rec = res.recipe;
            if (!rec) {
                const empty = document.createElement("div");
                empty.style.cssText = "font-size:13px;color:var(--text-3);padding:8px 0;";
                empty.textContent = "还没有配方文件（在电脑对反重力说「写入配方」就会出现在这里）。";
                recipeBody.appendChild(empty);
                return;
            }

            const summary = document.createElement("div");
            summary.style.cssText = "font-size:13px;color:var(--text-2);";
            summary.textContent = `${rec.title} · 包含：${(rec.present_sections || []).join(" / ")}`;
            recipeBody.appendChild(summary);

            const posNodes = findNodes(state, (n) => n.type === "NAIPositivePromptV2").sort((a, b) => a.id - b.id);
            const negNodes = findNodes(state, (n) => n.type === "NAINegativePromptV2").sort((a, b) => a.id - b.id);
            const opts = {};

            for (const [key, label] of [
                ["positive", "正面主"],
                ["positive_extra", "正面补"],
                ["negative", "负面主"],
                ["negative_extra", "负面补"],
            ]) {
                if (rec[key] === undefined) continue;
                const row = document.createElement("div");
                row.style.cssText = "background:var(--surface-2);border-radius:10px;padding:8px 10px;display:flex;flex-direction:column;gap:6px;";
                const pool = key.startsWith("positive") ? posNodes : negNodes;
                const defNode = key === "negative"
                    ? (pool.find((n) => (n.title || "").includes("乙")) || pool[1] || pool[0])
                    : (key.endsWith("extra") ? (pool.find((n) => (n.title || "").includes("乙")) || pool[1] || pool[0]) : (pool.find((n) => (n.title || "").includes("甲")) || pool[0]));

                const top = document.createElement("label");
                top.style.cssText = "display:flex;align-items:center;gap:8px;font-size:13px;font-weight:600;";
                const cb = document.createElement("input");
                cb.type = "checkbox";
                cb.className = "switch-input";
                cb.checked = true;
                top.append(cb, label);

                const ctrls = document.createElement("div");
                ctrls.className = "grid-2";
                const tSel = document.createElement("select");
                tSel.className = "select";
                tSel.style.minHeight = "36px";
                for (const n of pool) {
                    const op = document.createElement("option");
                    op.value = String(n.id);
                    op.textContent = `${n.title || n.type} (#${n.id})`;
                    if (defNode && n.id === defNode.id) op.selected = true;
                    tSel.appendChild(op);
                }
                const mSel = document.createElement("select");
                mSel.className = "select";
                mSel.style.minHeight = "36px";
                for (const [mv, ml] of [
                    ["replace", "直接替换"],
                    ["append", "在原有后追加"],
                    ["prepend", "在原有前插入"],
                ]) {
                    const op = document.createElement("option");
                    op.value = mv;
                    op.textContent = ml;
                    mSel.appendChild(op);
                }
                ctrls.append(tSel, mSel);
                row.append(top, ctrls);
                recipeBody.appendChild(row);
                opts[key] = () => ({ checked: cb.checked, targetId: tSel.value, mode: mSel.value });
            }

            for (const [key, label] of [
                ["characters", "角色分区"],
                ["core_settings", "核心参数"],
                ["advanced_settings", "高级参数"],
                ["style_preset", "画风预设"],
                ["seed", "随机种子"],
            ]) {
                if (rec[key] === undefined) continue;
                const row = document.createElement("label");
                row.className = "switch-row";
                const cb = document.createElement("input");
                cb.type = "checkbox";
                cb.className = "switch-input";
                cb.checked = true;
                row.append(label, cb);
                recipeBody.appendChild(row);
                opts[key] = () => ({ checked: cb.checked });
            }

            const applyBtn = document.createElement("button");
            applyBtn.type = "button";
            applyBtn.className = "btn btn-primary";
            applyBtn.textContent = "填入手机草稿（不自动出图）";
            applyBtn.onclick = () => {
                const resolved = {};
                for (const [k, fn] of Object.entries(opts)) resolved[k] = fn();
                const done = applyRecipeToMobileDraft(state, rec, resolved);
                onToast(done.length ? "ok" : "warn", done.length ? `已填入：${done.join(" / ")}` : "未填入任何块");
                if (done.length) onSwitchTab("workbench");
            };
            recipeBody.appendChild(applyBtn);
        } catch (err) {
            recipeBody.innerHTML = `<div style="color:#fca5a5;font-size:13px;">读取配方失败：${err?.message || err}</div>`;
        }
    };
    loadRecipeIntoPanel("");

    // 3. 工作流切换 & 草稿重置
    const wfCard = document.createElement("div");
    wfCard.className = "card";
    wfCard.style.cssText = "display:flex;flex-direction:column;gap:10px;";
    wfCard.innerHTML = `<div class="card-head"><div class="card-title">工作流与独立草稿</div><span class="badge ${state.hasDraft ? "badge-accent" : "badge-muted"}">${state.hasDraft ? "含手机修改草稿" : "与原版同步"}</span></div>`;

    const wfSel = document.createElement("select");
    wfSel.className = "select";
    for (const item of state.workflowList || []) {
        const op = document.createElement("option");
        op.value = item.name;
        op.textContent = `${item.name}${item.has_draft ? " (有草稿)" : ""}`;
        if (item.name === state.workflowName) op.selected = true;
        wfSel.appendChild(op);
    }
    wfSel.onchange = () => onReloadWorkflow(wfSel.value);

    const resetBtn = document.createElement("button");
    resetBtn.type = "button";
    resetBtn.className = "btn btn-danger";
    resetBtn.textContent = `重置「${state.workflowName}」草稿回原版`;
    resetBtn.onclick = async () => {
        try {
            await postJson("/novelai_v2/mobile/workflow/reset", { name: state.workflowName });
            await onReloadWorkflow(state.workflowName);
            onToast("ok", "已重置回原版工作流");
        } catch (err) {
            onToast("bad", err?.message || String(err));
        }
    };
    wfCard.append(wfSel, resetBtn);
    container.appendChild(wfCard);

    // 4. 安全 PIN 锁设置
    const secCard = document.createElement("div");
    secCard.className = "card";
    secCard.style.cssText = "display:flex;flex-direction:column;gap:10px;";
    secCard.innerHTML = `<div class="card-head"><div class="card-title">访问安全 PIN 锁</div><span class="badge ${state.pinEnabled ? "badge-ok" : "badge-muted"}">${state.pinEnabled ? "已开启" : "未开启"}</span></div>`;
    const pinInput = document.createElement("input");
    pinInput.type = "password";
    pinInput.className = "input";
    pinInput.placeholder = "输入 4~32 位新 PIN 码（留空保存即关闭 PIN 锁）";
    const savePinBtn = document.createElement("button");
    savePinBtn.type = "button";
    savePinBtn.className = "btn";
    savePinBtn.textContent = "保存 PIN 锁设置";
    savePinBtn.onclick = async () => {
        try {
            const res = await postJson("/novelai_v2/mobile/pin/set", { pin: pinInput.value.trim() });
            state.pinEnabled = Boolean(res.pin_enabled);
            if (res.token) setStoredToken(res.token);
            else if (!state.pinEnabled) setStoredToken("");
            pinInput.value = "";
            onToast("ok", state.pinEnabled ? "PIN 锁已开启并保存" : "PIN 锁已关闭");
            renderMoreTab(container, ctx);
        } catch (err) {
            onToast("bad", err?.message || String(err));
        }
    };
    secCard.append(pinInput, savePinBtn);
    container.appendChild(secCard);
}
