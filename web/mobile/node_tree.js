import {
    openStylePickerSheet,
    renderCharacterRegionControl,
    renderDynamicWidgetInput,
    setNodeMode,
} from "./widgets_shared.js";

const UI_SKIP_TYPES = new Set(["MarkdownNote", "Note", "WASFastGroups", "Label (rgthree)", "Bookmark (rgthree)"]);

function modeLabel(mode) {
    if (Number(mode || 0) === 2) return "静音";
    if (Number(mode || 0) === 4) return "旁路";
    return "启用";
}

export function renderNodeTreeTab(container, ctx) {
    const { state, rerender, onRequestUpload, onToast } = ctx;
    container.innerHTML = "";

    const nodes = (state.workflow?.nodes || []).filter((n) => !UI_SKIP_TYPES.has(n.type));
    const expandedGroups = state.expandedGroups || (state.expandedGroups = new Set());
    const expandedNodes = state.expandedNodes || (state.expandedNodes = new Set());

    // 顶部搜索与筛选卡
    const filterCard = document.createElement("div");
    filterCard.className = "card";
    filterCard.style.cssText = "display:flex;flex-direction:column;gap:10px;";

    const search = document.createElement("input");
    search.className = "input";
    search.placeholder = `搜索全部 ${nodes.length} 个节点（标题 / 类型 / #ID）…`;
    search.value = state.nodeSearch || "";

    const statusBar = document.createElement("div");
    statusBar.className = "segmented";
    statusBar.style.width = "100%";

    const curFilter = state.nodeFilter || "all";
    for (const [fKey, fLabel] of [
        ["all", "全部"],
        ["0", "启用"],
        ["4", "旁路"],
        ["2", "静音"],
    ]) {
        const b = document.createElement("button");
        b.type = "button";
        b.style.flex = "1";
        b.className = curFilter === fKey ? "active-accent" : "";
        b.textContent = fLabel;
        b.onclick = () => {
            state.nodeFilter = fKey;
            renderNodeTreeTab(container, ctx);
        };
        statusBar.appendChild(b);
    }

    filterCard.append(search, statusBar);
    container.appendChild(filterCard);

    const listHost = document.createElement("div");
    listHost.style.cssText = "display:flex;flex-direction:column;gap:12px;";
    container.appendChild(listHost);

    const renderGroups = () => {
        listHost.innerHTML = "";
        const q = (state.nodeSearch || "").trim().toLowerCase();
        const modeFilter = state.nodeFilter || "all";

        // 按工作流原 groups 顺序聚合
        const orderedGroups = [];
        const groupMap = new Map();
        for (const g of state.workflow?.groups || []) {
            const name = String(g.title || "未命名分组");
            if (!groupMap.has(name)) {
                groupMap.set(name, []);
                orderedGroups.push(name);
            }
        }
        if (!groupMap.has("未分组")) {
            groupMap.set("未分组", []);
            orderedGroups.push("未分组");
        }

        for (const node of nodes) {
            const gName = state.nodeGroups?.[String(node.id)] || "未分组";
            if (!groupMap.has(gName)) {
                groupMap.set(gName, []);
                orderedGroups.push(gName);
            }
            const m = String(Number(node.mode || 0));
            if (modeFilter !== "all" && m !== modeFilter) continue;
            if (q) {
                const hay = `#${node.id} ${node.title || ""} ${node.type || ""}`.toLowerCase();
                if (!hay.includes(q)) continue;
            }
            groupMap.get(gName).push(node);
        }

        let totalShown = 0;
        for (const gName of orderedGroups) {
            const gNodes = groupMap.get(gName) || [];
            if (!gNodes.length) continue;
            totalShown += gNodes.length;

            const activeCount = gNodes.filter((n) => Number(n.mode || 0) === 0).length;
            const isOpen = Boolean(q) || expandedGroups.has(gName);

            const gCard = document.createElement("div");
            gCard.className = "group-card";

            const gHead = document.createElement("button");
            gHead.type = "button";
            gHead.className = "group-head";
            gHead.innerHTML = `
              <div style="min-width:0;">
                <div style="font-size:14px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${gName}</div>
                <div style="font-size:12px;color:var(--text-2);">${activeCount} / ${gNodes.length} 个启用</div>
              </div>
              <span class="badge ${activeCount > 0 ? "badge-accent" : "badge-muted"}">${isOpen ? "收起" : "展开"}</span>
            `;
            gHead.onclick = () => {
                if (expandedGroups.has(gName)) expandedGroups.delete(gName);
                else expandedGroups.add(gName);
                renderGroups();
            };
            gCard.appendChild(gHead);

            if (isOpen) {
                const gBody = document.createElement("div");
                gBody.className = "group-body";

                for (const node of gNodes) {
                    const nRow = document.createElement("div");
                    nRow.className = "node-row";
                    const curMode = Number(node.mode || 0);
                    const nOpen = expandedNodes.has(node.id);

                    const bar = document.createElement("div");
                    bar.className = "node-bar";

                    const nameBtn = document.createElement("button");
                    nameBtn.type = "button";
                    nameBtn.className = "node-name-btn";
                    nameBtn.innerHTML = `
                      <div class="node-title">${node.title || node.type}</div>
                      <div class="node-meta">#${node.id} · ${node.type} · ${modeLabel(curMode)}</div>
                    `;
                    nameBtn.onclick = () => {
                        if (expandedNodes.has(node.id)) expandedNodes.delete(node.id);
                        else expandedNodes.add(node.id);
                        renderGroups();
                    };

                    const seg = document.createElement("div");
                    seg.className = "segmented";
                    for (const [mVal, mTxt] of [
                        [0, "启"],
                        [4, "旁"],
                        [2, "静"],
                    ]) {
                        const mb = document.createElement("button");
                        mb.type = "button";
                        mb.style.minHeight = "30px";
                        mb.style.padding = "0 9px";
                        mb.style.fontSize = "12px";
                        if (curMode === mVal) {
                            mb.className = mVal === 0 ? "active-accent" : "active";
                        }
                        mb.textContent = mTxt;
                        mb.onclick = (e) => {
                            e.stopPropagation();
                            setNodeMode(state, node, mVal);
                            renderGroups();
                        };
                        seg.appendChild(mb);
                    }

                    bar.append(nameBtn, seg);
                    nRow.appendChild(bar);

                    if (nOpen) {
                        const detail = document.createElement("div");
                        detail.className = "node-detail";

                        if (node.type === "NAICharacterRegionEditorV2") {
                            const coreNode = nodes.find((x) => x.type === "NAICoreSettingsV2");
                            detail.appendChild(renderCharacterRegionControl({ state, charNode: node, coreNode, onChange: renderGroups }));
                        } else if (node.type === "NAIStylePreset") {
                            const pickBtn = document.createElement("button");
                            pickBtn.type = "button";
                            pickBtn.className = "btn btn-sm btn-primary";
                            pickBtn.textContent = "打开画风预览网格挑选";
                            pickBtn.onclick = () => openStylePickerSheet({ state, node, onSelected: rerender, onToast });
                            detail.appendChild(pickBtn);
                        }

                        const aligned = state.alignedWidgets?.[String(node.id)] || {};
                        const objSpec = state.objectInfo?.[node.type];
                        const widgetNames = Object.keys(aligned);

                        if (!widgetNames.length && node.type !== "NAICharacterRegionEditorV2") {
                            const empty = document.createElement("div");
                            empty.style.cssText = "font-size:12px;color:var(--text-3);";
                            empty.textContent = "此节点无文本/数值控件（仅通过输入输出连线或三态开关工作）";
                            detail.appendChild(empty);
                        } else {
                            for (const wName of widgetNames) {
                                if (node.type === "NAICharacterRegionEditorV2" && wName === "roles_json") continue;
                                const rawSpec = objSpec?.input?.required?.[wName] || objSpec?.input?.optional?.[wName];
                                const specMeta = {};
                                if (Array.isArray(rawSpec) && rawSpec.length > 0) {
                                    if (Array.isArray(rawSpec[0])) {
                                        specMeta.kind = "COMBO";
                                        specMeta.options = rawSpec[0];
                                    } else {
                                        specMeta.kind = String(rawSpec[0]);
                                    }
                                    if (rawSpec[1] && typeof rawSpec[1] === "object") {
                                        Object.assign(specMeta, rawSpec[1]);
                                    }
                                } else {
                                    const val = aligned[wName];
                                    specMeta.kind = typeof val === "boolean" ? "BOOLEAN" : (typeof val === "number" ? "FLOAT" : "STRING");
                                }
                                detail.appendChild(
                                    renderDynamicWidgetInput({
                                        state,
                                        node,
                                        widgetName: wName,
                                        specMeta,
                                        onChange: renderGroups,
                                        onRequestUpload,
                                        onToast,
                                    })
                                );
                            }
                        }
                        nRow.appendChild(detail);
                    }

                    gBody.appendChild(nRow);
                }
                gCard.appendChild(gBody);
            }

            listHost.appendChild(gCard);
        }

        if (totalShown === 0) {
            listHost.innerHTML = `<div class="card" style="text-align:center;color:var(--text-3);padding:28px;">没有匹配条件的节点</div>`;
        }
    };

    search.oninput = () => {
        state.nodeSearch = search.value;
        renderGroups();
    };

    renderGroups();
}
