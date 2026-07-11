"""本地聊天室路由 - WebUI 与麦麦直接对话。"""

from typing import Dict, Optional

from fastapi import APIRouter, Depends, Query

from src.webui.dependencies import require_auth
from src.webui.services import chat_service
from src.webui.services.chat_service import (
    AdapterPolicyUpdateRequest,
    ChatPromptUpdateRequest,
    ChatTargetResolveBatchRequest,
    LearningUpdateRequest,
    TalkFrequencyUpdateRequest,
)

from .service import (
    WEBUI_CHAT_PLATFORM,
    chat_history,
    chat_manager,
    normalize_webui_user_id,
)

router = APIRouter(prefix="/api/chat", tags=["LocalChat"], dependencies=[Depends(require_auth)])


@router.get("/history")
async def get_chat_history(
    limit: int = Query(default=50, ge=1, le=200),
    user_id: Optional[str] = Query(default=None),
    group_id: Optional[str] = Query(default=None),
) -> Dict[str, object]:
    """获取聊天历史记录。

    优先按 ``group_id`` 加载虚拟群聊历史；未提供时使用规范化后的 ``user_id`` 加载 WebUI 私聊历史。
    """
    if group_id:
        history = chat_history.get_history(limit, group_id=group_id)
    else:
        normalized_user_id = normalize_webui_user_id(user_id)
        history = chat_history.get_history(limit, user_id=normalized_user_id)
    return {"success": True, "messages": history, "total": len(history)}


@router.get("/platforms")
async def get_available_platforms() -> Dict[str, object]:
    """获取可用平台列表。"""
    return await chat_service.get_available_platforms()


@router.get("/persons")
async def get_persons_by_platform(
    platform: str = Query(..., description="平台名称"),
    search: Optional[str] = Query(default=None, description="搜索关键词"),
    limit: int = Query(default=50, ge=1, le=200),
) -> Dict[str, object]:
    """获取指定平台的用户列表。"""
    return await chat_service.get_persons_by_platform(platform=platform, search=search, limit=limit)


@router.get("/sessions")
async def get_chat_sessions(
    limit: int = Query(default=200, ge=1, le=1000),
) -> Dict[str, object]:
    """获取已存在的聊天流列表。"""
    return await chat_service.get_chat_sessions(limit=limit)


@router.get("/resolve-target")
async def resolve_chat_target(
    platform: str = Query(..., description="平台名称"),
    item_id: str = Query(..., description="群号或用户 ID"),
    rule_type: str = Query(default="group", description="聊天类型：group/private"),
) -> Dict[str, object]:
    """按配置目标解析真实聊天流，用于配置页即时校验。"""
    return await chat_service.resolve_chat_target(platform=platform, item_id=item_id, rule_type=rule_type)


@router.post("/resolve-targets")
async def resolve_chat_targets(request: ChatTargetResolveBatchRequest) -> Dict[str, object]:
    """批量按配置目标解析真实聊天流，用于配置页即时校验。"""
    return await chat_service.resolve_chat_targets(request)


@router.get("/sessions/{session_id}")
async def get_chat_session_detail(session_id: str) -> Dict[str, object]:
    """获取单个聊天流详情。"""
    return await chat_service.get_chat_session_detail(session_id)


@router.delete("/sessions/{session_id}")
async def delete_chat_session(session_id: str) -> Dict[str, object]:
    """删除聊天流及所有与该 session_id 直接关联的数据。"""
    return await chat_service.delete_chat_session(session_id)


@router.put("/sessions/{session_id}/talk-frequency")
async def update_chat_session_talk_frequency(
    session_id: str,
    request: TalkFrequencyUpdateRequest,
) -> Dict[str, object]:
    """为当前聊天流新增或更新一条精确发言频率规则。"""
    return await chat_service.update_chat_session_talk_frequency(session_id, request)


@router.delete("/sessions/{session_id}/talk-frequency")
async def delete_chat_session_talk_frequency(
    session_id: str,
    time: Optional[str] = Query(default=None),
) -> Dict[str, object]:
    """删除当前聊天流的一条精确发言频率规则。"""
    return await chat_service.delete_chat_session_talk_frequency(session_id, time)


@router.put("/sessions/{session_id}/learning/{kind}")
async def update_chat_session_learning(
    session_id: str,
    kind: str,
    request: LearningUpdateRequest,
) -> Dict[str, object]:
    """为当前聊天流新增或更新一条精确学习配置。"""
    return await chat_service.update_chat_session_learning(session_id, kind, request)


@router.put("/sessions/{session_id}/prompts")
async def upsert_chat_session_prompt(
    session_id: str,
    request: ChatPromptUpdateRequest,
    index: Optional[int] = Query(default=None, ge=0),
) -> Dict[str, object]:
    """为当前聊天流新增或更新一条专属 Prompt。"""
    return await chat_service.upsert_chat_session_prompt(session_id, request, index)


@router.put("/sessions/{session_id}/adapters/policy")
async def update_chat_session_adapter_policy(
    session_id: str,
    request: AdapterPolicyUpdateRequest,
) -> Dict[str, object]:
    """为当前聊天流新增、更新或移除一条适配器显式放行规则。"""
    return await chat_service.update_chat_session_adapter_policy(session_id, request)


@router.delete("/sessions/{session_id}/prompts/{index}")
async def delete_chat_session_prompt(session_id: str, index: int) -> Dict[str, object]:
    """删除当前聊天流的一条专属 Prompt。"""
    return await chat_service.delete_chat_session_prompt(session_id, index)


@router.delete("/history")
async def clear_chat_history(
    user_id: Optional[str] = Query(default=None),
    group_id: Optional[str] = Query(default=None),
) -> Dict[str, object]:
    """清空聊天历史记录。

    优先按 ``group_id`` 清理虚拟群聊历史；未提供时使用规范化后的 ``user_id`` 清理 WebUI 私聊历史。
    """
    if group_id:
        deleted = chat_history.clear_history(group_id=group_id)
    else:
        normalized_user_id = normalize_webui_user_id(user_id)
        deleted = chat_history.clear_history(user_id=normalized_user_id)
    return {"success": True, "message": f"已清空 {deleted} 条聊天记录"}


@router.get("/info")
async def get_chat_info() -> Dict[str, object]:
    """获取聊天室信息。"""
    return {
        "bot_name": chat_service.get_bot_name(),
        "platform": WEBUI_CHAT_PLATFORM,
        "active_sessions": len(chat_manager.active_connections),
    }
