from __future__ import annotations

import json
import re
import time
import uuid
from datetime import datetime, timezone

import requests

from . import nai_client


def safe_error(status: int, body: str) -> str:
    body = (body or "")[:800].strip()
    if status == 400:
        return f"NovelAI 拒绝了请求参数（400）：{body}"
    if status == 401:
        return "NovelAI Token 无效或已失效（401），请在 ComfyUI 设置中重新配置。"
    if status == 402:
        return "NovelAI 账户没有有效订阅或 Anlas 不足（402）。"
    if status == 429:
        return "NovelAI 请求过于频繁（429），已按策略重试。"
    return f"NovelAI 请求失败（HTTP {status}）：{body}"

_LONG_ENCODING_RE = re.compile(r"[A-Za-z0-9+/]{120,}={0,2}")


def _redact_error_body(body: str) -> str:
    redacted = _LONG_ENCODING_RE.sub("<encoded-data-redacted>", body or "")
    return redacted[:800].strip()


def safe_error(status: int, body: str) -> str:
    body = _redact_error_body(body)
    if status == 400:
        return f"NovelAI \u62d2\u7edd\u4e86\u8bf7\u6c42\u53c2\u6570\uff08400\uff09\uff1a{body}"
    if status == 401:
        return "NovelAI Token \u65e0\u6548\u6216\u5df2\u5931\u6548\uff08401\uff09\uff0c\u8bf7\u5728 ComfyUI \u8bbe\u7f6e\u4e2d\u91cd\u65b0\u914d\u7f6e\u3002"
    if status == 402:
        return "NovelAI \u8d26\u6237\u6ca1\u6709\u6709\u6548\u8ba2\u9605\u6216 Anlas \u4e0d\u8db3\uff08402\uff09\u3002"
    if status == 429:
        return "NovelAI \u8bf7\u6c42\u8fc7\u4e8e\u9891\u7e41\uff08429\uff09\uff0c\u5df2\u6309\u7b56\u7565\u91cd\u8bd5\u3002"
    return f"NovelAI \u8bf7\u6c42\u5931\u8d25\uff08HTTP {status}\uff09\uff1a{body}"


def headers(self) -> dict:
    token = (self.token_provider() or "").strip()
    if not token:
        raise nai_client.NovelAIError("尚未配置 NovelAI Persistent API Token，请打开 ComfyUI 设置进行配置。")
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
        if response.status_code != 429 and response.status_code < 500:
            raise nai_client.NovelAIError(message)
        last_error = nai_client.NovelAIError(message)
        if attempt + 1 < self.max_attempts:
            self.sleep((2, 5, 10)[min(attempt, 2)])
    if isinstance(last_error, nai_client.NovelAIError):
        raise last_error
    raise nai_client.NovelAIError("NovelAI 请求失败。")


nai_client._safe_error = safe_error
nai_client.NovelAIClient._headers = headers
nai_client.NovelAIClient._post = post
