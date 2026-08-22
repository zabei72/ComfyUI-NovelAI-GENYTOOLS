from __future__ import annotations

import threading
import time
import math
from typing import Callable

import requests

from .nai_client import NovelAIError


SUBSCRIPTION_ENDPOINTS = (
    "https://image.novelai.net/user/subscription",
    "https://api.novelai.net/user/subscription",
)


class AccountCache:
    def __init__(self, token_provider: Callable[[], str], ttl: int = 60):
        self.token_provider = token_provider
        self.ttl = ttl
        self._lock = threading.Lock()
        self._value: dict | None = None
        self._time = 0.0

    def clear(self) -> None:
        with self._lock:
            self._value = None
            self._time = 0.0

    def get(self, force: bool = False) -> dict:
        with self._lock:
            if not force and self._value and time.time() - self._time < self.ttl:
                return dict(self._value)
        token = (self.token_provider() or "").strip()
        if not token:
            return {"configured": False, "summary": "尚未配置 NovelAI Token"}
        headers = {"Authorization": f"Bearer {token}"}
        last_error = None
        for endpoint in SUBSCRIPTION_ENDPOINTS:
            try:
                response = requests.get(endpoint, headers=headers, timeout=30)
                if response.status_code in (404, 405):
                    continue
                if response.status_code == 401:
                    raise NovelAIError("NovelAI Token 无效或已经失效。")
                response.raise_for_status()
                value = normalize_subscription(response.json())
                with self._lock:
                    self._value, self._time = value, time.time()
                return dict(value)
            except Exception as exc:
                last_error = exc
        raise NovelAIError("无法读取 NovelAI 订阅和积分信息。") from last_error


def normalize_opus_usage(payload: dict) -> dict:
    """Normalize the V5 Opus allowance using NovelAI's current web formulas."""
    usage = payload.get("usage")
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
    steps = payload.get("trainingStepsLeft") or payload.get("training_steps_left") or {}
    subscription = int(
        steps.get("fixedTrainingStepsLeft", steps.get("fixed_training_steps_left", payload.get("anlas", 0))) or 0
    )
    paid = int(
        steps.get("purchasedTrainingSteps", steps.get("purchased_training_steps", payload.get("paidAnlas", 0))) or 0
    )
    tier = payload.get("tier") or payload.get("subscriptionTier") or payload.get("perks", {}).get("tier") or "未知"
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
