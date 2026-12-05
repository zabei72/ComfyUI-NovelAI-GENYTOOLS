from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlparse

import requests

OFFICIAL_IMAGE_BASE = "https://image.novelai.net"
OFFICIAL_API_BASE = "https://api.novelai.net"
OFFICIAL_LOGIN_URL = "https://image.novelai.net/user/login"

VALID_METHODS = ("token", "official-login", "relay")
VALID_RELAY_PROTOCOLS = ("native", "models", "openai-images")

NAI_RELAY_MODEL_IDS = (
    "nai-diffusion-5-full",
    "nai-diffusion-5-curated",
    "nai-diffusion-4-5-full",
    "nai-diffusion-4-5-curated",
    "nai-diffusion-4-full",
    "nai-diffusion-4-curated",
    "nai-diffusion-3",
    "nai-diffusion-furry-3",
    "nai-diffusion-5-full-inpainting",
    "nai-diffusion-5-curated-inpainting",
    "nai-diffusion-4-5-full-inpainting",
    "nai-diffusion-4-5-curated-inpainting",
    "nai-diffusion-4-full-inpainting",
    "nai-diffusion-4-curated-inpainting",
    "nai-diffusion-3-inpainting",
)

_OPERATION_SUFFIX_RE = re.compile(
    r"/(?:ai/(?:generate-image(?:-stream|/request-price|/suggest-tags)?|upscale|augment-image|encode-vibe)|user/(?:data|subscription|login))$"
)
_V1_OPERATION_SUFFIX_RE = re.compile(r"/v1/(?:models|images/generations)$")
_DASHBOARD_PATH_RE = re.compile(r"/(?:dashboard|login|sign-in)(?:/|$)", re.IGNORECASE)
_VISIBLE_ASCII_RE = re.compile(r"^[\x21-\x7e]+$")

_LEGACY_TOKEN = ""
_LEGACY_LOCK = threading.Lock()
_CACHE_CLEARERS: List[Callable[[], None]] = []
_CLEARERS_LOCK = threading.Lock()


class AuthConfigError(ValueError):
    pass


def register_cache_clearer(clearer: Callable[[], None]) -> None:
    with _CLEARERS_LOCK:
        if clearer not in _CACHE_CLEARERS:
            _CACHE_CLEARERS.append(clearer)


def notify_auth_changed() -> None:
    with _CLEARERS_LOCK:
        clearers = list(_CACHE_CLEARERS)
    for fn in clearers:
        try:
            fn()
        except Exception:
            pass


def set_legacy_token(token: str) -> None:
    global _LEGACY_TOKEN
    with _LEGACY_LOCK:
        _LEGACY_TOKEN = (token or "").strip()
    notify_auth_changed()


def get_legacy_token() -> str:
    with _LEGACY_LOCK:
        return _LEGACY_TOKEN


def normalize_novelai_base_url(value: str, fallback: str = "") -> str:
    candidate = (value or "").strip() or fallback
    if not candidate:
        return ""
    parsed = urlparse(candidate)
    if not parsed.scheme or not parsed.netloc:
        return candidate.rstrip("/")
    clean_path = _OPERATION_SUFFIX_RE.sub("", parsed.path.rstrip("/"))
    base = f"{parsed.scheme.lower()}://{parsed.netloc}{clean_path}"
    return base.rstrip("/")


def normalize_v1_base(base: str) -> str:
    candidate = (base or "").strip()
    if not candidate:
        return ""
    prefix = _V1_OPERATION_SUFFIX_RE.sub("/v1", candidate.rstrip("/"))
    return prefix if prefix.endswith("/v1") else prefix + "/v1"


def relay_models_url(base: str) -> str:
    prefix = (base or "").strip().rstrip("/")
    if not prefix:
        return ""
    return prefix + ("/models" if prefix.endswith("/v1") else "/v1/models")


def validate_base_url(url: str, *, method: str, expected_official_host: str) -> str:
    candidate = (url or "").strip()
    if not candidate:
        raise AuthConfigError("接口地址不能为空。")
    parsed = urlparse(candidate)
    scheme = (parsed.scheme or "").lower()
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise AuthConfigError("接口地址不能包含账号密码、查询参数或锚点。")
    if not parsed.netloc or not parsed.hostname:
        raise AuthConfigError("接口地址格式无效，请以 https:// 或 http:// 开头。")
    host = parsed.hostname.lower()
    if method != "relay":
        if scheme != "https":
            raise AuthConfigError("官方账号与官方 Token 仅允许使用 HTTPS 官方地址。")
        if host != expected_official_host or parsed.port is not None or parsed.path not in ("", "/"):
            raise AuthConfigError("官方凭证仅允许请求 NovelAI 官方域名。")
        return f"https://{expected_official_host}"

    if scheme not in ("https", "http"):
        raise AuthConfigError("中转站地址仅支持 http:// 或 https://。")
    if _DASHBOARD_PATH_RE.search(parsed.path or ""):
        raise AuthConfigError("请填写中转站 API 基址，不要填写控制台或登录页面地址。")
    if host == "novelai.net" or host.endswith(".novelai.net"):
        raise AuthConfigError("中转站模式下不能填写 NovelAI 官方域名，请改用官方模式。")
    return candidate.rstrip("/")


def mask_secret(secret: str) -> str:
    value = (secret or "").strip()
    if not value:
        return ""
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:4]}…{value[-4:]}"


def mask_email(email: str) -> str:
    value = (email or "").strip()
    if not value or "@" not in value:
        return value
    name, domain = value.split("@", 1)
    if len(name) <= 2:
        return f"{name[:1]}***@{domain}"
    return f"{name[:2]}***@{domain}"


def normalize_account_input(raw: dict, existing: Optional[dict] = None) -> dict:
    if not isinstance(raw, dict):
        raise AuthConfigError("账号配置必须是 JSON 对象。")
    method = str(raw.get("method") or (existing or {}).get("method") or "token").strip()
    if method not in VALID_METHODS:
        raise AuthConfigError(f"不支持的账号类型：{method}")

    label = str(raw.get("label") or (existing or {}).get("label") or "").strip()
    if not label:
        raise AuthConfigError("请填写账号或中转站名称。")
    if len(label) > 120:
        raise AuthConfigError("账号名称不能超过 120 个字符。")

    raw_token = raw.get("token")
    token = (existing or {}).get("token", "") if raw_token in (None, "") and existing else str(raw_token or "").strip()
    if not token:
        raise AuthConfigError("请填写 API Token / Key。")
    if len(token) > 16384 or any(ch in token for ch in ("\r", "\n")):
        raise AuthConfigError("API Token / Key 格式无效。")

    email_hint = str(raw.get("email_hint") or raw.get("email") or (existing or {}).get("email_hint") or "").strip()
    if "@" in email_hint and "***@" not in email_hint:
        email_hint = mask_email(email_hint)

    relay_protocol = "native"
    relay_model = ""
    if method == "relay":
        relay_protocol = str(
            raw.get("relay_protocol") or raw.get("relayProtocol") or (existing or {}).get("relay_protocol") or "native"
        ).strip()
        if relay_protocol not in VALID_RELAY_PROTOCOLS:
            raise AuthConfigError(f"不支持的中转站协议：{relay_protocol}")
        raw_api = str(raw.get("api_base_url") or raw.get("apiBaseUrl") or "").strip()
        raw_img = str(raw.get("image_base_url") or raw.get("imageBaseUrl") or "").strip()
        if not raw_img and not raw_api and existing:
            raw_img = existing.get("image_base_url", "")
            raw_api = existing.get("api_base_url", "")
        primary = raw_img or raw_api
        if not primary:
            raise AuthConfigError("请填写中转站服务器地址。")
        if relay_protocol in ("models", "openai-images"):
            api_base = normalize_v1_base(raw_api or primary)
            if relay_protocol == "openai-images":
                image_base = api_base
            else:
                image_base = normalize_novelai_base_url(raw_img) if raw_img else api_base[:-3]
        else:
            image_base = normalize_novelai_base_url(raw_img or primary)
            api_base = normalize_novelai_base_url(raw_api or image_base)
        image_base = validate_base_url(image_base, method="relay", expected_official_host="image.novelai.net")
        api_base = validate_base_url(api_base, method="relay", expected_official_host="api.novelai.net")
        if relay_protocol == "openai-images":
            relay_model = str(
                raw.get("relay_model") or raw.get("relayModel") or (existing or {}).get("relay_model") or ""
            ).strip()
            if len(relay_model) > 256 or any(ord(ch) < 32 or ord(ch) == 127 for ch in relay_model):
                raise AuthConfigError("OpenAI 兼容生图模型名无效。")
    else:
        api_base = validate_base_url(OFFICIAL_API_BASE, method=method, expected_official_host="api.novelai.net")
        image_base = validate_base_url(OFFICIAL_IMAGE_BASE, method=method, expected_official_host="image.novelai.net")

    account_id = str(raw.get("id") or (existing or {}).get("id") or uuid.uuid4().hex[:12]).strip()
    return {
        "id": account_id,
        "label": label,
        "method": method,
        "token": token,
        "email_hint": email_hint if method == "official-login" else "",
        "api_base_url": api_base,
        "image_base_url": image_base,
        "relay_protocol": relay_protocol,
        "relay_model": relay_model,
        "updated_at": int(time.time()),
    }


def derive_novelai_access_key(email: str, password: str) -> str:
    """Match NovelAI / Aedial access-key derivation: BLAKE2b salt + Argon2id."""
    try:
        from argon2.low_level import Type, hash_secret_raw
    except ImportError as exc:
        raise AuthConfigError("当前 Python 环境缺少 argon2-cffi，无法执行官方账号密码登录。") from exc

    salt_source = (password[:6] + email + "novelai_data_access_key").encode("utf-8")
    salt = hashlib.blake2b(salt_source, digest_size=16).digest()
    derived = hash_secret_raw(
        secret=password.encode("utf-8"),
        salt=salt,
        time_cost=2,
        memory_cost=1953,
        parallelism=1,
        hash_len=64,
        type=Type.ID,
    )
    return base64.urlsafe_b64encode(derived).decode("ascii").rstrip("=")[:64]


def official_novelai_login(
    email: str,
    password: str,
    *,
    otp: str = "",
    session: Optional[requests.Session] = None,
    timeout: int = 15,
) -> dict:
    if otp:
        return {
            "ok": False,
            "code": "otp-unsupported",
            "message": "当前暂不支持二次验证码（2FA/OTP）自动登录，请在官网生成 Persistent API Token 后改用 Token 模式。",
        }
    if (
        not isinstance(email, str)
        or not isinstance(password, str)
        or not email.strip()
        or not password
        or len(email) > 320
        or len(password) > 4096
    ):
        return {"ok": False, "code": "auth", "message": "邮箱或密码输入无效。"}

    email_clean = email.strip()
    try:
        key = derive_novelai_access_key(email_clean, password)
        requester = session or requests
        response = requester.post(
            OFFICIAL_LOGIN_URL,
            json={"key": key},
            headers={"Content-Type": "application/json"},
            timeout=timeout,
            allow_redirects=False,
        )
    except AuthConfigError as exc:
        return {"ok": False, "code": "missing-dependency", "message": str(exc)}
    except requests.RequestException:
        return {"ok": False, "code": "network", "message": "连接 NovelAI 官方登录服务器失败，请检查网络或代理设置。"}

    status = int(getattr(response, "status_code", 0) or 0)
    data: Any = None
    raw_text = ""
    try:
        data = response.json()
    except Exception:
        raw_text = str(getattr(response, "text", "") or "")

    remote_msg = ""
    if isinstance(data, dict):
        remote_msg = str(data.get("message") or data.get("error") or "")
        otp_flags = ("otp", "otpRequired", "mfa", "mfaRequired", "twoFactorRequired", "requiresTwoFactor")
        if any(data.get(flag) not in (None, False) for flag in otp_flags) or re.search(
            r"otp|two.factor|2fa", remote_msg, re.IGNORECASE
        ):
            return {
                "ok": False,
                "code": "otp-unsupported",
                "status": status,
                "message": "官方账号开启了二次验证（2FA/OTP），请改用官网 Persistent API Token 模式。",
            }
        if data.get("challenge") not in (None, False) or data.get("captcha") not in (None, False):
            return {
                "ok": False,
                "code": "challenge",
                "status": status,
                "message": "官方登录触发网页安全验证，请先在浏览器登录官网后再使用 API Token。",
            }

    if status == 429:
        return {"ok": False, "code": "rate-limited", "status": 429, "message": "官方登录请求过于频繁（429），请稍后再试。"}

    if status == 403 and raw_text and re.search(r"<html|cloudflare|captcha", raw_text, re.IGNORECASE):
        return {
            "ok": False,
            "code": "challenge",
            "status": status,
            "message": "官方登录被 Cloudflare / 安全验证拦截（403），请改用 API Token。",
        }

    if status not in (200, 201):
        return {
            "ok": False,
            "code": "auth",
            "status": status,
            "message": f"官方拒绝本次登录（HTTP {status}），请核对邮箱与密码。",
        }

    token = data.get("accessToken") if isinstance(data, dict) else None
    if not isinstance(token, str) or not token or len(token) > 16384 or not _VISIBLE_ASCII_RE.match(token):
        return {
            "ok": False,
            "code": "invalid-response",
            "status": status,
            "message": "官方登录响应未包含有效 accessToken。",
        }
    return {"ok": True, "token": token}


def default_accounts_path() -> Path:
    override = os.environ.get("NAI_GENYTOOLS_ACCOUNTS_PATH", "").strip()
    if override:
        return Path(override)
    plugin_root = Path(__file__).resolve().parent
    comfy_user_default = plugin_root.parent.parent / "user" / "default"
    if comfy_user_default.is_dir():
        return comfy_user_default / "novelai_genytools_accounts.json"
    return plugin_root / ".nai_accounts.json"


class AccountStore:
    def __init__(self, file_path: Optional[Path] = None):
        self.file_path = Path(file_path) if file_path else default_accounts_path()
        self._lock = threading.RLock()

    def _read_raw(self) -> dict:
        if not self.file_path.is_file():
            return {"active_id": "", "accounts": []}
        try:
            data = json.loads(self.file_path.read_text(encoding="utf-8"))
        except Exception:
            return {"active_id": "", "accounts": []}
        if not isinstance(data, dict):
            return {"active_id": "", "accounts": []}
        accounts = [item for item in (data.get("accounts") or []) if isinstance(item, dict) and item.get("id")]
        active_id = str(data.get("active_id") or "")
        return {"active_id": active_id, "accounts": accounts}

    def _write_raw(self, payload: dict) -> None:
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.file_path.with_name(f"{self.file_path.name}.{uuid.uuid4().hex[:8]}.tmp")
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp_path, self.file_path)

    @staticmethod
    def public_account(account: dict, active_id: str = "") -> dict:
        token = str(account.get("token") or "")
        return {
            "id": account.get("id", ""),
            "label": account.get("label", ""),
            "method": account.get("method", "token"),
            "email_hint": account.get("email_hint", ""),
            "api_base_url": account.get("api_base_url", ""),
            "image_base_url": account.get("image_base_url", ""),
            "relay_protocol": account.get("relay_protocol", "native"),
            "relay_model": account.get("relay_model", ""),
            "has_token": bool(token),
            "token_masked": mask_secret(token),
            "updated_at": int(account.get("updated_at") or 0),
            "active": bool(active_id and account.get("id") == active_id),
        }

    def list_public(self) -> dict:
        with self._lock:
            state = self._read_raw()
            active_id = state["active_id"]
            accounts = [self.public_account(item, active_id) for item in state["accounts"]]
            legacy_token = get_legacy_token()
            active = next((item for item in accounts if item["active"]), None)
            return {
                "active_id": active_id if active else "",
                "accounts": accounts,
                "legacy_token_configured": bool(legacy_token),
                "legacy_token_masked": mask_secret(legacy_token),
                "using_legacy_fallback": bool(not active and legacy_token),
            }

    def get_account(self, account_id: str) -> Optional[dict]:
        with self._lock:
            state = self._read_raw()
            for item in state["accounts"]:
                if item.get("id") == account_id:
                    return dict(item)
            return None

    def get_active(self) -> Optional[dict]:
        with self._lock:
            state = self._read_raw()
            active_id = state["active_id"]
            if not active_id:
                return None
            for item in state["accounts"]:
                if item.get("id") == active_id:
                    return dict(item)
            return None

    def save_account(self, raw: dict, *, activate: bool = True) -> dict:
        with self._lock:
            state = self._read_raw()
            accounts = list(state["accounts"])
            target_id = str(raw.get("id") or "").strip()
            existing = next((item for item in accounts if item.get("id") == target_id), None) if target_id else None
            normalized = normalize_account_input(raw, existing=existing)
            if existing is not None:
                accounts = [normalized if item.get("id") == normalized["id"] else item for item in accounts]
            else:
                accounts.append(normalized)
            active_id = normalized["id"] if (activate or not state["active_id"]) else state["active_id"]
            self._write_raw({"active_id": active_id, "accounts": accounts})
            return self.public_account(normalized, active_id)

    def activate(self, account_id: str) -> dict:
        target = str(account_id or "").strip()
        with self._lock:
            state = self._read_raw()
            matched = next((item for item in state["accounts"] if item.get("id") == target), None)
            if matched is None:
                raise AuthConfigError("找不到要切换的账号。")
            self._write_raw({"active_id": target, "accounts": state["accounts"]})
            return self.public_account(matched, target)

    def delete(self, account_id: str) -> dict:
        target = str(account_id or "").strip()
        with self._lock:
            state = self._read_raw()
            remaining = [item for item in state["accounts"] if item.get("id") != target]
            if len(remaining) == len(state["accounts"]):
                raise AuthConfigError("找不到要删除的账号。")
            active_id = state["active_id"]
            if active_id == target:
                active_id = remaining[0]["id"] if remaining else ""
            self._write_raw({"active_id": active_id, "accounts": remaining})
            return self.list_public()


STORE = AccountStore()


def get_active_runtime_profile() -> Optional[dict]:
    active = STORE.get_active()
    if active and str(active.get("token") or "").strip():
        return active
    legacy_token = get_legacy_token()
    if legacy_token:
        return {
            "id": "__legacy__",
            "label": "旧版设置 Token",
            "method": "token",
            "token": legacy_token,
            "email_hint": "",
            "api_base_url": OFFICIAL_API_BASE,
            "image_base_url": OFFICIAL_IMAGE_BASE,
            "relay_protocol": "native",
            "relay_model": "",
        }
    return None


def get_active_token() -> str:
    profile = get_active_runtime_profile()
    return str((profile or {}).get("token") or "").strip()


def _compatible_subscription(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    sub = (
        payload.get("subscription")
        or (payload.get("information") or {}).get("subscription")
        or (payload.get("data") or {}).get("subscription")
        or payload
    )
    if not isinstance(sub, dict):
        return False
    return any(
        key in sub
        for key in ("tier", "subscriptionTier", "trainingStepsLeft", "training_steps_left", "active", "perks")
    )


def _extract_model_ids(payload: Any, *, filter_nai: bool = False) -> Optional[List[str]]:
    if not isinstance(payload, dict):
        return None
    if payload.get("success") is False or payload.get("error") is not None:
        return None
    rows = payload.get("data")
    if not isinstance(rows, list):
        return None
    ids: List[str] = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            return None
        mid = row["id"]
        if filter_nai and mid not in NAI_RELAY_MODEL_IDS:
            continue
        if mid not in seen:
            seen.add(mid)
            ids.append(mid)
    return ids


def validate_account_connection(
    raw: dict,
    *,
    store: Optional[AccountStore] = None,
    session: Optional[requests.Session] = None,
    timeout: int = 15,
) -> dict:
    target_store = store or STORE
    existing = None
    raw_id = str((raw or {}).get("id") or "").strip()
    if raw_id:
        existing = target_store.get_account(raw_id)
    profile = normalize_account_input(raw, existing=existing)

    method = profile["method"]
    protocol = profile["relay_protocol"] if method == "relay" else "native"
    token = profile["token"]
    headers = {"Authorization": f"Bearer {token}"}
    requester = session or requests

    probes: List[tuple[str, str]] = []
    if method != "relay":
        probes.append((f"{profile['image_base_url']}/user/data", "/user/data"))
        probes.append((f"{profile['api_base_url']}/user/subscription", "/user/subscription"))
    elif protocol == "native":
        probes.append((f"{profile['image_base_url']}/user/data", "/user/data"))
        probes.append((f"{profile['image_base_url']}/user/subscription", "/user/subscription"))
        if profile["api_base_url"] != profile["image_base_url"]:
            probes.append((f"{profile['api_base_url']}/user/subscription", "/user/subscription"))
        probes.append((relay_models_url(profile["api_base_url"]), "/v1/models"))
    else:
        probes.append((relay_models_url(profile["api_base_url"]), "/v1/models"))

    last_status = 0
    last_route = ""
    saw_auth_error = False
    saw_unsupported = False

    for url, route in probes:
        last_route = route
        try:
            response = requester.get(url, headers=headers, timeout=timeout, allow_redirects=False)
        except requests.RequestException:
            return {
                "ok": False,
                "code": "network",
                "status": 0,
                "route": route,
                "message": f"无法连接到 {url}，请检查网络、代理或中转站地址。",
            }

        status = int(getattr(response, "status_code", 0) or 0)
        last_status = status
        if status in (401, 403):
            saw_auth_error = True
            return {
                "ok": False,
                "code": "auth",
                "status": status,
                "route": route,
                "message": f"认证被拒绝（HTTP {status}），请检查 API Token / 中转站 Key 是否有效。",
            }
        if status in (301, 302, 303, 307, 308, 404, 405, 501):
            saw_unsupported = True
            continue
        if status != 200:
            return {
                "ok": False,
                "code": "http",
                "status": status,
                "route": route,
                "message": f"接口探测返回 HTTP {status}（{route}）。",
            }

        raw_text = str(getattr(response, "text", "") or "")
        if route != "/v1/models" and re.match(r"^\s*(?:<!doctype\s+html|<html(?:\s|>))", raw_text, re.IGNORECASE):
            saw_unsupported = True
            continue

        try:
            payload = response.json()
        except Exception:
            if method == "relay" and protocol == "native":
                saw_unsupported = True
                continue
            return {
                "ok": False,
                "code": "invalid-response",
                "status": status,
                "route": route,
                "message": f"接口 {route} 返回的不是有效 JSON。",
            }

        if route == "/v1/models":
            ids = _extract_model_ids(payload, filter_nai=(protocol == "models"))
            if ids is None:
                continue
            if protocol == "models" and not ids:
                return {
                    "ok": False,
                    "code": "unsupported",
                    "status": status,
                    "route": route,
                    "message": "中转站 /v1/models 未返回支持的 NovelAI 模型 ID。",
                }
            if protocol == "openai-images" and profile["relay_model"] and profile["relay_model"] not in ids:
                return {
                    "ok": True,
                    "partial": True,
                    "code": "model-not-listed",
                    "status": status,
                    "route": route,
                    "model_ids": ids[:50],
                    "message": f"中转站已连通（共 {len(ids)} 个模型），但列表里未找到「{profile['relay_model']}」，请确认模型名。",
                }
            return {
                "ok": True,
                "code": "passed",
                "status": status,
                "route": route,
                "model_ids": ids[:50],
                "message": f"中转站连接成功（{route} 发现 {len(ids)} 个可用模型）。",
            }

        if _compatible_subscription(payload):
            from .account import normalize_subscription

            summary = normalize_subscription(payload)
            return {
                "ok": True,
                "code": "passed",
                "status": status,
                "route": route,
                "account": summary,
                "message": f"连接成功：{summary.get('summary', '')}",
            }

    if method == "relay" and protocol == "native" and not saw_auth_error and saw_unsupported:
        return {
            "ok": True,
            "partial": True,
            "code": "no-status-route",
            "status": last_status,
            "route": last_route,
            "message": "中转站已连通（该站点未开放余额或 /v1/models 探测接口，可直接测试生图）。",
        }

    return {
        "ok": False,
        "code": "unsupported",
        "status": last_status,
        "route": last_route,
        "message": f"接口探测失败（HTTP {last_status or '未知'} @ {last_route}），请确认中转站协议与地址。",
    }
