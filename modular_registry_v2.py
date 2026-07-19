from __future__ import annotations

from . import account_patch, vibe_files_patch  # noqa: F401
from .modular_registry import NODE_CLASS_MAPPINGS as BASE_MAPPINGS
from .modular_registry import NODE_DISPLAY_NAME_MAPPINGS
from .modular_tools import TOOL_OVERRIDES


NODE_CLASS_MAPPINGS = {**BASE_MAPPINGS, **TOOL_OVERRIDES}
