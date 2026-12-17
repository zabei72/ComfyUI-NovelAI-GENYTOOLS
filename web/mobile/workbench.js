import { appendTokenQuery, comfyViewUrl, postJson } from "./api.js";
import { iconSvg } from "./icons.js";
import {
    findFirstNode,
    findNodeById,
    findNodes,
    getWidgetValue,
    openStylePickerSheet,
    renderCharacterRegionControl,
    renderLoadImageControls,
    setNodeMode,
    setWidgetValue,
} from "./widgets_shared.js";

const BRANCH_DEFS = [
    { key: "precise_ref", label: "精准参考", nodeIds: [20, 16], needsInputImage: true },
    { key: "vibe_file", label: "Vibe 文件", nodeIds: [18], needsInputImage: false },
    { key: "vibe_img", label: "图片 Vibe", nodeIds: [19, 16], needsInputImage: true },
    { key: "img2img", label: "图生图", nodeIds: [32, 33, 617, 16], needsInputImage: true },
    { key: "inpaint", label: "局部重绘", nodeIds: [34, 35, 616, 16], needsInputImage: true },
    { key: "enhance", label: "图像增强", nodeIds: [37, 38], needsInputImage: true },
    { key: "tiled_refine", label: "分块精修", nodeIds: [42, 43, 613], needsInputImage: true },
    { key: "official_up", label: "官方放大", nodeIds: [58, 59, 614], needsInputImage: true },
];

export function renderWorkbenchTab(container, ctx) {
    const { state, rerender, onInspectComfy, onTransferComfy, onOpenRecipe, onToast, onRequestUpload, onSwitchTab } = ctx;
    container.innerHTML = "";

    // 1. 主预览卡
    const previewCard = document.createElement("div");
    previewCard.className = "card";
    const pHead = document.createElement("div");
    pHead.className = "card-head";
    pHead.innerHTML = `<div class="card-title">出图预览</div>`;
    const latestImg = state.recentImages?.[0] || null;
    if (latestImg) {
        const metaHint = document.createElement("span");
        metaHint.className = "card-sub";
        metaHint.textContent = latestImg.filename;
        pHead.appendChild(metaHint);
    }
    previewCard.appendChild(pHead);

    const frame = document.createElement("div");
    frame.className = "preview-frame";
    if (latestImg) {
        const img = document.createElement("img");
        img.src = comfyViewUrl(latestImg);
        img.alt = latestImg.filename;
        frame.appendChild(img);
    } else {
        frame.innerHTML = `<div class="preview-empty">点底部「开始生成」后，成品图会实时显示在这里（已内置预览强制无数据保护）</div>`;
    }
    previewCard.appendChild(frame);

    if (latestImg) {
        const strip = document.createElement("div");
        strip.className = "action-strip";

        const dl = document.createElement("a");
        dl.className = "btn btn-sm";
        dl.href = comfyViewUrl(latestImg, true);
        dl.download = latestImg.filename;
        dl.innerHTML = `${iconSvg("download", 15)}<span>保存无数据图</span>`;

        const checkBtn = document.createElement("button");
        checkBtn.type = "button";
        checkBtn.className = "btn btn-sm";
        checkBtn.innerHTML = `${iconSvg("shield", 15)}<span>查元数据</span>`;
        checkBtn.onclick = () => onInspectComfy(latestImg);

        const toImg2Img = document.createElement("button");
        toImg2Img.type = "button";
        toImg2Img.className = "btn btn-sm";
        toImg2Img.textContent = "转图生图";
        toImg2Img.onclick = () => onTransferComfy(latestImg, "img2img");

        const toRef = document.createElement("button");
        toRef.type = "button";
        toRef.className = "btn btn-sm";
        toRef.textContent = "转精准参考";
        toRef.onclick = () => onTransferComfy(latestImg, "precise_ref");

        const toInpaint = document.createElement("button");
        toInpaint.type = "button";
        toInpaint.className = "btn btn-sm";
        toInpaint.textContent = "转局部重绘";
        toInpaint.onclick = () => onTransferComfy(latestImg, "inpaint");

        strip.append(dl, checkBtn, toImg2Img, toRef, toInpaint);
        previewCard.appendChild(strip);
    }
    container.appendChild(previewCard);

    // 检测当前是否为 NAI 主工作流
    const posNodes = findNodes(state, (n) => n.type === "NAIPositivePromptV2").sort((a, b) => a.id - b.id);
    const negNodes = findNodes(state, (n) => n.type === "NAINegativePromptV2").sort((a, b) => a.id - b.id);
    const styleNode = findFirstNode(state, (n) => n.type === "NAIStylePreset");
    const coreNode = findFirstNode(state, (n) => n.type === "NAICoreSettingsV2");
    const advNode = findFirstNode(state, (n) => n.type === "NAIAdvancedSettingsV2");
    const charNode = findFirstNode(state, (n) => n.type === "NAICharacterRegionEditorV2");
    const samplerNode = findFirstNode(state, (n) => n.type === "NAITextToImageSamplerV2");
    const rgSeedNode = findFirstNode(state, (n) => n.type === "Seed (rgthree)");
    const modelNode = findFirstNode(state, (n) => n.type === "NAIModelLoaderV2");

    if (!posNodes.length && !coreNode) {
        const notice = document.createElement("div");
        notice.className = "card";
        notice.innerHTML = `<div class="card-head"><div class="card-title">通用工作流模式</div></div>
          <div style="font-size:13px;color:var(--text-2);margin-bottom:10px;">当前工作流「${state.workflowName}」不是 NovelAI 专属模板，所有参数与连线已在「节点」页完整展开。</div>`;
        const goNodes = document.createElement("button");
        goNodes.className = "btn btn-primary";
        goNodes.textContent = "去「节点」页操控全部节点";
        goNodes.onclick = () => onSwitchTab("nodes");
        notice.appendChild(goNodes);
        container.appendChild(notice);
        return;
    }

    // 2. 提示词卡片（甲/乙双槽切换 + 反重力配方入口）
    const promptCard = document.createElement("div");
    promptCard.className = "card";
    const promptHead = document.createElement("div");
    promptHead.className = "card-head";
    promptHead.innerHTML = `<div class="card-title">提示词</div>`;
    const recipeBtn = document.createElement("button");
    recipeBtn.type = "button";
    recipeBtn.className = "btn btn-sm";
    recipeBtn.innerHTML = `${iconSvg("recipe", 15)}<span>反重力配方</span>`;
    recipeBtn.onclick = onOpenRecipe;
    promptHead.appendChild(recipeBtn);
    promptCard.appendChild(promptHead);

    const posMain = posNodes.find((n) => (n.title || "").includes("甲")) || posNodes[0];
    const posExtra = posNodes.find((n) => (n.title || "").includes("乙")) || posNodes[1];
    const negBase = negNodes.find((n) => (n.title || "").includes("甲")) || negNodes[0];
    const negMain = negNodes.find((n) => (n.title || "").includes("乙")) || negNodes[1];

    const addPromptField = (host, node, labelText, placeholder) => {
        if (!node) return;
        const wrap = document.createElement("div");
        wrap.style.marginTop = "8px";
        const lbl = document.createElement("label");
        lbl.className = "field-label";
        lbl.textContent = `${labelText}（#${node.id} ${node.title || ""}）`;
        const ta = document.createElement("textarea");
        ta.className = "textarea";
        ta.placeholder = placeholder;
        ta.value = String(getWidgetValue(state, node, "text", "") || "");
        ta.oninput = () => setWidgetValue(state, node, "text", ta.value);
        wrap.append(lbl, ta);
        host.appendChild(wrap);
    };

    const renderDualPromptGroup = ({
        groupTitle,
        modeKey,
        defaultMode,
        nodeA,
        labelA,
        placeholderA,
        nodeB,
        labelB,
        placeholderB,
    }) => {
        if (!nodeA && !nodeB) return;
        const section = document.createElement("div");
        section.style.cssText = "padding-top:10px;border-top:1px solid var(--border);margin-top:10px;";

        const topRow = document.createElement("div");
        topRow.style.cssText = "display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;";
        const titleEl = document.createElement("span");
        titleEl.style.cssText = "font-size:13px;font-weight:600;color:var(--text);";
        titleEl.textContent = groupTitle;

        const hasB = Boolean(nodeB && nodeB !== nodeA);
        const curMode = hasB ? (state[modeKey] || defaultMode) : "a";

        const seg = document.createElement("div");
        seg.className = "segmented";

        const textLen = (n) => String(getWidgetValue(state, n, "text", "") || "").trim().length;
        const slots = hasB
            ? [
                  ["a", textLen(nodeA) ? "甲 · 已填" : "甲"],
                  ["b", textLen(nodeB) ? "乙 · 已填" : "乙"],
                  ["both", "甲+乙"],
              ]
            : [["a", "甲"]];

        const boxesHost = document.createElement("div");

        const renderBoxes = (modeVal) => {
            boxesHost.innerHTML = "";
            if (modeVal === "a" || modeVal === "both") {
                addPromptField(boxesHost, nodeA, labelA, placeholderA);
            }
            if (hasB && (modeVal === "b" || modeVal === "both")) {
                addPromptField(boxesHost, nodeB, labelB, placeholderB);
            }
        };

        for (const [mVal, mText] of slots) {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.style.minHeight = "32px";
            btn.style.fontSize = "12px";
            btn.style.padding = "0 10px";
            btn.className = curMode === mVal ? "active-accent" : "";
            btn.textContent = mText;
            btn.onclick = () => {
                state[modeKey] = mVal;
                seg.querySelectorAll("button").forEach((b, i) => {
                    b.className = slots[i][0] === mVal ? "active-accent" : "";
                });
                renderBoxes(mVal);
            };
            seg.appendChild(btn);
        }

        topRow.append(titleEl, seg);
        section.append(topRow, boxesHost);
        renderBoxes(curMode);
        promptCard.appendChild(section);
    };

    renderDualPromptGroup({
        groupTitle: "正面提示词（甲接画风 / 乙直拼）",
        modeKey: "posSlotMode",
        defaultMode: "a",
        nodeA: posMain,
        labelA: "正面甲（进入浪白画风前缀）",
        placeholderA: "输入角色、构图、服饰、神态与画面标签…",
        nodeB: posExtra,
        labelB: "正面乙（绕过画风或追加补充词）",
        placeholderB: "想绕过画风或额外拼接到末尾的正向提示词…",
    });

    renderDualPromptGroup({
        groupTitle: "负面提示词（甲通用底料 / 乙本图补充）",
        modeKey: "negSlotMode",
        defaultMode: "b",
        nodeA: negBase,
        labelA: "负面甲（通用防崩底料）",
        placeholderA: "全局通用负面提示词…",
        nodeB: negMain,
        labelB: "负面乙（本图额外负面）",
        placeholderB: "仅针对本张图额外排除的元素（如不需要可直接留空）…",
    });

    container.appendChild(promptCard);

    // 3. 浪白风格预设（带缩略图预览）
    if (styleNode) {
        const styleCard = document.createElement("div");
        styleCard.className = "card";
        const sHead = document.createElement("div");
        sHead.className = "card-head";
        sHead.innerHTML = `<div class="card-title">浪白画风预设</div>`;

        const activeToggle = document.createElement("button");
        activeToggle.type = "button";
        const isBypassed = Number(styleNode.mode || 0) === 4;
        activeToggle.className = `btn btn-sm${isBypassed ? "" : " btn-primary"}`;
        activeToggle.textContent = isBypassed ? "已旁路（点此启用）" : "已启用";
        activeToggle.onclick = () => {
            setNodeMode(state, styleNode, isBypassed ? 0 : 4);
            rerender();
        };
        sHead.appendChild(activeToggle);
        styleCard.appendChild(sHead);

        const curStyleLabel = String(getWidgetValue(state, styleNode, "风格", "") || "点击选择画风");
        const matchedStyle = (state.stylesCatalog?.items || []).find((it) => it.label === curStyleLabel);

        const pickerBtn = document.createElement("button");
        pickerBtn.type = "button";
        pickerBtn.className = "style-picker-row";
        if (matchedStyle?.thumb_url) {
            const img = document.createElement("img");
            img.className = "style-thumb";
            img.src = appendTokenQuery(matchedStyle.thumb_url);
            pickerBtn.appendChild(img);
        }
        const txtCol = document.createElement("div");
        txtCol.style.cssText = "min-width:0;flex:1;";
        txtCol.innerHTML = `<div style="font-size:14px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${curStyleLabel}</div>
          <div style="font-size:12px;color:var(--text-2);margin-top:2px;">点击打开带缩略图网格选择</div>`;
        pickerBtn.appendChild(txtCol);
        pickerBtn.onclick = () => openStylePickerSheet({ state, node: styleNode, onSelected: rerender, onToast });
        styleCard.appendChild(pickerBtn);

        const weightRow = document.createElement("div");
        weightRow.style.cssText = "display:flex;align-items:center;gap:10px;margin-top:10px;";
        const curW = Number(getWidgetValue(state, styleNode, "整体权重", 1.0));
        const wLbl = document.createElement("span");
        wLbl.style.cssText = "font-size:12px;color:var(--text-2);min-width:74px;";
        wLbl.textContent = `权重 ${curW.toFixed(2)}`;
        const wRange = document.createElement("input");
        wRange.type = "range";
        wRange.min = "0";
        wRange.max = "2";
        wRange.step = "0.05";
        wRange.value = String(curW);
        wRange.style.flex = "1";
        wRange.oninput = () => {
            const v = Number(wRange.value);
            wLbl.textContent = `权重 ${v.toFixed(2)}`;
            setWidgetValue(state, styleNode, "整体权重", v);
        };
        weightRow.append(wLbl, wRange);
        styleCard.appendChild(weightRow);

        container.appendChild(styleCard);
    }

    // 4. 角色分区编辑器
    if (charNode) {
        const charCard = document.createElement("div");
        charCard.className = "card";
        const cHead = document.createElement("div");
        cHead.className = "card-head";
        cHead.innerHTML = `<div class="card-title">角色分区编辑器</div><span class="card-sub">手指拖动坐标点</span>`;
        charCard.appendChild(cHead);
        charCard.appendChild(renderCharacterRegionControl({ state, charNode, coreNode, onChange: rerender }));
        container.appendChild(charCard);
    }

    // 5. 核心参数 + 模型 + Seed
    if (coreNode) {
        const coreCard = document.createElement("div");
        coreCard.className = "card";
        coreCard.innerHTML = `<div class="card-head"><div class="card-title">核心生成参数</div></div>`;

        const coreSpec = state.objectInfo?.[coreNode.type]?.input?.required || {};
        const modelOpts = state.objectInfo?.[modelNode?.type]?.input?.required?.model?.[0] || ["V5 完整版", "V5 精选版", "V4.5 完整版", "V4.5 精选版"];
        const resOpts = coreSpec.resolution?.[0] || ["自定义", "普通竖图 832×1216", "普通横图 1216×832", "普通方图 1024×1024", "大型竖图 1024×1536", "大型横图 1536×1024"];
        const samplerOpts = coreSpec.sampler?.[0] || ["欧拉祖先采样", "欧拉采样", "DPM++ 2M", "DPM++ 2S 祖先采样", "DPM++ SDE", "DDIM"];
        const schedOpts = coreSpec.noise_schedule?.[0] || ["卡拉斯", "指数", "多项式指数", "原生"];

        const g1 = document.createElement("div");
        g1.className = "grid-2";

        if (modelNode) {
            const mWrap = document.createElement("div");
            mWrap.innerHTML = `<label class="field-label">模型版本</label>`;
            const mSel = document.createElement("select");
            mSel.className = "select";
            const curM = String(getWidgetValue(state, modelNode, "model", "V5 完整版"));
            for (const o of modelOpts) {
                const op = document.createElement("option");
                op.value = o;
                op.textContent = o;
                if (o === curM) op.selected = true;
                mSel.appendChild(op);
            }
            mSel.onchange = () => setWidgetValue(state, modelNode, "model", mSel.value);
            mWrap.appendChild(mSel);
            g1.appendChild(mWrap);
        }

        const rWrap = document.createElement("div");
        rWrap.innerHTML = `<label class="field-label">画幅预设</label>`;
        const rSel = document.createElement("select");
        rSel.className = "select";
        const curRes = String(getWidgetValue(state, coreNode, "resolution", "自定义"));
        for (const o of resOpts) {
            const op = document.createElement("option");
            op.value = o;
            op.textContent = o;
            if (o === curRes) op.selected = true;
            rSel.appendChild(op);
        }
        rSel.onchange = () => {
            setWidgetValue(state, coreNode, "resolution", rSel.value);
            const m = rSel.value.match(/(\d+)×(\d+)/);
            if (m) {
                setWidgetValue(state, coreNode, "width", Number(m[1]));
                setWidgetValue(state, coreNode, "height", Number(m[2]));
                rerender();
            }
        };
        rWrap.appendChild(rSel);
        g1.appendChild(rWrap);
        coreCard.appendChild(g1);

        const g2 = document.createElement("div");
        g2.className = "grid-2";
        g2.style.marginTop = "10px";
        for (const [key, lbl, step] of [
            ["width", "宽度", 64],
            ["height", "高度", 64],
            ["steps", "步数 (Steps)", 1],
            ["guidance", "CFG 引导", 0.1],
        ]) {
            const box = document.createElement("div");
            box.innerHTML = `<label class="field-label">${lbl}</label>`;
            const inp = document.createElement("input");
            inp.type = "number";
            inp.className = "input";
            inp.step = String(step);
            inp.value = String(getWidgetValue(state, coreNode, key, ""));
            inp.onchange = () => {
                const v = step < 1 ? parseFloat(inp.value) : parseInt(inp.value, 10);
                if (!Number.isNaN(v)) {
                    setWidgetValue(state, coreNode, key, v);
                    if (key === "width" || key === "height") {
                        setWidgetValue(state, coreNode, "resolution", "自定义");
                    }
                }
            };
            box.appendChild(inp);
            g2.appendChild(box);
        }
        coreCard.appendChild(g2);

        const g3 = document.createElement("div");
        g3.className = "grid-2";
        g3.style.marginTop = "10px";
        for (const [key, lbl, opts] of [
            ["sampler", "采样器", samplerOpts],
            ["noise_schedule", "调度器", schedOpts],
        ]) {
            const box = document.createElement("div");
            box.innerHTML = `<label class="field-label">${lbl}</label>`;
            const sel = document.createElement("select");
            sel.className = "select";
            const curV = String(getWidgetValue(state, coreNode, key, ""));
            for (const o of opts) {
                const op = document.createElement("option");
                op.value = o;
                op.textContent = o;
                if (o === curV) op.selected = true;
                sel.appendChild(op);
            }
            sel.onchange = () => setWidgetValue(state, coreNode, key, sel.value);
            box.appendChild(sel);
            g3.appendChild(box);
        }
        coreCard.appendChild(g3);

        // Seed 与张数
        const seedTarget = rgSeedNode || samplerNode;
        if (seedTarget) {
            const g4 = document.createElement("div");
            g4.className = "grid-2";
            g4.style.marginTop = "10px";

            const sBox = document.createElement("div");
            sBox.innerHTML = `<label class="field-label">随机种子（-1=每次随机）</label>`;
            const sInp = document.createElement("input");
            sInp.type = "number";
            sInp.className = "input";
            sInp.value = String(getWidgetValue(state, seedTarget, "seed", -1));
            sInp.onchange = () => {
                const v = parseInt(sInp.value || "-1", 10);
                if (!Number.isNaN(v)) setWidgetValue(state, seedTarget, "seed", v);
            };
            sBox.appendChild(sInp);
            g4.appendChild(sBox);

            if (samplerNode) {
                const cBox = document.createElement("div");
                cBox.innerHTML = `<label class="field-label">单次生成张数 (1-4)</label>`;
                const cInp = document.createElement("input");
                cInp.type = "number";
                cInp.className = "input";
                cInp.min = "1";
                cInp.max = "4";
                cInp.value = String(getWidgetValue(state, samplerNode, "image_count", 1));
                cInp.onchange = () => {
                    const v = Math.max(1, Math.min(4, parseInt(cInp.value || "1", 10) || 1));
                    setWidgetValue(state, samplerNode, "image_count", v);
                };
                cBox.appendChild(cInp);
                g4.appendChild(cBox);
            }
            coreCard.appendChild(g4);
        }

        if (advNode) {
            const det = document.createElement("details");
            det.style.marginTop = "10px";
            const sum = document.createElement("summary");
            sum.style.cssText = "font-size:13px;color:var(--text-2);cursor:pointer;padding:6px 0;";
            sum.textContent = "高级参数快捷调节（Variety+ / CFG Rescale / 数据集 / 透明底）";
            det.appendChild(sum);
            const advGrid = document.createElement("div");
            advGrid.className = "grid-2";
            advGrid.style.marginTop = "8px";

            const rescaleBox = document.createElement("div");
            rescaleBox.innerHTML = `<label class="field-label">CFG Rescale</label>`;
            const resInp = document.createElement("input");
            resInp.type = "number";
            resInp.step = "0.05";
            resInp.className = "input";
            resInp.value = String(getWidgetValue(state, advNode, "cfg_rescale", 0));
            resInp.onchange = () => setWidgetValue(state, advNode, "cfg_rescale", parseFloat(resInp.value || "0"));
            rescaleBox.appendChild(resInp);

            const delayBox = document.createElement("div");
            delayBox.innerHTML = `<label class="field-label">Variety+ (cfg_delay)</label>`;
            const delInp = document.createElement("input");
            delInp.type = "number";
            delInp.step = "0.1";
            delInp.className = "input";
            delInp.value = String(getWidgetValue(state, advNode, "cfg_delay", 0));
            delInp.onchange = () => setWidgetValue(state, advNode, "cfg_delay", parseFloat(delInp.value || "0"));
            delayBox.appendChild(delInp);

            const transLabel = document.createElement("label");
            transLabel.className = "switch-row";
            transLabel.style.gridColumn = "1 / -1";
            const tCb = document.createElement("input");
            tCb.type = "checkbox";
            tCb.className = "switch-input";
            tCb.checked = Boolean(getWidgetValue(state, advNode, "transparent_background", false));
            tCb.onchange = () => setWidgetValue(state, advNode, "transparent_background", tCb.checked);
            transLabel.append("V5 透明背景", tCb);

            advGrid.append(rescaleBox, delayBox, transLabel);
            det.appendChild(advGrid);
            coreCard.appendChild(det);
        }

        container.appendChild(coreCard);
    }

    // 6. 高频工作流分支快捷开关 + 共享输入图
    const validBranches = BRANCH_DEFS.filter((b) => findNodeById(state, b.nodeIds[0]));
    if (validBranches.length > 0) {
        const brCard = document.createElement("div");
        brCard.className = "card";
        brCard.innerHTML = `<div class="card-head"><div class="card-title">功能分支快捷开关</div><span class="card-sub">同步控制旁路 / 启用</span></div>`;

        const grid = document.createElement("div");
        grid.className = "branch-grid";
        let anyNeedsImage = false;

        for (const br of validBranches) {
            const lead = findNodeById(state, br.nodeIds[0]);
            const isOn = Number(lead?.mode || 0) === 0;
            if (isOn && br.needsInputImage) anyNeedsImage = true;

            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = `chip-toggle${isOn ? " on" : ""}`;
            btn.textContent = br.label;
            btn.onclick = () => {
                const targetMode = isOn ? 4 : 0;
                for (const nid of br.nodeIds) {
                    if (nid === 16 && targetMode === 4) continue; // 不轻易旁路其他分支也可能用到的 #16，除非都关
                    const node = findNodeById(state, nid);
                    if (node) node.mode = targetMode;
                }
                state.scheduleDraftSave();
                rerender();
            };
            grid.appendChild(btn);
        }
        brCard.appendChild(grid);

        const sharedLoadImg = findNodeById(state, 16);
        if (anyNeedsImage && sharedLoadImg) {
            const subWrap = document.createElement("div");
            subWrap.style.cssText = "margin-top:12px;padding-top:12px;border-top:1px solid var(--border);";
            subWrap.innerHTML = `<div class="field-label">共用输入图 / 参考图（#16）</div>`;
            subWrap.appendChild(
                renderLoadImageControls({
                    state,
                    node: sharedLoadImg,
                    onChange: rerender,
                    onRequestUpload,
                    onToast,
                })
            );
            brCard.appendChild(subWrap);
        }

        container.appendChild(brCard);
    }
}
