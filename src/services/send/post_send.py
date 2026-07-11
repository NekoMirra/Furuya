"""发送成功后的回执处理与副作用。"""

from src.chat.message_receive.message import SessionMessage
from src.common.data_models.message_component_data_model import EmojiComponent
from src.common.logger import get_logger
from src.common.utils.utils_message import MessageUtils
from src.platform_io import DeliveryBatch

logger = get_logger("send_service")


async def _store_sent_message(message: SessionMessage) -> None:
    """将已成功发送的消息写入数据库。

    Args:
        message: 已成功发送的内部消息对象。
    """
    await MessageUtils.store_message_to_db_async(message)


async def _apply_successful_delivery_receipt(message: SessionMessage, delivery_batch: DeliveryBatch) -> None:
    """将成功回执中的平台消息 ID 回填到内部消息。

    Args:
        message: 已发送成功的内部消息对象。
        delivery_batch: Platform IO 返回的批量回执。
    """
    if not delivery_batch.sent_receipts:
        return

    original_message_id = str(message.message_id or "").strip()
    external_message_id = str(delivery_batch.sent_receipts[0].external_message_id or "").strip()
    if not external_message_id or external_message_id == original_message_id:
        return

    message.message_id = external_message_id


async def _dispatch_adapter_callbacks(delivery_batch: DeliveryBatch) -> None:
    """分发适配器随成功回执返回的自定义回调。

    Args:
        delivery_batch: Platform IO 返回的批量回执。
    """
    try:
        from src.common.message_server import api as message_server_api

        global_api = getattr(message_server_api, "global_api", None)
        custom_handlers = getattr(global_api, "_custom_message_handlers", None)
        if not isinstance(custom_handlers, dict):
            return

        for receipt in delivery_batch.sent_receipts:
            raw_callbacks = receipt.metadata.get("adapter_callbacks")
            if not isinstance(raw_callbacks, list):
                continue

            for raw_callback in raw_callbacks:
                if not isinstance(raw_callback, dict):
                    continue

                callback_name = str(raw_callback.get("name") or "").strip()
                payload = raw_callback.get("payload")
                if not callback_name or not isinstance(payload, dict):
                    continue

                handler = custom_handlers.get(callback_name)
                if handler is None:
                    continue

                await handler(payload)
    except Exception as exc:
        logger.warning("[SendService] 分发适配器回调失败", error=exc)


async def _notify_memory_automation_on_message_sent(message: SessionMessage) -> None:
    """在发送成功后通知长期记忆自动化服务。

    Args:
        message: 已成功发送的内部消息对象。
    """
    try:
        from src.services.memory_flow_service import memory_automation_service

        await memory_automation_service.on_message_sent(message)
    except Exception as exc:
        session_id = message.session_id or "unknown-session"
        logger.warning("长期记忆人物事实写回注册失败", session_id=session_id, error=exc)


def _record_sent_emoji_usage(message: SessionMessage) -> None:
    """在消息真实发送成功后记录其中表情包的使用次数。"""

    emoji_hashes = [
        component.binary_hash.strip()
        for component in message.raw_message.components
        if isinstance(component, EmojiComponent) and component.binary_hash.strip()
    ]
    if not emoji_hashes:
        return

    try:
        from src.emoji_system.emoji_manager import emoji_manager

        for emoji_hash in emoji_hashes:
            emoji_manager.update_emoji_usage_by_hash(emoji_hash, log_missing=False)
    except Exception as exc:
        logger.warning("[SendService] 记录表情包使用次数失败", error=exc)


def _sync_sent_message_to_maisaka_history(
    message: SessionMessage,
    *,
    source_kind: str,
) -> None:
    """将已发送成功的消息同步到当前会话对应的 Maisaka 历史。"""

    session_id = str(message.session_id or "").strip()
    if not session_id:
        return

    try:
        from src.chat.heart_flow.heartflow_manager import heartflow_manager

        runtime = heartflow_manager.heartflow_chat_list.get(session_id)
        if runtime is None:
            return
        runtime.append_sent_message_to_chat_history(message, source_kind=source_kind)
    except Exception as exc:
        logger.warning("[SendService] 同步消息到 Maisaka 历史失败", session_id=session_id, error=exc)


def _log_platform_io_failures(delivery_batch: DeliveryBatch) -> None:
    """输出 Platform IO 批量发送失败详情。

    Args:
        delivery_batch: Platform IO 返回的批量回执。
    """
    failed_details = (
        "; ".join(
            f"driver={receipt.driver_id} status={receipt.status} error={receipt.error}"
            for receipt in delivery_batch.failed_receipts
        )
        or "未命中任何发送路由"
    )
    logger.warning(
        "[SendService] Platform IO 发送失败",
        platform=delivery_batch.route_key.platform,
        failed_details=failed_details,
    )
