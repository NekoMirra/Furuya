"""表达方式聊天/分组/聚类相关路由。"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

import json
import random
import sqlite3
import uuid

from fastapi import Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import case, func
from sqlmodel import col, delete, select

from src.chat.replyer.expression_vector_index import normalize_text, resolve_project_path
from src.common.database.database_model import ChatSession, Expression, Messages, ModifiedBy
from src.common.utils.utils_config import ChatConfigUtils, ExpressionConfigUtils
from src.learners.expression_review_store import (
    append_manual_rescue_log,
    get_ai_review_log,
    get_recent_ai_review_logs,
)

from .common import (
    EXCLUDE_IDS_QUERY,
    EXPRESSION_CHAT_IDS_QUERY,
    LEGACY_EXPRESSION_IMPORT_FILE,
    LEGACY_IMPORT_UPLOAD_DIR,
    LOGGED_INVALID_EXPRESSION_SESSION_IDS,
    _chat_manager,
    get_db_session,
    global_config,
    logger,
    router,
)
from .helpers import (
    apply_expression_list_review_filter,
    apply_review_filter,
    apply_valid_expression_session_scope,
    build_chat_info,
    build_legacy_preview,
    cleanup_legacy_db_upload,
    connect_legacy_sqlite,
    count_expressions,
    decode_expression_session_id,
    expression_cluster_member_to_response,
    expression_cluster_summary_to_response,
    expression_to_export_item,
    expression_to_response,
    find_cluster_summary,
    get_chat_name,
    get_chat_names_batch,
    get_cluster_summaries,
    get_configured_platform_accounts,
    get_expression_session_ids,
    get_legacy_upload_path,
    get_visible_expression_chat_ids,
    is_current_account_session,
    is_global_expression_group_marker,
    load_legacy_chat_streams,
    load_legacy_expressions,
    normalize_legacy_bool,
    normalize_legacy_content_list,
    normalize_legacy_datetime,
    normalize_legacy_int,
    parse_export_datetime,
    parse_modified_by,
    parse_optional_int,
    parse_review_log_datetime,
    read_expression_vector_index_payload,
    require_existing_chat_id,
    require_non_empty_chat_id,
    resolve_legacy_group_preview,
    review_log_to_response,
    save_legacy_db_upload,
    select_legacy_import_matched_sessions,
)
from .schemas import (
    BatchDeleteRequest,
    BatchReviewItem,
    BatchReviewRequest,
    BatchReviewResponse,
    BatchReviewResultItem,
    ChatInfo,
    ChatListResponse,
    ExpressionClearRequest,
    ExpressionClearResponse,
    ExpressionClusterListResponse,
    ExpressionClusterMemberListResponse,
    ExpressionClusterMemberResponse,
    ExpressionClusterSummaryResponse,
    ExpressionCreateRequest,
    ExpressionCreateResponse,
    ExpressionDeleteResponse,
    ExpressionDetailResponse,
    ExpressionExportItem,
    ExpressionExportRequest,
    ExpressionExportResponse,
    ExpressionGroupInfo,
    ExpressionGroupListResponse,
    ExpressionImportRequest,
    ExpressionImportResponse,
    ExpressionListResponse,
    ExpressionResponse,
    ExpressionReviewLogApproveResponse,
    ExpressionReviewLogListResponse,
    ExpressionReviewLogResponse,
    ExpressionReviewStatusRequest,
    ExpressionUpdateRequest,
    ExpressionUpdateResponse,
    LegacyExpressionGroupPreview,
    LegacyExpressionImportMapping,
    LegacyExpressionImportPreviewRequest,
    LegacyExpressionImportPreviewResponse,
    LegacyExpressionImportRequest,
    LegacyExpressionImportResponse,
    LegacyExpressionMatchOption,
    ReviewListResponse,
    ReviewStatsResponse,
)

@router.get("/chats", response_model=ChatListResponse)
async def get_chat_list(
    include_legacy: bool = Query(False, description="是否显示旧格式/非当前账号的表达方式聊天流"),
) -> ChatListResponse:
    """获取所有聊天列表。

    Returns:
        ChatListResponse: 可用于下拉选择的聊天列表。
    """
    try:
        chat_by_id: Dict[str, ChatInfo] = {}
        with get_db_session() as session:
            expression_chat_ids = get_visible_expression_chat_ids(session, include_legacy)
            for session_id in expression_chat_ids:
                chat_session = session.exec(select(ChatSession).where(col(ChatSession.session_id) == session_id)).first()
                chat_by_id[session_id] = build_chat_info(session_id, session, chat_session)

        # 按名称排序
        chat_list = list(chat_by_id.values())
        chat_list.sort(key=lambda x: x.chat_name)

        return ChatListResponse(success=True, data=chat_list)

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("获取聊天列表失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"获取聊天列表失败: {str(e)}") from e

@router.get("/chat-targets", response_model=ChatListResponse)
async def get_chat_targets(
    include_legacy: bool = Query(False, description="是否显示旧格式/非当前账号的聊天流"),
) -> ChatListResponse:
    """获取可作为导入目标的全部已知聊天流。"""

    try:
        chat_by_id: Dict[str, ChatInfo] = {}
        with get_db_session() as session:
            for chat_session in session.exec(select(ChatSession)).all():
                if not include_legacy and not is_current_account_session(chat_session):
                    continue
                chat_by_id[chat_session.session_id] = build_chat_info(
                    chat_session.session_id,
                    session,
                    chat_session,
                )

        chat_list = list(chat_by_id.values())
        chat_list.sort(key=lambda item: item.chat_name)
        return ChatListResponse(success=True, data=chat_list)

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("获取导入目标聊天流失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"获取导入目标聊天流失败: {str(e)}") from e

@router.get("/groups", response_model=ExpressionGroupListResponse)
async def get_expression_groups(
    include_legacy: bool = Query(False, description="是否显示旧格式/非当前账号的表达方式"),
) -> ExpressionGroupListResponse:
    """获取已解析的表达共享组。"""
    try:
        groups: List[ExpressionGroupInfo] = []
        with get_db_session() as session:
            all_expression_chat_ids = get_visible_expression_chat_ids(session, include_legacy)
            for index, expression_group in enumerate(global_config.expression.expression_groups):
                chat_ids: set[str] = set()
                is_global = False

                for target_item in expression_group.targets:
                    platform = str(target_item.platform or "").strip()
                    item_id = str(target_item.item_id or "").strip()
                    if not platform and not item_id:
                        continue
                    if is_global_expression_group_marker(platform, item_id):
                        is_global = True
                    chat_ids.update(ChatConfigUtils.get_target_session_ids_with_wildcards(target_item))

                if not expression_group.targets:
                    is_global = True

                resolved_chat_ids = sorted(all_expression_chat_ids if is_global else chat_ids & all_expression_chat_ids)
                members = [build_chat_info(chat_id, session) for chat_id in resolved_chat_ids]
                groups.append(
                    ExpressionGroupInfo(
                        index=index,
                        name=f"共享组 {index + 1}",
                        chat_ids=resolved_chat_ids,
                        members=members,
                        is_global=is_global,
                    )
                )

        return ExpressionGroupListResponse(success=True, data=groups)

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("获取表达共享组失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"获取表达共享组失败: {str(e)}") from e

@router.get("/clusters", response_model=ExpressionClusterListResponse)
async def get_expression_clusters() -> ExpressionClusterListResponse:
    """获取表达向量聚类摘要。"""

    try:
        index_path, payload = read_expression_vector_index_payload()
        if payload is None:
            return ExpressionClusterListResponse(index_exists=False, index_path=str(index_path))

        return ExpressionClusterListResponse(
            index_exists=True,
            index_path=str(index_path),
            generated_at=normalize_text(payload.get("generated_at")) or None,
            updated_at=normalize_text(payload.get("updated_at")) or None,
            embedding_model=normalize_text(payload.get("embedding_model")) or None,
            embedding_dimension=int(payload.get("embedding_dimension") or 0) or None,
            sample_count=int(payload.get("sample_count") or 0),
            clusters=get_cluster_summaries(payload),
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("获取表达聚类失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"获取表达聚类失败: {str(e)}") from e


@router.get("/clusters/{cluster_id}/members", response_model=ExpressionClusterMemberListResponse)
async def get_expression_cluster_members(
    cluster_id: int,
    profile_marker: Optional[str] = Query(None, description="embedding profile marker"),
) -> ExpressionClusterMemberListResponse:
    """获取指定表达聚类的完整成员列表。"""

    try:
        _, payload = read_expression_vector_index_payload()
        if payload is None:
            return ExpressionClusterMemberListResponse(cluster=None, data=[])

        clusters = get_cluster_summaries(payload)
        cluster = find_cluster_summary(clusters, cluster_id=cluster_id, profile_marker=profile_marker)
        if cluster is None:
            raise HTTPException(status_code=404, detail=f"未找到表达聚类: {cluster_id}")

        members: List[ExpressionClusterMemberResponse] = []
        for raw_expression in payload.get("expressions") or []:
            if not isinstance(raw_expression, dict):
                continue
            if int(raw_expression.get("cluster_id") or 0) != cluster_id:
                continue
            raw_profile_marker = normalize_text(raw_expression.get("embedding_profile_marker"))
            if cluster.embedding_profile_marker and raw_profile_marker != cluster.embedding_profile_marker:
                continue
            members.append(expression_cluster_member_to_response(raw_expression))
        members.sort(key=lambda item: (-item.count, item.id))

        return ExpressionClusterMemberListResponse(cluster=cluster, data=members)

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("获取表达聚类成员失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"获取表达聚类成员失败: {str(e)}") from e
