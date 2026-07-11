"""
记忆管理 API 路由

将原 memory.py 按领域拆分为子模块，对外仍导出 router / compat_router 及测试依赖的符号。
"""

from pathlib import Path

from .common import (
    STAGING_ROOT,
    a_memorix_host_service,
    compat_router,
    get_db_session,
    get_runtime_kernel,
    memory_service,
    resolve_person_id_for_memory,
    router,
    _chat_manager,
)
from .helpers import (
    _find_real_chat_session,
    _get_memory_metadata_store,
    _get_person_name_for_person_id,
    _metadata_matches_chat,
    _prefetch_latest_messages_by_session,
)
from .profile import _profile_list
from . import admin as _admin  # noqa: F401
from . import graph as _graph  # noqa: F401
from . import ingest as _ingest  # noqa: F401
from . import search as _search  # noqa: F401
from . import routes as _routes  # noqa: F401
from . import compat as _compat  # noqa: F401

__all__ = [
    "Path",
    "STAGING_ROOT",
    "_chat_manager",
    "_find_real_chat_session",
    "_get_memory_metadata_store",
    "_get_person_name_for_person_id",
    "_metadata_matches_chat",
    "_prefetch_latest_messages_by_session",
    "_profile_list",
    "a_memorix_host_service",
    "compat_router",
    "get_db_session",
    "get_runtime_kernel",
    "memory_service",
    "resolve_person_id_for_memory",
    "router",
]
