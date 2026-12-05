from __future__ import annotations

import math
import threading
import time
from typing import Callable, Optional
from urllib.parse import urlparse

import requests

from .auth_config import OFFICIAL_API_BASE, OFFICIAL_IMAGE_BASE
from .nai_client import NovelAIError


SUBSCRIPTION_ENDPOINTS = (
    f"{OFFICIAL_IMAGE_BASE}/user/subscription",
    f"{OFFICIAL_IMAGE_BASE}/user/data",
    f"{OFFICIAL_API_BASE}/user/subscription",
)
TIER_LABELS = {0: "无订阅", 1: "Paper", 2: "Tablet", 3: "Scroll", 4: "Opus"}


def _unwrap_subscription_payload(payload: dict) -> dict:
    if not isinstance(payload, dict):
        return {}
    nested = (
        payload.get("subscription")
        or (payload.get("information") or {}).get("subscription")
        or (payload.get("data") or {}).get("subscription")
    )
    return nested if isinstance(nested, dict) else payload


def normalize_opus_usage(payload: dict) -> dict:
    """Normalize the V5 Opus allowance using NovelAI's current web formulas."""
    sub = _unwrap_subscription_payload(payload)
    usage = sub.get("usage") if isinstance(sub, dict) else None
    if not isinstance(usage, dict) or "percent" not in usage:
        usage = payload.get("usage") if isinstance(payload, dict) else None
    if not isinstance(usage, dict) or "percent" not in usage:
        return {"available": False}
    try:
        raw_percent = float(usage.get("percent", 0) or 0)
    except (TypeError, ValueError):
        return {"available": False}
    is_negative = bool(usage.get("isNegative", usage.get("is_negative", False)))
    percent = 0.0 if is_negative else max(0.0, raw_percent)
    seconds = usage.get("timeUntilNextPercent", usage.get("time_until_next_percent"))
    try:
        seconds = float(seconds)
    except (TypeError, ValueError):
        seconds = 0.0
    refill_percent = round(86400.0 / seconds, 1) if seconds > 0 else 0.0

    def official_image_estimate(value: float) -> int:
        # JavaScript Math.round for the non-negative values used by NovelAI.
        return int(math.floor(17.3 * value + 0.5))

    return {
        "available": True,
        "percent": percent,
        "remaining_images": official_image_estimate(percent),
        "refill_percent_per_day": refill_percent,
        "refill_images_per_day": official_image_estimate(refill_percent),
        "is_negative": is_negative,
    }


def normalize_subscription(payload: dict) -> dict:
    sub = _unwrap_subscription_payload(payload)
    steps = sub.get("trainingStepsLeft") or sub.get("training_steps_left") or {}
    subscription = int(
        steps.get("fixedTrainingStepsLeft", steps.get("fixed_training_steps_left", sub.get("anlas", 0))) or 0
    )
    paid = int(
        steps.get("purchasedTrainingSteps", steps.get("purchased_training_steps", sub.get("paidAnlas", 0))) or 0
    )
    raw_tier = sub.get("tier", sub.get("subscriptionTier", sub.get("perks", {}).get("tier", "未知")))
    if isinstance(raw_tier, str) and raw_tier.isdigit():
        raw_tier = int(raw_tier)
    tier = TIER_LABELS.get(raw_tier, str(raw_tier))
    total = subscription + paid
    return {
        "configured": True,
        "tier": tier,
        "subscription_anlas": subscription,
        "paid_anlas": paid,
        "total_anlas": total,
        "updated_at": int(time.time()),
        "summary": f"订阅：{tier}｜订阅积分：{subscription}｜付费积分：{paid}｜总计：{total}",
        "opus_usage": normalize_opus_usage(payload),
    }


def _looks_like_subscription(payload: object) -> bool:
    if not isinstance(payload, dict):
        return False
    sub = _unwrap_subscription_payload(payload)
    if not isinstance(sub, dict):
        return False
    return any(
        key in sub
        for key in ("tier", "subscriptionTier", "trainingStepsLeft", "training_steps_left", "perks", "anlas", "paidAnlas")
    )


class AccountCache:
    def __init__(
        self,
        token_provider: Callable[[], str],
        ttl: int = 60,
        profile_provider: Optional[Callable[[], Optional[dict]]] = None,
    ):
        self.token_provider = token_provider
        self.profile_provider = profile_provider
        self.ttl = ttl
        self._lock = threading.Lock()
        self._value: dict | None = None
        self._time = 0.0
        self._fingerprint: tuple | None = None

    def clear(self) -> None:
        with self._lock:
            self._value = None
            self._time = 0.0
            self._fingerprint = None

    def _current_identity(self) -> tuple[Optional[dict], str, tuple]:
        profile = self.profile_provider() if self.profile_provider else None
        if isinstance(profile, dict):
            token = (profile.get("token") or self.token_provider() or "").strip()
            fp = (
                profile.get("id", ""),
                token,
                profile.get("method", "token"),
                profile.get("image_base_url", OFFICIAL_IMAGE_BASE),
                profile.get("api_base_url", OFFICIAL_API_BASE),
                profile.get("relay_protocol", "native"),
                profile.get("relay_model", ""),
            )
            return profile, token, fp
        token = (self.token_provider() or "").strip()
        fp = ("__token__", token, "token", OFFICIAL_IMAGE_BASE, OFFICIAL_API_BASE, "native", "")
        return None, token, fp

    def get(self, force: bool = False) -> dict:
        profile, token, fp = self._current_identity()
        with self._lock:
            if not force and self._value and self._fingerprint == fp and time.time() - self._time < self.ttl:
                return dict(self._value)
        if not token:
            return {"configured": False, "summary": "尚未配置 NovelAI 账号或中转站"}

        label = str((profile or {}).get("label") or "").strip()
        method = str((profile or {}).get("method") or "token")
        relay_protocol = str((profile or {}).get("relay_protocol") or "native")
        image_base = str((profile or {}).get("image_base_url") or OFFICIAL_IMAGE_BASE).rstrip("/")
        api_base = str((profile or {}).get("api_base_url") or OFFICIAL_API_BASE).rstrip("/")
        relay_model = str((profile or {}).get("relay_model") or "").strip()
        prefix = f"[{label}] " if label else ""

        headers = {"Authorization": f"Bearer {token}"}

        if method == "relay" and relay_protocol == "openai-images":
            host = urlparse(api_base).netloc or api_base
            value = {
                "configured": True,
                "mode": "relay",
                "relay_protocol": "openai-images",
                "label": label,
                "updated_at": int(time.time()),
                "summary": f"{prefix}OpenAI 兼容中转（{host}｜模型：{relay_model or '默认'}）",
                "opus_usage": {"available": False},
            }
            with self._lock:
                self._value, self._time, self._fingerprint = value, time.time(), fp
            return dict(value)

        if method == "relay" and relay_protocol == "models":
            from .auth_config import _extract_model_ids, relay_models_url

            models_url = relay_models_url(api_base)
            try:
                response = requests.get(models_url, headers=headers, timeout=20, allow_redirects=False)
                if response.status_code in (401, 403):
                    raise NovelAIError("中转站 Key 无效或已失效。")
                response.raise_for_status()
                ids = _extract_model_ids(response.json(), filter_nai=True) or []
            except NovelAIError:
                raise
            except Exception as exc:
                raise NovelAIError("无法读取中转站 /v1/models 模型列表。") from exc
            host = urlparse(image_base).netloc or image_base
            value = {
                "configured": True,
                "mode": "relay",
                "relay_protocol": "models",
                "label": label,
                "updated_at": int(time.time()),
                "summary": f"{prefix}Models 中转已连通（{host}｜{len(ids)} 个可用 NAI 模型）",
                "opus_usage": {"available": False},
            }
            with self._lock:
                self._value, self._time, self._fingerprint = value, time.time(), fp
            return dict(value)

        if method == "relay":
            endpoints: list[str] = [f"{image_base}/user/subscription", f"{image_base}/user/data"]
            if api_base and api_base != image_base:
                endpoints.append(f"{api_base}/user/subscription")
        elif self.profile_provider is None:
            endpoints = list(SUBSCRIPTION_ENDPOINTS)
        else:
            endpoints = [
                f"{image_base}/user/subscription",
                f"{image_base}/user/data",
                f"{api_base}/user/subscription",
            ]

        last_error = None
        for endpoint in endpoints:
            try:
                response = requests.get(endpoint, headers=headers, timeout=30)
                if response.status_code in (404, 405, 501):
                    continue
                if response.status_code in (401, 403):
                    raise NovelAIError("NovelAI Token / 中转站 Key 无效或已经失效。")
                response.raise_for_status()
                data = response.json()
                if not _looks_like_subscription(data):
                    if method == "relay":
                        continue
                value = normalize_subscription(data)
                value["mode"] = method
                value["label"] = label
                if method == "relay":
                    value["relay_protocol"] = "native"
                    value["opus_usage"] = {"available": False}
                if prefix:
                    value["summary"] = f"{prefix}{value['summary']}"
                with self._lock:
                    self._value, self._time, self._fingerprint = value, time.time(), fp
                return dict(value)
            except NovelAIError:
                raise
            except Exception as exc:
                last_error = exc

        if method == "relay":
            host = urlparse(image_base).netloc or image_base
            value = {
                "configured": True,
                "mode": "relay",
                "relay_protocol": "native",
                "label": label,
                "updated_at": int(time.time()),
                "summary": f"{prefix}原生中转站已配置（{host}｜未提供积分查询）",
                "opus_usage": {"available": False},
            }
            with self._lock:
                self._value, self._time, self._fingerprint = value, time.time(), fp
            return dict(value)

        raise NovelAIError("无法读取 NovelAI 订阅和积分信息。") from last_error
