"""发送服务对外 API 与目标发送入口。"""

from typing import Any, Dict, List, Optional

import traceback

from src.chat.message_receive.message import SessionMessage
from src.common.data_models.mai_message_data_model import MaiMessage
from src.common.data_models.message_component_data_model import MessageSequence, TextComponent
from src.common.logger import get_logger
from src.services.send.builders import (
    _build_message_sequence_from_custom_message,
    _build_outbound_session_message,
    _describe_message_sequence,
)
from src.services.send.hooks import _coerce_bool, _invoke_send_hook
from src.services.send.pipeline import _send_via_platform_io
from src.services.send.post_send import _sync_sent_message_to_maisaka_history

logger = get_logger("send_service")


async def send_session_message_with_message(
    message: SessionMessage,
    *,
    typing: bool = False,
    set_reply: bool = False,
    reply_message_id: Optional[str] = None,
    reply_message: Optional[MaiMessage] = None,
    storage_message: bool = True,
    show_log: bool = True,
    sync_to_maisaka_history: bool = False,
    maisaka_source_kind: str = "outbound_send",
) -> Optional[SessionMessage]:
    """统一发送一条内部消息，并返回最终发送成功的消息对象。"""
    if not message.message_id:
        logger.error("[SendService] 消息缺少 message_id，无法发送")
        raise ValueError("消息缺少 message_id，无法发送")

    sent_message = await _send_via_platform_io(
        message,
        typing=typing,
        set_reply=set_reply,
        reply_message_id=reply_message_id,
        reply_message=reply_message,
        storage_message=storage_message,
        show_log=show_log,
    )
    if sent_message is not None and sync_to_maisaka_history:
        _sync_sent_message_to_maisaka_history(
            sent_message,
            source_kind=str(maisaka_source_kind or "outbound_send"),
        )
    return sent_message


async def send_session_message(
    message: SessionMessage,
    *,
    typing: bool = False,
    set_reply: bool = False,
    reply_message_id: Optional[str] = None,
    reply_message: Optional[MaiMessage] = None,
    storage_message: bool = True,
    show_log: bool = True,
    sync_to_maisaka_history: bool = False,
    maisaka_source_kind: str = "outbound_send",
) -> bool:
    """统一发送一条内部消息。

    该方法是内部模块的统一发送入口：

    1. 构造并维护内部消息对象。
    2. 由 Platform IO 统一决定走插件链还是 legacy 旧链。
    3. send service 不再自行判断底层发送路径。

    Args:
        message: 待发送的内部消息对象。
        typing: 是否模拟打字等待。
        set_reply: 是否设置引用回复。
        reply_message_id: 被引用消息的 ID。
        storage_message: 发送成功后是否写入数据库。
        show_log: 是否输出发送日志。

    Returns:
        bool: 发送成功时返回 ``True``，否则返回 ``False``。
    """
    if not message.message_id:
        logger.error("[SendService] 消息缺少 message_id，无法发送")
        raise ValueError("消息缺少 message_id，无法发送")

    return (
        await send_session_message_with_message(
            message,
            typing=typing,
            set_reply=set_reply,
            reply_message_id=reply_message_id,
            reply_message=reply_message,
            storage_message=storage_message,
            show_log=show_log,
            sync_to_maisaka_history=sync_to_maisaka_history,
            maisaka_source_kind=maisaka_source_kind,
        )
        is not None
    )


async def _send_to_target(
    message_sequence: MessageSequence,
    stream_id: str,
    processed_plain_text: str = "",
    typing: bool = False,
    set_reply: bool = False,
    reply_message: Optional[MaiMessage] = None,
    storage_message: bool = True,
    show_log: bool = True,
    selected_expressions: Optional[List[int]] = None,
    sync_to_maisaka_history: bool = False,
    maisaka_source_kind: str = "outbound_send",
) -> bool:
    """向指定目标构建并发送消息，并返回是否发送成功。"""
    return (
        await _send_to_target_with_message(
            message_sequence=message_sequence,
            stream_id=stream_id,
            processed_plain_text=processed_plain_text,
            typing=typing,
            set_reply=set_reply,
            reply_message=reply_message,
            storage_message=storage_message,
            show_log=show_log,
            selected_expressions=selected_expressions,
            sync_to_maisaka_history=sync_to_maisaka_history,
            maisaka_source_kind=maisaka_source_kind,
        )
        is not None
    )


async def _send_to_target_with_message(
    message_sequence: MessageSequence,
    stream_id: str,
    processed_plain_text: str = "",
    typing: bool = False,
    set_reply: bool = False,
    reply_message: Optional[MaiMessage] = None,
    storage_message: bool = True,
    show_log: bool = True,
    selected_expressions: Optional[List[int]] = None,
    sync_to_maisaka_history: bool = False,
    maisaka_source_kind: str = "outbound_send",
) -> Optional[SessionMessage]:
    """向指定目标构建并发送消息。

    Args:
        message_sequence: 待发送的消息组件序列。
        stream_id: 目标会话 ID。
        processed_plain_text: 可选的预处理纯文本内容。
        typing: 是否显示输入中状态。
        set_reply: 是否在发送时附带引用回复。
        reply_message: 被回复的消息对象。
        storage_message: 是否将发送结果写入消息存储。
        show_log: 是否输出发送日志。
        selected_expressions: 可选的表情候选索引列表。

    Returns:
        bool: 发送成功返回 ``True``，否则返回 ``False``。
    """
    try:
        if set_reply and reply_message is None:
            logger.warning("[SendService] 使用引用回复，但未提供回复消息")
            return None

        if show_log:
            logger.debug(
                "[SendService] 发送消息",
                sequence=_describe_message_sequence(message_sequence),
                stream_id=stream_id,
            )

        outbound_message = _build_outbound_session_message(
            message_sequence=message_sequence,
            stream_id=stream_id,
            processed_plain_text=processed_plain_text,
            reply_message=reply_message,
            selected_expressions=selected_expressions,
        )
        if outbound_message is None:
            return None

        after_build_result, outbound_message = await _invoke_send_hook(
            "send_service.after_build_message",
            outbound_message,
            stream_id=stream_id,
            processed_plain_text=processed_plain_text,
            typing=typing,
            set_reply=set_reply,
            storage_message=storage_message,
            show_log=show_log,
        )
        if after_build_result.aborted:
            logger.info("[SendService] 消息在构建后被 Hook 中止", message_id=outbound_message.message_id)
            return None

        after_build_kwargs = after_build_result.kwargs
        typing = _coerce_bool(after_build_kwargs.get("typing"), typing)
        set_reply = _coerce_bool(after_build_kwargs.get("set_reply"), set_reply)
        storage_message = _coerce_bool(after_build_kwargs.get("storage_message"), storage_message)
        show_log = _coerce_bool(after_build_kwargs.get("show_log"), show_log)

        sent_message = await send_session_message_with_message(
            outbound_message,
            typing=typing,
            set_reply=set_reply,
            reply_message_id=reply_message.message_id if reply_message is not None else None,
            reply_message=reply_message,
            storage_message=storage_message,
            show_log=show_log,
            sync_to_maisaka_history=sync_to_maisaka_history,
            maisaka_source_kind=maisaka_source_kind,
        )
        if sent_message is not None:
            logger.debug("[SendService] 成功发送消息", stream_id=stream_id)
            return sent_message

        logger.error("[SendService] 发送消息失败")
        return None
    except Exception as exc:
        logger.error("[SendService] 发送消息时出错", error=exc)
        traceback.print_exc()
        return None


async def text_to_stream_with_message(
    text: str,
    stream_id: str,
    typing: bool = False,
    set_reply: bool = False,
    reply_message: Optional[MaiMessage] = None,
    storage_message: bool = True,
    selected_expressions: Optional[List[int]] = None,
    sync_to_maisaka_history: bool = False,
    maisaka_source_kind: str = "outbound_send",
) -> Optional[SessionMessage]:
    """向指定流发送文本消息，并返回发送成功后的消息对象。"""
    return await _send_to_target_with_message(
        message_sequence=MessageSequence(components=[TextComponent(text=text)]),
        stream_id=stream_id,
        typing=typing,
        set_reply=set_reply,
        reply_message=reply_message,
        storage_message=storage_message,
        selected_expressions=selected_expressions,
        sync_to_maisaka_history=sync_to_maisaka_history,
        maisaka_source_kind=maisaka_source_kind,
    )


async def text_to_stream(
    text: str,
    stream_id: str,
    typing: bool = False,
    set_reply: bool = False,
    reply_message: Optional[MaiMessage] = None,
    storage_message: bool = True,
    selected_expressions: Optional[List[int]] = None,
    sync_to_maisaka_history: bool = False,
    maisaka_source_kind: str = "outbound_send",
) -> bool:
    """向指定流发送文本消息。

    Args:
        text: 要发送的文本内容。
        stream_id: 目标会话 ID。
        typing: 是否显示输入中状态。
        set_reply: 是否附带引用回复。
        reply_message: 被回复的消息对象。
        storage_message: 是否在发送成功后写入数据库。
        selected_expressions: 可选的表情候选索引列表。

    Returns:
        bool: 发送成功时返回 ``True``。
    """
    return (
        await text_to_stream_with_message(
            text=text,
            stream_id=stream_id,
            typing=typing,
            set_reply=set_reply,
            reply_message=reply_message,
            storage_message=storage_message,
            selected_expressions=selected_expressions,
            sync_to_maisaka_history=sync_to_maisaka_history,
            maisaka_source_kind=maisaka_source_kind,
        )
        is not None
    )


async def emoji_to_stream_with_message(
    emoji_base64: str,
    stream_id: str,
    storage_message: bool = True,
    set_reply: bool = False,
    reply_message: Optional[MaiMessage] = None,
    sync_to_maisaka_history: bool = False,
    maisaka_source_kind: str = "outbound_send",
) -> Optional[SessionMessage]:
    """向指定流发送表情消息，并返回发送成功后的消息对象。"""
    return await _send_to_target_with_message(
        message_sequence=_build_message_sequence_from_custom_message("emoji", emoji_base64),
        stream_id=stream_id,
        typing=False,
        storage_message=storage_message,
        set_reply=set_reply,
        reply_message=reply_message,
        sync_to_maisaka_history=sync_to_maisaka_history,
        maisaka_source_kind=maisaka_source_kind,
    )


async def emoji_to_stream(
    emoji_base64: str,
    stream_id: str,
    storage_message: bool = True,
    set_reply: bool = False,
    reply_message: Optional[MaiMessage] = None,
    sync_to_maisaka_history: bool = False,
    maisaka_source_kind: str = "outbound_send",
) -> bool:
    """向指定流发送表情消息。

    Args:
        emoji_base64: 表情图片的 Base64 内容。
        stream_id: 目标会话 ID。
        storage_message: 是否在发送成功后写入数据库。
        set_reply: 是否附带引用回复。
        reply_message: 被回复的消息对象。

    Returns:
        bool: 发送成功时返回 ``True``。
    """
    return (
        await emoji_to_stream_with_message(
            emoji_base64=emoji_base64,
            stream_id=stream_id,
            storage_message=storage_message,
            set_reply=set_reply,
            reply_message=reply_message,
            sync_to_maisaka_history=sync_to_maisaka_history,
            maisaka_source_kind=maisaka_source_kind,
        )
        is not None
    )


async def image_to_stream(
    image_base64: str,
    stream_id: str,
    storage_message: bool = True,
    set_reply: bool = False,
    reply_message: Optional[MaiMessage] = None,
    sync_to_maisaka_history: bool = False,
    maisaka_source_kind: str = "outbound_send",
) -> bool:
    """向指定流发送图片消息。

    Args:
        image_base64: 图片的 Base64 内容。
        stream_id: 目标会话 ID。
        storage_message: 是否在发送成功后写入数据库。
        set_reply: 是否附带引用回复。
        reply_message: 被回复的消息对象。

    Returns:
        bool: 发送成功时返回 ``True``。
    """
    return await _send_to_target(
        message_sequence=_build_message_sequence_from_custom_message("image", image_base64),
        stream_id=stream_id,
        typing=False,
        storage_message=storage_message,
        set_reply=set_reply,
        reply_message=reply_message,
        sync_to_maisaka_history=sync_to_maisaka_history,
        maisaka_source_kind=maisaka_source_kind,
    )


async def custom_to_stream(
    message_type: str,
    content: str | Dict[str, Any],
    stream_id: str,
    processed_plain_text: str = "",
    typing: bool = False,
    reply_message: Optional[MaiMessage] = None,
    set_reply: bool = False,
    storage_message: bool = True,
    show_log: bool = True,
    sync_to_maisaka_history: bool = False,
    maisaka_source_kind: str = "outbound_send",
) -> bool:
    """向指定流发送自定义类型消息。

    Args:
        message_type: 自定义消息类型。
        content: 自定义消息内容。
        stream_id: 目标会话 ID。
        processed_plain_text: 可选的预处理纯文本内容。
        typing: 是否显示输入中状态。
        reply_message: 被回复的消息对象。
        set_reply: 是否附带引用回复。
        storage_message: 是否在发送成功后写入数据库。
        show_log: 是否输出发送日志。

    Returns:
        bool: 发送成功时返回 ``True``。
    """
    return await _send_to_target(
        message_sequence=_build_message_sequence_from_custom_message(message_type, content),
        stream_id=stream_id,
        processed_plain_text=processed_plain_text,
        typing=typing,
        reply_message=reply_message,
        set_reply=set_reply,
        storage_message=storage_message,
        show_log=show_log,
        sync_to_maisaka_history=sync_to_maisaka_history,
        maisaka_source_kind=maisaka_source_kind,
    )


async def custom_reply_set_to_stream(
    reply_set: MessageSequence,
    stream_id: str,
    processed_plain_text: str = "",
    typing: bool = False,
    reply_message: Optional[MaiMessage] = None,
    set_reply: bool = False,
    storage_message: bool = True,
    show_log: bool = True,
    sync_to_maisaka_history: bool = False,
    maisaka_source_kind: str = "outbound_send",
) -> bool:
    """向指定流发送消息组件序列。

    Args:
        reply_set: 待发送的消息组件序列。
        stream_id: 目标会话 ID。
        processed_plain_text: 可选的预处理纯文本内容。
        typing: 是否显示输入中状态。
        reply_message: 被回复的消息对象。
        set_reply: 是否附带引用回复。
        storage_message: 是否在发送成功后写入数据库。
        show_log: 是否输出发送日志。

    Returns:
        bool: 发送成功时返回 ``True``。
    """
    return await _send_to_target(
        message_sequence=reply_set,
        stream_id=stream_id,
        processed_plain_text=processed_plain_text,
        typing=typing,
        reply_message=reply_message,
        set_reply=set_reply,
        storage_message=storage_message,
        show_log=show_log,
        sync_to_maisaka_history=sync_to_maisaka_history,
        maisaka_source_kind=maisaka_source_kind,
    )
