"""表达方式列表/导入导出/CRUD 路由。"""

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

@router.get("/list", response_model=ExpressionListResponse)
async def get_expression_list(
    page: int = Query(1, ge=1, description="页码"),
    page_size: int = Query(20, ge=1, le=100, description="每页数量"),
    search: Optional[str] = Query(None, description="搜索关键词"),
    chat_id: Optional[str] = Query(None, description="聊天ID筛选"),
    chat_ids: Optional[List[str]] = EXPRESSION_CHAT_IDS_QUERY,
    review_filter: str = Query("all", description="表达方式筛选: all/user_checked/unchecked"),
    sort_by: str = Query("time", description="表达方式排序: time"),
    include_legacy: bool = Query(False, description="是否显示旧格式/非当前账号的表达方式"),
) -> ExpressionListResponse:
    """获取表达方式列表。

    Args:
        page: 页码，从 1 开始。
        page_size: 每页数量，范围为 1-100。
        search: 搜索关键词，用于匹配情景和风格。
        chat_id: 聊天 ID 筛选条件。

    Returns:
        ExpressionListResponse: 分页后的表达方式列表。
    """
    try:
        # 构建查询
        if sort_by != "time":
            raise HTTPException(status_code=400, detail=f"不支持的表达方式排序: {sort_by}")

        visible_chat_ids: set[str] = set()
        valid_expression_chat_ids: set[str] = set()
        with get_db_session() as filter_session:
            if include_legacy:
                valid_expression_chat_ids = get_expression_session_ids(filter_session)
            else:
                visible_chat_ids = get_visible_expression_chat_ids(filter_session, include_legacy=False)
        if not include_legacy:
            if chat_id:
                if chat_id not in visible_chat_ids:
                    return ExpressionListResponse(success=True, total=0, page=page, page_size=page_size, data=[])
            elif chat_ids:
                chat_ids = [item for item in chat_ids if item in visible_chat_ids]
                if not chat_ids:
                    return ExpressionListResponse(success=True, total=0, page=page, page_size=page_size, data=[])
            elif not visible_chat_ids:
                return ExpressionListResponse(success=True, total=0, page=page, page_size=page_size, data=[])

        statement = select(Expression)

        # 搜索过滤
        if search:
            statement = statement.where(
                (col(Expression.situation).contains(search)) | (col(Expression.style).contains(search))
            )

        # 聊天ID过滤
        if chat_id:
            statement = statement.where(col(Expression.session_id) == chat_id)
        elif chat_ids:
            statement = statement.where(col(Expression.session_id).in_(chat_ids))
        elif not include_legacy:
            statement = statement.where(col(Expression.session_id).in_(visible_chat_ids))
        else:
            statement = apply_valid_expression_session_scope(statement, valid_expression_chat_ids)

        statement = apply_expression_list_review_filter(statement, review_filter)

        # 排序：最后活跃时间倒序（NULL 值放在最后）
        statement = statement.order_by(
            case((col(Expression.last_active_time).is_(None), 1), else_=0),
            col(Expression.last_active_time).desc(),
        )

        offset = (page - 1) * page_size
        statement = statement.offset(offset).limit(page_size)

        with get_db_session() as session:
            expressions = session.exec(statement).all()

            count_statement = select(Expression.id)
            if search:
                count_statement = count_statement.where(
                    (col(Expression.situation).contains(search)) | (col(Expression.style).contains(search))
                )
            if chat_id:
                count_statement = count_statement.where(col(Expression.session_id) == chat_id)
            elif chat_ids:
                count_statement = count_statement.where(col(Expression.session_id).in_(chat_ids))
            elif not include_legacy:
                count_statement = count_statement.where(col(Expression.session_id).in_(visible_chat_ids))
            else:
                count_statement = apply_valid_expression_session_scope(count_statement, valid_expression_chat_ids)
            count_statement = apply_expression_list_review_filter(count_statement, review_filter)
            total = count_expressions(session, count_statement)
            data = [expression_to_response(expr, session) for expr in expressions]

        return ExpressionListResponse(success=True, total=total, page=page, page_size=page_size, data=data)

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("获取表达方式列表失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"获取表达方式列表失败: {str(e)}") from e


@router.post("/export", response_model=ExpressionExportResponse)
async def export_expressions(request: ExpressionExportRequest) -> ExpressionExportResponse:
    """按单个聊天流导出表达方式，导出内容不包含 session_id。"""

    try:
        chat_id = require_non_empty_chat_id(request.chat_id)

        statement = select(Expression).where(col(Expression.session_id) == chat_id)
        if request.ids:
            statement = statement.where(col(Expression.id).in_(request.ids))
        statement = statement.order_by(
            case((col(Expression.last_active_time).is_(None), 1), else_=0),
            col(Expression.last_active_time).desc(),
        )

        with get_db_session() as session:
            expressions = session.exec(statement).all()
            if request.ids and len(expressions) != len(set(request.ids)):
                found_ids = {expression.id for expression in expressions}
                missing_ids = sorted(set(request.ids) - found_ids)
                raise HTTPException(status_code=400, detail=f"部分表达方式不属于该聊天或不存在: {missing_ids}")

            items = [expression_to_export_item(expression) for expression in expressions]
            chat_name = get_chat_name(chat_id, session)

        return ExpressionExportResponse(
            exported_at=datetime.now().isoformat(),
            source_chat_name=chat_name,
            count=len(items),
            expressions=items,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("导出表达方式失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"导出表达方式失败: {str(e)}") from e


@router.post("/import", response_model=ExpressionImportResponse)
async def import_expressions(request: ExpressionImportRequest) -> ExpressionImportResponse:
    """将表达方式 JSON 导入到指定聊天流。"""

    try:
        chat_id = require_existing_chat_id(request.chat_id)
        if not request.expressions:
            raise HTTPException(status_code=400, detail="导入文件中没有表达方式")

        imported_count = 0
        skipped_count = 0
        failed_count = 0

        with get_db_session() as session:
            existing_pairs = {
                (situation, style)
                for situation, style in session.exec(
                    select(Expression.situation, Expression.style).where(col(Expression.session_id) == chat_id)
                ).all()
            }

            for item in request.expressions:
                situation = item.situation.strip()
                style = item.style.strip()
                if not situation or not style:
                    failed_count += 1
                    continue

                dedupe_key = (situation, style)
                if dedupe_key in existing_pairs:
                    skipped_count += 1
                    continue

                expression = Expression(
                    situation=situation,
                    style=style,
                    content_list=item.content_list,
                    count=item.count,
                    last_active_time=parse_export_datetime(item.last_active_time),
                    create_time=parse_export_datetime(item.create_time),
                    session_id=chat_id,
                    checked=item.checked,
                    modified_by=parse_modified_by(item.modified_by),
                )
                session.add(expression)
                existing_pairs.add(dedupe_key)
                imported_count += 1

        logger.info(
            f"导入表达方式完成: chat_id={chat_id}, imported={imported_count}, "
            f"skipped={skipped_count}, failed={failed_count}"
        )
        return ExpressionImportResponse(
            message=f"导入完成：成功 {imported_count} 个，跳过 {skipped_count} 个，失败 {failed_count} 个",
            imported_count=imported_count,
            skipped_count=skipped_count,
            failed_count=failed_count,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("导入表达方式失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"导入表达方式失败: {str(e)}") from e


@router.post("/clear", response_model=ExpressionClearResponse)
async def clear_expressions(request: ExpressionClearRequest) -> ExpressionClearResponse:
    """清除指定聊天流下的全部表达方式，允许清除旧的无效 session_id 数据。"""

    try:
        chat_id = require_non_empty_chat_id(request.chat_id)
        with get_db_session() as session:
            existing_ids = list(session.exec(select(Expression.id).where(col(Expression.session_id) == chat_id)).all())
            if existing_ids:
                session.exec(delete(Expression).where(col(Expression.session_id) == chat_id))

        deleted_count = len(existing_ids)
        logger.info("清除聊天流表达方式完成: chat_id={chat_id}, deleted={deleted_count}", chat_id=chat_id, deleted_count=deleted_count)
        return ExpressionClearResponse(message=f"成功清除 {deleted_count} 个表达方式", deleted_count=deleted_count)

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("清除表达方式失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"清除表达方式失败: {str(e)}") from e


@router.post("/legacy-import/preview", response_model=LegacyExpressionImportPreviewResponse)
async def preview_legacy_expression_import(
    request: LegacyExpressionImportPreviewRequest,
) -> LegacyExpressionImportPreviewResponse:
    """预览旧版数据库表达方式导入分组。"""

    try:
        return build_legacy_preview(request.db_path)
    except HTTPException:
        raise
    except sqlite3.Error as e:
        logger.exception("读取旧版表达方式数据库失败: {e}", e=e)
        raise HTTPException(status_code=400, detail=f"读取旧版表达方式数据库失败: {str(e)}") from e
    except Exception as e:
        logger.exception("预览旧版表达方式导入失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"预览旧版表达方式导入失败: {str(e)}") from e


@router.post("/legacy-import/preview-file", response_model=LegacyExpressionImportPreviewResponse)
async def preview_legacy_expression_import_file(
    file: UploadFile = LEGACY_EXPRESSION_IMPORT_FILE,
) -> LegacyExpressionImportPreviewResponse:
    """上传旧版数据库文件并预览表达方式导入分组。"""

    try:
        db_path = await save_legacy_db_upload(file)
        return build_legacy_preview(str(db_path))
    except HTTPException:
        raise
    except sqlite3.Error as e:
        logger.exception("读取上传的旧版表达方式数据库失败: {e}", e=e)
        raise HTTPException(status_code=400, detail=f"读取上传的旧版表达方式数据库失败: {str(e)}") from e
    except Exception as e:
        logger.exception("预览上传旧版表达方式导入失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"预览上传旧版表达方式导入失败: {str(e)}") from e


@router.post("/legacy-import/import", response_model=LegacyExpressionImportResponse)
async def import_legacy_expressions(request: LegacyExpressionImportRequest) -> LegacyExpressionImportResponse:
    """按预览后的映射从旧版数据库导入表达方式。"""

    try:
        mapping_by_old_chat_id: Dict[str, List[str]] = {}
        for mapping in request.mappings:
            target_chat_ids = mapping.target_chat_ids or ([mapping.target_chat_id] if mapping.target_chat_id else [])
            valid_target_chat_ids = []
            for target_chat_id in target_chat_ids:
                valid_chat_id = require_existing_chat_id(target_chat_id)
                if valid_chat_id not in valid_target_chat_ids:
                    valid_target_chat_ids.append(valid_chat_id)
            if valid_target_chat_ids:
                mapping_by_old_chat_id[mapping.old_chat_id] = valid_target_chat_ids
        if not mapping_by_old_chat_id:
            raise HTTPException(status_code=400, detail="没有可导入的聊天映射")

        with connect_legacy_sqlite(request.db_path) as connection:
            expression_rows, expression_columns = load_legacy_expressions(connection)

        imported_count = 0
        skipped_count = 0
        failed_count = 0
        ignored_old_chat_ids: set[str] = set()

        with get_db_session() as session:
            existing_pairs_by_chat: Dict[str, set[tuple[str, str]]] = {}

            for row in expression_rows:
                old_chat_id = get_legacy_row_chat_id(row, expression_columns)
                target_chat_ids = mapping_by_old_chat_id.get(old_chat_id)
                if not target_chat_ids:
                    if old_chat_id:
                        ignored_old_chat_ids.add(old_chat_id)
                    continue

                situation = str(row["situation"] or "").strip()
                style = str(row["style"] or "").strip()
                if not situation or not style:
                    failed_count += 1
                    continue

                legacy_checked = normalize_legacy_bool(row["checked"] if "checked" in expression_columns else None)
                legacy_rejected = normalize_legacy_bool(row["rejected"] if "rejected" in expression_columns else None)
                if legacy_checked and legacy_rejected:
                    skipped_count += 1
                    continue

                dedupe_key = (situation, style)
                for target_chat_id in target_chat_ids:
                    if target_chat_id not in existing_pairs_by_chat:
                        existing_pairs_by_chat[target_chat_id] = {
                            (existing_situation, existing_style)
                            for existing_situation, existing_style in session.exec(
                                select(Expression.situation, Expression.style).where(
                                    col(Expression.session_id) == target_chat_id
                                )
                            ).all()
                        }

                    if dedupe_key in existing_pairs_by_chat[target_chat_id]:
                        skipped_count += 1
                        continue

                    expression = Expression(
                        situation=situation,
                        style=style,
                        content_list=normalize_legacy_content_list(
                            row["content_list"] if "content_list" in expression_columns else None
                        ),
                        count=normalize_legacy_int(row["count"] if "count" in expression_columns else None),
                        last_active_time=normalize_legacy_datetime(
                            row["last_active_time"] if "last_active_time" in expression_columns else None
                        ),
                        create_time=normalize_legacy_datetime(
                            row["create_date"] if "create_date" in expression_columns else None
                        ),
                        session_id=target_chat_id,
                        checked=legacy_checked,
                        modified_by=parse_modified_by(
                            str(row["modified_by"]) if "modified_by" in expression_columns and row["modified_by"] else None
                        ),
                    )
                    session.add(expression)
                    existing_pairs_by_chat[target_chat_id].add(dedupe_key)
                    imported_count += 1

        message = (
            f"旧版导入完成：成功 {imported_count} 个，跳过 {skipped_count} 个，"
            f"失败 {failed_count} 个，未导入分组 {len(ignored_old_chat_ids)} 个"
        )
        logger.info(message)
        cleanup_legacy_db_upload(request.db_path)
        return LegacyExpressionImportResponse(
            message=message,
            imported_count=imported_count,
            skipped_count=skipped_count,
            failed_count=failed_count,
            ignored_group_count=len(ignored_old_chat_ids),
        )

    except HTTPException:
        raise
    except sqlite3.Error as e:
        logger.exception("读取旧版表达方式数据库失败: {e}", e=e)
        raise HTTPException(status_code=400, detail=f"读取旧版表达方式数据库失败: {str(e)}") from e
    except Exception as e:
        logger.exception("导入旧版表达方式失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"导入旧版表达方式失败: {str(e)}") from e

@router.get("/{expression_id}", response_model=ExpressionDetailResponse)
async def get_expression_detail(expression_id: int) -> ExpressionDetailResponse:
    """获取表达方式详细信息。

    Args:
        expression_id: 表达方式 ID。

    Returns:
        ExpressionDetailResponse: 指定表达方式的详细信息。
    """
    try:
        with get_db_session() as session:
            statement = select(Expression).where(col(Expression.id) == expression_id).limit(1)
            expression = session.exec(statement).first()

            if not expression:
                raise HTTPException(status_code=404, detail=f"未找到 ID 为 {expression_id} 的表达方式")

            data = expression_to_response(expression, session)

        return ExpressionDetailResponse(success=True, data=data)

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("获取表达方式详情失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"获取表达方式详情失败: {str(e)}") from e


@router.post("/", response_model=ExpressionCreateResponse)
async def create_expression(
    request: ExpressionCreateRequest,
) -> ExpressionCreateResponse:
    """创建新的表达方式。

    Args:
        request: 创建表达方式所需的请求数据。

    Returns:
        ExpressionCreateResponse: 创建结果和新表达方式数据。
    """
    try:
        current_time = datetime.now()
        chat_id = require_existing_chat_id(request.chat_id)

        # 创建表达方式
        with get_db_session() as session:
            expression = Expression(
                situation=request.situation,
                style=request.style,
                content_list="[]",
                count=0,
                last_active_time=current_time,
                create_time=current_time,
                session_id=chat_id,
            )
            session.add(expression)
            session.flush()
            expression_id = expression.id
            data = expression_to_response(expression, session)

        logger.info("表达方式已创建: ID={expression_id}, situation={request_situation}", expression_id=expression_id, request_situation=request.situation)

        return ExpressionCreateResponse(success=True, message="表达方式创建成功", data=data)

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("创建表达方式失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"创建表达方式失败: {str(e)}") from e


@router.patch("/{expression_id}", response_model=ExpressionUpdateResponse)
async def update_expression(
    expression_id: int,
    request: ExpressionUpdateRequest,
) -> ExpressionUpdateResponse:
    """增量更新表达方式。

    Args:
        expression_id: 表达方式 ID。
        request: 只包含需要更新字段的请求数据。

    Returns:
        ExpressionUpdateResponse: 更新结果和更新后的表达方式数据。
    """
    try:
        # 只更新提供的字段
        update_data = request.model_dump(exclude_unset=True)

        # 映射 API 字段名到数据库字段名
        if "chat_id" in update_data:
            update_data["session_id"] = require_existing_chat_id(update_data.pop("chat_id"))

        if not update_data:
            raise HTTPException(status_code=400, detail="未提供任何需要更新的字段")

        # 更新最后活跃时间
        update_data["last_active_time"] = datetime.now()

        # 执行更新
        with get_db_session() as session:
            db_expression = session.exec(select(Expression).where(col(Expression.id) == expression_id).limit(1)).first()
            if not db_expression:
                raise HTTPException(status_code=404, detail=f"未找到 ID 为 {expression_id} 的表达方式")
            if "situation" in update_data:
                db_expression.situation = update_data["situation"]
            if "style" in update_data:
                db_expression.style = update_data["style"]
            if "session_id" in update_data:
                db_expression.session_id = update_data["session_id"]
            db_expression.last_active_time = update_data["last_active_time"]
            session.add(db_expression)
            data = expression_to_response(db_expression, session)

        logger.info(f"表达方式已更新: ID={expression_id}, 字段: {list(update_data.keys())}")

        return ExpressionUpdateResponse(success=True, message=f"成功更新 {len(update_data)} 个字段", data=data)

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("更新表达方式失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"更新表达方式失败: {str(e)}") from e


@router.patch("/{expression_id}/review-status", response_model=ExpressionUpdateResponse)
async def update_expression_review_status(
    expression_id: int,
    request: ExpressionReviewStatusRequest,
) -> ExpressionUpdateResponse:
    """切换表达方式的人工审核状态，不删除表达方式。"""

    try:
        with get_db_session() as session:
            db_expression = session.exec(select(Expression).where(col(Expression.id) == expression_id).limit(1)).first()
            if not db_expression:
                raise HTTPException(status_code=404, detail=f"未找到 ID 为 {expression_id} 的表达方式")

            db_expression.checked = request.approved
            db_expression.modified_by = ModifiedBy.USER if request.approved else None
            db_expression.last_active_time = datetime.now()
            session.add(db_expression)
            data = expression_to_response(db_expression, session)

        message = "已设为人工通过" if request.approved else "已设为拒绝"
        logger.info("表达方式审核状态已更新: ID={expression_id}, approved={request_approved}", expression_id=expression_id, request_approved=request.approved)
        return ExpressionUpdateResponse(success=True, message=message, data=data)

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("更新表达方式审核状态失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"更新表达方式审核状态失败: {str(e)}") from e


@router.delete("/{expression_id}", response_model=ExpressionDeleteResponse)
async def delete_expression(expression_id: int) -> ExpressionDeleteResponse:
    """删除表达方式。

    Args:
        expression_id: 表达方式 ID。

    Returns:
        ExpressionDeleteResponse: 删除结果。
    """
    try:
        with get_db_session() as session:
            statement = select(Expression).where(col(Expression.id) == expression_id).limit(1)
            expression = session.exec(statement).first()

            if not expression:
                raise HTTPException(status_code=404, detail=f"未找到 ID 为 {expression_id} 的表达方式")

            # 记录删除信息
            situation = expression.situation

            session.exec(delete(Expression).where(col(Expression.id) == expression_id))

        logger.info("表达方式已删除: ID={expression_id}, situation={situation}", expression_id=expression_id, situation=situation)

        return ExpressionDeleteResponse(success=True, message=f"成功删除表达方式: {situation}")

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("删除表达方式失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"删除表达方式失败: {str(e)}") from e

@router.post("/batch/delete", response_model=ExpressionDeleteResponse)
async def batch_delete_expressions(
    request: BatchDeleteRequest,
) -> ExpressionDeleteResponse:
    """批量删除表达方式。

    Args:
        request: 包含要删除表达方式 ID 列表的请求。

    Returns:
        ExpressionDeleteResponse: 批量删除结果。
    """
    try:
        if not request.ids:
            raise HTTPException(status_code=400, detail="未提供要删除的表达方式ID")

        # 查找所有要删除的表达方式
        with get_db_session() as session:
            statements = select(Expression.id).where(col(Expression.id).in_(request.ids))
            found_ids = list(session.exec(statements).all())

        # 检查是否有未找到的ID
        if not_found_ids := set(request.ids) - set(found_ids):
            logger.warning("部分表达方式未找到: {not_found_ids}", not_found_ids=not_found_ids)

        # 执行批量删除
        with get_db_session() as session:
            result = session.exec(delete(Expression).where(col(Expression.id).in_(found_ids)))
            deleted_count = result.rowcount or 0

        logger.info("批量删除了 {deleted_count} 个表达方式", deleted_count=deleted_count)

        return ExpressionDeleteResponse(success=True, message=f"成功删除 {deleted_count} 个表达方式")

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("批量删除表达方式失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"批量删除表达方式失败: {str(e)}") from e
