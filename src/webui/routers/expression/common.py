"""表达方式路由共享依赖与常量。"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, File, Query

from src.chat.message_receive.chat_manager import chat_manager as _chat_manager
from src.common.database.database import get_db_session
from src.common.logger import get_logger
from src.config.config import global_config
from src.webui.dependencies import require_auth

logger = get_logger("webui.expression")
EXCLUDE_IDS_QUERY = Query(None, description="需要排除的表达方式 ID")
EXPRESSION_CHAT_IDS_QUERY = Query(None, description="multiple chat ids")
LEGACY_EXPRESSION_IMPORT_FILE = File(...)

router = APIRouter(prefix="/expression", tags=["Expression"], dependencies=[Depends(require_auth)])
LEGACY_IMPORT_UPLOAD_DIR = Path("data/webui_legacy_expression_imports")
LOGGED_INVALID_EXPRESSION_SESSION_IDS: set[int] = set()

__all__ = [
    "EXCLUDE_IDS_QUERY",
    "EXPRESSION_CHAT_IDS_QUERY",
    "LEGACY_EXPRESSION_IMPORT_FILE",
    "LEGACY_IMPORT_UPLOAD_DIR",
    "LOGGED_INVALID_EXPRESSION_SESSION_IDS",
    "_chat_manager",
    "get_db_session",
    "global_config",
    "logger",
    "router",
]
