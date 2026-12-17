from __future__ import annotations

import gzip
import io
import json
import re
import struct
import zlib
from pathlib import Path
from typing import Any, Optional

import numpy as np
from PIL import Image

GENERATION_KEYS = {
    "prompt", "prompts", "negative_prompt", "v4_prompt", "v4_negative_prompt",
    "steps", "seed", "sampler", "scale", "cfg_scale", "width", "height",
    "n_samples", "noise_schedule", "workflow", "nodes", "class_type",
}
GEN_KEYS_STRICT = GENERATION_KEYS - {"prompt", "prompts", "workflow"}
NAI_MARKER_KEYS = {"signed_hash", "v4_prompt", "request_type"}
A1111_TEXT_MARKERS = (
    "negative prompt:", "steps:", "sampler:", "seed:", "size:", "cfg scale:", "model hash:"
)

TIFF_TAGS = {
    0x010E: "ImageDescription",
    0x010F: "Make",
    0x0110: "Model",
    0x0131: "Software",
    0x0132: "DateTime",
    0x013B: "Artist",
    0x8298: "Copyright",
    0x9286: "UserComment",
    0x9003: "DateTimeOriginal",
    0x9C9B: "XPTitle",
    0x9C9C: "XPComment",
    0x9C9D: "XPAuthor",
    0x9C9E: "XPKeywords",
    0x9C9F: "XPSubject",
    0xA420: "ImageUniqueID",
}
TIFF_TYPE_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4}


def _norm_key(k: Any) -> str:
    return str(k).lower().replace(" ", "_").replace("-", "_")


def _py_str(v: Any) -> str:
    if v is None:
        return "None"
    if isinstance(v, bool):
        return "True" if v else "False"
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def _try_json(text: Any) -> Any:
    if not isinstance(text, str):
        return None
    t = text.strip()
    if not t or t[0] not in "{[":
        return None
    try:
        return json.loads(t)
    except Exception:
        return None


def _get_ci(obj: Any, key: str) -> Any:
    if not isinstance(obj, dict):
        return None
    kl = key.lower()
    for k, v in obj.items():
        if str(k).lower() == kl:
            return v
    return None


def _iter_items(v: Any, depth: int = 0):
    if depth > 12:
        return
    if isinstance(v, dict):
        for k, item in v.items():
            yield str(k), item
            yield from _iter_items(item, depth + 1)
    elif isinstance(v, list):
        for item in v:
            yield from _iter_items(item, depth + 1)
    elif isinstance(v, str):
        parsed = _try_json(v)
        if parsed is not None:
            yield from _iter_items(parsed, depth + 1)


def _contains_gen(v: Any, depth: int = 0) -> bool:
    if depth > 8:
        return False
    if isinstance(v, str):
        parsed = _try_json(v)
        if parsed is not None:
            return _contains_gen(parsed, depth + 1)
        f = v.strip().lower()
        hits = sum(1 for m in A1111_TEXT_MARKERS if m in f)
        return hits >= 2 or ("negative prompt:" in f and "steps:" in f)

    keys = {_norm_key(k) for k, _ in _iter_items(v)}
    if "nodes" in keys and "class_type" in keys:
        return True
    if {"prompts", "schema_version", "mode"}.issubset(keys):
        return True
    if any(k in keys for k in NAI_MARKER_KEYS) and ("prompt" in keys or "v4_prompt" in keys):
        return True
    if "prompt" in keys or "prompts" in keys:
        return any(k in keys for k in ("steps", "seed", "sampler", "width", "height", "scale"))
    return any(k in keys for k in GEN_KEYS_STRICT)


def _field_text(fields: dict[str, Any], key: str) -> str:
    kl = key.lower()
    for k, v in fields.items():
        if str(k).lower() == kl:
            return _py_str(v).strip().lower()
    return ""


def _has_nai_marker(fields: dict[str, Any]) -> bool:
    for k, v in _iter_items(fields):
        nk = _norm_key(k)
        txt = _py_str(v).strip().lower()
        if nk in NAI_MARKER_KEYS:
            return True
        if nk == "software" and txt == "novelai":
            return True
        if nk == "source" and txt.startswith("novelai"):
            return True
    return False


def _has_comfy_marker(fields: dict[str, Any]) -> bool:
    keys = {_norm_key(k) for k, _ in _iter_items(fields)}
    if "workflow" in keys:
        return True
    if "class_type" in keys and "nodes" in keys:
        return True
    if _field_text(fields, "Version") == "comfyui":
        return True
    return "version: comfyui" in _field_text(fields, "parameters")


def _has_native_nai(fields: dict[str, Any]) -> bool:
    if not _has_nai_marker(fields):
        return False
    for k, v in fields.items():
        if _norm_key(k) in ("comment", "usercomment") and _contains_gen(v):
            return True
    return False


def _classify_fields(fields: dict[str, Any]) -> tuple[dict[str, Any], Optional[str]]:
    if not fields:
        return {}, None
    ex_nai = _has_nai_marker(fields)
    ex_comfy = _has_comfy_marker(fields)
    accepted = {k: v for k, v in fields.items() if _contains_gen(v)}
    folded = {k.lower() for k in accepted}
    if ex_comfy:
        return dict(fields), "comfyui"
    if ex_nai:
        return dict(fields), "novelai"
    if "parameters" in folded or "usercomment" in folded:
        return accepted, "a1111-compatible"
    if accepted:
        return accepted, "unknown-generator"
    return {}, None


def _decode_user_comment(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    if isinstance(raw, str):
        s = raw.replace("\x00", "").strip()
        return s or None
    if not isinstance(raw, (bytes, bytearray)):
        s = _py_str(raw).replace("\x00", "").strip()
        return s or None

    data = bytes(raw)
    if data.startswith(b"ASCII\x00\x00\x00"):
        payload = data[8:]
        encs = ("utf-8", "latin-1")
    elif data.startswith(b"UNICODE\x00"):
        payload = data[8:]
        # 检测 0 字节分布智能判断大小端
        sample = payload[:4000]
        even_zero = sum(1 for idx in range(0, len(sample), 2) if sample[idx] == 0)
        odd_zero = sum(1 for idx in range(1, len(sample), 2) if sample[idx] == 0)
        if payload.startswith(b"\xff\xfe"):
            encs = ("utf-16-le", "utf-8")
            payload = payload[2:]
        elif payload.startswith(b"\xfe\xff"):
            encs = ("utf-16-be", "utf-8")
            payload = payload[2:]
        elif even_zero > odd_zero:
            encs = ("utf-16-be", "utf-16-le", "utf-8")
        else:
            encs = ("utf-16-le", "utf-16-be", "utf-8")
    elif data.startswith(b"JIS\x00\x00\x00\x00\x00"):
        payload = data[8:]
        encs = ("shift_jis", "utf-8", "latin-1")
    else:
        payload = data
        encs = ("utf-8", "utf-16-le", "latin-1")

    for enc in encs:
        try:
            decoded = payload.decode(enc).replace("\x00", "").strip()
            if decoded:
                return decoded
        except Exception:
            continue
    return None


def _decode_png_text(raw: bytes) -> Optional[str]:
    for enc in ("utf-8", "latin-1"):
        try:
            s = raw.decode(enc).replace("\x00", "").strip()
            if s:
                return s
        except Exception:
            continue
    return None


def _parse_tiff_blob(blob: bytes) -> dict[str, Any]:
    data = blob[6:] if blob.startswith(b"Exif\x00\x00") else blob
    if len(data) < 8:
        return {}
    if data[:2] == b"II":
        endian = "<"
    elif data[:2] == b"MM":
        endian = ">"
    else:
        return {}

    magic = struct.unpack_from(f"{endian}H", data, 2)[0]
    if magic != 42:
        return {}

    seen_offsets: set[int] = set()

    def _read_ifd(offset: int) -> dict[int, tuple[int, bytes, Optional[int]]]:
        if not offset or offset + 2 > len(data) or offset in seen_offsets:
            return {}
        seen_offsets.add(offset)
        count = struct.unpack_from(f"{endian}H", data, offset)[0]
        if count > 1000:
            return {}
        entries: dict[int, tuple[int, bytes, Optional[int]]] = {}
        for i in range(count):
            pos = offset + 2 + i * 12
            if pos + 12 > len(data):
                break
            tag, ftype, fcount = struct.unpack_from(f"{endian}HHI", data, pos)
            val_size = TIFF_TYPE_SIZE.get(ftype, 1) * fcount
            if val_size > 16 * 1024 * 1024:
                continue
            val_at = pos + 8 if val_size <= 4 else struct.unpack_from(f"{endian}I", data, pos + 8)[0]
            if val_at + val_size > len(data):
                continue
            raw_val = data[val_at : val_at + val_size]
            int_val = struct.unpack_from(f"{endian}I", data, pos + 8)[0] if ftype in (4, 13) else None
            entries[tag] = (ftype, raw_val, int_val)
        return entries

    ifd0_off = struct.unpack_from(f"{endian}I", data, 4)[0]
    ifd0 = _read_ifd(ifd0_off)
    exif_ptr = ifd0.get(0x8769, (0, b"", None))[2]
    exif_ifd = _read_ifd(exif_ptr) if exif_ptr else {}

    out: dict[str, Any] = {}
    for merged in (ifd0, exif_ifd):
        for tag, (ftype, raw_val, _) in merged.items():
            name = TIFF_TAGS.get(tag)
            if not name:
                continue
            if 0x9C9B <= tag <= 0x9C9F:
                text = raw_val.decode("utf-16-le", errors="ignore").replace("\x00", "").strip()
            elif tag == 0x9286:
                text = _decode_user_comment(raw_val)
            elif ftype == 2:
                before_nul = raw_val.split(b"\x00", 1)[0]
                text = _decode_png_text(before_nul)
            elif ftype in (1, 7):
                text = _decode_user_comment(raw_val)
            else:
                text = None
            if text:
                out[name] = text
    return out


def _sniff_format(b: bytes) -> str:
    if b.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if b.startswith(b"\xff\xd8"):
        return "JPEG"
    if b.startswith(b"GIF8"):
        return "GIF"
    if len(b) >= 12 and b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "WEBP"
    if len(b) >= 12 and b[4:8] == b"ftyp":
        head = b[:64].lower()
        if b"avif" in head or b"avis" in head:
            return "AVIF"
        return "HEIF"
    return "UNKNOWN"


def _parse_png(b: bytes, state: dict[str, Any]) -> None:
    off = 8
    while off + 12 <= len(b):
        length = struct.unpack_from(">I", b, off)[0]
        ctype = b[off + 4 : off + 8].decode("latin-1", errors="replace")
        end = off + 12 + length
        if end > len(b):
            break
        data = b[off + 8 : off + 8 + length]

        if ctype == "IHDR" and len(data) >= 10:
            state["width"], state["height"] = struct.unpack_from(">II", data, 0)
            state["has_alpha_band"] = data[9] in (4, 6)
        elif ctype in ("tEXt", "zTXt", "iTXt"):
            sep = data.find(b"\x00")
            if sep > 0:
                kw = _decode_png_text(data[:sep]) or ""
                text: Optional[str] = None
                if ctype == "tEXt":
                    text = _decode_png_text(data[sep + 1 :])
                elif ctype == "zTXt":
                    if len(data) > sep + 2 and data[sep + 1] == 0:
                        try:
                            text = _decode_png_text(zlib.decompress(data[sep + 2 :], 15, 16 * 1024 * 1024))
                        except Exception:
                            text = None
                else:
                    rem = data[sep + 1 :]
                    if len(rem) >= 2:
                        compressed = rem[0] == 1
                        method = rem[1]
                        rest = rem[2:]
                        le = rest.find(b"\x00")
                        if le >= 0:
                            rest = rest[le + 1 :]
                            te = rest.find(b"\x00")
                            if te >= 0:
                                tb = rest[te + 1 :]
                                if compressed and method == 0:
                                    try:
                                        tb = zlib.decompress(tb, 15, 16 * 1024 * 1024)
                                    except Exception:
                                        tb = b""
                                text = _decode_png_text(tb)
                if kw:
                    if ctype == "zTXt":
                        if text:
                            state["ztxt"][kw] = text
                    else:
                        if text is not None:
                            state["regular"][kw] = text
                    if text is not None:
                        state["info"][kw] = text
        elif ctype == "eXIf":
            parsed = _parse_tiff_blob(data)
            if parsed:
                state["exif"].update(parsed)

        off = end
        if ctype == "IEND":
            break

    raw_profile = state["info"].get("Raw profile type exif")
    if isinstance(raw_profile, str) and not state["exif"]:
        lines = raw_profile.splitlines()[3:]
        hex_str = re.sub(r"\s+", "", "".join(lines))
        if hex_str and len(hex_str) % 2 == 0 and re.fullmatch(r"[0-9a-fA-F]+", hex_str):
            parsed = _parse_tiff_blob(bytes.fromhex(hex_str))
            if parsed:
                state["exif"].update(parsed)


def _parse_jpeg(b: bytes, state: dict[str, Any]) -> None:
    i = 2
    state["has_alpha_band"] = False
    while i + 1 < len(b):
        if b[i] != 0xFF:
            i += 1
            continue
        m = b[i + 1]
        if m == 0xFF:
            i += 1
            continue
        if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
            i += 2
            continue
        if m == 0xD9 or i + 4 > len(b):
            break
        seg_len = struct.unpack_from(">H", b, i + 2)[0]
        data = b[i + 4 : i + 2 + seg_len]
        if m == 0xE1:
            if data.startswith(b"Exif\x00\x00"):
                parsed = _parse_tiff_blob(data)
                if parsed:
                    state["exif"].update(parsed)
            elif data.startswith(b"http://ns.adobe.com/xap/1.0/\x00"):
                xmp = _decode_user_comment(data[29:])
                if xmp:
                    state["info"]["xmp"] = xmp
                    state["xmp_comments"].append(("JPEG APP1 XMP", xmp))
        elif m == 0xFE:
            com = _decode_user_comment(data)
            if com:
                state["info"]["comment"] = com
                state["xmp_comments"].append(("JPEG COM 注释", com))
        elif 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC) and len(data) >= 5:
            state["height"], state["width"] = struct.unpack_from(">HH", data, 1)

        i += 2 + seg_len
        if m == 0xDA:
            while i + 1 < len(b):
                if b[i] == 0xFF:
                    nxt = b[i + 1]
                    if nxt == 0x00 or (0xD0 <= nxt <= 0xD7):
                        i += 2
                        continue
                    if nxt == 0xFF:
                        i += 1
                        continue
                    break
                i += 1


def _parse_webp(b: bytes, state: dict[str, Any]) -> None:
    if len(b) < 12:
        return
    riff_end = min(len(b), 8 + struct.unpack_from("<I", b, 4)[0])
    off = 12
    while off + 8 <= riff_end:
        cid = b[off : off + 4].decode("latin-1", errors="replace")
        size = struct.unpack_from("<I", b, off + 4)[0]
        data = b[off + 8 : off + 8 + size]
        if cid == "VP8X" and len(data) >= 10:
            state["has_alpha_band"] = bool(data[0] & 0x10)
            state["width"] = int.from_bytes(data[4:7], "little") + 1
            state["height"] = int.from_bytes(data[7:10], "little") + 1
        elif cid == "EXIF":
            parsed = _parse_tiff_blob(data)
            if parsed:
                state["exif"].update(parsed)
        elif cid == "XMP ":
            xmp = _decode_user_comment(data)
            if xmp:
                state["info"]["xmp"] = xmp
                state["xmp_comments"].append(("WebP XMP", xmp))
        off += 8 + size + (size & 1)


def _parse_isobmff(b: bytes, state: dict[str, Any]) -> None:
    for sig in (b"II*\x00", b"MM\x00*"):
        idx = b.find(sig)
        while idx >= 0:
            parsed = _parse_tiff_blob(b[idx:])
            if parsed:
                state["exif"].update(parsed)
                break
            idx = b.find(sig, idx + 1)
    xs = b.find(b"<x:xmpmeta")
    if xs >= 0:
        xe = b.find(b"</x:xmpmeta>", xs)
        chunk = b[xs : xe + 12 if xe > 0 else min(len(b), xs + 65536)]
        xmp = _decode_user_comment(chunk)
        if xmp:
            state["info"]["xmp"] = xmp
            state["xmp_comments"].append(("AVIF/HEIF XMP", xmp))


def _parse_gif(b: bytes, state: dict[str, Any]) -> None:
    if len(b) >= 10:
        state["width"], state["height"] = struct.unpack_from("<HH", b, 6)
    i = 13
    if len(b) > 10 and (b[10] & 0x80):
        i += 3 * (1 << ((b[10] & 7) + 1))
    while i + 2 < len(b):
        t = b[i]
        i += 1
        if t == 0x21:
            label = b[i]
            i += 1
            parts = []
            while i < len(b):
                n = b[i]
                i += 1
                if n == 0:
                    break
                parts.append(b[i : i + n])
                i += n
            if label == 0xFE and parts:
                com = _decode_user_comment(b"".join(parts))
                if com:
                    state["info"]["comment"] = com
                    state["xmp_comments"].append(("GIF 注释", com))
        else:
            break


def _extract_stealth_from_array(arr: np.ndarray, mode: str) -> Optional[dict[str, Any]]:
    """向量化按列优先（x 优先、y 次之）读取 stealth_png* / stealth_rgb* 隐写信息。"""
    if arr.ndim != 3:
        return None
    h, w, ch = arr.shape
    if mode == "alpha":
        if ch < 4:
            return None
        # shape (w, h) -> 列优先展平
        bits = (arr[:, :, 3].T.reshape(-1) & 1).astype(np.uint8)
        valid_magics = ("stealth_pnginfo", "stealth_pngcomp")
    else:
        if ch < 3:
            return None
        # 每个像素 R, G, B 顺序取 bit，整体列优先 (w, h, 3) -> reshape(-1)
        bits = (arr[:, :, :3].transpose(1, 0, 2).reshape(-1) & 1).astype(np.uint8)
        valid_magics = ("stealth_rgbinfo", "stealth_rgbcomp")

    if bits.size < 152:
        return None

    magic_bytes = np.packbits(bits[:120]).tobytes()
    magic = magic_bytes.decode("latin-1", errors="ignore")
    if magic not in valid_magics:
        return None

    bit_len = int(struct.unpack(">I", np.packbits(bits[120:152]).tobytes())[0])
    if bit_len <= 0 or bit_len % 8 != 0 or bit_len > bits.size - 152:
        return {"magic": magic, "error": f"隐写长度字段无效（{bit_len} bit）"}

    payload_bytes = np.packbits(bits[152 : 152 + bit_len]).tobytes()
    compressed = magic.endswith("comp")
    try:
        raw_bytes = gzip.decompress(payload_bytes) if compressed else payload_bytes
        text = raw_bytes.decode("utf-8")
    except Exception as exc:
        return {"magic": magic, "error": f"隐写解码失败：{exc}"}

    parsed = _try_json(text)
    if isinstance(parsed, dict):
        return {"magic": magic, "compressed": compressed, "data": parsed, "text": text}
    return {"magic": magic, "compressed": compressed, "data": {"stealth": parsed or text}, "text": text}


def _looks_a1111(text: str) -> bool:
    f = text.lower()
    return sum(1 for m in A1111_TEXT_MARKERS if m in f) >= 2


def _parse_a1111(text: str) -> dict[str, Any]:
    lines = text.replace("\r", "").strip().splitlines()
    last = lines[-1] if lines else ""
    kv: dict[str, str] = {}
    matches = list(re.finditer(r'\s*([\w ./()-]+?):\s*("(?:\\.|[^\\"])*"|[^,]*)(?:,|$)', last))
    matches = [m for m in matches if m.group(0).strip()]
    if len(matches) >= 3 and re.search(r"steps:", last, re.I):
        lines.pop()
        for m in matches:
            val = m.group(2).strip()
            if val.startswith('"') and val.endswith('"'):
                try:
                    val = json.loads(val)
                except Exception:
                    pass
            kv[m.group(1).strip()] = val

    pos_lines, neg_lines = [], []
    in_neg = False
    for line in lines:
        if not in_neg and re.match(r"^\s*negative prompt:", line, re.I):
            in_neg = True
            neg_lines.append(re.sub(r"^\s*negative prompt:\s*", "", line, flags=re.I))
            continue
        (neg_lines if in_neg else pos_lines).append(line)

    sampler = kv.pop("Sampler", None)
    sched = kv.pop("Schedule type", None)
    size_str = kv.pop("Size", None)
    w, h = None, None
    if size_str and "x" in size_str.lower():
        parts = size_str.lower().split("x", 1)
        try:
            w, h = int(parts[0].strip()), int(parts[1].strip())
        except Exception:
            pass

    is_comfy = bool(re.search(r"comfy", kv.get("Version", ""), re.I))
    return {
        "kind": "ComfyUI（A1111 文本）" if is_comfy else "A1111 / Forge 参数",
        "prompt": "\n".join(pos_lines).strip(),
        "negative": "\n".join(neg_lines).strip(),
        "seed": kv.pop("Seed", None),
        "steps": kv.pop("Steps", None),
        "sampler": sampler or "",
        "noise_schedule": sched or "",
        "scale": kv.pop("CFG scale", None),
        "width": w,
        "height": h,
        "model": kv.pop("Model", None) or kv.pop("Model hash", None) or "",
        "characters": [],
        "extra": kv,
    }


def _extract_nai_params(c: dict[str, Any], outer: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    v4p = c.get("v4_prompt", {}).get("caption") if isinstance(c.get("v4_prompt"), dict) else None
    v4n = c.get("v4_negative_prompt", {}).get("caption") if isinstance(c.get("v4_negative_prompt"), dict) else None
    char_pos_list = v4p.get("char_captions", []) if isinstance(v4p, dict) else []
    char_neg_list = v4n.get("char_captions", []) if isinstance(v4n, dict) else []

    characters: list[dict[str, Any]] = []
    for idx, ch in enumerate(char_pos_list):
        if not isinstance(ch, dict):
            continue
        centers = ch.get("centers") or []
        c0 = centers[0] if centers and isinstance(centers[0], dict) else {}
        neg_ch = char_neg_list[idx] if idx < len(char_neg_list) and isinstance(char_neg_list[idx], dict) else {}
        item: dict[str, Any] = {
            "positive": str(ch.get("char_caption") or ""),
            "negative": str(neg_ch.get("char_caption") or ""),
        }
        if "x" in c0 and "y" in c0:
            item["x"] = round(float(c0["x"]), 3)
            item["y"] = round(float(c0["y"]), 3)
        characters.append(item)

    extra: dict[str, Any] = {}
    for k in ("cfg_rescale", "request_type", "uncond_scale", "strength", "noise", "skip_cfg_above_sigma"):
        if c.get(k) is not None and c.get(k) != "":
            extra[k] = c[k]
    if "sm" in c or "sm_dyn" in c:
        extra["SMEA / DYN"] = f"{c.get('sm', '-')} / {c.get('sm_dyn', '-')}"
    if outer:
        for ok in ("Software", "Generation time", "Title"):
            ov = _get_ci(outer, ok)
            if ov:
                extra[ok] = ov

    base_pos = c.get("prompt")
    if not base_pos and isinstance(v4p, dict):
        base_pos = v4p.get("base_caption")
    if not base_pos and outer:
        base_pos = _get_ci(outer, "Description")

    base_neg = c.get("uc") or c.get("negative_prompt")
    if not base_neg and isinstance(v4n, dict):
        base_neg = v4n.get("base_caption")

    return {
        "kind": "NovelAI",
        "prompt": str(base_pos or ""),
        "negative": str(base_neg or ""),
        "characters": characters,
        "seed": c.get("seed"),
        "steps": c.get("steps"),
        "sampler": str(c.get("sampler") or ""),
        "noise_schedule": str(c.get("noise_schedule") or ""),
        "scale": c.get("scale"),
        "width": c.get("width"),
        "height": c.get("height"),
        "model": str(_get_ci(outer, "Source") or "") if outer else "",
        "extra": extra,
    }


def _is_comfy_api_graph(obj: Any) -> bool:
    return isinstance(obj, dict) and any(
        isinstance(v, dict) and isinstance(v.get("class_type"), str)
        for v in obj.values()
    )


def _extract_comfy_api_params(graph: dict[str, Any]) -> dict[str, Any]:
    def _is_link(v: Any) -> bool:
        return isinstance(v, list) and len(v) == 2 and str(v[0]) in graph

    def _text_of(ref: Any, depth: int = 0, seen: Optional[set[str]] = None) -> Optional[str]:
        if isinstance(ref, str):
            return ref
        seen = seen or set()
        if not _is_link(ref) or depth > 10 or str(ref[0]) in seen:
            return None
        seen = seen | {str(ref[0])}
        ins = graph.get(str(ref[0]), {}).get("inputs") or {}
        found = []
        for k in ("text", "text_g", "text_l", "string", "prompt", "value", "wildcard_text", "populated_text"):
            val = ins.get(k)
            if isinstance(val, str) and val.strip():
                found.append(val.strip())
            elif _is_link(val):
                sub = _text_of(val, depth + 1, seen)
                if sub and sub.strip():
                    found.append(sub.strip())
        if found:
            return "\n".join(dict.fromkeys(found))
        nested = [_text_of(v, depth + 1, seen) for v in ins.values() if _is_link(v)]
        nested = [x for x in nested if x]
        return "\n---\n".join(nested) if nested else None

    def _scalar(v: Any, keys: tuple[str, ...], depth: int = 0) -> Any:
        if not _is_link(v):
            return v
        if depth > 4:
            return None
        ins = graph.get(str(v[0]), {}).get("inputs") or {}
        for k in keys:
            if k in ins:
                return _scalar(ins[k], keys, depth + 1)
        return None

    sorted_nodes = sorted(
        [(nid, node) for nid, node in graph.items() if isinstance(node, dict)],
        key=lambda item: 0 if "sampler" in str(item[1].get("class_type", "")).lower() else 1,
    )

    def _pick(keys: tuple[str, ...]) -> Any:
        for _, n in sorted_nodes:
            ins = n.get("inputs") or {}
            for k in keys:
                if k in ins:
                    v = _scalar(ins[k], keys + ("seed", "noise_seed", "value", "int", "float", "number"))
                    if v is not None and not isinstance(v, list):
                        return v
        return None

    prompt, negative = None, None
    for _, n in sorted_nodes:
        ins = n.get("inputs") or {}
        if "positive" in ins and "negative" in ins:
            prompt = _text_of(ins["positive"])
            negative = _text_of(ins["negative"])
            if prompt or negative:
                break

    models = []
    for _, n in sorted_nodes:
        ins = n.get("inputs") or {}
        for k in ("ckpt_name", "unet_name", "model_name", "model"):
            if isinstance(ins.get(k), str) and ins[k] not in models:
                models.append(ins[k])

    return {
        "kind": "ComfyUI",
        "prompt": str(prompt or ""),
        "negative": str(negative or ""),
        "characters": [],
        "seed": _pick(("seed", "noise_seed")),
        "steps": _pick(("steps",)),
        "sampler": str(_pick(("sampler_name", "sampler")) or ""),
        "noise_schedule": str(_pick(("scheduler", "noise_schedule")) or ""),
        "scale": _pick(("cfg", "guidance")),
        "width": _pick(("width",)),
        "height": _pick(("height",)),
        "model": ", ".join(models),
        "extra": {"节点数": len(sorted_nodes)},
    }


def _extract_params(v: Any, depth: int = 0) -> Optional[dict[str, Any]]:
    if depth > 5 or v is None:
        return None
    if isinstance(v, str):
        parsed = _try_json(v)
        if parsed is not None:
            return _extract_params(parsed, depth + 1)
        return _parse_a1111(v) if _looks_a1111(v) else None
    if not isinstance(v, dict):
        return None
    if _is_comfy_api_graph(v):
        return _extract_comfy_api_params(v)

    cp = _get_ci(v, "prompt")
    api_obj = _try_json(cp) if isinstance(cp, str) else cp
    if _is_comfy_api_graph(api_obj):
        return _extract_comfy_api_params(api_obj)

    wf_raw = _get_ci(v, "workflow")
    wf = _try_json(wf_raw) if isinstance(wf_raw, str) else wf_raw
    if isinstance(wf, dict) and isinstance(wf.get("nodes"), list) and not isinstance(_get_ci(v, "Comment"), dict):
        params_txt = _get_ci(v, "parameters")
        if isinstance(params_txt, str) and _looks_a1111(params_txt):
            res = _parse_a1111(params_txt)
            res["kind"] = "ComfyUI（附带 A1111 格式参数）"
            return res
        return {
            "kind": "ComfyUI（仅 UI 工作流）",
            "prompt": "",
            "negative": "",
            "characters": [],
            "extra": {"节点数": len(wf["nodes"])},
        }

    comment = _get_ci(v, "Comment")
    if comment is not None:
        c = _try_json(comment) if isinstance(comment, str) else comment
        if isinstance(c, dict) and any(k in c for k in ("prompt", "v4_prompt", "uc", "steps")):
            return _extract_nai_params(c, v)

    if (
        isinstance(v.get("v4_prompt"), dict)
        or ("prompt" in v and any(k in v for k in ("uc", "steps", "v4_prompt")))
    ):
        return _extract_nai_params(v, None)

    for k in ("parameters", "UserComment", "Comment", "Description", "comment", "xmp"):
        val = _get_ci(v, k)
        if isinstance(val, str) and _looks_a1111(val):
            return _parse_a1111(val)

    for val in v.values():
        if isinstance(val, (str, dict)):
            sub = _extract_params(val, depth + 1)
            if sub:
                return sub
    return None


def _summarize_fields(fields: dict[str, Any]) -> list[dict[str, str]]:
    out = []
    for k, v in fields.items():
        text = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
        if len(text) > 1200:
            text = text[:1200] + f"\n…（已截断，总长 {len(text)} 字符）"
        out.append({"key": str(k), "value": text})
    return out


def inspect_image_bytes(raw_bytes: bytes, filename: str = "") -> dict[str, Any]:
    """全通道扫描图片字节，判定是否纯净无数据或包含 NAI / ComfyUI / A1111 / 隐写元数据。"""
    fmt = _sniff_format(raw_bytes)
    state: dict[str, Any] = {
        "width": None,
        "height": None,
        "has_alpha_band": None,
        "regular": {},
        "ztxt": {},
        "info": {},
        "exif": {},
        "xmp_comments": [],
    }

    if fmt == "PNG":
        _parse_png(raw_bytes, state)
    elif fmt == "JPEG":
        _parse_jpeg(raw_bytes, state)
    elif fmt == "WEBP":
        _parse_webp(raw_bytes, state)
    elif fmt in ("AVIF", "HEIF"):
        _parse_isobmff(raw_bytes, state)
    elif fmt == "GIF":
        _parse_gif(raw_bytes, state)

    stealth_alpha: Optional[dict[str, Any]] = None
    stealth_rgb: Optional[dict[str, Any]] = None
    try:
        with Image.open(io.BytesIO(raw_bytes)) as opened:
            if state["width"] is None or state["height"] is None:
                state["width"], state["height"] = opened.size
            if state["has_alpha_band"] is None:
                state["has_alpha_band"] = "A" in opened.getbands()
            # 补充 Pillow image.info 里尚未捕捉的字段（跳过二进制字节）
            for k, v in (opened.info or {}).items():
                if k not in state["info"] and isinstance(v, (str, int, float, bool)):
                    state["info"][str(k)] = str(v)

            if fmt != "GIF":
                has_alpha = "A" in opened.getbands()
                arr_rgba = np.asarray(opened.convert("RGBA" if has_alpha else "RGB"), dtype=np.uint8)
                if has_alpha:
                    stealth_alpha = _extract_stealth_from_array(arr_rgba, "alpha")
                stealth_rgb = _extract_stealth_from_array(arr_rgba, "rgb")
    except Exception:
        pass

    st_alpha_data = (stealth_alpha or {}).get("data") if isinstance(stealth_alpha, dict) else None
    st_rgb_data = (stealth_rgb or {}).get("data") if isinstance(stealth_rgb, dict) else None

    reg_accepted, reg_src = _classify_fields(state["regular"])
    exif_accepted, exif_src = _classify_fields(state["exif"])
    ztxt_accepted, ztxt_src = _classify_fields(state["ztxt"])
    info_accepted, info_src = _classify_fields(state["info"])

    st_alpha_src = None
    if st_alpha_data:
        if _has_comfy_marker(st_alpha_data):
            st_alpha_src = "comfyui"
        elif _has_nai_marker(st_alpha_data):
            st_alpha_src = "novelai"
        elif _contains_gen(st_alpha_data):
            st_alpha_src = "unknown-generator"

    st_rgb_src = None
    if st_rgb_data:
        if _has_comfy_marker(st_rgb_data):
            st_rgb_src = "comfyui"
        elif _has_nai_marker(st_rgb_data):
            st_rgb_src = "novelai"
        elif _contains_gen(st_rgb_data):
            st_rgb_src = "unknown-generator"

    stages = [
        ("info", "合并文本/XMP/注释", info_src, info_accepted),
        ("regular", "PNG tEXt / iTXt（普通文本）", reg_src, reg_accepted),
        ("exif", "EXIF / UserComment", exif_src, exif_accepted),
        ("ztxt", "PNG zTXt（压缩文本）", ztxt_src, ztxt_accepted),
        ("stealth", "Alpha 隐写 stealth_png*", st_alpha_src, st_alpha_data or {}),
    ]

    if fmt == "GIF":
        verdict = "filtered_gif"
        verdict_label = "GIF 格式"
        reason = "GIF 格式不携带常用 AI 生成元数据。"
        decided_fields: dict[str, Any] = {}
    else:
        sources = [s for _, _, s, _ in stages]
        nai_found = "novelai" in sources or st_rgb_src == "novelai"
        reg_non = bool(state["regular"])
        exif_non = bool(state["exif"])

        if "comfyui" in sources or st_rgb_src == "comfyui":
            hit = next((item for item in stages if item[2] == "comfyui"), None)
            if hit:
                verdict = "comfyui"
                verdict_label = "含 ComfyUI 参数"
                decided_fields = hit[3]
                reason = f"在「{hit[1]}」中发现 ComfyUI 工作流/节点参数。"
            else:
                verdict = "comfyui"
                verdict_label = "含 ComfyUI 参数（RGB 隐写）"
                decided_fields = st_rgb_data or {}
                reason = "在 RGB 最低位隐写中发现 ComfyUI 参数。"
        elif reg_non and _has_native_nai(state["regular"]):
            verdict = "novelai"
            verdict_label = "含 NovelAI 参数"
            decided_fields = reg_accepted
            reason = "PNG tEXt/iTXt 中包含完整 NovelAI 原生参数（官方可直接读取）。"
        elif reg_non and nai_found:
            verdict = "novelai_unreadable"
            verdict_label = "含 NAI 隐藏/残余参数"
            decided_fields = {**reg_accepted, **ztxt_accepted, **exif_accepted, **(st_alpha_data or {}), **(st_rgb_data or {})}
            reason = "PNG 普通文本不完整，但从 zTXt / EXIF / 像素隐写中检测到了 NAI 参数。"
        elif exif_non and _has_native_nai(state["exif"]):
            verdict = "novelai"
            verdict_label = "含 NovelAI 参数"
            decided_fields = exif_accepted
            reason = "EXIF UserComment 中包含完整 NovelAI 原生参数。"
        elif exif_non and nai_found:
            verdict = "novelai_unreadable"
            verdict_label = "含 NAI 隐藏/残余参数"
            decided_fields = {**exif_accepted, **ztxt_accepted, **(st_alpha_data or {}), **(st_rgb_data or {})}
            reason = "EXIF 文本不完整，从 zTXt 或隐写通道恢复到了 NAI 参数。"
        elif st_alpha_src == "novelai":
            verdict = "novelai"
            verdict_label = "含 NovelAI 隐写参数"
            decided_fields = st_alpha_data or {}
            reason = "未含明文块，但在 Alpha 像素隐写（stealth_pngcomp）中检测到了 NovelAI 参数。"
        elif ztxt_src == "novelai" or info_src == "novelai" or st_rgb_src == "novelai":
            verdict = "novelai_unreadable"
            verdict_label = "含 NAI 隐藏通道参数"
            decided_fields = {**info_accepted, **ztxt_accepted, **(st_rgb_data or {})}
            reason = "NovelAI 参数藏在 zTXt / XMP / RGB 隐写等非常规通道中。"
        elif reg_src or exif_src or ztxt_src or info_src or st_alpha_src or st_rgb_src:
            verdict = "other_ai"
            verdict_label = "含其他生成器参数"
            decided_fields = reg_accepted or exif_accepted or ztxt_accepted or info_accepted or st_alpha_data or st_rgb_data or {}
            reason = "检测到 A1111 或其他 AI 生图参数。"
        else:
            has_any_non_ai = bool(state["regular"] or state["ztxt"] or state["exif"] or state["xmp_comments"])
            if has_any_non_ai:
                verdict = "non_ai_meta"
                verdict_label = "无 AI 参数（含普通元数据）"
                reason = "未检测到任何 AI 生成参数与隐写，但图片保留有普通 EXIF / 注释 / 非 AI 文本标签。"
            else:
                verdict = "clean"
                verdict_label = "纯净无数据"
                reason = "全部明文块、EXIF、XMP、Alpha 隐写与 RGB 隐写通道均干净，无任何元数据。"
            decided_fields = {}

    extracted = _extract_params(decided_fields) if decided_fields else None

    channels = [
        {
            "id": "png_regular",
            "label": "PNG 明文块 (tEXt / iTXt)",
            "present": bool(state["regular"]),
            "source": reg_src,
            "entries": _summarize_fields(state["regular"]),
        },
        {
            "id": "png_ztxt",
            "label": "PNG 压缩文本 (zTXt)",
            "present": bool(state["ztxt"]),
            "source": ztxt_src,
            "entries": _summarize_fields(state["ztxt"]),
        },
        {
            "id": "exif",
            "label": "EXIF / UserComment",
            "present": bool(state["exif"]),
            "source": exif_src,
            "entries": _summarize_fields(state["exif"]),
        },
        {
            "id": "xmp_comment",
            "label": "JPEG COM / XMP / GIF 注释",
            "present": bool(state["xmp_comments"]),
            "source": info_src if state["xmp_comments"] else None,
            "entries": [{"key": k, "value": v[:1200]} for k, v in state["xmp_comments"]],
        },
        {
            "id": "stealth_alpha",
            "label": "Alpha 通道隐写 (stealth_png*)",
            "present": bool(stealth_alpha),
            "source": st_alpha_src,
            "magic": (stealth_alpha or {}).get("magic"),
            "error": (stealth_alpha or {}).get("error"),
            "entries": _summarize_fields(st_alpha_data or {}),
        },
        {
            "id": "stealth_rgb",
            "label": "RGB 最低位隐写 (stealth_rgb*)",
            "present": bool(stealth_rgb),
            "source": st_rgb_src,
            "magic": (stealth_rgb or {}).get("magic"),
            "error": (stealth_rgb or {}).get("error"),
            "entries": _summarize_fields(st_rgb_data or {}),
        },
    ]

    return {
        "ok": True,
        "filename": filename or "image",
        "format": fmt,
        "size_bytes": len(raw_bytes),
        "width": state["width"],
        "height": state["height"],
        "has_alpha_band": state["has_alpha_band"],
        "verdict": verdict,
        "verdict_label": verdict_label,
        "is_clean": verdict == "clean",
        "has_ai_params": verdict in ("novelai", "comfyui", "novelai_unreadable", "other_ai"),
        "reason": reason,
        "extracted": extracted,
        "channels": channels,
    }


def inspect_image_file(path: Path) -> dict[str, Any]:
    target = Path(path)
    if not target.is_file():
        raise FileNotFoundError(f"找不到图片文件：{target}")
    return inspect_image_bytes(target.read_bytes(), filename=target.name)
