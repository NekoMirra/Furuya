import base64
import binascii
import io
import json
from typing import Any, Dict, List, Tuple, cast

from openai._types import omit
from openai.types.chat import (
    ChatCompletionAssistantMessageParam,
    ChatCompletionContentPartImageParam,
    ChatCompletionContentPartParam,
    ChatCompletionContentPartTextParam,
    ChatCompletionMessageFunctionToolCallParam,
    ChatCompletionMessageParam,
    ChatCompletionSystemMessageParam,
    ChatCompletionToolMessageParam,
    ChatCompletionToolParam,
    ChatCompletionUserMessageParam,
)
from openai.types.shared_params.function_definition import FunctionDefinition
from PIL import Image as PILImage

from src.common.logger import get_logger
from src.llm_models.payload_content.message import ImageMessagePart, Message, RoleType, TextMessagePart
from src.llm_models.payload_content.resp_format import RespFormat, RespFormatType
from src.llm_models.payload_content.tool_option import ToolCall, ToolOption

from .constants import SUPPORTED_OPENAI_IMAGE_FORMATS

logger = get_logger("llm_models")

def _build_text_content_part(text: str) -> ChatCompletionContentPartTextParam:
    """构建文本内容片段。

    Args:
        text: 文本内容。

    Returns:
        ChatCompletionContentPartTextParam: OpenAI 兼容的文本片段。
    """
    return {
        "type": "text",
        "text": text,
    }


def _build_image_content_part(part: ImageMessagePart) -> ChatCompletionContentPartImageParam:
    """构建图片内容片段。

    Args:
        part: 内部图片片段。

    Returns:
        ChatCompletionContentPartImageParam: OpenAI 兼容的图片片段。
    """
    normalized_image = _normalize_image_part_for_openai(part)
    if normalized_image is None:
        raise ValueError("图片数据无效，无法构建图片消息片段")

    image_format, image_base64 = normalized_image
    return {
        "type": "image_url",
        "image_url": {
            "url": f"data:image/{image_format};base64,{image_base64}",
        },
    }


def _normalize_image_part_for_openai(part: ImageMessagePart) -> Tuple[str, str] | None:
    """将图片片段规范化为 OpenAI 兼容格式。

    Args:
        part: 内部图片片段。

    Returns:
        Tuple[str, str] | None: `(image_format, image_base64)`；无法解析时返回 `None`。
    """
    try:
        image_bytes = base64.b64decode(part.image_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        logger.warning(f"图片 Base64 解码失败，已跳过该图片片段: {exc}")
        return None

    try:
        with PILImage.open(io.BytesIO(image_bytes)) as image:
            image_format = (image.format or part.normalized_image_format).lower()
            if image_format in {"jpg", "jpeg"}:
                image_format = "jpeg"

            if image_format in SUPPORTED_OPENAI_IMAGE_FORMATS:
                return image_format, part.image_base64

            if image_format == "gif":
                frame_count = getattr(image, "n_frames", 1)
                frames: List[PILImage.Image] = []
                durations: List[int] = []

                for frame_index in range(frame_count):
                    image.seek(frame_index)
                    frame = image.copy()
                    if frame.mode not in {"RGB", "RGBA"}:
                        frame = frame.convert("RGBA")
                    frames.append(frame)
                    durations.append(int(image.info.get("duration", 100) or 100))

                output_buffer = io.BytesIO()
                save_kwargs: Dict[str, Any] = {
                    "format": "WEBP",
                    "save_all": True,
                    "append_images": frames[1:],
                    "duration": durations,
                    "loop": int(image.info.get("loop", 0) or 0),
                }
                if frame_count > 1:
                    save_kwargs["lossless"] = True

                frames[0].save(output_buffer, **save_kwargs)
                converted_base64 = base64.b64encode(output_buffer.getvalue()).decode("utf-8")
                return "webp", converted_base64

            image.seek(0)
            normalized_image = image.copy()
            if normalized_image.mode not in {"RGB", "RGBA"}:
                normalized_image = normalized_image.convert("RGBA")

            output_buffer = io.BytesIO()
            normalized_image.save(output_buffer, format="PNG")
            converted_base64 = base64.b64encode(output_buffer.getvalue()).decode("utf-8")
            return "png", converted_base64
    except Exception as exc:
        logger.warning(f"图片内容无法被识别为有效图片，已跳过该图片片段: {exc}")
        return None


def _convert_response_format(response_format: RespFormat | None) -> Any:
    """将内部响应格式转换为 OpenAI 兼容结构。

    Args:
        response_format: 内部响应格式定义。

    Returns:
        Any: OpenAI SDK 可接受的响应格式参数；未指定时返回 `omit`。
    """
    if response_format is None or response_format.format_type == RespFormatType.TEXT:
        return omit
    if response_format.format_type == RespFormatType.JSON_OBJ:
        return {"type": "json_object"}
    if response_format.format_type == RespFormatType.JSON_SCHEMA:
        return {
            "type": "json_schema",
            "json_schema": response_format.schema,
        }
    return omit


def _convert_text_only_message_content(
    message: Message,
) -> str | List[ChatCompletionContentPartTextParam]:
    """将仅允许文本的消息转换为 OpenAI 兼容内容。

    Args:
        message: 内部统一消息对象。

    Returns:
        str | List[ChatCompletionContentPartTextParam]: 文本内容结构。

    Raises:
        ValueError: 当消息中包含非文本片段时抛出。
    """
    if not message.parts:
        return ""
    if len(message.parts) == 1 and isinstance(message.parts[0], TextMessagePart):
        return message.parts[0].text

    content: List[ChatCompletionContentPartTextParam] = []
    for part in message.parts:
        if not isinstance(part, TextMessagePart):
            raise ValueError(f"{message.role.value} 消息仅支持文本片段")
        if not part.text.strip():
            continue
        content.append(_build_text_content_part(part.text))
    if not content:
        return ""
    return content


def _convert_user_message_content(message: Message) -> str | List[ChatCompletionContentPartParam]:
    """将用户消息转换为 OpenAI 兼容内容。

    Args:
        message: 内部统一消息对象。

    Returns:
        str | List[ChatCompletionContentPartParam]: 用户消息内容结构。
    """
    if len(message.parts) == 1 and isinstance(message.parts[0], TextMessagePart):
        return message.parts[0].text

    content: List[ChatCompletionContentPartParam] = []
    for part in message.parts:
        if isinstance(part, TextMessagePart):
            if part.text.strip():
                content.append(_build_text_content_part(part.text))
            continue

        normalized_image = _normalize_image_part_for_openai(part)
        if normalized_image is None:
            content.append(_build_text_content_part("[图片内容不可用]"))
            continue

        image_format, image_base64 = normalized_image
        content.append(
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:image/{image_format};base64,{image_base64}",
                },
            }
        )
    if not content:
        return ""
    return content


def _convert_assistant_tool_calls(tool_calls: List[ToolCall]) -> List[ChatCompletionMessageFunctionToolCallParam]:
    """将内部工具调用转换为 OpenAI assistant tool_calls 结构。

    Args:
        tool_calls: 内部工具调用列表。

    Returns:
        List[ChatCompletionMessageFunctionToolCallParam]: OpenAI 兼容工具调用结构。
    """
    converted_tool_calls: List[ChatCompletionMessageFunctionToolCallParam] = []
    for tool_call in tool_calls:
        converted_tool_calls.append(
            {
                "id": tool_call.call_id,
                "type": "function",
                "function": {
                    "name": tool_call.func_name,
                    "arguments": json.dumps(tool_call.args or {}, ensure_ascii=False),
                },
            }
        )
    return converted_tool_calls


def _sanitize_messages_for_toolless_request(messages: List[Message]) -> List[Message]:
    """在无工具请求时清洗历史工具调用链，避免兼容接口拒收消息。"""
    sanitized_messages: List[Message] = []

    for message in messages:
        if message.role == RoleType.Tool:
            continue

        if message.role == RoleType.Assistant and message.tool_calls:
            if not message.parts:
                continue
            assistant_message = Message(
                role=message.role,
                parts=list(message.parts),
                tool_call_id=message.tool_call_id,
                tool_name=message.tool_name,
                tool_calls=None,
            )
            sanitized_messages.append(assistant_message)
            continue

        sanitized_messages.append(message)

    return sanitized_messages


def _convert_messages(messages: List[Message]) -> List[ChatCompletionMessageParam]:
    """将内部消息列表转换为 OpenAI 兼容消息列表。

    Args:
        messages: 内部统一消息列表。

    Returns:
        List[ChatCompletionMessageParam]: OpenAI SDK 所需的消息结构列表。
    """
    converted_messages: List[ChatCompletionMessageParam] = []
    for message in messages:
        if message.role == RoleType.System:
            system_payload: ChatCompletionSystemMessageParam = {
                "role": "system",
                "content": _convert_text_only_message_content(message),
            }
            converted_messages.append(system_payload)
            continue

        if message.role == RoleType.User:
            user_payload: ChatCompletionUserMessageParam = {
                "role": "user",
                "content": _convert_user_message_content(message),
            }
            converted_messages.append(user_payload)
            continue

        if message.role == RoleType.Assistant:
            assistant_payload: ChatCompletionAssistantMessageParam = {
                "role": "assistant",
                "content": None if not message.parts and message.tool_calls else _convert_text_only_message_content(message),
            }
            if message.tool_calls:
                assistant_payload["tool_calls"] = _convert_assistant_tool_calls(message.tool_calls)
            converted_messages.append(assistant_payload)
            continue

        if message.role == RoleType.Tool:
            if message.tool_call_id is None:
                raise ValueError("Tool 消息缺少 tool_call_id")
            tool_payload: ChatCompletionToolMessageParam = {
                "role": "tool",
                "content": _convert_text_only_message_content(message),
                "tool_call_id": message.tool_call_id,
            }
            converted_messages.append(tool_payload)
            continue

        raise ValueError(f"不支持的消息角色：{message.role}")

    return converted_messages


def _convert_tool_options(tool_options: List[ToolOption]) -> List[ChatCompletionToolParam]:
    """将工具定义转换为 OpenAI 兼容的工具列表。

    Args:
        tool_options: 内部统一工具定义列表。

    Returns:
        List[ChatCompletionToolParam]: OpenAI SDK 所需的工具定义列表。
    """
    converted_tools: List[ChatCompletionToolParam] = []
    for tool_option in tool_options:
        parameters_schema = cast(
            Dict[str, object],
            tool_option.parameters_schema or {"type": "object", "properties": {}, "required": []},
        )
        function_schema: FunctionDefinition = {
            "name": tool_option.name,
            "description": tool_option.description,
            "parameters": parameters_schema,
        }
        converted_tools.append(
            {
                "type": "function",
                "function": function_schema,
            }
        )
    return converted_tools
