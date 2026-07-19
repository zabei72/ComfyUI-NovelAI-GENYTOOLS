from __future__ import annotations

import threading

from .cache import TileCache


_TOKEN = ""
_TOKEN_LOCK = threading.Lock()


def set_token(token: str) -> None:
    global _TOKEN
    with _TOKEN_LOCK:
        _TOKEN = (token or "").strip()


def get_token() -> str:
    with _TOKEN_LOCK:
        return _TOKEN


def token_configured() -> bool:
    return bool(get_token())


def register_routes() -> None:
    try:
        from aiohttp import web
        from server import PromptServer
    except Exception:
        return

    routes = PromptServer.instance.routes

    @routes.post("/novelai_tiled_upscale/token")
    async def novelai_tiled_token(request):
        try:
            data = await request.json()
        except Exception:
            return web.json_response({"error": "invalid_json"}, status=400)
        token = data.get("token", "") if isinstance(data, dict) else ""
        if not isinstance(token, str):
            return web.json_response({"error": "token_must_be_string"}, status=400)
        set_token(token)
        return web.json_response({"configured": token_configured()})

    @routes.get("/novelai_tiled_upscale/token/status")
    async def novelai_tiled_token_status(_request):
        return web.json_response({"configured": token_configured()})

    @routes.post("/novelai_tiled_upscale/cache/clear")
    async def novelai_tiled_cache_clear(_request):
        removed = TileCache().clear()
        return web.json_response({"removed": removed})


register_routes()

