from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from urllib.parse import quote

from .account import AccountCache
from .auth_config import (
    AuthConfigError,
    STORE,
    get_active_runtime_profile,
    mask_email,
    notify_auth_changed,
    official_novelai_login,
    register_cache_clearer,
    validate_account_connection,
)
from .metadata_inspector import inspect_image_bytes, inspect_image_file
from .mobile_bridge import (
    MOBILE_CONFIG,
    build_gallery_thumbnail,
    build_langbai_style_catalog,
    compile_ui_workflow_to_api,
    list_gallery_images,
    list_workflows,
    load_workflow_state,
    reset_workflow_draft,
    resolve_gallery_file,
    save_uploaded_image_or_mask,
    save_workflow_draft,
    transfer_image_to_input,
)
from .preview_ps_bridge import get_prefs, resolve_comfy_image_path, send_image_to_photoshop, update_prefs
from .recipe_bridge import (
    get_latest_recipe_meta,
    list_recipe_history,
    normalize_recipe,
    read_latest_recipe,
    read_recipe_history_item,
    save_latest_recipe,
)
from .routes import get_token
from .vibe_export import extract_vibe_previews
from .vibe_authorization import authorize_vibe_encode, revoke_vibe_encode_authorization
from .vibe_files import list_vibe_files, parse_vibe_file, safe_filename, save_uploaded_vibe, vibe_directory


ACCOUNT = AccountCache(get_token, profile_provider=get_active_runtime_profile)
register_cache_clearer(ACCOUNT.clear)


def register_routes() -> None:
    try:
        from aiohttp import web
        from server import PromptServer
    except Exception:
        return
    routes = getattr(getattr(PromptServer, "instance", None), "routes", None)
    if routes is None:
        return

    @routes.get("/novelai_v2/account")
    async def account(_request):
        try:
            return web.json_response(ACCOUNT.get(force=True))
        except Exception as exc:
            return web.json_response({"error": str(exc)}, status=400)

    @routes.get("/novelai_v2/auth/accounts")
    async def list_auth_accounts(_request):
        return web.json_response(STORE.list_public())

    @routes.post("/novelai_v2/auth/accounts/save")
    async def save_auth_account(request):
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                raise AuthConfigError("请求体必须是 JSON 对象。")
            activate = bool(payload.get("activate", True))
            saved = STORE.save_account(payload, activate=activate)
            notify_auth_changed()
            return web.json_response({"ok": True, "account": saved, "state": STORE.list_public()})
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

    @routes.post("/novelai_v2/auth/accounts/official-login")
    async def official_login_account(request):
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                raise AuthConfigError("请求体必须是 JSON 对象。")
            email = str(payload.get("email") or "").strip()
            password = str(payload.get("password") or "")
            otp = str(payload.get("otp") or "").strip()
            result = official_novelai_login(email, password, otp=otp)
            if not result.get("ok"):
                return web.json_response(
                    {"ok": False, "code": result.get("code", "auth"), "error": result.get("message", "官方登录失败。")},
                    status=400,
                )
            masked = mask_email(email)
            label = str(payload.get("label") or "").strip() or f"官方账号 ({masked})"
            saved = STORE.save_account(
                {
                    "id": str(payload.get("id") or "").strip(),
                    "label": label,
                    "method": "official-login",
                    "token": result["token"],
                    "email_hint": masked,
                },
                activate=bool(payload.get("activate", True)),
            )
            notify_auth_changed()
            return web.json_response({"ok": True, "account": saved, "state": STORE.list_public()})
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

    @routes.post("/novelai_v2/auth/accounts/activate")
    async def activate_auth_account(request):
        try:
            payload = await request.json()
            account_id = str((payload or {}).get("id") or "").strip()
            activated = STORE.activate(account_id)
            notify_auth_changed()
            return web.json_response({"ok": True, "account": activated, "state": STORE.list_public()})
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

    @routes.post("/novelai_v2/auth/accounts/delete")
    async def delete_auth_account(request):
        try:
            payload = await request.json()
            account_id = str((payload or {}).get("id") or "").strip()
            state = STORE.delete(account_id)
            notify_auth_changed()
            return web.json_response({"ok": True, "state": state})
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

    @routes.post("/novelai_v2/auth/accounts/test")
    async def test_auth_account(request):
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                raise AuthConfigError("请求体必须是 JSON 对象。")
            result = validate_account_connection(payload, store=STORE)
            return web.json_response(result, status=200 if result.get("ok") else 400)
        except Exception as exc:
            return web.json_response({"ok": False, "code": "invalid-input", "message": str(exc)}, status=400)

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

    @routes.get("/novelai_v2/prefs")
    async def get_bridge_prefs(_request):
        try:
            return web.json_response({"ok": True, **get_prefs()})
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

    @routes.post("/novelai_v2/prefs")
    async def set_bridge_prefs(request):
        try:
            payload = await request.json()
            updated = update_prefs(payload)
            return web.json_response({"ok": True, **updated})
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

    @routes.post("/novelai_v2/send_to_photoshop")
    async def route_send_to_photoshop(request):
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                raise ValueError("请求体必须是 JSON 对象。")
            result = await asyncio.to_thread(
                send_image_to_photoshop,
                filename=str(payload.get("filename") or ""),
                subfolder=str(payload.get("subfolder") or ""),
                image_type=str(payload.get("type") or "temp"),
                mode=str(payload.get("mode") or "new_document"),
                layer_name=str(payload.get("layer_name") or ""),
            )
            return web.json_response(result)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400)

    no_store_headers = {"Cache-Control": "no-store"}

    @routes.get("/novelai_v2/recipe/status")
    async def route_recipe_status(_request):
        try:
            data = await asyncio.to_thread(get_latest_recipe_meta)
            return web.json_response(data, headers=no_store_headers)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400, headers=no_store_headers)

    @routes.get("/novelai_v2/recipe/latest")
    async def route_recipe_latest(_request):
        try:
            data = await asyncio.to_thread(read_latest_recipe)
            return web.json_response(data, headers=no_store_headers)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400, headers=no_store_headers)

    @routes.get("/novelai_v2/recipe/history")
    async def route_recipe_history(_request):
        try:
            items = await asyncio.to_thread(list_recipe_history)
            return web.json_response({"ok": True, "items": items}, headers=no_store_headers)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400, headers=no_store_headers)

    @routes.get("/novelai_v2/recipe/history/{item_id}")
    async def route_recipe_history_item(request):
        try:
            item_id = request.match_info.get("item_id", "")
            data = await asyncio.to_thread(read_recipe_history_item, item_id)
            return web.json_response(data, headers=no_store_headers)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=404, headers=no_store_headers)

    @routes.post("/novelai_v2/recipe/save")
    async def route_recipe_save(request):
        try:
            payload = await request.json()
            data = await asyncio.to_thread(save_latest_recipe, payload)
            return web.json_response(data, headers=no_store_headers)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400, headers=no_store_headers)

    @routes.post("/novelai_v2/recipe/parse")
    async def route_recipe_parse(request):
        try:
            payload = await request.json()
            normalized = normalize_recipe(payload)
            return web.json_response({"ok": True, "recipe": normalized}, headers=no_store_headers)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400, headers=no_store_headers)

    mobile_root = (Path(__file__).resolve().parent / "web" / "mobile").resolve()
    mobile_mime_map = {
        ".html": "text/html; charset=utf-8",
        ".js": "application/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".json": "application/manifest+json; charset=utf-8",
        ".svg": "image/svg+xml",
        ".png": "image/png",
    }

    def _mobile_token(request) -> str:
        return (
            request.headers.get("X-NAI-Mobile-Token")
            or request.query.get("token")
            or ""
        ).strip()

    def _check_mobile_auth(request):
        if MOBILE_CONFIG.is_token_valid(_mobile_token(request)):
            return None
        return web.json_response(
            {"ok": False, "code": "pin_required", "error": "需要先输入 PIN 码解锁。"},
            status=401,
            headers=no_store_headers,
        )

    @routes.get("/novelai_mobile")
    async def route_mobile_redirect(_request):
        raise web.HTTPFound("/novelai_mobile/")

    @routes.get("/novelai_mobile/")
    async def route_mobile_index(_request):
        index_path = (mobile_root / "index.html").resolve()
        if not index_path.is_file():
            return web.Response(text="NovelAI Pro Mobile UI 尚未部署。", status=404)
        return web.Response(
            text=index_path.read_text(encoding="utf-8"),
            content_type="text/html",
            charset="utf-8",
            headers=no_store_headers,
        )

    @routes.get("/novelai_mobile/{asset:.+}")
    async def route_mobile_asset(request):
        rel = str(request.match_info.get("asset") or "").strip().lstrip("/")
        if not rel or "\x00" in rel or ".." in rel:
            return web.Response(status=404)
        target = (mobile_root / rel).resolve()
        if not target.is_relative_to(mobile_root) or not target.is_file():
            return web.Response(status=404)
        ctype = mobile_mime_map.get(target.suffix.lower(), "application/octet-stream")
        headers = {**no_store_headers, "Content-Type": ctype}
        return web.FileResponse(target, headers=headers)

    @routes.get("/novelai_v2/mobile/pin/status")
    async def route_mobile_pin_status(request):
        pub = MOBILE_CONFIG.get_public()
        return web.json_response(
            {
                "ok": True,
                **pub,
                "authenticated": MOBILE_CONFIG.is_token_valid(_mobile_token(request)),
            },
            headers=no_store_headers,
        )

    @routes.post("/novelai_v2/mobile/pin/verify")
    async def route_mobile_pin_verify(request):
        try:
            payload = await request.json()
            res = MOBILE_CONFIG.verify_pin(str((payload or {}).get("pin") or ""))
            return web.json_response(res, headers=no_store_headers)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=403, headers=no_store_headers)

    @routes.post("/novelai_v2/mobile/pin/set")
    async def route_mobile_pin_set(request):
        denied = _check_mobile_auth(request)
        if denied:
            return denied
        try:
            payload = await request.json()
            res = MOBILE_CONFIG.set_pin(str((payload or {}).get("pin") or ""))
            return web.json_response(res, headers=no_store_headers)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400, headers=no_store_headers)

    @routes.post("/novelai_v2/mobile/prefs")
    async def route_mobile_prefs(request):
        denied = _check_mobile_auth(request)
        if denied:
            return denied
        try:
            payload = await request.json()
            res = MOBILE_CONFIG.update_prefs(payload or {})
            return web.json_response({"ok": True, **res}, headers=no_store_headers)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400, headers=no_store_headers)

    @routes.get("/novelai_v2/mobile/workflows")
    async def route_mobile_workflows(request):
        denied = _check_mobile_auth(request)
        if denied:
            return denied
        try:
            items = await asyncio.to_thread(list_workflows)
            return web.json_response(
                {"ok": True, "active": MOBILE_CONFIG.get_public()["active_workflow"], "items": items},
                headers=no_store_headers,
            )
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400, headers=no_store_headers)

    @routes.get("/novelai_v2/mobile/workflow")
    async def route_mobile_workflow_get(request):
        denied = _check_mobile_auth(request)
        if denied:
            return denied
        try:
            name = request.query.get("name") or MOBILE_CONFIG.get_public()["active_workflow"]
            data = await asyncio.to_thread(load_workflow_state, name)
            return web.json_response(data, headers=no_store_headers)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400, headers=no_store_headers)

    @routes.post("/novelai_v2/mobile/workflow/draft")
    async def route_mobile_workflow_draft(request):
        denied = _check_mobile_auth(request)
        if denied:
            return denied
        try:
            payload = await request.json()
            name = str((payload or {}).get("name") or MOBILE_CONFIG.get_public()["active_workflow"])
            wf = (payload or {}).get("workflow")
            res = await asyncio.to_thread(save_workflow_draft, name, wf)
            return web.json_response(res, headers=no_store_headers)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400, headers=no_store_headers)

    @routes.post("/novelai_v2/mobile/workflow/reset")
    async def route_mobile_workflow_reset(request):
        denied = _check_mobile_auth(request)
        if denied:
            return denied
        try:
            payload = await request.json()
            name = str((payload or {}).get("name") or MOBILE_CONFIG.get_public()["active_workflow"])
            res = await asyncio.to_thread(reset_workflow_draft, name)
            return web.json_response(res, headers=no_store_headers)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400, headers=no_store_headers)

    @routes.post("/novelai_v2/mobile/workflow/compile")
    async def route_mobile_workflow_compile(request):
        denied = _check_mobile_auth(request)
        if denied:
            return denied
        try:
            payload = await request.json()
            wf = (payload or {}).get("workflow")
            res = await asyncio.to_thread(compile_ui_workflow_to_api, wf)
            return web.json_response(res, headers=no_store_headers)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400, headers=no_store_headers)

    @routes.get("/novelai_v2/mobile/styles")
    async def route_mobile_styles(request):
        denied = _check_mobile_auth(request)
        if denied:
            return denied
        try:
            res = await asyncio.to_thread(build_langbai_style_catalog)
            return web.json_response(res, headers=no_store_headers)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400, headers=no_store_headers)

    @routes.post("/novelai_v2/mobile/upload")
    async def route_mobile_upload(request):
        denied = _check_mobile_auth(request)
        if denied:
            return denied
        try:
            ctype = (request.content_type or "").lower()
            filename = "upload.png"
            image_bytes = b""
            mask_bytes = None
            if "multipart/form-data" in ctype:
                reader = await request.multipart()
                while True:
                    field = await reader.next()
                    if field is None:
                        break
                    if field.name == "file":
                        filename = field.filename or filename
                        buf = bytearray()
                        while True:
                            chunk = await field.read_chunk(1024 * 1024)
                            if not chunk:
                                break
                            buf.extend(chunk)
                            if len(buf) > 48 * 1024 * 1024:
                                raise ValueError("上传图片超过 48MB 限制。")
                        image_bytes = bytes(buf)
                    elif field.name == "mask":
                        buf = bytearray()
                        while True:
                            chunk = await field.read_chunk(1024 * 1024)
                            if not chunk:
                                break
                            buf.extend(chunk)
                            if len(buf) > 48 * 1024 * 1024:
                                raise ValueError("蒙版图片超过 48MB 限制。")
                        mask_bytes = bytes(buf)
            else:
                payload = await request.json()
                filename = str((payload or {}).get("filename") or filename)
                raw_img = str((payload or {}).get("image_base64") or "")
                if "," in raw_img:
                    raw_img = raw_img.split(",", 1)[1]
                image_bytes = base64.b64decode(raw_img)
                raw_mask = str((payload or {}).get("mask_base64") or "")
                if raw_mask:
                    if "," in raw_mask:
                        raw_mask = raw_mask.split(",", 1)[1]
                    mask_bytes = base64.b64decode(raw_mask)

            res = await asyncio.to_thread(save_uploaded_image_or_mask, filename, image_bytes, mask_bytes)
            return web.json_response(res, headers=no_store_headers)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400, headers=no_store_headers)

    @routes.post("/novelai_v2/mobile/transfer")
    async def route_mobile_transfer(request):
        denied = _check_mobile_auth(request)
        if denied:
            return denied
        try:
            payload = await request.json()
            res = await asyncio.to_thread(
                transfer_image_to_input,
                source_kind=str((payload or {}).get("source_kind") or "comfy"),
                filename=str((payload or {}).get("filename") or ""),
                subfolder=str((payload or {}).get("subfolder") or ""),
                image_type=str((payload or {}).get("type") or "temp"),
            )
            return web.json_response(res, headers=no_store_headers)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400, headers=no_store_headers)

    @routes.get("/novelai_v2/mobile/gallery")
    async def route_mobile_gallery(request):
        denied = _check_mobile_auth(request)
        if denied:
            return denied
        try:
            page = int(request.query.get("page", "1"))
            page_size = int(request.query.get("page_size", "24"))
            res = await asyncio.to_thread(list_gallery_images, page, page_size)
            return web.json_response(res, headers=no_store_headers)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400, headers=no_store_headers)

    @routes.get("/novelai_v2/mobile/gallery/thumb")
    async def route_mobile_gallery_thumb(request):
        denied = _check_mobile_auth(request)
        if denied:
            return denied
        try:
            name = request.query.get("name", "")
            path = await asyncio.to_thread(build_gallery_thumbnail, name)
            return web.FileResponse(path, headers={"Cache-Control": "private, max-age=3600"})
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=404, headers=no_store_headers)

    @routes.get("/novelai_v2/mobile/gallery/file")
    async def route_mobile_gallery_file(request):
        denied = _check_mobile_auth(request)
        if denied:
            return denied
        try:
            name = request.query.get("name", "")
            path = await asyncio.to_thread(resolve_gallery_file, name)
            headers = {"Cache-Control": "no-store"}
            if request.query.get("download") == "1":
                ascii_name = "image" + path.suffix.lower()
                headers["Content-Disposition"] = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(path.name)}"
            return web.FileResponse(path, headers=headers)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=404, headers=no_store_headers)

    @routes.post("/novelai_v2/mobile/inspect_meta")
    async def route_mobile_inspect_meta(request):
        denied = _check_mobile_auth(request)
        if denied:
            return denied
        try:
            ctype = (request.content_type or "").lower()
            if "multipart/form-data" in ctype:
                reader = await request.multipart()
                field = await reader.next()
                if field is None or field.name != "file":
                    raise ValueError("缺少要检测的图片文件。")
                buf = bytearray()
                while True:
                    chunk = await field.read_chunk(1024 * 1024)
                    if not chunk:
                        break
                    buf.extend(chunk)
                    if len(buf) > 48 * 1024 * 1024:
                        raise ValueError("图片超过 48MB 检测上限。")
                res = await asyncio.to_thread(inspect_image_bytes, bytes(buf), field.filename or "image")
                return web.json_response(res, headers=no_store_headers)

            payload = await request.json()
            kind = str((payload or {}).get("source_kind") or "comfy").strip().lower()
            fname = str((payload or {}).get("filename") or "")
            if kind == "gallery":
                target = await asyncio.to_thread(resolve_gallery_file, fname)
            elif kind == "comfy":
                target = await asyncio.to_thread(
                    resolve_comfy_image_path,
                    filename=fname,
                    subfolder=str((payload or {}).get("subfolder") or ""),
                    image_type=str((payload or {}).get("type") or "temp"),
                )
            else:
                raise ValueError(f"不支持的检测来源：{kind}")
            res = await asyncio.to_thread(inspect_image_file, target)
            return web.json_response(res, headers=no_store_headers)
        except Exception as exc:
            return web.json_response({"ok": False, "error": str(exc)}, status=400, headers=no_store_headers)


register_routes()
