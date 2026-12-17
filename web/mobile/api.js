const LS_TOKEN_KEY = "nai_mobile_token";

export function getStoredToken() {
    try {
        return localStorage.getItem(LS_TOKEN_KEY) || "";
    } catch (_) {
        return "";
    }
}

export function setStoredToken(token) {
    try {
        if (token) {
            localStorage.setItem(LS_TOKEN_KEY, token);
        } else {
            localStorage.removeItem(LS_TOKEN_KEY);
        }
    } catch (_) {}
}

export function appendTokenQuery(url) {
    const token = getStoredToken();
    if (!token || !url) return url;
    const sep = url.includes("?") ? "&" : "?";
    return `${url}${sep}token=${encodeURIComponent(token)}`;
}

let onPinRequired = null;
export function setPinRequiredHandler(fn) {
    onPinRequired = fn;
}

export async function apiFetch(url, options = {}) {
    const headers = new Headers(options.headers || {});
    const token = getStoredToken();
    if (token) {
        headers.set("X-NAI-Mobile-Token", token);
    }
    const res = await fetch(url, { ...options, headers });
    if (res.status === 401 && onPinRequired) {
        onPinRequired();
    }
    return res;
}

export async function apiJson(url, options = {}) {
    const res = await apiFetch(url, options);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
        throw new Error(data.error || `请求失败 (HTTP ${res.status})`);
    }
    return data;
}

export async function postJson(url, body) {
    return apiJson(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body ?? {}),
    });
}

export function comfyViewUrl(desc, download = false) {
    if (!desc?.filename) return "";
    const params = new URLSearchParams({
        filename: desc.filename,
        subfolder: desc.subfolder || "",
        type: desc.type || "temp",
    });
    return `/view?${params.toString()}${download ? "&download=1" : ""}`;
}
