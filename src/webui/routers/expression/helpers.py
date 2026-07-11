"""表达方式路由辅助函数。"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import json
import random
import sqlite3
import uuid

from fastapi import HTTPException, UploadFile
from sqlalchemy import case, func
from sqlmodel import col, select

from src.chat.replyer.expression_vector_index import normalize_text, resolve_project_path
from src.common.database.database_model import ChatSession, Expression, Messages, ModifiedBy
from src.common.utils.utils_config import ChatConfigUtils, ExpressionConfigUtils
from src.learners.expression_review_store import (
    append_manual_rescue_log,
    get_ai_review_log,
    get_recent_ai_review_logs,
)

from .common import (
    LEGACY_IMPORT_UPLOAD_DIR,
    LOGGED_INVALID_EXPRESSION_SESSION_IDS,
    _chat_manager,
    get_db_session,
    global_config,
    logger,
)
from .schemas import (
    ChatInfo,
    ExpressionClusterMemberResponse,
    ExpressionClusterSummaryResponse,
    ExpressionExportItem,
    ExpressionResponse,
    ExpressionReviewLogResponse,
    LegacyExpressionGroupPreview,
    LegacyExpressionImportPreviewResponse,
    LegacyExpressionMatchOption,
)

def get_configured_platform_accounts() -> set[tuple[str, str]]:
    """读取配置中当前启用的平台账号对。"""

    pairs: set[tuple[str, str]] = set()
    base_platform = str(global_config.bot.platform or "").strip()
    base_account = str(global_config.bot.qq_account or "").strip()
    if base_platform and base_account:
        pairs.add((base_platform, base_account))

    for item in global_config.bot.platforms:
        platform, separator, account_id = str(item or "").partition(":")
        platform = platform.strip()
        account_id = account_id.strip()
        if separator and platform and account_id:
            pairs.add((platform, account_id))

    return pairs


def is_current_account_session(chat_session: Optional[ChatSession]) -> bool:
    """判断聊天流是否属于当前配置中的平台账号。"""

    if not chat_session:
        return False
    platform = str(chat_session.platform or "").strip()
    account_id = str(chat_session.account_id or "").strip()
    return bool(platform and account_id and (platform, account_id) in get_configured_platform_accounts())


def select_legacy_import_matched_sessions(
    sessions: List[Any],
    configured_accounts: set[tuple[str, str]],
) -> List[Any]:
    """为旧版导入选择可自动匹配的聊天流。"""

    configured_matches = [
        session
        for session in sessions
        if (str(session.platform or "").strip(), str(session.account_id or "").strip()) in configured_accounts
    ]
    if configured_matches:
        return configured_matches

    # 旧数据升级后可能没有 account_id。严格账号匹配没有结果时，允许这些历史聊天流参与自动匹配。
    return [session for session in sessions if not str(session.account_id or "").strip()]


def decode_expression_session_id(expression_id: int, raw_session_id: Any) -> Optional[str]:
    """严格解码表达方式归属聊天流 ID，定位数据库中的坏编码记录。"""

    if raw_session_id is None:
        return None
    if isinstance(raw_session_id, memoryview):
        raw_session_id = raw_session_id.tobytes()
    if isinstance(raw_session_id, bytes):
        try:
            session_id = raw_session_id.decode("utf-8")
        except UnicodeDecodeError as exc:
            if expression_id not in LOGGED_INVALID_EXPRESSION_SESSION_IDS:
                LOGGED_INVALID_EXPRESSION_SESSION_IDS.add(expression_id)
                logger.error(
                    "表达方式记录 session_id 非 UTF-8，已从 WebUI 表达列表排除: "
                    f"id={expression_id}, session_id_hex={raw_session_id.hex().upper()}, error={exc}"
                )
            return None
    elif isinstance(raw_session_id, str):
        session_id = raw_session_id
    else:
        raise TypeError(f"表达方式记录 session_id 类型异常: id={expression_id}, type={type(raw_session_id)!r}")

    return session_id or None


def get_expression_session_ids(db_session: Any) -> set[str]:
    """读取表达方式中可安全展示的聊天流 ID。"""

    rows = db_session.connection().exec_driver_sql(
        "SELECT id, CAST(session_id AS BLOB) FROM expressions WHERE session_id IS NOT NULL"
    )
    chat_ids: set[str] = set()
    for expression_id, raw_session_id in rows:
        session_id = decode_expression_session_id(expression_id, raw_session_id)
        if session_id:
            chat_ids.add(session_id)
    return chat_ids


def apply_valid_expression_session_scope(statement: Any, valid_chat_ids: set[str]) -> Any:
    """限制表达方式查询只返回全局记录或 session_id 可正常解码的记录。"""

    if valid_chat_ids:
        return statement.where(
            (col(Expression.session_id).is_(None)) | (col(Expression.session_id).in_(valid_chat_ids))
        )
    return statement.where(col(Expression.session_id).is_(None))


def get_visible_expression_chat_ids(db_session: Any, include_legacy: bool) -> set[str]:
    """返回表达方式页面默认可见的聊天流 ID。"""

    chat_ids = get_expression_session_ids(db_session)
    if include_legacy:
        return chat_ids

    if not chat_ids:
        return set()

    visible_ids: set[str] = set()
    for chat_session in db_session.exec(select(ChatSession).where(col(ChatSession.session_id).in_(chat_ids))).all():
        if is_current_account_session(chat_session):
            visible_ids.add(chat_session.session_id)
    return visible_ids

def require_existing_chat_id(chat_id: Optional[str]) -> str:
    """校验资源归属的聊天流 ID 必须是真实存在的会话。"""

    normalized_chat_id = str(chat_id or "").strip()
    if not normalized_chat_id:
        raise HTTPException(status_code=400, detail="缺少聊天流 ID")
    if _chat_manager.get_existing_session_by_session_id(normalized_chat_id) is None:
        raise HTTPException(status_code=400, detail=f"聊天流不存在: {normalized_chat_id}")
    return normalized_chat_id


def require_non_empty_chat_id(chat_id: Optional[str]) -> str:
    """校验聊天流 ID 非空，不要求会话仍存在。"""

    normalized_chat_id = str(chat_id or "").strip()
    if not normalized_chat_id:
        raise HTTPException(status_code=400, detail="缺少聊天流 ID")
    return normalized_chat_id


def get_chat_name_from_latest_message(chat_id: str, db_session: Any) -> Optional[str]:
    """从最近消息中解析聊天显示名称。"""

    statement = (
        select(Messages).where(col(Messages.session_id) == chat_id).order_by(col(Messages.timestamp).desc()).limit(1)
    )
    message = db_session.exec(statement).first()
    if not message:
        return None
    if message.group_id:
        return message.group_name or f"群聊{message.group_id}"
    private_name = message.user_cardname or message.user_nickname or (f"用户{message.user_id}" if message.user_id else None)
    return f"{private_name}的私聊" if private_name else None


def get_chat_name_from_session_record(chat_session: ChatSession) -> str:
    """从会话记录推断兜底显示名称。"""

    if chat_session.group_id:
        return f"群聊{chat_session.group_id}"
    if chat_session.user_id:
        return f"用户{chat_session.user_id}的私聊"
    return chat_session.session_id


def get_chat_name(chat_id: str, db_session: Optional[Any] = None) -> str:
    """根据聊天 ID 获取聊天名称。

    Args:
        chat_id: 聊天会话 ID。
        db_session: 可选数据库会话，用于从历史消息中解析群名或私聊用户名。

    Returns:
        str: 聊天显示名称，获取失败时返回原始聊天 ID。
    """

    try:
        if name := _chat_manager.get_session_name(chat_id):
            return name
        if db_session and (name := get_chat_name_from_latest_message(chat_id, db_session)):
            return name
        session = _chat_manager.get_session_by_session_id(chat_id)
        if session:
            if session.group_id:
                return f"群聊{session.group_id}"
            if session.user_id:
                return f"用户{session.user_id}"
        return chat_id
    except Exception:
        return chat_id


def expression_to_response(expression: Expression, db_session: Optional[Any] = None) -> ExpressionResponse:
    """将表达方式模型转换为响应对象。

    Args:
        expression: 数据库中的表达方式记录。

    Returns:
        ExpressionResponse: WebUI 可直接序列化的响应对象。
    """
    last_active_time = expression.last_active_time.timestamp() if expression.last_active_time else 0.0
    create_date = expression.create_time.timestamp() if expression.create_time else None
    chat_id = expression.session_id or ""
    return ExpressionResponse(
        id=expression.id if expression.id is not None else 0,
        situation=expression.situation,
        style=expression.style,
        last_active_time=last_active_time,
        chat_id=chat_id,
        chat_name=get_chat_name(chat_id, db_session) if chat_id else None,
        create_date=create_date,
        checked=expression.checked,
        modified_by=expression.modified_by.value.lower() if expression.modified_by else None,
    )


def parse_review_log_datetime(value: Any) -> float:
    """将审核日志中的 ISO 时间转换为前端使用的 Unix 时间戳。"""

    if not value:
        return 0.0
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except ValueError:
        return 0.0


def parse_optional_int(value: Any) -> Optional[int]:
    """宽松解析日志中的整数 ID。"""

    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def review_log_to_response(entry: Dict[str, Any], db_session: Optional[Any] = None) -> ExpressionReviewLogResponse:
    """将表达方式审核日志转换为 WebUI 响应对象。"""

    session_id = str(entry.get("session_id") or "").strip()
    return ExpressionReviewLogResponse(
        id=str(entry.get("id") or ""),
        created_at=parse_review_log_datetime(entry.get("created_at")),
        expression_id=parse_optional_int(entry.get("expression_id")),
        session_id=session_id,
        chat_name=get_chat_name(session_id, db_session) if session_id else None,
        passed=bool(entry.get("passed", False)),
        reason=str(entry.get("reason") or ""),
        situation=str(entry.get("situation") or ""),
        style=str(entry.get("style") or ""),
        source=str(entry.get("source") or ""),
        error=str(entry.get("error")) if entry.get("error") else None,
        rescued=bool(entry.get("rescued", False)),
        rescued_expression_id=parse_optional_int(entry.get("rescued_expression_id")),
        rescued_at=parse_review_log_datetime(entry.get("rescued_at")) if entry.get("rescued_at") else None,
    )


def expression_to_export_item(expression: Expression) -> ExpressionExportItem:
    """将表达方式转换为可迁移的导出条目，不包含聊天流 ID。"""

    return ExpressionExportItem(
        situation=expression.situation,
        style=expression.style,
        content_list=expression.content_list,
        count=expression.count,
        last_active_time=expression.last_active_time.isoformat() if expression.last_active_time else None,
        create_time=expression.create_time.isoformat() if expression.create_time else None,
        checked=expression.checked,
        modified_by=expression.modified_by.value if expression.modified_by else None,
    )


def parse_export_datetime(value: Optional[str]) -> datetime:
    """解析导入文件中的时间字段，失败时使用当前时间。"""

    if not value:
        return datetime.now()
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return datetime.now()


def parse_modified_by(value: Optional[str]) -> Optional[ModifiedBy]:
    """解析导入文件中的修改来源字段。"""

    if not value:
        return None
    normalized_value = value.strip()
    if normalized_value.startswith('"') and normalized_value.endswith('"'):
        try:
            loaded_value = json.loads(normalized_value)
        except json.JSONDecodeError:
            loaded_value = normalized_value
        if isinstance(loaded_value, str):
            normalized_value = loaded_value.strip()
    normalized_value = normalized_value.upper()
    try:
        return ModifiedBy(normalized_value)
    except ValueError:
        return None


def normalize_legacy_bool(raw_value: Any, default: bool = False) -> bool:
    """兼容旧 SQLite 中的布尔字段。"""

    if raw_value is None:
        return default
    if isinstance(raw_value, bool):
        return raw_value
    if isinstance(raw_value, (int, float)):
        return bool(raw_value)
    value = str(raw_value).strip().lower()
    if value in {"1", "true", "t", "yes", "y"}:
        return True
    if value in {"0", "false", "f", "no", "n", "", "none", "null"}:
        return False
    return default


def normalize_legacy_int(raw_value: Any, default: int = 0) -> int:
    """兼容旧 SQLite 中的整数字段。"""

    if raw_value is None:
        return default
    try:
        return int(raw_value)
    except (TypeError, ValueError):
        return default


def normalize_legacy_datetime(raw_value: Any, fallback_now: bool = True) -> datetime:
    """兼容旧 SQLite 中的 Unix 时间戳或 ISO 时间字符串。"""

    if raw_value in (None, ""):
        return datetime.now() if fallback_now else datetime.fromtimestamp(0)
    if isinstance(raw_value, datetime):
        return raw_value
    if isinstance(raw_value, (int, float)):
        return datetime.fromtimestamp(float(raw_value))
    value = str(raw_value).strip()
    try:
        return datetime.fromtimestamp(float(value))
    except (TypeError, ValueError, OSError, OverflowError):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return datetime.now() if fallback_now else datetime.fromtimestamp(0)


def normalize_legacy_content_list(raw_value: Any) -> str:
    """将旧库 content_list 标准化为 JSON 字符串。"""

    def normalize_list(items: list[Any]) -> str:
        normalized_items = [str(item).strip() for item in items if str(item).strip()]
        return json.dumps(normalized_items, ensure_ascii=False)

    if raw_value is None:
        return "[]"
    if isinstance(raw_value, str):
        raw_text = raw_value.strip()
        if not raw_text:
            return "[]"
        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError:
            return normalize_list([raw_text])
        if isinstance(parsed, list):
            return normalize_list(parsed)
        return normalize_list([parsed])
    if isinstance(raw_value, list):
        return normalize_list(raw_value)
    return normalize_list([raw_value])


def apply_expression_list_review_filter(statement: Any, review_filter: str) -> Any:
    """为表达方式列表应用人工审核状态筛选。"""

    if review_filter == "all":
        return statement
    if review_filter == "user_checked":
        return statement.where(col(Expression.checked).is_(True), col(Expression.modified_by) == ModifiedBy.USER)
    if review_filter == "unchecked":
        return statement.where(col(Expression.checked).is_(False))
    raise HTTPException(status_code=400, detail=f"不支持的表达方式筛选: {review_filter}")


def connect_legacy_sqlite(db_path: str) -> sqlite3.Connection:
    """以只读方式连接旧版 SQLite 数据库。"""

    path = Path(db_path).expanduser().resolve()
    if not path.is_file():
        raise HTTPException(status_code=400, detail=f"旧数据库文件不存在: {path}")
    connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


async def save_legacy_db_upload(file: UploadFile) -> Path:
    """保存上传的旧版数据库文件到临时导入目录。"""

    filename = Path(file.filename or "legacy.db").name
    suffix = Path(filename).suffix or ".db"
    LEGACY_IMPORT_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    target_path = (LEGACY_IMPORT_UPLOAD_DIR / f"{uuid.uuid4().hex}{suffix}").resolve()
    try:
        with target_path.open("wb") as target_file:
            while chunk := await file.read(1024 * 1024):
                target_file.write(chunk)
    finally:
        await file.close()
    return target_path


def get_legacy_upload_path(db_path: str) -> Optional[Path]:
    """仅在旧版导入路径属于临时上传目录时解析出路径。"""

    upload_dir = LEGACY_IMPORT_UPLOAD_DIR.resolve()
    path = Path(db_path).expanduser().resolve()
    try:
        path.relative_to(upload_dir)
    except ValueError:
        return None
    return path


def cleanup_legacy_db_upload(db_path: str) -> None:
    """旧版导入成功后删除临时上传的数据库文件。"""

    upload_path = get_legacy_upload_path(db_path)
    if not upload_path or not upload_path.is_file():
        return
    try:
        upload_path.unlink()
    except OSError as e:
        logger.warning("删除旧版导入临时文件失败: {e}", e=e)


def legacy_table_exists(connection: sqlite3.Connection, table_name: str) -> bool:
    """判断旧库中表是否存在。"""

    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ? LIMIT 1",
        (table_name,),
    ).fetchone()
    return row is not None


def resolve_legacy_table(connection: sqlite3.Connection, candidates: List[str]) -> str:
    """从候选表名中解析旧库实际表名。"""

    for table_name in candidates:
        if legacy_table_exists(connection, table_name):
            return table_name
    raise HTTPException(status_code=400, detail=f"旧数据库缺少表: {', '.join(candidates)}")


def get_legacy_columns(connection: sqlite3.Connection, table_name: str) -> set[str]:
    """读取旧库表字段集合。"""

    return {str(row["name"]) for row in connection.execute(f"PRAGMA table_info('{table_name}')").fetchall()}


def load_legacy_expressions(connection: sqlite3.Connection) -> tuple[List[sqlite3.Row], set[str]]:
    """读取旧库表达方式表。"""

    table_name = resolve_legacy_table(connection, ["expression", "expressions"])
    columns = get_legacy_columns(connection, table_name)
    if "situation" not in columns or "style" not in columns:
        raise HTTPException(status_code=400, detail=f"旧表达方式表 {table_name} 缺少 situation/style 字段")
    rows = connection.execute(f"SELECT * FROM {table_name}").fetchall()
    return rows, columns


def load_legacy_chat_streams(connection: sqlite3.Connection) -> Dict[str, sqlite3.Row]:
    """读取旧库 chat_streams，按 stream_id 建索引。"""

    if not legacy_table_exists(connection, "chat_streams"):
        return {}
    columns = get_legacy_columns(connection, "chat_streams")
    if "stream_id" not in columns:
        return {}
    rows = connection.execute("SELECT * FROM chat_streams").fetchall()
    return {str(row["stream_id"]).strip(): row for row in rows if row["stream_id"] is not None}


def get_legacy_row_chat_id(row: sqlite3.Row, columns: set[str]) -> str:
    """读取旧表达方式归属的聊天流 ID。"""

    if "chat_id" in columns and row["chat_id"] is not None:
        return str(row["chat_id"]).strip()
    if "session_id" in columns and row["session_id"] is not None:
        return str(row["session_id"]).strip()
    return ""


def resolve_legacy_group_preview(
    old_chat_id: str,
    expression_count: int,
    stream_row: Optional[sqlite3.Row],
) -> LegacyExpressionGroupPreview:
    """解析单个旧聊天流分组与当前聊天流的匹配关系。"""

    platform = str(stream_row["platform"]).strip() if stream_row and "platform" in stream_row.keys() and stream_row["platform"] else None
    group_id = str(stream_row["group_id"]).strip() if stream_row and "group_id" in stream_row.keys() and stream_row["group_id"] else None
    user_id = str(stream_row["user_id"]).strip() if stream_row and "user_id" in stream_row.keys() and stream_row["user_id"] else None

    chat_type: Optional[str] = None
    target_id: Optional[str] = None
    matched_session_id: Optional[str] = None
    matched_chat_name: Optional[str] = None
    matched_options: List[LegacyExpressionMatchOption] = []
    if platform and group_id:
        chat_type = "group"
        target_id = group_id
    elif platform and user_id:
        chat_type = "private"
        target_id = user_id

    if platform and target_id and chat_type:
        configured_accounts = get_configured_platform_accounts()
        candidate_sessions = _chat_manager.resolve_sessions_by_target(
            platform=platform,
            target_id=target_id,
            chat_type=chat_type,
        )
        matched_sessions = sorted(
            select_legacy_import_matched_sessions(candidate_sessions, configured_accounts),
            key=lambda session: session.session_id,
        )
        if matched_sessions:
            with get_db_session() as db_session:
                matched_session_id = matched_sessions[0].session_id if len(matched_sessions) == 1 else None
                matched_chat_name = get_chat_name(matched_session_id, db_session) if matched_session_id else None
                matched_options = [
                    LegacyExpressionMatchOption(
                        session_id=session.session_id,
                        chat_name=get_chat_name(session.session_id, db_session),
                    )
                    for session in matched_sessions
                ]
        else:
            matched_options = []

    return LegacyExpressionGroupPreview(
        old_chat_id=old_chat_id,
        expression_count=expression_count,
        platform=platform,
        target_id=target_id,
        chat_type=chat_type,
        matched_session_id=matched_session_id,
        matched_chat_name=matched_chat_name,
        matched=bool(matched_options),
        matched_sessions=matched_options,
    )


def build_legacy_preview(db_path: str) -> LegacyExpressionImportPreviewResponse:
    """构建旧版表达方式导入预览。"""

    with connect_legacy_sqlite(db_path) as connection:
        expression_rows, expression_columns = load_legacy_expressions(connection)
        chat_streams = load_legacy_chat_streams(connection)

        grouped_counts: Dict[str, int] = {}
        for row in expression_rows:
            old_chat_id = get_legacy_row_chat_id(row, expression_columns)
            if not old_chat_id:
                continue
            grouped_counts[old_chat_id] = grouped_counts.get(old_chat_id, 0) + 1

        groups = [
            resolve_legacy_group_preview(
                old_chat_id=old_chat_id,
                expression_count=count,
                stream_row=chat_streams.get(old_chat_id),
            )
            for old_chat_id, count in sorted(grouped_counts.items())
        ]

    matched_count = sum(1 for group in groups if group.matched)
    return LegacyExpressionImportPreviewResponse(
        db_path=str(Path(db_path).expanduser().resolve()),
        total_count=sum(group.expression_count for group in groups),
        matched_count=matched_count,
        unmatched_count=len(groups) - matched_count,
        groups=groups,
    )


def get_chat_names_batch(chat_ids: List[str]) -> Dict[str, str]:
    """批量获取聊天名称。

    Args:
        chat_ids: 需要查询的聊天会话 ID 列表。

    Returns:
        Dict[str, str]: 以聊天 ID 为键、显示名称为值的映射。
    """
    result = {cid: cid for cid in chat_ids}  # 默认值为原始ID
    try:
        for chat_id in chat_ids:
            result[chat_id] = get_chat_name(chat_id)
    except Exception as e:
        logger.warning("批量获取聊天名称失败: {e}", e=e)
    return result

def is_global_expression_group_marker(platform: str, item_id: str) -> bool:
    """判断共享组成员是否为全局共享标记。"""
    return platform == "*" and item_id == "*"

def read_expression_vector_index_payload() -> tuple[Path, Optional[dict[str, Any]]]:
    """读取当前表达向量索引 JSON。"""

    index_path = resolve_project_path(global_config.expression.expression_vector_index_path)
    if not index_path.exists():
        return index_path, None
    payload = json.loads(index_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"表达向量索引格式异常: {index_path}")
    return index_path, payload


def expression_cluster_member_to_response(raw_member: dict[str, Any]) -> ExpressionClusterMemberResponse:
    """将索引中的表达聚类成员转换为 WebUI 响应。"""

    expression_id = int(raw_member.get("id") or 0)
    chat_id = normalize_text(raw_member.get("session_id")) or None
    modified_by = normalize_text(raw_member.get("modified_by")).lower() or None
    return ExpressionClusterMemberResponse(
        id=expression_id,
        situation=normalize_text(raw_member.get("situation")),
        style=normalize_text(raw_member.get("style")),
        count=int(raw_member.get("count") or 0),
        chat_id=chat_id,
        chat_name=get_chat_name(chat_id) if chat_id else None,
        checked=bool(raw_member.get("checked", False)),
        modified_by=modified_by,
    )


def expression_cluster_summary_to_response(raw_cluster: dict[str, Any]) -> ExpressionClusterSummaryResponse:
    """将索引中的表达聚类摘要转换为 WebUI 响应。"""

    return ExpressionClusterSummaryResponse(
        embedding_profile_marker=normalize_text(raw_cluster.get("embedding_profile_marker")),
        cluster_id=int(raw_cluster.get("cluster_id") or 0),
        size=int(raw_cluster.get("size") or 0),
        members=[
            expression_cluster_member_to_response(raw_member)
            for raw_member in raw_cluster.get("members") or []
            if isinstance(raw_member, dict)
        ],
    )


def get_cluster_summaries(payload: dict[str, Any]) -> List[ExpressionClusterSummaryResponse]:
    """读取并排序表达聚类摘要。"""

    clusters = [
        expression_cluster_summary_to_response(raw_cluster)
        for raw_cluster in payload.get("clusters") or []
        if isinstance(raw_cluster, dict)
    ]
    return sorted(clusters, key=lambda item: (-item.size, item.embedding_profile_marker, item.cluster_id))


def find_cluster_summary(
    clusters: List[ExpressionClusterSummaryResponse],
    *,
    cluster_id: int,
    profile_marker: Optional[str],
) -> Optional[ExpressionClusterSummaryResponse]:
    """定位指定表达聚类摘要。"""

    normalized_profile_marker = normalize_text(profile_marker)
    for cluster in clusters:
        if cluster.cluster_id != cluster_id:
            continue
        if normalized_profile_marker and cluster.embedding_profile_marker != normalized_profile_marker:
            continue
        return cluster
    return None

def apply_review_filter(statement: Any, filter_type: str) -> Any:
    """按审核状态过滤表达方式查询。"""
    if filter_type == "unchecked":
        return statement.where(col(Expression.checked).is_(False))
    if filter_type == "passed":
        return statement.where(col(Expression.checked).is_(True))
    if filter_type == "all":
        return statement
    return statement.where(col(Expression.id).is_(None))


def count_expressions(session: Any, statement: Any) -> int:
    """统计表达方式查询结果数量。"""
    return int(session.exec(select(func.count()).select_from(statement.subquery())).one() or 0)


def build_chat_info(chat_id: str, db_session: Any, chat_session: Optional[ChatSession] = None) -> ChatInfo:
    """根据聊天流 ID 构建 WebUI 展示用的聊天信息。"""

    use_expression, enable_learning = ExpressionConfigUtils.get_expression_config_for_chat(chat_id)
    return ChatInfo(
        chat_id=chat_id,
        chat_name=get_chat_name(chat_id, db_session),
        platform=chat_session.platform if chat_session else None,
        is_group=bool(chat_session and chat_session.group_id),
        use_expression=use_expression,
        enable_learning=enable_learning,
    )
