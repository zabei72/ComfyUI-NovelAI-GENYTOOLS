import { appendTokenQuery, apiJson, comfyViewUrl, postJson } from "./api.js";
import { iconSvg } from "./icons.js";
import { openMaskEditor } from "./mask_editor.js";

export function findNodeById(state, id) {
    const wf = state.workflow;
    if (!wf || !Array.isArray(wf.nodes)) return null;
    return wf.nodes.find((n) => Number(n.id) === Number(id)) || null;
}

export function findFirstNode(state, predicate) {
    const nodes = state.workflow?.nodes || [];
    return nodes.find(predicate) || null;
}

export function findNodes(state, predicate) {
    const nodes = state.workflow?.nodes || [];
    return nodes.filter(predicate);
}

export function getWidgetValue(state, node, widgetName, fallback = "") {
    if (!node) return fallback;
    const overrides = node.mobile_widgets;
    if (overrides && Object.prototype.hasOwnProperty.call(overrides, widgetName)) {
        return overrides[widgetName];
    }
    const aligned = state.alignedWidgets?.[String(node.id)];
    if (aligned && Object.prototype.hasOwnProperty.call(aligned, widgetName)) {
        return aligned[widgetName];
    }
    return fallback;
}

export function setWidgetValue(state, node, widgetName, value) {
    if (!node) return;
    if (!node.mobile_widgets || typeof node.mobile_widgets !== "object") {
        node.mobile_widgets = {};
    }
    node.mobile_widgets[widgetName] = value;
    if (!state.alignedWidgets[String(node.id)]) {
        state.alignedWidgets[String(node.id)] = {};
    }
    state.alignedWidgets[String(node.id)][widgetName] = value;
    state.scheduleDraftSave();
}

export function setNodeMode(state, node, mode) {
    if (!node) return;
    node.mode = Number(mode);
    state.scheduleDraftSave();
}

export function loadImageNameToDescriptor(rawValue) {
    const raw = String(rawValue || "").trim();
    if (!raw) return null;
    const clean = raw.replace(/\\/g, "/");
    const parts = clean.split("/");
    const filename = parts.pop() || "";
    const subfolder = parts.join("/");
    return { filename, subfolder, type: "input" };
}

export function renderLoadImageControls({ state, node, onChange, onRequestUpload, onToast }) {
    const wrap = document.createElement("div");
    wrap.style.cssText = "display:flex;flex-direction:column;gap:8px;";

    const curName = String(getWidgetValue(state, node, "image", "") || "");
    const desc = loadImageNameToDescriptor(curName);
    const previewUrl = desc ? comfyViewUrl(desc) : "";

    if (previewUrl) {
        const imgBox = document.createElement("div");
        imgBox.style.cssText = "display:flex;gap:10px;align-items:center;background:var(--surface-2);padding:8px;border-radius:10px;border:1px solid var(--border);";
        const thumb = document.createElement("img");
        thumb.src = previewUrl;
        thumb.style.cssText = "width:64px;height:64px;border-radius:8px;object-fit:cover;background:#0b0c10;flex:none;";
        thumb.onerror = () => { thumb.style.display = "none"; };
        const info = document.createElement("div");
        info.style.cssText = "min-width:0;flex:1;";
        info.innerHTML = `<div style="font-size:13px;font-weight:500;word-break:break-all;">${curName}</div>
          <div style="font-size:11px;color:var(--text-3);">ComfyUI input 目录图像</div>`;
        imgBox.append(thumb, info);
        wrap.appendChild(imgBox);
    }

    const row = document.createElement("div");
    row.style.cssText = "display:flex;gap:8px;flex-wrap:wrap;";

    const uploadBtn = document.createElement("button");
    uploadBtn.type = "button";
    uploadBtn.className = "btn btn-sm";
    uploadBtn.innerHTML = `${iconSvg("upload", 16)}<span>相册上传图片</span>`;
    uploadBtn.onclick = () => {
        onRequestUpload(async (file) => {
            const fd = new FormData();
            fd.append("file", file);
            const res = await apiJson("/novelai_v2/mobile/upload", { method: "POST", body: fd });
            setWidgetValue(state, node, "image", res.name);
            onToast?.("ok", `已上传：${res.filename}`);
            onChange?.();
        });
    };
    row.appendChild(uploadBtn);

    if (previewUrl) {
        const maskBtn = document.createElement("button");
        maskBtn.type = "button";
        maskBtn.className = "btn btn-sm";
        maskBtn.innerHTML = `${iconSvg("brush", 16)}<span>涂抹局部重绘蒙版</span>`;
        maskBtn.onclick = () => {
            openMaskEditor({
                imageUrl: previewUrl,
                filename: desc?.filename || "inpaint.png",
                onToast,
                onSaveMask: async (imgBlob, maskBlob, fname) => {
                    const fd = new FormData();
                    fd.append("file", imgBlob, fname);
                    fd.append("mask", maskBlob, "mask.png");
                    const res = await apiJson("/novelai_v2/mobile/upload", { method: "POST", body: fd });
                    setWidgetValue(state, node, "image", res.name);
                    onToast?.("ok", "局部重绘蒙版已保存并接入输入图");
                    onChange?.();
                },
            });
        };
        row.appendChild(maskBtn);
    }

    wrap.appendChild(row);
    return wrap;
}

export function openStylePickerSheet({ state, node, onSelected, onToast }) {
    const root = document.getElementById("sheet-root");
    if (!root) return;

    const close = () => {
        root.innerHTML = "";
    };

    const backdrop = document.createElement("div");
    backdrop.className = "sheet-backdrop";
    backdrop.onclick = (e) => {
        if (e.target === backdrop) close();
    };

    const panel = document.createElement("div");
    panel.className = "glass-sheet sheet-panel";
    panel.innerHTML = `<div class="sheet-grabber"></div>`;

    const head = document.createElement("div");
    head.className = "sheet-head";
    head.innerHTML = `<div><div style="font-size:16px;font-weight:600;">浪白风格预设（按软件排序）</div>
      <div style="font-size:12px;color:var(--text-2);">点击即可选定并同步预览</div></div>`;
    const closeBtn = document.createElement("button");
    closeBtn.className = "icon-btn";
    closeBtn.innerHTML = iconSvg("close", 18);
    closeBtn.onclick = close;
    head.appendChild(closeBtn);

    const body = document.createElement("div");
    body.className = "sheet-body";
    body.innerHTML = `<div style="text-align:center;color:var(--text-2);padding:24px;">正在加载风格库…</div>`;

    panel.append(head, body);
    backdrop.appendChild(panel);
    root.innerHTML = "";
    root.appendChild(backdrop);

    (async () => {
        try {
            const catalog = state.stylesCatalog || await apiJson("/novelai_v2/mobile/styles");
            state.stylesCatalog = catalog;
            const currentLabel = String(getWidgetValue(state, node, "风格", "") || "");
            let activeGroup = "全部";
            let query = "";

            const search = document.createElement("input");
            search.className = "input";
            search.placeholder = "搜索风格名称…";

            const tabs = document.createElement("div");
            tabs.style.cssText = "display:flex;gap:6px;overflow-x:auto;padding-bottom:2px;";

            const grid = document.createElement("div");
            grid.className = "style-grid";

            const renderGrid = () => {
                grid.innerHTML = "";
                const q = query.trim().toLowerCase();
                const filtered = (catalog.items || []).filter((item) => {
                    if (activeGroup !== "全部" && item.group !== activeGroup) return false;
                    if (q && !item.name.toLowerCase().includes(q) && !item.label.toLowerCase().includes(q)) return false;
                    return true;
                });
                if (!filtered.length) {
                    grid.innerHTML = `<div style="grid-column:1/-1;text-align:center;color:var(--text-3);padding:24px;">没有匹配的画风</div>`;
                    return;
                }
                for (const item of filtered) {
                    const tile = document.createElement("button");
                    tile.type = "button";
                    tile.className = `style-tile${item.label === currentLabel ? " selected" : ""}`;
                    if (item.thumb_url) {
                        const img = document.createElement("img");
                        img.loading = "lazy";
                        img.src = appendTokenQuery(item.thumb_url);
                        tile.appendChild(img);
                    } else {
                        const ph = document.createElement("div");
                        ph.style.cssText = "width:100%;aspect-ratio:1/1;background:var(--surface-3);display:flex;align-items:center;justify-content:center;color:var(--text-3);font-size:12px;";
                        ph.textContent = "暂无预览图";
                        tile.appendChild(ph);
                    }
                    const cap = document.createElement("div");
                    cap.className = "tile-cap";
                    cap.textContent = `${item.index}. ${item.name}`;
                    tile.appendChild(cap);
                    tile.onclick = () => {
                        setWidgetValue(state, node, "风格", item.label);
                        onToast?.("ok", `已切换画风：${item.name}`);
                        close();
                        onSelected?.();
                    };
                    grid.appendChild(tile);
                }
            };

            const renderTabs = () => {
                tabs.innerHTML = "";
                for (const grp of ["全部", ...(catalog.groups || [])]) {
                    const b = document.createElement("button");
                    b.type = "button";
                    b.className = `chip-toggle${activeGroup === grp ? " on" : ""}`;
                    b.style.minHeight = "34px";
                    b.textContent = grp;
                    b.onclick = () => {
                        activeGroup = grp;
                        renderTabs();
                        renderGrid();
                    };
                    tabs.appendChild(b);
                }
            };

            search.oninput = () => {
                query = search.value;
                renderGrid();
            };

            body.innerHTML = "";
            body.append(search, tabs, grid);
            renderTabs();
            renderGrid();
        } catch (err) {
            body.innerHTML = `<div style="color:#fca5a5;padding:18px;">加载画风失败：${err?.message || err}</div>`;
        }
    })();
}

export function renderCharacterRegionControl({ state, charNode, coreNode, onChange }) {
    const container = document.createElement("div");
    container.style.cssText = "display:flex;flex-direction:column;gap:10px;";

    let roles = [];
    try {
        const parsed = JSON.parse(String(getWidgetValue(state, charNode, "roles_json", "[]") || "[]"));
        if (Array.isArray(parsed)) roles = parsed;
    } catch (_) {
        roles = [];
    }

    const persistRoles = () => {
        setWidgetValue(state, charNode, "roles_json", JSON.stringify(roles));
    };

    const aspectW = Number(getWidgetValue(state, coreNode, "width", 832)) || 832;
    const aspectH = Number(getWidgetValue(state, coreNode, "height", 1216)) || 1216;
    let selectedIndex = roles.length > 0 ? 0 : -1;

    const pad = document.createElement("div");
    pad.className = "char-pad";
    pad.style.aspectRatio = `${aspectW} / ${aspectH}`;

    const listWrap = document.createElement("div");
    listWrap.style.cssText = "display:flex;flex-direction:column;gap:8px;width:100%;";

    const renderAll = () => {
        pad.innerHTML = "";
        listWrap.innerHTML = "";

        const dotRefs = [];
        const titleRefs = [];
        const xInputRefs = [];
        const yInputRefs = [];
        const aiCbRefs = [];

        const syncRoleUiInPlace = (idx, syncInputs = true) => {
            const r = roles[idx];
            if (!r) return;
            const x = Math.max(0, Math.min(1, Number(r.x ?? 0.5)));
            const y = Math.max(0, Math.min(1, Number(r.y ?? 0.5)));
            r.x = Math.round(x * 1000) / 1000;
            r.y = Math.round(y * 1000) / 1000;
            r.col = Math.min(4, Math.max(0, Math.floor(r.x * 5)));
            r.row = Math.min(4, Math.max(0, Math.floor(r.y * 5)));

            const dot = dotRefs[idx];
            if (dot) {
                dot.style.left = `${r.x * 100}%`;
                dot.style.top = `${r.y * 100}%`;
                dot.classList.toggle("ai", r.ai_choice !== false);
            }
            const titleEl = titleRefs[idx];
            if (titleEl) {
                titleEl.textContent = `角色 ${idx + 1} · ${r.ai_choice !== false ? "AI 决定位置" : `X ${r.x.toFixed(3)} · Y ${r.y.toFixed(3)}`}`;
            }
            const aiCb = aiCbRefs[idx];
            if (aiCb) aiCb.checked = r.ai_choice !== false;

            if (syncInputs) {
                if (xInputRefs[idx] && document.activeElement !== xInputRefs[idx]) {
                    xInputRefs[idx].value = r.x.toFixed(2);
                }
                if (yInputRefs[idx] && document.activeElement !== yInputRefs[idx]) {
                    yInputRefs[idx].value = r.y.toFixed(2);
                }
            }
        };

        roles.forEach((role, idx) => {
            const x = Math.max(0, Math.min(1, Number(role.x ?? 0.5)));
            const y = Math.max(0, Math.min(1, Number(role.y ?? 0.5)));
            role.x = x;
            role.y = y;

            const dot = document.createElement("div");
            dot.className = `char-dot${role.ai_choice !== false ? " ai" : ""}${idx === selectedIndex ? " selected" : ""}`;
            dot.style.left = `${x * 100}%`;
            dot.style.top = `${y * 100}%`;
            dot.textContent = String(idx + 1);
            dotRefs[idx] = dot;

            const moveDot = (clientX, clientY) => {
                const rect = pad.getBoundingClientRect();
                const nx = Math.max(0, Math.min(1, (clientX - rect.left) / Math.max(1, rect.width)));
                const ny = Math.max(0, Math.min(1, (clientY - rect.top) / Math.max(1, rect.height)));
                role.x = Math.round(nx * 1000) / 1000;
                role.y = Math.round(ny * 1000) / 1000;
                role.ai_choice = false;
                syncRoleUiInPlace(idx, true);
                persistRoles();
            };

            dot.addEventListener("pointerdown", (e) => {
                e.preventDefault();
                e.stopPropagation();
                selectedIndex = idx;
                dotRefs.forEach((d, di) => d?.classList.toggle("selected", di === idx));
                dot.setPointerCapture?.(e.pointerId);
                const onMove = (ev) => moveDot(ev.clientX, ev.clientY);
                const onUp = () => {
                    dot.removeEventListener("pointermove", onMove);
                    dot.removeEventListener("pointerup", onUp);
                    dot.removeEventListener("pointercancel", onUp);
                };
                dot.addEventListener("pointermove", onMove);
                dot.addEventListener("pointerup", onUp);
                dot.addEventListener("pointercancel", onUp);
            });
            pad.appendChild(dot);
        });

        if (!roles.length) {
            const empty = document.createElement("div");
            empty.style.cssText = "font-size:13px;color:var(--text-3);text-align:center;padding:8px 0;";
            empty.textContent = "当前无角色分区（单人图模式）";
            listWrap.appendChild(empty);
        }

        roles.forEach((role, idx) => {
            const item = document.createElement("div");
            item.style.cssText = "background:var(--surface-2);border:1px solid var(--border);border-radius:12px;padding:10px;display:flex;flex-direction:column;gap:8px;";

            const head = document.createElement("div");
            head.style.cssText = "display:flex;align-items:center;justify-content:space-between;gap:8px;";
            const title = document.createElement("span");
            title.style.cssText = "font-size:13px;font-weight:600;";
            title.textContent = `角色 ${idx + 1} · ${role.ai_choice !== false ? "AI 决定位置" : `X ${Number(role.x).toFixed(3)} · Y ${Number(role.y).toFixed(3)}`}`;
            titleRefs[idx] = title;

            const delBtn = document.createElement("button");
            delBtn.type = "button";
            delBtn.className = "btn btn-sm btn-danger";
            delBtn.style.minHeight = "30px";
            delBtn.textContent = "删除";
            delBtn.onclick = () => {
                roles.splice(idx, 1);
                persistRoles();
                onChange?.();
            };
            head.append(title, delBtn);

            const posInput = document.createElement("textarea");
            posInput.className = "textarea";
            posInput.style.minHeight = "64px";
            posInput.placeholder = "角色正面提示词（如 1girl, silver hair…）";
            posInput.value = role.positive || "";
            posInput.oninput = () => {
                role.positive = posInput.value;
                persistRoles();
            };

            const negInput = document.createElement("input");
            negInput.className = "input";
            negInput.style.minHeight = "38px";
            negInput.placeholder = "角色专属负面词（可选）";
            negInput.value = role.negative || "";
            negInput.oninput = () => {
                role.negative = negInput.value;
                persistRoles();
            };

            // 手动坐标数值控制区（X / Y 输入 + ±0.05 步进 + 常用点位）
            const coordBox = document.createElement("div");
            coordBox.style.cssText = "background:#11131a;border:1px solid var(--border);border-radius:10px;padding:8px 10px;display:flex;flex-direction:column;gap:8px;";

            const coordGrid = document.createElement("div");
            coordGrid.className = "grid-2";

            const buildAxisControl = (axisKey, axisLabel, refArr) => {
                const wrap = document.createElement("div");
                wrap.style.cssText = "display:flex;flex-direction:column;gap:4px;";
                const lbl = document.createElement("span");
                lbl.style.cssText = "font-size:11px;color:var(--text-2);";
                lbl.textContent = `${axisLabel} (0~1)`;

                const ctrlRow = document.createElement("div");
                ctrlRow.style.cssText = "display:flex;align-items:center;gap:4px;";

                const decBtn = document.createElement("button");
                decBtn.type = "button";
                decBtn.className = "btn btn-sm";
                decBtn.style.cssText = "min-height:36px;padding:0 8px;";
                decBtn.textContent = "−";
                decBtn.onclick = () => {
                    role[axisKey] = Math.max(0, Math.round((Number(role[axisKey] ?? 0.5) - 0.05) * 1000) / 1000);
                    role.ai_choice = false;
                    syncRoleUiInPlace(idx, true);
                    persistRoles();
                };

                const numInp = document.createElement("input");
                numInp.type = "number";
                numInp.inputMode = "decimal";
                numInp.min = "0";
                numInp.max = "1";
                numInp.step = "0.01";
                numInp.className = "input";
                numInp.style.cssText = "min-height:36px;padding:4px 6px;text-align:center;font-size:13px;";
                numInp.value = Number(role[axisKey] ?? 0.5).toFixed(2);
                numInp.oninput = () => {
                    const parsed = parseFloat(numInp.value);
                    if (Number.isNaN(parsed)) return;
                    role[axisKey] = Math.max(0, Math.min(1, parsed));
                    role.ai_choice = false;
                    syncRoleUiInPlace(idx, false);
                    persistRoles();
                };
                numInp.onblur = () => {
                    syncRoleUiInPlace(idx, true);
                };
                refArr[idx] = numInp;

                const incBtn = document.createElement("button");
                incBtn.type = "button";
                incBtn.className = "btn btn-sm";
                incBtn.style.cssText = "min-height:36px;padding:0 8px;";
                incBtn.textContent = "+";
                incBtn.onclick = () => {
                    role[axisKey] = Math.min(1, Math.round((Number(role[axisKey] ?? 0.5) + 0.05) * 1000) / 1000);
                    role.ai_choice = false;
                    syncRoleUiInPlace(idx, true);
                    persistRoles();
                };

                ctrlRow.append(decBtn, numInp, incBtn);
                wrap.append(lbl, ctrlRow);
                return wrap;
            };

            coordGrid.append(
                buildAxisControl("x", "X 水平坐标", xInputRefs),
                buildAxisControl("y", "Y 垂直坐标", yInputRefs)
            );

            const presetRow = document.createElement("div");
            presetRow.style.cssText = "display:flex;flex-wrap:wrap;gap:5px;";
            for (const [pLabel, px, py] of [
                ["左上", 0.25, 0.3],
                ["左中", 0.25, 0.5],
                ["居中", 0.5, 0.5],
                ["右中", 0.75, 0.5],
                ["右上", 0.75, 0.3],
            ]) {
                const pb = document.createElement("button");
                pb.type = "button";
                pb.className = "btn btn-sm";
                pb.style.cssText = "min-height:30px;padding:0 9px;font-size:12px;flex:1 1 auto;";
                pb.textContent = pLabel;
                pb.onclick = () => {
                    role.x = px;
                    role.y = py;
                    role.ai_choice = false;
                    syncRoleUiInPlace(idx, true);
                    persistRoles();
                };
                presetRow.appendChild(pb);
            }
            coordBox.append(coordGrid, presetRow);

            const toggles = document.createElement("div");
            toggles.style.cssText = "display:flex;align-items:center;gap:14px;flex-wrap:wrap;font-size:13px;color:var(--text-2);";

            const aiLabel = document.createElement("label");
            aiLabel.style.cssText = "display:inline-flex;align-items:center;gap:6px;min-height:36px;";
            const aiCb = document.createElement("input");
            aiCb.type = "checkbox";
            aiCb.className = "switch-input";
            aiCb.checked = role.ai_choice !== false;
            aiCbRefs[idx] = aiCb;
            aiCb.onchange = () => {
                role.ai_choice = aiCb.checked;
                syncRoleUiInPlace(idx, true);
                persistRoles();
            };
            aiLabel.append(aiCb, "由 AI 决定位置");

            const enLabel = document.createElement("label");
            enLabel.style.cssText = "display:inline-flex;align-items:center;gap:6px;min-height:36px;";
            const enCb = document.createElement("input");
            enCb.type = "checkbox";
            enCb.className = "switch-input";
            enCb.checked = role.enabled !== false;
            enCb.onchange = () => {
                role.enabled = enCb.checked;
                persistRoles();
            };
            enLabel.append(enCb, "启用");

            toggles.append(enLabel, aiLabel);
            item.append(head, posInput, negInput, coordBox, toggles);
            listWrap.appendChild(item);
        });
    };

    const padWrap = document.createElement("div");
    padWrap.className = "char-pad-wrap";
    if (roles.length > 0) padWrap.appendChild(pad);

    const addBtn = document.createElement("button");
    addBtn.type = "button";
    addBtn.className = "btn btn-sm";
    addBtn.textContent = "＋ 添加角色分区";
    addBtn.onclick = () => {
        roles.push({
            positive: "",
            negative: "",
            enabled: true,
            ai_choice: false,
            x: 0.5,
            y: 0.5,
            row: 2,
            col: 2,
        });
        persistRoles();
        onChange?.();
    };

    renderAll();
    container.append(padWrap, listWrap, addBtn);
    return container;
}

export function renderDynamicWidgetInput({ state, node, widgetName, specMeta, onChange, onRequestUpload, onToast }) {
    const field = document.createElement("div");
    const kind = specMeta?.kind || "STRING";
    const value = getWidgetValue(state, node, widgetName, specMeta?.default ?? "");

    if (node.type === "LoadImage" && widgetName === "image") {
        field.appendChild(renderLoadImageControls({ state, node, onChange, onRequestUpload, onToast }));
        return field;
    }

    if (kind === "BOOLEAN") {
        const row = document.createElement("label");
        row.className = "switch-row";
        const span = document.createElement("span");
        span.style.cssText = "font-size:13px;color:var(--text-2);";
        span.textContent = widgetName;
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.className = "switch-input";
        cb.checked = Boolean(value);
        cb.onchange = () => {
            setWidgetValue(state, node, widgetName, cb.checked);
            onChange?.();
        };
        row.append(span, cb);
        field.appendChild(row);
        return field;
    }

    const label = document.createElement("label");
    label.className = "field-label";
    label.textContent = widgetName;
    field.appendChild(label);

    if (kind === "COMBO" || Array.isArray(specMeta?.options) && specMeta.options.length > 0) {
        const sel = document.createElement("select");
        sel.className = "select";
        const opts = Array.isArray(specMeta?.options) ? [...specMeta.options] : [];
        if (value !== undefined && value !== null && !opts.includes(value)) {
            opts.unshift(value);
        }
        for (const optVal of opts) {
            const o = document.createElement("option");
            o.value = String(optVal);
            o.textContent = String(optVal);
            if (optVal === value || String(optVal) === String(value)) o.selected = true;
            sel.appendChild(o);
        }
        sel.onchange = () => {
            setWidgetValue(state, node, widgetName, sel.value);
            onChange?.();
        };
        field.appendChild(sel);
        return field;
    }

    if (kind === "INT" || kind === "FLOAT") {
        const inp = document.createElement("input");
        inp.type = "number";
        inp.className = "input";
        inp.step = kind === "INT" ? String(specMeta?.step || 1) : String(specMeta?.step || "any");
        if (specMeta?.min !== undefined && specMeta?.min !== null) inp.min = String(specMeta.min);
        if (specMeta?.max !== undefined && specMeta?.max !== null) inp.max = String(specMeta.max);
        inp.value = value !== undefined && value !== null ? String(value) : "0";
        inp.onchange = () => {
            const num = kind === "INT" ? parseInt(inp.value || "0", 10) : parseFloat(inp.value || "0");
            if (!Number.isNaN(num)) {
                setWidgetValue(state, node, widgetName, num);
                onChange?.();
            }
        };
        field.appendChild(inp);
        return field;
    }

    const multiline = Boolean(specMeta?.multiline) || String(value || "").length > 60 || widgetName.includes("text") || widgetName.includes("json");
    if (multiline) {
        const ta = document.createElement("textarea");
        ta.className = "textarea";
        ta.value = String(value ?? "");
        ta.oninput = () => setWidgetValue(state, node, widgetName, ta.value);
        field.appendChild(ta);
    } else {
        const inp = document.createElement("input");
        inp.type = "text";
        inp.className = "input";
        inp.value = String(value ?? "");
        inp.oninput = () => setWidgetValue(state, node, widgetName, inp.value);
        field.appendChild(inp);
    }
    return field;
}
