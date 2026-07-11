"""出站消息构造与组件序列辅助。"""

from copy import deepcopy
from typing import Any, Dict, List, Optional

import base64
import hashlib
from datetime import datetime

from src.chat.message_receive.chat_manager import BotChatSession
from src.chat.message_receive.message import SessionMessage
from src.common.data_models.mai_message_data_model import GroupInfo, MaiMessage, MessageInfo, UserInfo
from src.common.data_models.message_component_data_model import (
    AtComponent,
    DictComponent,
    EmojiComponent,
    FileComponent,
    ForwardNodeComponent,
    ImageComponent,
    MessageSequence,
    ReplyComponent,
    StandardMessageComponents,
    TextComponent,
    VoiceComponent,
)
from src.common.logger import get_logger
from src.config.config import global_config
from src.platform_io.route_key_factory import RouteKeyFactory

logger = get_logger("send_service")


def _resolve_send_service_facade():
    """延迟获取兼容门面，保留门面上的 monkeypatch 行为。"""
    from src.services import send_service as send_service_facade

    return send_service_facade


def _inherit_platform_io_route_metadata(target_stream: BotChatSession) -> Dict[str, object]:
    """从目标会话继承 Platform IO 路由元数据。

    Args:
        target_stream: 当前消息要发送到的会话对象。

    Returns:
        Dict[str, object]: 可安全透传到出站消息 ``additional_config`` 中的
        路由辅助字段。
    """
    inherited_metadata: Dict[str, object] = {}

    context_message = target_stream.context.message if target_stream.context else None
    if context_message is not None:
        additional_config = context_message.message_info.additional_config
        if isinstance(additional_config, dict):
            for key in (*RouteKeyFactory.ACCOUNT_ID_KEYS, *RouteKeyFactory.SCOPE_KEYS):
                value = additional_config.get(key)
                if value is None:
                    continue
                normalized_value = str(value).strip()
                if normalized_value:
                    inherited_metadata[key] = value

    # 当目标会话没有可继承的上下文消息时，至少补齐当前平台账号，
    # 让按 ``platform + account_id`` 绑定的路由仍有机会命中。
    if not RouteKeyFactory.extract_components(inherited_metadata)[0]:
        bot_account = _resolve_send_service_facade().get_bot_account(target_stream.platform)
        if bot_account:
            inherited_metadata["platform_io_account_id"] = bot_account

    if target_stream.group_id and (normalized_group_id := str(target_stream.group_id).strip()):
        inherited_metadata["platform_io_target_group_id"] = normalized_group_id

    if target_stream.user_id and (normalized_user_id := str(target_stream.user_id).strip()):
        inherited_metadata["platform_io_target_user_id"] = normalized_user_id

    return inherited_metadata


def _build_binary_component_from_base64(component_type: str, raw_data: str) -> StandardMessageComponents:
    """根据 Base64 数据构造二进制消息组件。

    Args:
        component_type: 组件类型名称。
        raw_data: Base64 编码后的二进制数据。

    Returns:
        StandardMessageComponents: 转换后的内部消息组件。

    Raises:
        ValueError: 当组件类型不受支持时抛出。
    """
    binary_data = base64.b64decode(raw_data)
    binary_hash = hashlib.sha256(binary_data).hexdigest()

    if component_type == "image":
        return ImageComponent(binary_hash=binary_hash, binary_data=binary_data)
    if component_type == "emoji":
        return EmojiComponent(binary_hash=binary_hash, binary_data=binary_data)
    if component_type == "voice":
        return VoiceComponent(binary_hash=binary_hash, binary_data=binary_data)
    raise ValueError(f"不支持的二进制组件类型: {component_type}")


def _build_message_sequence_from_custom_message(
    message_type: str,
    content: str | Dict[str, Any],
) -> MessageSequence:
    """根据自定义消息类型构造内部消息组件序列。

    Args:
        message_type: 自定义消息类型。
        content: 自定义消息内容。

    Returns:
        MessageSequence: 转换后的消息组件序列。
    """
    normalized_type = message_type.strip().lower()

    if normalized_type == "text":
        return MessageSequence(components=[TextComponent(text=str(content))])

    if normalized_type in {"image", "emoji", "voice"}:
        return MessageSequence(components=[_build_binary_component_from_base64(normalized_type, str(content))])

    if normalized_type == "at":
        return MessageSequence(components=[AtComponent(target_user_id=str(content))])

    if normalized_type == "reply":
        return MessageSequence(components=[ReplyComponent(target_message_id=str(content))])

    if normalized_type == "file" and isinstance(content, dict):
        return MessageSequence(components=[FileComponent.from_payload(deepcopy(content))])

    if normalized_type == "dict" and isinstance(content, dict):
        return MessageSequence(components=[DictComponent(data=deepcopy(content))])

    return MessageSequence(
        components=[
            DictComponent(
                data={
                    "type": normalized_type,
                    "data": deepcopy(content),
                }
            )
        ]
    )


def _clone_message_sequence(message_sequence: MessageSequence) -> MessageSequence:
    """复制消息组件序列，避免原对象被发送流程修改。

    Args:
        message_sequence: 原始消息组件序列。

    Returns:
        MessageSequence: 深拷贝后的消息组件序列。
    """
    return deepcopy(message_sequence)


def _detect_outbound_message_flags(message_sequence: MessageSequence) -> Dict[str, bool]:
    """根据消息组件序列推断出站消息标记。

    Args:
        message_sequence: 待发送的消息组件序列。

    Returns:
        Dict[str, bool]: 包含 ``is_emoji``、``is_picture``、``is_command`` 的标记字典。
    """
    if len(message_sequence.components) != 1:
        return {
            "is_emoji": False,
            "is_picture": False,
            "is_command": False,
        }

    component = message_sequence.components[0]
    is_command = False
    if isinstance(component, DictComponent) and isinstance(component.data, dict):
        is_command = str(component.data.get("type") or "").strip().lower() == "command"

    return {
        "is_emoji": isinstance(component, EmojiComponent),
        "is_picture": isinstance(component, ImageComponent),
        "is_command": is_command,
    }


def _describe_message_sequence(message_sequence: MessageSequence) -> str:
    """生成消息组件序列的简短描述文本。

    Args:
        message_sequence: 待描述的消息组件序列。

    Returns:
        str: 适用于日志的简短类型描述。
    """
    if len(message_sequence.components) != 1:
        return "message_sequence"

    component = message_sequence.components[0]
    if isinstance(component, DictComponent) and isinstance(component.data, dict):
        custom_type = str(component.data.get("type") or "").strip()
        return custom_type or "dict"

    if isinstance(component, TextComponent):
        return component.format_name

    if isinstance(component, ImageComponent):
        return component.format_name

    if isinstance(component, EmojiComponent):
        return component.format_name

    if isinstance(component, VoiceComponent):
        return component.format_name

    if isinstance(component, FileComponent):
        return component.format_name

    if isinstance(component, AtComponent):
        return component.format_name

    if isinstance(component, ReplyComponent):
        return component.format_name

    if isinstance(component, ForwardNodeComponent):
        return component.format_name

    return "unknown"


def _build_processed_plain_text(message: SessionMessage) -> str:
    """为出站消息构造轻量纯文本摘要。

    Args:
        message: 待发送的内部消息对象。

    Returns:
        str: 适用于日志与打字时长估算的纯文本摘要。
    """
    processed_parts: List[str] = []
    for component in message.raw_message.components:
        if isinstance(component, TextComponent):
            processed_parts.append(component.text)
            continue

        if isinstance(component, ImageComponent):
            processed_parts.append(component.content.strip() or "[图片]")
            continue

        if isinstance(component, EmojiComponent):
            processed_parts.append(component.content.strip() or "[表情]")
            continue

        if isinstance(component, VoiceComponent):
            processed_parts.append(component.content.strip() or "[语音]")
            continue

        if isinstance(component, FileComponent):
            processed_parts.append(component.to_plain_text())
            continue

        if isinstance(component, AtComponent):
            at_target = component.target_user_cardname or component.target_user_nickname or component.target_user_id
            processed_parts.append(f"@{at_target}")
            continue

        if isinstance(component, ReplyComponent):
            processed_parts.append(component.target_message_content or "[回复消息]")
            continue

        if isinstance(component, DictComponent):
            raw_type = component.data.get("type") if isinstance(component.data, dict) else None
            if isinstance(raw_type, str) and raw_type.strip():
                processed_parts.append(f"[{raw_type.strip()}消息]")
            else:
                processed_parts.append("[自定义消息]")
            continue

    return " ".join(part for part in processed_parts if part)


def _build_outbound_log_preview(message: SessionMessage, max_length: int = 160) -> str:
    """构造出站消息的日志预览文本。

    Args:
        message: 待发送的内部消息对象。
        max_length: 预览文本最大长度。

    Returns:
        str: 适用于日志展示的消息摘要。
    """
    preview_text = (message.processed_plain_text or "").strip()
    if not preview_text:
        preview_text = f"[{_describe_message_sequence(message.raw_message)}]"

    normalized_preview = " ".join(preview_text.split())
    if len(normalized_preview) <= max_length:
        return normalized_preview
    return f"{normalized_preview[:max_length]}..."


def _build_outbound_session_message(
    message_sequence: MessageSequence,
    stream_id: str,
    processed_plain_text: str = "",
    reply_message: Optional[MaiMessage] = None,
    selected_expressions: Optional[List[int]] = None,
) -> Optional[SessionMessage]:
    """根据目标会话构建待发送的内部消息对象。

    Args:
        message_sequence: 待发送的消息组件序列。
        stream_id: 目标会话 ID。
        processed_plain_text: 可选的预处理纯文本内容。
        reply_message: 被回复的锚点消息。
        selected_expressions: 可选的表情候选索引列表。

    Returns:
        Optional[SessionMessage]: 构建成功时返回内部消息对象；若目标会话或
        机器人账号不存在，则返回 ``None``。
    """
    facade = _resolve_send_service_facade()
    target_stream = facade._chat_manager.get_session_by_session_id(stream_id)
    if target_stream is None:
        logger.error("[SendService] 未找到聊天流", stream_id=stream_id)
        return None

    bot_user_id = facade.get_bot_account(target_stream.platform)
    if not bot_user_id:
        logger.error("[SendService] 平台未配置机器人账号，无法发送消息", platform=target_stream.platform)
        return None

    current_time = facade.time.time()
    message_id = f"send_api_{int(current_time * 1000)}"
    anchor_message = reply_message.deepcopy() if reply_message is not None else None

    group_info: Optional[GroupInfo] = None
    if target_stream.group_id:
        group_name = str(target_stream.group_name or "").strip()
        if (
            not group_name
            and target_stream.context
            and target_stream.context.message
            and target_stream.context.message.message_info.group_info
        ):
            group_name = target_stream.context.message.message_info.group_info.group_name
        if group_name:
            group_info = GroupInfo(
                group_id=target_stream.group_id,
                group_name=group_name,
            )

    additional_config: Dict[str, object] = _inherit_platform_io_route_metadata(target_stream)
    if selected_expressions is not None:
        additional_config["selected_expressions"] = selected_expressions

    outbound_message = SessionMessage(
        message_id=message_id,
        timestamp=datetime.fromtimestamp(current_time),
        platform=target_stream.platform,
    )
    outbound_message.message_info = MessageInfo(
        user_info=UserInfo(
            user_id=bot_user_id,
            user_nickname=global_config.bot.nickname,
        ),
        group_info=group_info,
        additional_config=additional_config,
    )
    outbound_message.raw_message = _clone_message_sequence(message_sequence)
    outbound_message.session_id = target_stream.session_id
    outbound_message.processed_plain_text = processed_plain_text.strip() or _build_processed_plain_text(
        outbound_message
    )
    outbound_message.reply_to = anchor_message.message_id if anchor_message is not None else None
    message_flags = _detect_outbound_message_flags(outbound_message.raw_message)
    outbound_message.is_emoji = message_flags["is_emoji"]
    outbound_message.is_picture = message_flags["is_picture"]
    outbound_message.is_command = message_flags["is_command"]
    outbound_message.initialized = True
    return outbound_message


def _build_reply_component(reply_message_id: str, reply_message: Optional[MaiMessage]) -> ReplyComponent:
    """根据被引用消息构造包含预览信息的回复组件。"""
    if reply_message is None or reply_message.message_id != reply_message_id:
        return ReplyComponent(target_message_id=reply_message_id)

    user_info = reply_message.message_info.user_info
    return ReplyComponent(
        target_message_id=reply_message_id,
        target_message_content=reply_message.processed_plain_text or "",
        target_message_sender_id=user_info.user_id,
        target_message_sender_nickname=user_info.user_nickname,
        target_message_sender_cardname=user_info.user_cardname,
    )


def _fill_reply_component(component: ReplyComponent, reply_message: Optional[MaiMessage]) -> None:
    """补齐已存在回复组件中的目标消息预览信息。"""
    if reply_message is None or reply_message.message_id != component.target_message_id:
        return

    user_info = reply_message.message_info.user_info
    if not component.target_message_content:
        component.target_message_content = reply_message.processed_plain_text or ""
    if not component.target_message_sender_id:
        component.target_message_sender_id = user_info.user_id
    if not component.target_message_sender_nickname:
        component.target_message_sender_nickname = user_info.user_nickname
    if not component.target_message_sender_cardname:
        component.target_message_sender_cardname = user_info.user_cardname


def _ensure_reply_component(
    message: SessionMessage,
    reply_message_id: str,
    reply_message: Optional[MaiMessage] = None,
) -> None:
    """为消息补充回复组件。

    Args:
        message: 待发送的内部消息对象。
        reply_message_id: 被引用消息的 ID。
    """
    if message.raw_message.components:
        first_component = message.raw_message.components[0]
        if isinstance(first_component, ReplyComponent) and first_component.target_message_id == reply_message_id:
            _fill_reply_component(first_component, reply_message)
            return

    message.raw_message.components.insert(0, _build_reply_component(reply_message_id, reply_message))
