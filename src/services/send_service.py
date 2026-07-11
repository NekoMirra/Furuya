"""
发送服务模块。

统一封装内部模块的出站消息发送逻辑：

1. 内部模块统一调用本模块。
2. send service 只负责构造和预处理消息。
3. 具体走插件链还是 legacy 旧链，由 Platform IO 内部统一决策。

实现已拆分到 ``src.services.send`` 包；本模块作为兼容门面，保留既有导入路径与
可被测试 monkeypatch 的名称。
"""

import time

from src.chat.message_receive.chat_manager import chat_manager as _chat_manager
from src.chat.utils.utils import get_bot_account
from src.platform_io import get_platform_io_manager
from src.services.send.api import (
    _send_to_target,
    _send_to_target_with_message,
    custom_reply_set_to_stream,
    custom_to_stream,
    emoji_to_stream,
    emoji_to_stream_with_message,
    image_to_stream,
    send_session_message,
    send_session_message_with_message,
    text_to_stream,
    text_to_stream_with_message,
)
from src.services.send.builders import (
    _build_binary_component_from_base64,
    _build_message_sequence_from_custom_message,
    _build_outbound_log_preview,
    _build_outbound_session_message,
    _build_processed_plain_text,
    _build_reply_component,
    _clone_message_sequence,
    _describe_message_sequence,
    _detect_outbound_message_flags,
    _ensure_reply_component,
    _fill_reply_component,
    _inherit_platform_io_route_metadata,
)
from src.services.send.hooks import (
    _coerce_bool,
    _get_runtime_manager,
    _invoke_send_hook,
    register_send_service_hook_specs,
)
from src.services.send.pipeline import _prepare_message_for_platform_io, _send_via_platform_io
from src.services.send.post_send import (
    _apply_successful_delivery_receipt,
    _dispatch_adapter_callbacks,
    _log_platform_io_failures,
    _notify_memory_automation_on_message_sent,
    _record_sent_emoji_usage,
    _store_sent_message,
    _sync_sent_message_to_maisaka_history,
)

__all__ = [
    "register_send_service_hook_specs",
    "send_session_message",
    "send_session_message_with_message",
    "text_to_stream",
    "text_to_stream_with_message",
    "emoji_to_stream",
    "emoji_to_stream_with_message",
    "image_to_stream",
    "custom_to_stream",
    "custom_reply_set_to_stream",
    "_send_to_target",
    "_send_to_target_with_message",
    # 兼容测试 monkeypatch 与内部调用
    "time",
    "_chat_manager",
    "get_bot_account",
    "get_platform_io_manager",
    "_get_runtime_manager",
    "_coerce_bool",
    "_invoke_send_hook",
    "_inherit_platform_io_route_metadata",
    "_build_binary_component_from_base64",
    "_build_message_sequence_from_custom_message",
    "_clone_message_sequence",
    "_detect_outbound_message_flags",
    "_describe_message_sequence",
    "_build_processed_plain_text",
    "_build_outbound_log_preview",
    "_build_outbound_session_message",
    "_build_reply_component",
    "_fill_reply_component",
    "_ensure_reply_component",
    "_prepare_message_for_platform_io",
    "_store_sent_message",
    "_apply_successful_delivery_receipt",
    "_dispatch_adapter_callbacks",
    "_notify_memory_automation_on_message_sent",
    "_record_sent_emoji_usage",
    "_sync_sent_message_to_maisaka_history",
    "_log_platform_io_failures",
    "_send_via_platform_io",
]
