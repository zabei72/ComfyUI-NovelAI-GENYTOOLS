from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone

import requests

from . import nai_client


_LONG_ENCODING_RE = re.compile(r"[A-Za-z0-9+/]{120,}={0,2}")


def _redact_error_body(body: str) -> str:
    redacted = _LONG_ENCODING_RE.sub("<encoded-data-redacted>", body or "")
    return redacted[:800].strip()


def safe_error(status: int, body: str) -> str:
    body = _redact_error_body(body)
    if status == 400:
        return f"NovelAI 拒绝了请求参数（400）：{body}"
    if status == 401:
        return "NovelAI Token / 中转站 Key 无效或已失效（401），请在模型加载器或 ComfyUI 设置中重新配置。"
    if status == 402:
        return "NovelAI 账户没有有效订阅或 Anlas 不足（402）。"
    if status == 429:
        return "NovelAI 请求过于频繁（429），已按策略重试。"
    return f"NovelAI 请求失败（HTTP {status}）：{body}"


def headers(self) -> dict:
    token = self._resolve_token()
    if not token:
        raise nai_client.NovelAIError("尚未配置 NovelAI 账号或中转站，请在模型加载器节点或 ComfyUI 设置中配置。")
    return {
        "Authorization": f"Bearer {token}",
        "x-correlation-id": uuid.uuid4().hex[:6],
        "x-initiated-at": datetime.now(timezone.utc).isoformat(),
    }


def post(self, url: str, *, payload: dict, attachments=None, json_request: bool = False):
    request_headers = self._headers()
    last_error = None
    for attempt in range(self.max_attempts):
        try:
            if json_request:
                response = self.session.post(url, headers=request_headers, json=payload, timeout=self.timeout)
            else:
                files = {name: (f"{name}.png", data, "image/png") for name, data in (attachments or {}).items()}
                files["request"] = ("request.json", json.dumps(payload), "application/json")
                response = self.session.post(url, headers=request_headers, files=files, timeout=self.timeout)
        except requests.RequestException as exc:
            last_error = exc
            if attempt + 1 < self.max_attempts:
                self.sleep((2, 5, 10)[min(attempt, 2)])
                continue
            raise nai_client.NovelAIError(f"连接 NovelAI 失败，已重试 {self.max_attempts} 次。") from exc
        if response.ok:
            return response
        message = safe_error(response.status_code, getattr(response, "text", ""))
        if response.status_code not in (429, 503) and response.status_code < 500:
            raise nai_client.NovelAIError(message)
        last_error = nai_client.NovelAIError(message)
        if attempt + 1 < self.max_attempts:
            self.sleep(self._retry_delay(response, attempt))
    if isinstance(last_error, nai_client.NovelAIError):
        raise last_error
    raise nai_client.NovelAIError("NovelAI 请求失败。")


nai_client._safe_error = safe_error
nai_client.NovelAIClient._headers = headers
nai_client.NovelAIClient._post = post
