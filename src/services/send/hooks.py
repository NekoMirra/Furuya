"""发送服务 Hook 规格与调用。"""

from typing import Any, List

from src.chat.message_receive.message import SessionMessage
from src.common.logger import get_logger
from src.plugin_runtime.hook_payloads import deserialize_session_message, serialize_session_message
from src.plugin_runtime.hook_schema_utils import build_object_schema
from src.plugin_runtime.host.hook_dispatcher import HookDispatchResult
from src.plugin_runtime.host.hook_spec_registry import HookSpec, HookSpecRegistry

logger = get_logger("send_service")


def register_send_service_hook_specs(registry: HookSpecRegistry) -> List[HookSpec]:
    """注册发送服务内置 Hook 规格。

    Args:
        registry: 目标 Hook 规格注册中心。

    Returns:
        List[HookSpec]: 实际注册的 Hook 规格列表。
    """

    return registry.register_hook_specs(
        [
            HookSpec(
                name="send_service.after_build_message",
                description="在出站 SessionMessage 构建完成后触发，可改写消息体或取消发送。",
                parameters_schema=build_object_schema(
                    {
                        "message": {
                            "type": "object",
                            "description": "待发送消息的序列化 SessionMessage。",
                        },
                        "stream_id": {
                            "type": "string",
                            "description": "目标会话 ID。",
                        },
                        "processed_plain_text": {
                            "type": "string",
                            "description": "可选的预处理纯文本内容。",
                        },
                        "typing": {
                            "type": "boolean",
                            "description": "是否模拟打字。",
                        },
                        "set_reply": {
                            "type": "boolean",
                            "description": "是否附带引用回复。",
                        },
                        "storage_message": {
                            "type": "boolean",
                            "description": "发送成功后是否写库。",
                        },
                        "show_log": {
                            "type": "boolean",
                            "description": "是否输出发送日志。",
                        },
                    },
                    required=[
                        "message",
                        "stream_id",
                        "processed_plain_text",
                        "typing",
                        "set_reply",
                        "storage_message",
                        "show_log",
                    ],
                ),
                default_timeout_ms=5000,
                allow_abort=True,
                allow_kwargs_mutation=True,
            ),
            HookSpec(
                name="send_service.before_send",
                description="在真正调用 Platform IO 发送前触发，可改写消息或取消本次发送。",
                parameters_schema=build_object_schema(
                    {
                        "message": {
                            "type": "object",
                            "description": "待发送消息的序列化 SessionMessage。",
                        },
                        "typing": {
                            "type": "boolean",
                            "description": "是否模拟打字。",
                        },
                        "set_reply": {
                            "type": "boolean",
                            "description": "是否附带引用回复。",
                        },
                        "reply_message_id": {
                            "type": "string",
                            "description": "被引用消息 ID。",
                        },
                        "storage_message": {
                            "type": "boolean",
                            "description": "发送成功后是否写库。",
                        },
                        "show_log": {
                            "type": "boolean",
                            "description": "是否输出发送日志。",
                        },
                    },
                    required=["message", "typing", "set_reply", "storage_message", "show_log"],
                ),
                default_timeout_ms=5000,
                allow_abort=True,
                allow_kwargs_mutation=True,
            ),
            HookSpec(
                name="send_service.after_send",
                description="在发送流程结束后触发，用于观察最终发送结果。",
                parameters_schema=build_object_schema(
                    {
                        "message": {
                            "type": "object",
                            "description": "本次发送消息的序列化 SessionMessage。",
                        },
                        "sent": {
                            "type": "boolean",
                            "description": "本次发送是否成功。",
                        },
                        "typing": {
                            "type": "boolean",
                            "description": "是否模拟打字。",
                        },
                        "set_reply": {
                            "type": "boolean",
                            "description": "是否附带引用回复。",
                        },
                        "reply_message_id": {
                            "type": "string",
                            "description": "被引用消息 ID。",
                        },
                        "storage_message": {
                            "type": "boolean",
                            "description": "发送成功后是否写库。",
                        },
                        "show_log": {
                            "type": "boolean",
                            "description": "是否输出发送日志。",
                        },
                    },
                    required=["message", "sent", "typing", "set_reply", "storage_message", "show_log"],
                ),
                default_timeout_ms=5000,
                allow_abort=False,
                allow_kwargs_mutation=False,
            ),
        ]
    )


def _get_runtime_manager() -> Any:
    """获取插件运行时管理器。

    Returns:
        Any: 插件运行时管理器单例。
    """

    from src.plugin_runtime.integration import get_plugin_runtime_manager

    return get_plugin_runtime_manager()


def _coerce_bool(value: Any, default: bool) -> bool:
    """将任意值安全转换为布尔值。

    Args:
        value: 待转换的值。
        default: 当值为空时使用的默认值。

    Returns:
        bool: 转换后的布尔值。
    """

    if value is None:
        return default
    return bool(value)


async def _invoke_send_hook(
    hook_name: str,
    message: SessionMessage,
    **kwargs: Any,
) -> tuple[HookDispatchResult, SessionMessage]:
    """触发携带出站消息的命名 Hook。

    Args:
        hook_name: 目标 Hook 名称。
        message: 当前待发送消息。
        **kwargs: 需要附带的额外参数。

    Returns:
        tuple[HookDispatchResult, SessionMessage]: Hook 聚合结果以及可能被改写后的消息对象。
    """

    # 通过兼容门面解析，保留对 send_service._get_runtime_manager 的 monkeypatch。
    from src.services import send_service as send_service_facade

    hook_result = await send_service_facade._get_runtime_manager().invoke_hook(
        hook_name,
        message=serialize_session_message(message),
        **kwargs,
    )
    mutated_message = message
    raw_message = hook_result.kwargs.get("message")
    if raw_message is not None:
        try:
            mutated_message = deserialize_session_message(raw_message)
        except Exception as exc:
            logger.warning("Hook 返回的 message 无法反序列化，已忽略", hook_name=hook_name, error=exc)
    return hook_result, mutated_message
