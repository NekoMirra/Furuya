"""find_messages 内置工具：基于消息库按会话拉取历史。

默认对模型可见，不依赖 Focus 模式。可查询当前会话，也可通过
chat_id 或 platform/id/type 指定其它已知会话（含私聊侧查群聊）。
"""

from __future__ import annotations

from typing import Any, Optional

from src.chat.message_receive.chat_manager import BotChatSession, chat_manager
from src.core.tooling import ToolExecutionContext, ToolExecutionResult, ToolInvocation, ToolSpec
from src.services.message_service import (
    build_readable_messages_with_id,
    get_messages_before_time_in_chat_async,
    get_messages_by_time_in_chat_async,
)

from .context import BuiltinToolRuntimeContext

_DEFAULT_LIMIT = 10
_MAX_LIMIT = 50


def get_tool_spec() -> ToolSpec:
    """构建 find_messages 工具声明。"""

    return ToolSpec(
        name="find_messages",
        description=(
            "从机器人消息库中查询历史消息，供你随时调取。"
            "默认查当前聊天；也可指定 chat_id，或 platform + id + type(group/private) 查询其它已知会话"
            "（例如在私聊中查看某个群的历史）。"
            "按从新到旧最多返回 num 条；结果含 message_id，便于引用。"
            "这不是 Focus 专用工具，任何时候都可调用。"
        ),
        parameters_schema={
            "type": "object",
            "properties": {
                "num": {
                    "type": "integer",
                    "description": "获取消息条数；默认 10，最多 50。",
                    "minimum": 1,
                    "maximum": 50,
                },
                "chat_id": {
                    "type": "string",
                    "description": "目标会话的真实 chat_id/session_id；不填则使用当前聊天。",
                },
                "platform": {
                    "type": "string",
                    "description": "目标平台；与 id、type 一起使用以定位会话。",
                },
                "id": {
                    "type": "string",
                    "description": "目标 ID。type=group 时为群 ID，type=private 时为用户 ID。",
                },
                "type": {
                    "type": "string",
                    "enum": ["group", "private"],
                    "description": "目标聊天类型；与 platform、id 组合使用。",
                },
                "before_time": {
                    "type": "number",
                    "description": "可选。只取该 Unix 时间戳之前的消息（不含该时刻）。",
                },
                "after_time": {
                    "type": "number",
                    "description": "可选。只取该 Unix 时间戳之后的消息；与 before_time 可组成时间窗。",
                },
                "include_bot": {
                    "type": "boolean",
                    "description": "是否包含机器人自己的消息；默认 false（只看他人消息）。",
                },
            },
        },
        provider_name="maisaka_builtin",
        provider_type="builtin",
    )


def _coerce_limit(value: Any) -> int:
    try:
        return min(_MAX_LIMIT, max(1, int(value)))
    except (TypeError, ValueError):
        return _DEFAULT_LIMIT


def _coerce_optional_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _resolve_target_session(
    tool_ctx: BuiltinToolRuntimeContext,
    arguments: dict[str, Any],
) -> tuple[BotChatSession | None, str]:
    """解析目标会话：chat_id 优先，其次 platform/id/type，否则当前会话。"""

    chat_id = str(arguments.get("chat_id") or arguments.get("session_id") or "").strip()
    if chat_id:
        session = chat_manager.get_existing_session_by_session_id(chat_id)
        if session is None:
            return None, f"未找到 chat_id={chat_id} 对应的已知会话（需机器人曾参与或已入库）。"
        return session, ""

    platform = str(arguments.get("platform") or "").strip()
    target_id = str(
        arguments.get("id")
        or arguments.get("target_id")
        or arguments.get("item_id")
        or ""
    ).strip()
    chat_type = str(arguments.get("type") or arguments.get("chat_type") or "").strip().lower()

    if platform or target_id or chat_type:
        if not platform or not target_id or chat_type not in {"group", "private"}:
            return None, "需要提供 chat_id，或同时提供 platform、id、type(group/private)。"
        matched = chat_manager.resolve_sessions_by_target(
            platform=platform,
            target_id=target_id,
            chat_type=chat_type,
        )
        if not matched:
            return (
                None,
                f"未找到 platform={platform} id={target_id} type={chat_type} 的已知会话。",
            )
        if len(matched) > 1:
            ids = ", ".join(session.session_id for session in matched)
            return None, f"匹配到多个会话，请改用 chat_id 指定：{ids}"
        return matched[0], ""

    # 默认当前运行时会话
    current = tool_ctx.runtime.chat_stream
    if current is None:
        return None, "当前没有有效聊天会话。"
    return current, ""


async def handle_tool(
    tool_ctx: BuiltinToolRuntimeContext,
    invocation: ToolInvocation,
    context: Optional[ToolExecutionContext] = None,
) -> ToolExecutionResult:
    """执行 find_messages：从消息库拉取目标会话历史。"""

    del context
    arguments = dict(invocation.arguments or {})
    limit = _coerce_limit(arguments.get("num") if arguments.get("num") is not None else arguments.get("limit"))
    before_time = _coerce_optional_float(arguments.get("before_time"))
    after_time = _coerce_optional_float(arguments.get("after_time"))
    include_bot = bool(arguments.get("include_bot", False))

    session, error = _resolve_target_session(tool_ctx, arguments)
    if session is None:
        return tool_ctx.build_failure_result(invocation.tool_name, error)

    session_id = str(session.session_id or "").strip()
    if not session_id:
        return tool_ctx.build_failure_result(invocation.tool_name, "目标会话缺少 session_id。")

    try:
        if before_time is not None and after_time is not None:
            if after_time >= before_time:
                return tool_ctx.build_failure_result(
                    invocation.tool_name,
                    "after_time 必须小于 before_time。",
                )
            messages = await get_messages_by_time_in_chat_async(
                session_id,
                after_time,
                before_time,
                limit=limit,
                limit_mode="latest",
                filter_mai=not include_bot,
            )
        elif before_time is not None:
            messages = await get_messages_before_time_in_chat_async(
                session_id,
                before_time,
                limit=limit,
                filter_mai=not include_bot,
            )
        elif after_time is not None:
            # 从 after_time 到现在
            import time as _time

            messages = await get_messages_by_time_in_chat_async(
                session_id,
                after_time,
                _time.time(),
                limit=limit,
                limit_mode="latest",
                filter_mai=not include_bot,
            )
        else:
            # 最新 N 条：用足够大的时间窗 + latest limit
            import time as _time

            messages = await get_messages_by_time_in_chat_async(
                session_id,
                0.0,
                _time.time() + 1.0,
                limit=limit,
                limit_mode="latest",
                filter_mai=not include_bot,
            )
    except Exception as exc:
        return tool_ctx.build_failure_result(
            invocation.tool_name,
            f"查询消息库失败: {exc}",
        )

    # build_readable 默认按时间正序；messages 已是正序（latest 模式会 reverse）
    readable, id_pairs = build_readable_messages_with_id(
        messages,
        replace_bot_name=True,
        timestamp_mode="normal",
        show_actions=False,
    )

    chat_type = "group" if session.is_group_session else "private"
    target_id = session.group_id if session.is_group_session else session.user_id
    current_id = str(tool_ctx.runtime.session_id or "").strip()
    is_current = session_id == current_id

    header_lines = [
        f"已从消息库查询会话 chat_id={session_id}。",
        f"平台: {session.platform}",
        f"id: {target_id or ''}",
        f"类型: {chat_type}",
        f"是否当前会话: {'是' if is_current else '否'}",
        f"请求数量: {limit}",
        f"返回条数: {len(messages)}",
        f"包含机器人消息: {'是' if include_bot else '否'}",
        "消息按时间从旧到新排列；可用 [消息ID: xxx] 引用。",
    ]
    body = readable.strip() if readable.strip() else "（该范围内没有消息）"
    content = "\n".join(header_lines) + "\n\n" + body

    structured_content: dict[str, Any] = {
        "chat_id": session_id,
        "platform": session.platform,
        "id": target_id or "",
        "type": chat_type,
        "is_current_session": is_current,
        "num": limit,
        "count": len(messages),
        "include_bot": include_bot,
        "before_time": before_time,
        "after_time": after_time,
        "messages": [
            {
                "message_id": message.message_id,
                "timestamp": message.timestamp.isoformat(timespec="seconds"),
                "user_id": message.message_info.user_info.user_id,
                "user_name": (
                    message.message_info.user_info.user_cardname
                    or message.message_info.user_info.user_nickname
                    or message.message_info.user_info.user_id
                ),
                "text": str(message.processed_plain_text or "").strip(),
            }
            for message in messages
        ],
        "message_ids": [pair[0] for pair in id_pairs],
    }

    return tool_ctx.build_success_result(
        invocation.tool_name,
        content,
        structured_content=structured_content,
        metadata={
            "chat_id": session_id,
            "count": len(messages),
            "is_current_session": is_current,
        },
    )
