import { iconSvg } from "./icons.js";

export function openMaskEditor({ imageUrl, filename, onSaveMask, onToast }) {
    const root = document.getElementById("lightbox-root");
    if (!root) return;

    const close = () => {
        root.innerHTML = "";
    };

    const overlay = document.createElement("div");
    overlay.className = "fullscreen-overlay";

    const head = document.createElement("div");
    head.className = "fullscreen-head";
    const title = document.createElement("div");
    title.innerHTML = `<div style="font-size:15px;font-weight:600;">手指涂抹重绘蒙版</div>
      <div style="font-size:11px;color:var(--text-2);">涂抹区域将被重绘；保存后自动写入节点透明度</div>`;
    const closeBtn = document.createElement("button");
    closeBtn.className = "icon-btn";
    closeBtn.innerHTML = iconSvg("close", 18);
    closeBtn.onclick = close;
    head.append(title, closeBtn);

    const stage = document.createElement("div");
    stage.className = "fullscreen-stage";
    stage.style.cssText = "position:relative;touch-action:none;user-select:none;";

    const canvasWrap = document.createElement("div");
    canvasWrap.style.cssText = "position:relative;max-width:100%;max-height:100%;display:inline-flex;align-items:center;justify-content:center;";

    const bgImg = document.createElement("img");
    bgImg.crossOrigin = "anonymous";
    bgImg.src = imageUrl;
    bgImg.style.cssText = "display:block;max-width:100%;max-height:68dvh;object-fit:contain;pointer-events:none;border-radius:8px;";

    const maskCanvas = document.createElement("canvas");
    maskCanvas.style.cssText = "position:absolute;inset:0;width:100%;height:100%;touch-action:none;border-radius:8px;";

    canvasWrap.append(bgImg, maskCanvas);
    stage.appendChild(canvasWrap);

    let ctx = null;
    let imgW = 512;
    let imgH = 512;
    let brushRadius = 28;
    let eraseMode = false;
    const undoStack = [];

    const pushUndo = () => {
        if (!ctx) return;
        undoStack.push(maskCanvas.toDataURL("image/png"));
        if (undoStack.length > 16) undoStack.shift();
    };

    bgImg.onload = () => {
        imgW = bgImg.naturalWidth || 512;
        imgH = bgImg.naturalHeight || 512;
        maskCanvas.width = imgW;
        maskCanvas.height = imgH;
        ctx = maskCanvas.getContext("2d");
        pushUndo();
    };

    let drawing = false;
    let lastPt = null;

    const canvasPoint = (e) => {
        const rect = maskCanvas.getBoundingClientRect();
        const scaleX = maskCanvas.width / Math.max(1, rect.width);
        const scaleY = maskCanvas.height / Math.max(1, rect.height);
        return {
            x: (e.clientX - rect.left) * scaleX,
            y: (e.clientY - rect.top) * scaleY,
        };
    };

    const strokeSegment = (a, b) => {
        if (!ctx) return;
        ctx.save();
        ctx.lineCap = "round";
        ctx.lineJoin = "round";
        const scaleFactor = Math.max(maskCanvas.width, maskCanvas.height) / 768;
        ctx.lineWidth = brushRadius * 2 * Math.max(0.8, scaleFactor);
        if (eraseMode) {
            ctx.globalCompositeOperation = "destination-out";
            ctx.strokeStyle = "rgba(0,0,0,1)";
        } else {
            ctx.globalCompositeOperation = "source-over";
            ctx.strokeStyle = "rgba(59, 130, 246, 0.58)";
        }
        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(b.x, b.y);
        ctx.stroke();
        ctx.restore();
    };

    maskCanvas.addEventListener("pointerdown", (e) => {
        if (!ctx) return;
        e.preventDefault();
        maskCanvas.setPointerCapture?.(e.pointerId);
        drawing = true;
        lastPt = canvasPoint(e);
        strokeSegment(lastPt, { x: lastPt.x + 0.01, y: lastPt.y + 0.01 });
    });

    maskCanvas.addEventListener("pointermove", (e) => {
        if (!drawing || !lastPt) return;
        e.preventDefault();
        const pt = canvasPoint(e);
        strokeSegment(lastPt, pt);
        lastPt = pt;
    });

    const endStroke = () => {
        if (!drawing) return;
        drawing = false;
        lastPt = null;
        pushUndo();
    };
    maskCanvas.addEventListener("pointerup", endStroke);
    maskCanvas.addEventListener("pointercancel", endStroke);

    const foot = document.createElement("div");
    foot.className = "fullscreen-foot";
    foot.style.flexDirection = "column";

    const sliderRow = document.createElement("div");
    sliderRow.style.cssText = "display:flex;align-items:center;gap:10px;width:100%;";
    const sizeLabel = document.createElement("span");
    sizeLabel.style.cssText = "font-size:12px;color:var(--text-2);min-width:68px;";
    sizeLabel.textContent = `笔刷 ${brushRadius}`;
    const sizeRange = document.createElement("input");
    sizeRange.type = "range";
    sizeRange.min = "6";
    sizeRange.max = "96";
    sizeRange.value = String(brushRadius);
    sizeRange.style.flex = "1";
    sizeRange.oninput = () => {
        brushRadius = Number(sizeRange.value);
        sizeLabel.textContent = `笔刷 ${brushRadius}`;
    };
    sliderRow.append(sizeLabel, sizeRange);

    const btnRow = document.createElement("div");
    btnRow.style.cssText = "display:flex;gap:8px;width:100%;flex-wrap:wrap;";

    const modeBtn = document.createElement("button");
    modeBtn.className = "btn btn-sm";
    modeBtn.textContent = "画笔模式";
    modeBtn.onclick = () => {
        eraseMode = !eraseMode;
        modeBtn.textContent = eraseMode ? "橡皮擦中" : "画笔模式";
        modeBtn.className = eraseMode ? "btn btn-sm btn-danger" : "btn btn-sm";
    };

    const undoBtn = document.createElement("button");
    undoBtn.className = "btn btn-sm";
    undoBtn.textContent = "撤销";
    undoBtn.onclick = () => {
        if (!ctx || undoStack.length <= 1) return;
        undoStack.pop();
        const prev = undoStack[undoStack.length - 1];
        const im = new Image();
        im.onload = () => {
            ctx.clearRect(0, 0, maskCanvas.width, maskCanvas.height);
            ctx.drawImage(im, 0, 0);
        };
        im.src = prev;
    };

    const clearBtn = document.createElement("button");
    clearBtn.className = "btn btn-sm";
    clearBtn.textContent = "清空";
    clearBtn.onclick = () => {
        if (!ctx) return;
        ctx.clearRect(0, 0, maskCanvas.width, maskCanvas.height);
        pushUndo();
    };

    const saveBtn = document.createElement("button");
    saveBtn.className = "btn btn-sm btn-primary";
    saveBtn.style.marginLeft = "auto";
    saveBtn.textContent = "保存蒙版并应用";
    saveBtn.onclick = async () => {
        saveBtn.disabled = true;
        saveBtn.textContent = "上传中…";
        try {
            const imgBlob = await fetch(imageUrl).then((r) => r.blob());
            const maskBlob = await new Promise((resolve) => maskCanvas.toBlob(resolve, "image/png"));
            await onSaveMask(imgBlob, maskBlob, filename || "inpaint.png");
            close();
        } catch (err) {
            onToast?.("bad", `保存蒙版失败：${err?.message || err}`);
            saveBtn.disabled = false;
            saveBtn.textContent = "保存蒙版并应用";
        }
    };

    btnRow.append(modeBtn, undoBtn, clearBtn, saveBtn);
    foot.append(sliderRow, btnRow);

    overlay.append(head, stage, foot);
    root.innerHTML = "";
    root.appendChild(overlay);
}
