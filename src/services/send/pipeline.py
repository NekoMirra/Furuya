"""Platform IO 发送管线。"""

from typing import Optional

import asyncio
import traceback

from src.chat.message_receive.message import SessionMessage
from src.chat.utils.utils import calculate_typing_time
from src.common.data_models.mai_message_data_model import MaiMessage
from src.common.logger import get_logger
from src.services.send.builders import (
    _build_outbound_log_preview,
    _build_processed_plain_text,
    _ensure_reply_component,
)
from src.services.send.hooks import _coerce_bool, _invoke_send_hook
from src.services.send.post_send import (
    _apply_successful_delivery_receipt,
    _dispatch_adapter_callbacks,
    _log_platform_io_failures,
    _notify_memory_automation_on_message_sent,
    _record_sent_emoji_usage,
    _store_sent_message,
)

logger = get_logger("send_service")


async def _prepare_message_for_platform_io(
    message: SessionMessage,
    *,
    typing: bool,
    set_reply: bool,
    reply_message_id: Optional[str],
    reply_message: Optional[MaiMessage] = None,
) -> None:
    """为 Platform IO 发送链预处理消息。

    Args:
        message: 待发送的内部消息对象。
        typing: 是否模拟打字等待。
        set_reply: 是否构建引用回复组件。
        reply_message_id: 被引用消息的 ID。

    Raises:
        ValueError: 当要求设置引用回复但缺少 ``reply_message_id`` 时抛出。
    """
    if set_reply:
        if not reply_message_id:
            raise ValueError("set_reply=True 时必须提供 reply_message_id")
        _ensure_reply_component(message, reply_message_id, reply_message)

    if set_reply or not message.processed_plain_text:
        message.processed_plain_text = _build_processed_plain_text(message)
    if typing:
        typing_time = calculate_typing_time(
            input_string=message.processed_plain_text or "",
            is_emoji=message.is_emoji,
        )
        await asyncio.sleep(typing_time)


async def _send_via_platform_io(
    message: SessionMessage,
    *,
    typing: bool,
    set_reply: bool,
    reply_message_id: Optional[str],
    reply_message: Optional[MaiMessage] = None,
    storage_message: bool,
    show_log: bool,
) -> Optional[SessionMessage]:
    """通过 Platform IO 发送消息。

    Args:
        message: 待发送的内部消息对象。
        typing: 是否模拟打字等待。
        set_reply: 是否设置引用回复。
        reply_message_id: 被引用消息的 ID。
        storage_message: 发送成功后是否写入数据库。
        show_log: 是否输出发送成功日志。

    Returns:
        bool: 发送成功时返回 ``True``。
    """
    before_send_result, message = await _invoke_send_hook(
        "send_service.before_send",
        message,
        typing=typing,
        set_reply=set_reply,
        reply_message_id=reply_message_id,
        storage_message=storage_message,
        show_log=show_log,
    )
    if before_send_result.aborted:
        logger.info("[SendService] 消息在发送前被 Hook 中止", message_id=message.message_id)
        return None

    before_kwargs = before_send_result.kwargs
    typing = _coerce_bool(before_kwargs.get("typing"), typing)
    set_reply = _coerce_bool(before_kwargs.get("set_reply"), set_reply)
    storage_message = _coerce_bool(before_kwargs.get("storage_message"), storage_message)
    show_log = _coerce_bool(before_kwargs.get("show_log"), show_log)
    raw_reply_message_id = before_kwargs.get("reply_message_id", reply_message_id)
    reply_message_id = None if raw_reply_message_id in {None, ""} else str(raw_reply_message_id)

    # 通过兼容门面解析，保留对 send_service.get_platform_io_manager 的 monkeypatch。
    from src.services import send_service as send_service_facade

    platform_io_manager = send_service_facade.get_platform_io_manager()
    try:
        await platform_io_manager.ensure_send_pipeline_ready()
    except Exception as exc:
        logger.error("[SendService] 准备 Platform IO 发送管线失败", error=exc)
        logger.debug(traceback.format_exc())
        return None

    try:
        route_key = platform_io_manager.build_route_key_from_message(message)
    except Exception as exc:
        logger.warning("[SendService] 根据消息构造 Platform IO 路由键失败", error=exc)
        return None

    try:
        await _prepare_message_for_platform_io(
            message,
            typing=typing,
            set_reply=set_reply,
            reply_message_id=reply_message_id,
            reply_message=reply_message,
        )
        delivery_batch = await platform_io_manager.send_message(
            message,
            route_key,
            metadata={"show_log": False},
        )
    except Exception as exc:
        logger.error("[SendService] Platform IO 发送异常", error=exc)
        logger.debug(traceback.format_exc())
        return None

    sent = bool(delivery_batch.has_success)
    if sent:
        await _apply_successful_delivery_receipt(message, delivery_batch)
        await _dispatch_adapter_callbacks(delivery_batch)
    await _invoke_send_hook(
        "send_service.after_send",
        message,
        sent=sent,
        typing=typing,
        set_reply=set_reply,
        reply_message_id=reply_message_id,
        storage_message=storage_message,
        show_log=show_log,
    )

    if delivery_batch.has_success:
        _record_sent_emoji_usage(message)
        if storage_message:
            await _store_sent_message(message)
        await _notify_memory_automation_on_message_sent(message)
        if show_log:
            successful_driver_ids = [receipt.driver_id or "unknown" for receipt in delivery_batch.sent_receipts]
            logger.info(
                f"已通过 Platform IO 将消息发往平台 '{route_key.platform}' "
                f"(drivers: {', '.join(successful_driver_ids)}) "
                f"message={_build_outbound_log_preview(message)}"
            )
        return message

    _log_platform_io_failures(delivery_batch)
    return None
