"""表达方式管理 API 请求/响应模型。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

class ExpressionResponse(BaseModel):
    """表达方式响应"""

    id: int
    situation: str
    style: str
    last_active_time: float
    chat_id: str
    chat_name: Optional[str] = None
    create_date: Optional[float]
    checked: bool
    modified_by: Optional[str] = None  # 'ai' 或 'user' 或 None


class ExpressionListResponse(BaseModel):
    """表达方式列表响应"""

    success: bool
    total: int
    page: int
    page_size: int
    data: List[ExpressionResponse]


class ExpressionDetailResponse(BaseModel):
    """表达方式详情响应"""

    success: bool
    data: ExpressionResponse


class ExpressionCreateRequest(BaseModel):
    """表达方式创建请求"""

    situation: str
    style: str
    chat_id: str


class ExpressionUpdateRequest(BaseModel):
    """表达方式更新请求"""

    situation: Optional[str] = None
    style: Optional[str] = None
    chat_id: Optional[str] = None


class ExpressionReviewStatusRequest(BaseModel):
    """表达方式列表行审核状态切换请求。"""

    approved: bool


class ExpressionUpdateResponse(BaseModel):
    """表达方式更新响应"""

    success: bool
    message: str
    data: Optional[ExpressionResponse] = None


class ExpressionDeleteResponse(BaseModel):
    """表达方式删除响应"""

    success: bool
    message: str


class ExpressionCreateResponse(BaseModel):
    """表达方式创建响应"""

    success: bool
    message: str
    data: ExpressionResponse


class ExpressionExportItem(BaseModel):
    """表达方式导出条目，不包含会话 ID。"""

    situation: str
    style: str
    content_list: str = "[]"
    count: int = 0
    last_active_time: Optional[str] = None
    create_time: Optional[str] = None
    checked: bool = False
    modified_by: Optional[str] = None


class ExpressionExportRequest(BaseModel):
    """表达方式导出请求。"""

    chat_id: str
    ids: Optional[List[int]] = None


class ExpressionExportResponse(BaseModel):
    """表达方式导出响应。"""

    success: bool = True
    version: int = 1
    type: str = "maibot.expression.export"
    exported_at: str
    source_chat_name: str
    count: int
    expressions: List[ExpressionExportItem]


class ExpressionImportRequest(BaseModel):
    """表达方式导入请求。"""

    chat_id: str
    expressions: List[ExpressionExportItem]


class ExpressionImportResponse(BaseModel):
    """表达方式导入响应。"""

    success: bool = True
    message: str
    imported_count: int
    skipped_count: int = 0
    failed_count: int = 0


class ExpressionClearRequest(BaseModel):
    """清除指定聊天流表达方式请求。"""

    chat_id: str


class ExpressionClearResponse(BaseModel):
    """清除指定聊天流表达方式响应。"""

    success: bool = True
    message: str
    deleted_count: int = 0


class ExpressionReviewLogResponse(BaseModel):
    """表达方式 AI 审核日志响应。"""

    id: str
    created_at: float
    expression_id: Optional[int] = None
    session_id: str
    chat_name: Optional[str] = None
    passed: bool
    reason: str
    situation: str
    style: str
    source: str
    error: Optional[str] = None
    rescued: bool = False
    rescued_expression_id: Optional[int] = None
    rescued_at: Optional[float] = None


class ExpressionReviewLogListResponse(BaseModel):
    """表达方式 AI 审核日志列表响应。"""

    success: bool = True
    total: int
    data: List[ExpressionReviewLogResponse]


class ExpressionReviewLogApproveResponse(BaseModel):
    """从 AI 审核日志人工恢复表达方式的响应。"""

    success: bool = True
    message: str
    data: ExpressionResponse


class LegacyExpressionImportPreviewRequest(BaseModel):
    """旧版表达方式导入预览请求。"""

    db_path: str


class LegacyExpressionMatchOption(BaseModel):
    """旧版导入自动匹配到的当前聊天流候选。"""

    session_id: str
    chat_name: str


class LegacyExpressionGroupPreview(BaseModel):
    """旧版表达方式按旧聊天流分组后的预览信息。"""

    old_chat_id: str
    expression_count: int
    platform: Optional[str] = None
    target_id: Optional[str] = None
    chat_type: Optional[str] = None
    matched_session_id: Optional[str] = None
    matched_chat_name: Optional[str] = None
    matched: bool = False
    matched_sessions: List[LegacyExpressionMatchOption] = Field(default_factory=list)


class LegacyExpressionImportPreviewResponse(BaseModel):
    """旧版表达方式导入预览响应。"""

    success: bool = True
    db_path: str
    total_count: int
    matched_count: int
    unmatched_count: int
    groups: List[LegacyExpressionGroupPreview]


class LegacyExpressionImportMapping(BaseModel):
    """旧聊天流到新聊天流的导入映射。"""

    old_chat_id: str
    target_chat_id: Optional[str] = None
    target_chat_ids: Optional[List[str]] = None


class LegacyExpressionImportRequest(BaseModel):
    """旧版表达方式导入请求。"""

    db_path: str
    mappings: List[LegacyExpressionImportMapping]


class LegacyExpressionImportResponse(BaseModel):
    """旧版表达方式导入响应。"""

    success: bool = True
    message: str
    imported_count: int = 0
    skipped_count: int = 0
    failed_count: int = 0
    ignored_group_count: int = 0

class ChatInfo(BaseModel):
    """聊天信息"""

    chat_id: str
    chat_name: str
    platform: Optional[str] = None
    is_group: bool = False
    use_expression: bool = True
    enable_learning: bool = True


class ChatListResponse(BaseModel):
    """聊天列表响应"""

    success: bool
    data: List[ChatInfo]


class ExpressionGroupInfo(BaseModel):
    """表达共享组信息。"""

    index: int
    name: str
    chat_ids: List[str]
    members: List[ChatInfo]
    is_global: bool = False


class ExpressionGroupListResponse(BaseModel):
    """表达共享组列表响应。"""

    success: bool
    data: List[ExpressionGroupInfo]


class ExpressionClusterMemberResponse(BaseModel):
    """表达聚类成员。"""

    id: int
    situation: str
    style: str
    count: int = 0
    chat_id: Optional[str] = None
    chat_name: Optional[str] = None
    checked: bool = False
    modified_by: Optional[str] = None


class ExpressionClusterSummaryResponse(BaseModel):
    """表达聚类摘要。"""

    embedding_profile_marker: str
    cluster_id: int
    size: int
    members: List[ExpressionClusterMemberResponse] = Field(default_factory=list)


class ExpressionClusterListResponse(BaseModel):
    """表达聚类列表响应。"""

    success: bool = True
    index_exists: bool
    index_path: str
    generated_at: Optional[str] = None
    updated_at: Optional[str] = None
    embedding_model: Optional[str] = None
    embedding_dimension: Optional[int] = None
    sample_count: int = 0
    clusters: List[ExpressionClusterSummaryResponse] = Field(default_factory=list)


class ExpressionClusterMemberListResponse(BaseModel):
    """表达聚类成员列表响应。"""

    success: bool = True
    cluster: Optional[ExpressionClusterSummaryResponse] = None
    data: List[ExpressionClusterMemberResponse] = Field(default_factory=list)

class BatchDeleteRequest(BaseModel):
    """批量删除请求"""

    ids: List[int]

class ReviewStatsResponse(BaseModel):
    """审核统计响应"""

    total: int
    unchecked: int
    passed: int
    ai_checked: int
    user_checked: int

class ReviewListResponse(BaseModel):
    """审核列表响应"""

    success: bool
    total: int
    page: int
    page_size: int
    data: List[ExpressionResponse]

class BatchReviewItem(BaseModel):
    """批量审核项"""

    id: int
    approved: bool
    require_unchecked: bool = True  # 前端保留的来源标记，人工审核提交时不再阻断覆盖


class BatchReviewRequest(BaseModel):
    """批量审核请求"""

    items: List[BatchReviewItem]


class BatchReviewResultItem(BaseModel):
    """批量审核结果项"""

    id: int
    success: bool
    message: str


class BatchReviewResponse(BaseModel):
    """批量审核响应"""

    success: bool
    total: int
    succeeded: int
    failed: int
    results: List[BatchReviewResultItem]
