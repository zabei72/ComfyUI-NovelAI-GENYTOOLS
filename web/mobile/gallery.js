import { appendTokenQuery, apiJson, comfyViewUrl } from "./api.js";
import { iconSvg } from "./icons.js";

function openImageLightbox({ url, downloadUrl, title, onInspect, onTransfer }) {
    const root = document.getElementById("lightbox-root");
    if (!root) return;

    const close = () => {
        root.innerHTML = "";
    };

    const overlay = document.createElement("div");
    overlay.className = "fullscreen-overlay";

    const head = document.createElement("div");
    head.className = "fullscreen-head";
    const tEl = document.createElement("div");
    tEl.style.cssText = "font-size:14px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;";
    tEl.textContent = title || "查看大图";
    const closeBtn = document.createElement("button");
    closeBtn.className = "icon-btn";
    closeBtn.innerHTML = iconSvg("close", 18);
    closeBtn.onclick = close;
    head.append(tEl, closeBtn);

    const stage = document.createElement("div");
    stage.className = "fullscreen-stage";
    const img = document.createElement("img");
    img.src = url;
    stage.appendChild(img);

    const foot = document.createElement("div");
    foot.className = "fullscreen-foot";

    const saveA = document.createElement("a");
    saveA.className = "btn btn-sm btn-primary";
    saveA.href = downloadUrl || url;
    saveA.download = title || "image.png";
    saveA.innerHTML = `${iconSvg("download", 15)}<span>保存原图</span>`;

    const metaBtn = document.createElement("button");
    metaBtn.className = "btn btn-sm";
    metaBtn.innerHTML = `${iconSvg("shield", 15)}<span>查元数据</span>`;
    metaBtn.onclick = () => onInspect();

    const toImg2Img = document.createElement("button");
    toImg2Img.className = "btn btn-sm";
    toImg2Img.textContent = "转图生图";
    toImg2Img.onclick = () => {
        close();
        onTransfer("img2img");
    };

    const toRef = document.createElement("button");
    toRef.className = "btn btn-sm";
    toRef.textContent = "转精准参考";
    toRef.onclick = () => {
        close();
        onTransfer("precise_ref");
    };

    const toInpaint = document.createElement("button");
    toInpaint.className = "btn btn-sm";
    toInpaint.textContent = "转局部重绘";
    toInpaint.onclick = () => {
        close();
        onTransfer("inpaint");
    };

    foot.append(saveA, metaBtn, toImg2Img, toRef, toInpaint);
    overlay.append(head, stage, foot);
    root.innerHTML = "";
    root.appendChild(overlay);
}

export function renderGalleryTab(container, ctx) {
    const { state, onInspectComfy, onInspectGallery, onInspectUploadedFile, onTransferComfy, onTransferGallery } = ctx;
    container.innerHTML = "";

    const topCard = document.createElement("div");
    topCard.className = "card";
    topCard.style.cssText = "display:flex;flex-direction:column;gap:10px;";

    const head = document.createElement("div");
    head.style.cssText = "display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;";
    head.innerHTML = `<div class="card-title">成品图库 & 验图</div>`;

    const inspectUploadBtn = document.createElement("button");
    inspectUploadBtn.type = "button";
    inspectUploadBtn.className = "btn btn-sm btn-primary";
    inspectUploadBtn.innerHTML = `${iconSvg("shield", 15)}<span>选手机原图查元数据</span>`;
    inspectUploadBtn.onclick = onInspectUploadedFile;
    head.appendChild(inspectUploadBtn);

    const seg = document.createElement("div");
    seg.className = "segmented";
    seg.style.width = "100%";
    const mode = state.galleryMode || "disk";
    for (const [mKey, mLabel] of [
        ["disk", "本机无数据目录"],
        ["recent", `本次出图 (${(state.recentImages || []).length})`],
    ]) {
        const b = document.createElement("button");
        b.type = "button";
        b.style.flex = "1";
        b.className = mode === mKey ? "active-accent" : "";
        b.textContent = mLabel;
        b.onclick = () => {
            state.galleryMode = mKey;
            renderGalleryTab(container, ctx);
        };
        seg.appendChild(b);
    }

    topCard.append(head, seg);
    container.appendChild(topCard);

    const bodyHost = document.createElement("div");
    bodyHost.className = "card";
    container.appendChild(bodyHost);

    if (mode === "recent") {
        const list = state.recentImages || [];
        if (!list.length) {
            bodyHost.innerHTML = `<div class="preview-empty">这次还没在手机上生成图片，先去「创作」页抽一张吧</div>`;
            return;
        }
        const grid = document.createElement("div");
        grid.className = "gallery-grid";
        for (const item of list) {
            const cell = document.createElement("button");
            cell.type = "button";
            cell.className = "gallery-cell";
            const img = document.createElement("img");
            img.loading = "lazy";
            img.src = comfyViewUrl(item);
            cell.appendChild(img);
            cell.onclick = () =>
                openImageLightbox({
                    url: comfyViewUrl(item),
                    downloadUrl: comfyViewUrl(item, true),
                    title: item.filename,
                    onInspect: () => onInspectComfy(item),
                    onTransfer: (branch) => onTransferComfy(item, branch),
                });
            grid.appendChild(cell);
        }
        bodyHost.appendChild(grid);
        return;
    }

    // 磁盘无数据图库分页加载
    const page = state.galleryPage || 1;
    bodyHost.innerHTML = `<div style="text-align:center;color:var(--text-2);padding:24px;">正在加载图库第 ${page} 页…</div>`;

    (async () => {
        try {
            const res = await apiJson(`/novelai_v2/mobile/gallery?page=${page}&page_size=24`);
            bodyHost.innerHTML = "";
            if (!res.exists) {
                bodyHost.innerHTML = `<div class="preview-empty">找不到目录：${res.dir}</div>`;
                return;
            }
            if (!res.items?.length) {
                bodyHost.innerHTML = `<div class="preview-empty">目录里还没有图片</div>`;
                return;
            }

            const metaLine = document.createElement("div");
            metaLine.style.cssText = "display:flex;justify-content:space-between;align-items:center;font-size:12px;color:var(--text-2);margin-bottom:10px;";
            metaLine.innerHTML = `<span>共 ${res.total} 张（无数据成品）</span><span>第 ${res.page} / ${res.pages} 页</span>`;
            bodyHost.appendChild(metaLine);

            const grid = document.createElement("div");
            grid.className = "gallery-grid";
            for (const item of res.items) {
                const cell = document.createElement("button");
                cell.type = "button";
                cell.className = "gallery-cell";
                const img = document.createElement("img");
                img.loading = "lazy";
                img.src = appendTokenQuery(item.thumb_url);
                cell.appendChild(img);
                cell.onclick = () =>
                    openImageLightbox({
                        url: appendTokenQuery(item.file_url),
                        downloadUrl: appendTokenQuery(`${item.file_url}&download=1`),
                        title: item.name,
                        onInspect: () => onInspectGallery(item.name, appendTokenQuery(item.thumb_url)),
                        onTransfer: (branch) => onTransferGallery(item.name, branch),
                    });
                grid.appendChild(cell);
            }
            bodyHost.appendChild(grid);

            if (res.pages > 1) {
                const pager = document.createElement("div");
                pager.style.cssText = "display:flex;gap:10px;justify-content:center;margin-top:12px;";
                const prev = document.createElement("button");
                prev.className = "btn btn-sm";
                prev.textContent = "上一页";
                prev.disabled = res.page <= 1;
                prev.onclick = () => {
                    state.galleryPage = Math.max(1, res.page - 1);
                    renderGalleryTab(container, ctx);
                };
                const next = document.createElement("button");
                next.className = "btn btn-sm";
                next.textContent = "下一页";
                next.disabled = res.page >= res.pages;
                next.onclick = () => {
                    state.galleryPage = Math.min(res.pages, res.page + 1);
                    renderGalleryTab(container, ctx);
                };
                pager.append(prev, next);
                bodyHost.appendChild(pager);
            }
        } catch (err) {
            bodyHost.innerHTML = `<div style="color:#fca5a5;padding:18px;">加载图库失败：${err?.message || err}</div>`;
        }
    })();
}
