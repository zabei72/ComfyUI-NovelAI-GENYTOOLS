from __future__ import annotations

import time

from . import account


TIER_LABELS = {0: "无订阅", 1: "Paper", 2: "Tablet", 3: "Scroll", 4: "Opus"}


def normalize_subscription(payload: dict) -> dict:
    steps = payload.get("trainingStepsLeft") or payload.get("training_steps_left") or {}
    subscription = int(steps.get("fixedTrainingStepsLeft", steps.get("fixed_training_steps_left", 0)) or 0)
    paid = int(steps.get("purchasedTrainingSteps", steps.get("purchased_training_steps", 0)) or 0)
    raw_tier = payload.get("tier", payload.get("subscriptionTier", "未知"))
    tier = TIER_LABELS.get(raw_tier, str(raw_tier))
    total = subscription + paid
    return {
        "configured": True, "tier": tier, "subscription_anlas": subscription,
        "paid_anlas": paid, "total_anlas": total, "updated_at": int(time.time()),
        "summary": f"订阅：{tier}｜订阅积分：{subscription}｜付费积分：{paid}｜总计：{total}",
        "opus_usage": account.normalize_opus_usage(payload),
    }


account.normalize_subscription = normalize_subscription
