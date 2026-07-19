from __future__ import annotations

from urllib.parse import quote

from .account import AccountCache
from .routes import get_token
from .vibe_export import extract_vibe_previews
from .vibe_authorization import authorize_vibe_encode, revoke_vibe_encode_authorization
from .vibe_files import list_vibe_files, parse_vibe_file, safe_filename, save_uploaded_vibe, vibe_directory


ACCOUNT = AccountCache(get_token)


def register_routes() -> None:
    try:
        from aiohttp import web
        from server import PromptServer
    except Exception:
        return
    routes = PromptServer.instance.routes

    @routes.get("/novelai_v2/account")
    async def account(_request):
        try:
            return web.json_response(ACCOUNT.get(force=True))
        except Exception as exc:
            return web.json_response({"error": str(exc)}, status=400)

    @routes.get("/novelai_v2/vibes")
    async def vibes(_request):
        result = []
        for name in list_vibe_files():
            if name.startswith("（"):
                continue
            try:
                items = parse_vibe_file(vibe_directory() / name)
                result.append({
                    "name": name,
                    "items": [{"name": item["name"], "information_extracted": item["information_extracted"]} for item in items],
                })
            except Exception as exc:
                result.append({"name": name, "error": str(exc), "items": []})
        return web.json_response({"files": result})

    @routes.post("/novelai_v2/vibes/upload")
    async def upload_vibe(request):
        try:
            reader = await request.multipart()
            field = await reader.next()
            if field is None or field.name != "file":
                raise ValueError("缺少 Vibe 文件。")
            data = bytearray()
            while True:
                chunk = await field.read_chunk(size=1024 * 1024)
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > 128 * 1024 * 1024:
                    raise ValueError("Vibe 文件超过 128 MB。")
            name, size = save_uploaded_vibe(field.filename or "vibe.naiv4vibe", bytes(data))
            items = parse_vibe_file(vibe_directory() / name)
            return web.json_response({"name": name, "size": size, "items": len(items)})
        except Exception as exc:
            return web.json_response({"error": str(exc)}, status=400)

    def _safe_vibe_path(raw_name: str):
        name = safe_filename(raw_name)
        root = vibe_directory().resolve()
        path = (root / name).resolve()
        if path.parent != root or not path.is_file():
            raise ValueError("找不到要读取的 Vibe 文件。")
        return path

    @routes.post("/novelai_v2/vibes/authorize")
    async def authorize_vibe(request):
        try:
            payload = await request.json()
            node_id = str(payload.get("node_id") or "").strip()
            if payload.get("action") == "revoke":
                revoke_vibe_encode_authorization(node_id)
                return web.json_response({"ok": True})
            authorize_vibe_encode(node_id, bool(payload.get("force", False)))
            return web.json_response({
                "ok": True,
                "expires_in": 120,
                "message": "已授权一次 Vibe 编码；授权在使用后立即失效。",
            })
        except Exception as exc:
            return web.json_response({"error": str(exc)}, status=400)


    @routes.get("/novelai_v2/vibes/download")
    async def download_vibe(request):
        try:
            path = _safe_vibe_path(request.query.get("name", ""))
            parse_vibe_file(path)
            ascii_name = "vibe" + path.suffix.lower()
            headers = {
                "Content-Type": "application/octet-stream",
                "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(path.name)}",
                "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
            }
            return web.FileResponse(path, headers=headers)
        except Exception as exc:
            return web.json_response({"error": str(exc)}, status=404)

    @routes.get("/novelai_v2/vibes/preview")
    async def preview_vibe(request):
        try:
            path = _safe_vibe_path(request.query.get("name", ""))
            previews = extract_vibe_previews(path)
            if not previews:
                raise ValueError("该 Vibe 文件没有内嵌预览图。")
            index = max(0, min(len(previews) - 1, int(request.query.get("index", "0"))))
            return web.Response(body=previews[index], content_type="image/png",
                                headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
        except Exception as exc:
            return web.json_response({"error": str(exc)}, status=404)


register_routes()
