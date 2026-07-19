from __future__ import annotations

import threading
import time


_LOCK = threading.Lock()
_TICKETS: dict[str, tuple[float, bool]] = {}
_TTL_SECONDS = 120.0


def authorize_vibe_encode(node_id: str, force: bool = False) -> None:
    """Grant one short-lived, one-use paid Vibe encoding authorization."""
    key = str(node_id or "").strip()
    if not key or len(key) > 128:
        raise ValueError("Vibe 节点标识无效。")
    now = time.monotonic()
    with _LOCK:
        _TICKETS[key] = (now + _TTL_SECONDS, bool(force))
        _purge_expired(now)


def consume_vibe_encode_authorization(node_id: str, force: bool = False) -> bool:
    """Consume an authorization; prompt-history replay cannot reuse it."""
    key = str(node_id or "").strip()
    if not key:
        return False
    now = time.monotonic()
    with _LOCK:
        ticket = _TICKETS.pop(key, None)
        _purge_expired(now)
    if ticket is None:
        return False
    expires_at, allows_force = ticket
    return expires_at >= now and (not force or allows_force)


def revoke_vibe_encode_authorization(node_id: str) -> None:
    key = str(node_id or "").strip()
    if not key:
        return
    with _LOCK:
        _TICKETS.pop(key, None)


def _purge_expired(now: float) -> None:
    expired = [key for key, (expires_at, _force) in _TICKETS.items() if expires_at < now]
    for key in expired:
        _TICKETS.pop(key, None)
