from __future__ import annotations

from . import vibe_files


def save_uploaded_vibe(filename: str, data: bytes) -> tuple[str, int]:
    name = vibe_files.safe_filename(filename)
    if not data or len(data) > vibe_files.MAX_FILE_BYTES:
        raise ValueError("Vibe 文件为空或超过 128 MB。")
    decoded = vibe_files._decode_container(data)
    found = list(vibe_files._walk(decoded, name))
    if not found:
        raise ValueError("Vibe 文件中没有找到可用的已编码数据。")
    target = vibe_files.vibe_directory() / name
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_bytes(data)
    temporary.replace(target)
    return name, len(data)


vibe_files.save_uploaded_vibe = save_uploaded_vibe
