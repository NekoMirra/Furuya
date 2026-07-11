"""记忆路由共享依赖与常量。"""

from __future__ import annotations

from pathlib import Path
from typing import Any
import sys

from fastapi import APIRouter, Depends

from src.A_memorix.host_service import a_memorix_host_service
from src.A_memorix.runtime_registry import get_runtime_kernel
from src.chat.message_receive.chat_manager import chat_manager as _chat_manager
from src.common.database.database import get_db_session
from src.person_info.person_info import resolve_person_id_for_memory
from src.services.memory_service import MemorySearchResult, memory_service
from src.webui.dependencies import require_auth

router = APIRouter(prefix="/memory", tags=["memory"], dependencies=[Depends(require_auth)])
compat_router = APIRouter(prefix="/api", tags=["memory-compat"], dependencies=[Depends(require_auth)])
STAGING_ROOT = Path(__file__).resolve().parents[4] / "data" / "memory_upload_staging"

_PKG_NAME = "src.webui.routers.memory"
_PATCHABLE_ATTRS = frozenset(
    {
        "STAGING_ROOT",
        "Path",
        "get_db_session",
        "resolve_person_id_for_memory",
        "_get_memory_metadata_store",
        "_prefetch_latest_messages_by_session",
        "_find_real_chat_session",
        "_profile_list",
        "_get_person_name_for_person_id",
        "memory_service",
        "a_memorix_host_service",
        "_chat_manager",
        "get_runtime_kernel",
    }
)


def resolve_attr(name: str) -> Any:
    """读取包级可被测试 monkeypatch 的属性，否则回落到 common/helpers 默认值。"""

    if name in _PATCHABLE_ATTRS:
        pkg = sys.modules.get(_PKG_NAME)
        if pkg is not None and name in pkg.__dict__:
            return pkg.__dict__[name]
    if name in globals():
        return globals()[name]
    helpers = sys.modules.get(f"{_PKG_NAME}.helpers")
    if helpers is not None and hasattr(helpers, name):
        return getattr(helpers, name)
    profile = sys.modules.get(f"{_PKG_NAME}.profile")
    if profile is not None and hasattr(profile, name):
        return getattr(profile, name)
    raise AttributeError(f"memory common cannot resolve {name!r}")
