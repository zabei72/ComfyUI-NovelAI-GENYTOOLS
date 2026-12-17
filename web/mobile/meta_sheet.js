import { iconSvg } from "./icons.js";

function verdictBadgeClass(verdict) {
    if (verdict === "clean") return "badge-ok";
    if (verdict === "novelai") return "badge-accent";
    if (verdict === "comfyui") return "badge-purple";
    if (verdict === "novelai_unreadable") return "badge-warn";
    if (verdict === "other_ai") return "badge-ok";
    return "badge-muted";
}

function formatBytes(n) {
    if (!Number.isFinite(n)) return "";
    if (n < 1024) return `${n} B`;
    if (n < 1048576) return `${(n / 1024).toFixed(1)} KB`;
    return `${(n / 1048576).toFixed(2)} MB`;
}

export function openMetadataSheet({ result, previewUrl = "", onImportParams = null, onToast = null }) {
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
    const headTitle = document.createElement("div");
    headTitle.innerHTML = `<div style="font-size:16px;font-weight:600;">图片全通道元数据检测</div>
      <div style="font-size:12px;color:var(--text-2);">${result.filename || "image"} · ${result.format || ""} ${result.width ? `${result.width}×${result.height}` : ""} · ${formatBytes(result.size_bytes)}</div>`;
    const closeBtn = document.createElement("button");
    closeBtn.className = "icon-btn";
    closeBtn.innerHTML = iconSvg("close", 18);
    closeBtn.onclick = close;
    head.append(headTitle, closeBtn);

    const body = document.createElement("div");
    body.className = "sheet-body";

    // Verdict Summary Card
    const summaryCard = document.createElement("div");
    summaryCard.className = "card";
    const row = document.createElement("div");
    row.style.cssText = "display:flex;gap:12px;align-items:center;";
    if (previewUrl) {
        const img = document.createElement("img");
        img.src = previewUrl;
        img.style.cssText = "width:72px;height:72px;border-radius:10px;object-fit:cover;background:var(--surface-2);flex:none;";
        row.appendChild(img);
    }
    const verdictRight = document.createElement("div");
    verdictRight.style.cssText = "min-width:0;flex:1;";
    const badge = document.createElement("span");
    badge.className = `badge ${verdictBadgeClass(result.verdict)}`;
    badge.style.cssText = "font-size:13px;padding:4px 10px;margin-bottom:6px;";
    badge.textContent = result.verdict_label || result.verdict;
    const reason = document.createElement("div");
    reason.style.cssText = "font-size:13px;color:var(--text-2);";
    reason.textContent = result.reason || "";
    verdictRight.append(badge, reason);
    row.appendChild(verdictRight);
    summaryCard.appendChild(row);
    body.appendChild(summaryCard);

    // Extracted Parameters
    const ext = result.extracted;
    if (ext) {
        const extCard = document.createElement("div");
        extCard.className = "card";
        const extHead = document.createElement("div");
        extHead.className = "card-head";
        const extTitle = document.createElement("div");
        extTitle.className = "card-title";
        extTitle.textContent = `解析参数（${ext.kind || "AI"}）`;

        extHead.appendChild(extTitle);
        if (onImportParams && (ext.prompt || ext.negative || ext.steps || ext.scale)) {
            const importBtn = document.createElement("button");
            importBtn.className = "btn btn-sm btn-primary";
            importBtn.textContent = "一键填入工作台";
            importBtn.onclick = () => {
                onImportParams(ext);
                close();
            };
            extHead.appendChild(importBtn);
        }
        extCard.appendChild(extHead);

        const kvWrap = document.createElement("div");
        kvWrap.style.cssText = "display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px;";
        for (const [k, v] of [
            ["Seed", ext.seed],
            ["Steps", ext.steps],
            ["CFG", ext.scale],
            ["采样器", ext.sampler],
            ["调度器", ext.noise_schedule],
            ["尺寸", ext.width && ext.height ? `${ext.width}×${ext.height}` : null],
            ["模型", ext.model],
        ]) {
            if (v === undefined || v === null || v === "") continue;
            const chip = document.createElement("span");
            chip.className = "badge badge-muted";
            chip.textContent = `${k}: ${v}`;
            kvWrap.appendChild(chip);
        }
        if (kvWrap.childElementCount) extCard.appendChild(kvWrap);

        const addPromptBlock = (label, text) => {
            if (!text) return;
            const lblRow = document.createElement("div");
            lblRow.style.cssText = "display:flex;align-items:center;justify-content:space-between;margin:8px 0 4px;";
            const lbl = document.createElement("span");
            lbl.className = "field-label";
            lbl.style.margin = "0";
            lbl.textContent = label;
            const copyBtn = document.createElement("button");
            copyBtn.className = "btn btn-sm";
            copyBtn.style.minHeight = "28px";
            copyBtn.textContent = "复制";
            copyBtn.onclick = async () => {
                try {
                    await navigator.clipboard.writeText(text);
                    onToast?.("ok", `已复制${label}`);
                } catch (_) {}
            };
            lblRow.append(lbl, copyBtn);
            const box = document.createElement("div");
            box.className = "mono-box";
            box.textContent = text;
            extCard.append(lblRow, box);
        };

        addPromptBlock("正面提示词", ext.prompt);
        addPromptBlock("负面提示词", ext.negative);
        if (Array.isArray(ext.characters) && ext.characters.length > 0) {
            const charSummary = ext.characters
                .map((c, idx) => `[角色 ${idx + 1}]${c.x !== undefined ? ` (${c.x}, ${c.y})` : ""}: ${c.positive}${c.negative ? ` | 负: ${c.negative}` : ""}`)
                .join("\n");
            addPromptBlock(`角色分区 (${ext.characters.length} 个)`, charSummary);
        }
        body.appendChild(extCard);
    }

    // Channel-by-Channel Scan Details
    const chanCard = document.createElement("div");
    chanCard.className = "card";
    chanCard.innerHTML = `<div class="card-head"><div class="card-title">全通道扫描明细</div><span class="card-sub">明文 / zTXt / EXIF / XMP / 像素隐写</span></div>`;

    for (const ch of result.channels || []) {
        const item = document.createElement("div");
        item.style.cssText = "padding:8px 0;border-top:1px solid var(--border);";
        const top = document.createElement("div");
        top.style.cssText = "display:flex;align-items:center;justify-content:space-between;gap:8px;";
        const title = document.createElement("span");
        title.style.cssText = "font-size:13px;font-weight:500;";
        title.textContent = ch.label;
        const st = document.createElement("span");
        if (!ch.present) {
            st.className = "badge badge-muted";
            st.textContent = "空";
        } else if (ch.source) {
            st.className = `badge ${verdictBadgeClass(ch.source === "unknown-generator" ? "other_ai" : ch.source)}`;
            st.textContent = ch.magic ? `命中 (${ch.magic})` : `命中 (${ch.source})`;
        } else {
            st.className = "badge badge-muted";
            st.textContent = ch.error ? "损坏" : "非 AI 内容";
        }
        top.append(title, st);
        item.appendChild(top);

        if (ch.error) {
            const errEl = document.createElement("div");
            errEl.style.cssText = "font-size:12px;color:#fca5a5;margin-top:4px;";
            errEl.textContent = ch.error;
            item.appendChild(errEl);
        }

        if (ch.entries && ch.entries.length > 0) {
            const det = document.createElement("details");
            det.style.marginTop = "6px";
            const sum = document.createElement("summary");
            sum.style.cssText = "font-size:12px;color:var(--text-2);cursor:pointer;";
            sum.textContent = `查看 ${ch.entries.length} 个字段`;
            det.appendChild(sum);
            for (const entry of ch.entries) {
                const kv = document.createElement("div");
                kv.style.marginTop = "6px";
                const kEl = document.createElement("div");
                kEl.style.cssText = "font-size:11px;font-family:var(--font-mono);color:var(--text-2);";
                kEl.textContent = entry.key;
                const vEl = document.createElement("div");
                vEl.className = "mono-box";
                vEl.textContent = entry.value;
                kv.append(kEl, vEl);
                det.appendChild(kv);
            }
            item.appendChild(det);
        }
        chanCard.appendChild(item);
    }
    body.appendChild(chanCard);

    panel.append(head, body);
    backdrop.appendChild(panel);
    root.innerHTML = "";
    root.appendChild(backdrop);
}
