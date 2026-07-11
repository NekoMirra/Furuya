"""表达方式统计与审核路由。"""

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

@router.get("/stats/summary")
async def get_expression_stats(
    include_legacy: bool = Query(False, description="是否显示旧格式/非当前账号的表达方式"),
) -> Dict[str, Any]:
    """获取表达方式统计数据。

    Returns:
        Dict[str, Any]: 表达方式数量、近期新增和聊天分布统计。
    """
    try:
        with get_db_session() as session:
            visible_chat_ids = get_visible_expression_chat_ids(session, include_legacy)
            total_statement = select(Expression.id)
            if not include_legacy:
                total_statement = total_statement.where(col(Expression.session_id).in_(visible_chat_ids))
            else:
                total_statement = apply_valid_expression_session_scope(total_statement, visible_chat_ids)
            total = count_expressions(session, total_statement)

            chat_stats_statement = (
                select(Expression.session_id, func.count())
                .where(col(Expression.session_id).is_not(None))
                .group_by(col(Expression.session_id))
            )
            chat_stats_statement = chat_stats_statement.where(col(Expression.session_id).in_(visible_chat_ids))
            chat_stats = {chat_id: count for chat_id, count in session.exec(chat_stats_statement).all() if chat_id}

            seven_days_ago = datetime.now() - timedelta(days=7)
            recent_statement = (
                select(func.count())
                .select_from(Expression)
                .where(col(Expression.create_time).is_not(None), col(Expression.create_time) >= seven_days_ago)
            )
            if not include_legacy:
                recent_statement = recent_statement.where(col(Expression.session_id).in_(visible_chat_ids))
            else:
                recent_statement = apply_valid_expression_session_scope(recent_statement, visible_chat_ids)
            recent = session.exec(recent_statement).one()

        return {
            "success": True,
            "data": {
                "total": total,
                "recent_7days": recent,
                "chat_count": len(chat_stats),
                "top_chats": dict(sorted(chat_stats.items(), key=lambda x: x[1], reverse=True)[:10]),
            },
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("获取统计数据失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"获取统计数据失败: {str(e)}") from e

@router.get("/review/stats", response_model=ReviewStatsResponse)
async def get_review_stats() -> ReviewStatsResponse:
    """获取审核统计数据。

    Returns:
        ReviewStatsResponse: 审核统计数据。
    """
    try:
        with get_db_session() as session:
            total = count_expressions(session, select(Expression.id))
            unchecked = count_expressions(session, apply_review_filter(select(Expression.id), "unchecked"))
            passed = count_expressions(session, apply_review_filter(select(Expression.id), "passed"))
            ai_checked = count_expressions(
                session,
                select(Expression.id).where(
                    col(Expression.checked).is_(True),
                    col(Expression.modified_by) == ModifiedBy.AI,
                ),
            )
            user_checked = count_expressions(
                session,
                select(Expression.id).where(
                    col(Expression.checked).is_(True),
                    col(Expression.modified_by) == ModifiedBy.USER,
                ),
            )

        return ReviewStatsResponse(
            total=total,
            unchecked=unchecked,
            passed=passed,
            ai_checked=ai_checked,
            user_checked=user_checked,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("获取审核统计失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"获取审核统计失败: {str(e)}") from e

@router.get("/review/list", response_model=ReviewListResponse)
async def get_review_list(
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页数量"),
    filter_type: str = Query("unchecked", description="筛选类型: unchecked/passed/all"),
    order: str = Query("latest", description="排序方式: latest/random"),
    search: Optional[str] = Query(None, description="搜索关键词"),
    chat_id: Optional[str] = Query(None, description="聊天ID筛选"),
    exclude_ids: Optional[List[int]] = EXCLUDE_IDS_QUERY,
) -> ReviewListResponse:
    """获取待审核或已审核的表达方式列表。

    Args:
        page: 页码。
        page_size: 每页数量。
        filter_type: 筛选类型，可选 unchecked、passed 或 all。
        order: 排序方式，可选 latest 或 random。
        search: 搜索关键词。
        chat_id: 聊天 ID 筛选条件。
        exclude_ids: 需要排除的表达方式 ID。

    Returns:
        ReviewListResponse: 审核列表响应。
    """
    try:
        statement = apply_review_filter(select(Expression), filter_type)
        # all 不需要额外过滤

        # 搜索过滤
        if search:
            statement = statement.where(
                (col(Expression.situation).contains(search)) | (col(Expression.style).contains(search))
            )

        # 聊天ID过滤
        if chat_id:
            statement = statement.where(col(Expression.session_id) == chat_id)

        if exclude_ids:
            statement = statement.where(~col(Expression.id).in_(exclude_ids))

        if order != "random":
            # 排序：创建时间倒序
            statement = statement.order_by(
                case((col(Expression.create_time).is_(None), 1), else_=0),
                col(Expression.create_time).desc(),
            )

        with get_db_session() as session:
            count_statement = apply_review_filter(select(Expression.id), filter_type)
            if search:
                count_statement = count_statement.where(
                    (col(Expression.situation).contains(search)) | (col(Expression.style).contains(search))
                )
            if chat_id:
                count_statement = count_statement.where(col(Expression.session_id) == chat_id)
            if exclude_ids:
                count_statement = count_statement.where(~col(Expression.id).in_(exclude_ids))
            total = count_expressions(session, count_statement)

            offset = (
                random.randint(0, max(total - page_size, 0))
                if order == "random" and total > 0
                else (page - 1) * page_size
            )
            if order == "random":
                statement = statement.order_by(col(Expression.id))
            statement = statement.offset(offset).limit(page_size)

            expressions = session.exec(statement).all()
            data = [expression_to_response(expr, session) for expr in expressions]

        return ReviewListResponse(
            success=True,
            total=total,
            page=page,
            page_size=page_size,
            data=data,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("获取审核列表失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"获取审核列表失败: {str(e)}") from e

@router.get("/review/logs", response_model=ExpressionReviewLogListResponse)
async def get_expression_review_logs(
    limit: int = Query(50, ge=1, le=200, description="返回最近多少条 AI 审核记录"),
    passed: Optional[bool] = Query(None, description="按 AI 审核是否通过筛选"),
    chat_id: Optional[str] = Query(None, description="按聊天流 ID 筛选"),
) -> ExpressionReviewLogListResponse:
    """查看最近的表达方式 AI 审核记录。"""

    try:
        normalized_chat_id = str(chat_id or "").strip() or None
        log_entries = get_recent_ai_review_logs(limit=limit, passed=passed, session_id=normalized_chat_id)
        with get_db_session() as session:
            data = [review_log_to_response(entry, session) for entry in log_entries]
        return ExpressionReviewLogListResponse(total=len(data), data=data)

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("获取表达方式 AI 审核日志失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"获取表达方式 AI 审核日志失败: {str(e)}") from e


@router.post("/review/logs/{review_log_id}/approve", response_model=ExpressionReviewLogApproveResponse)
async def approve_expression_review_log(review_log_id: str) -> ExpressionReviewLogApproveResponse:
    """将 AI 审核日志中的表达方式设为人工审核通过，必要时从日志恢复记录。"""

    try:
        review_log = get_ai_review_log(review_log_id)
        if not review_log:
            raise HTTPException(status_code=404, detail=f"未找到审核日志: {review_log_id}")

        session_id = require_non_empty_chat_id(review_log.get("session_id"))
        situation = str(review_log.get("situation") or "").strip()
        style = str(review_log.get("style") or "").strip()
        if not situation or not style:
            raise HTTPException(status_code=400, detail="审核日志缺少表达方式内容，无法恢复")

        current_time = datetime.now()
        expression_id = parse_optional_int(review_log.get("expression_id"))
        created = False

        with get_db_session() as session:
            db_expression = None
            if expression_id is not None:
                db_expression = session.exec(select(Expression).where(col(Expression.id) == expression_id).limit(1)).first()

            if db_expression is None:
                db_expression = session.exec(
                    select(Expression)
                    .where(
                        col(Expression.session_id) == session_id,
                        col(Expression.situation) == situation,
                        col(Expression.style) == style,
                    )
                    .limit(1)
                ).first()

            if db_expression is None:
                db_expression = Expression(
                    situation=situation,
                    style=style,
                    content_list=json.dumps([situation], ensure_ascii=False),
                    count=1,
                    last_active_time=current_time,
                    create_time=current_time,
                    session_id=session_id,
                    checked=True,
                    modified_by=ModifiedBy.USER,
                )
                created = True
            else:
                db_expression.checked = True
                db_expression.modified_by = ModifiedBy.USER
                db_expression.last_active_time = current_time

            session.add(db_expression)
            session.flush()
            session.refresh(db_expression)
            restored_expression_id = db_expression.id
            data = expression_to_response(db_expression, session)

        if restored_expression_id is None:
            raise HTTPException(status_code=500, detail="表达方式恢复后缺少 ID")

        append_manual_rescue_log(review_log_id=review_log_id, expression_id=restored_expression_id)
        message = "已从 AI 审核日志救回表达方式并设为人工通过" if created else "已设为人工审核通过"
        logger.info(
            f"表达方式审核日志已人工通过: review_log_id={review_log_id}, "
            f"expression_id={restored_expression_id}, session_id={session_id}"
        )
        return ExpressionReviewLogApproveResponse(message=message, data=data)

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("从表达方式 AI 审核日志恢复失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"从表达方式 AI 审核日志恢复失败: {str(e)}") from e


@router.post("/review/batch", response_model=BatchReviewResponse)
async def batch_review_expressions(
    request: BatchReviewRequest,
) -> BatchReviewResponse:
    """批量审核表达方式。

    Args:
        request: 批量审核请求。

    Returns:
        BatchReviewResponse: 每条表达方式的审核结果。
    """
    try:
        if not request.items:
            raise HTTPException(status_code=400, detail="未提供要审核的表达方式")

        results = []
        succeeded = 0
        failed = 0

        for item in request.items:
            try:
                with get_db_session() as session:
                    expression = session.exec(select(Expression).where(col(Expression.id) == item.id).limit(1)).first()

                if not expression:
                    results.append(
                        BatchReviewResultItem(id=item.id, success=False, message=f"未找到 ID 为 {item.id} 的表达方式")
                    )
                    failed += 1
                    continue

                # 更新状态
                with get_db_session() as session:
                    db_expression = session.exec(
                        select(Expression).where(col(Expression.id) == item.id).limit(1)
                    ).first()
                    if not db_expression:
                        results.append(
                            BatchReviewResultItem(
                                id=item.id, success=False, message=f"未找到 ID 为 {item.id} 的表达方式"
                            )
                        )
                        failed += 1
                        continue
                    if not item.approved:
                        session.exec(delete(Expression).where(col(Expression.id) == item.id))
                    else:
                        db_expression.checked = True
                        db_expression.modified_by = ModifiedBy.USER
                        db_expression.last_active_time = datetime.now()
                        session.add(db_expression)

                results.append(
                    BatchReviewResultItem(id=item.id, success=True, message="通过" if item.approved else "拒绝并删除")
                )
                succeeded += 1

            except Exception as e:
                results.append(BatchReviewResultItem(id=item.id, success=False, message=str(e)))
                failed += 1

        logger.info("批量审核完成: 成功 {succeeded}, 失败 {failed}", succeeded=succeeded, failed=failed)

        return BatchReviewResponse(
            success=True, total=len(request.items), succeeded=succeeded, failed=failed, results=results
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("批量审核失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"批量审核失败: {str(e)}") from e
