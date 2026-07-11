import base64
import binascii
import json
from typing import Any, Dict, List, Tuple, cast

from google.genai.types import (
    Content,
    ContentListUnion,
    ContentUnion,
    FunctionCall,
    FunctionDeclaration,
    FunctionResponse,
    Part,
    Tool,
)

from src.llm_models.payload_content.message import ImageMessagePart, Message, RoleType, TextMessagePart
from src.llm_models.payload_content.resp_format import RespFormat
from src.llm_models.payload_content.tool_option import ToolCall, ToolOption

from .constants import (
    GEMINI_EXTRA_CONTENT_PROVIDER_KEY,
    GEMINI_EXTRA_CONTENT_THOUGHT_SIGNATURE_KEY,
    GEMINI_FALLBACK_THOUGHT_SIGNATURE,
)

def _normalize_image_mime_type(image_format: str) -> str:
    """将图片格式名称转换为标准 MIME 类型。

    Args:
        image_format: 图片格式名，例如 `png`、`jpg`。

    Returns:
        str: 规范化后的图片 MIME 类型。
    """
    normalized_image_format = image_format.lower()
    if normalized_image_format in {"jpg", "jpeg"}:
        return "image/jpeg"
    return f"image/{normalized_image_format}"


def _build_non_tool_parts(message: Message) -> List[Part]:
    """将消息中的文本与图片片段转换为 Gemini `Part` 列表。

    Args:
        message: 内部统一消息对象。

    Returns:
        List[Part]: Gemini 所需的内容片段列表。
    """
    converted_parts: List[Part] = []
    for message_part in message.parts:
        if isinstance(message_part, TextMessagePart):
            converted_parts.append(Part.from_text(text=message_part.text))
            continue
        if isinstance(message_part, ImageMessagePart):
            converted_parts.append(
                Part.from_bytes(
                    data=base64.b64decode(message_part.image_base64),
                    mime_type=_normalize_image_mime_type(message_part.normalized_image_format),
                )
            )
    return converted_parts


def _normalize_function_response_payload(message: Message) -> Dict[str, Any]:
    """将内部工具结果消息转换为 Gemini 函数响应负载。

    Args:
        message: 工具结果消息。

    Returns:
        Dict[str, Any]: 可用于 `Part.from_function_response()` 的响应对象。
    """
    content = message.content
    if isinstance(content, str):
        stripped_content = content.strip()
        if not stripped_content:
            return {}
        try:
            parsed_content = json.loads(stripped_content)
        except json.JSONDecodeError:
            return {"result": content}
        if isinstance(parsed_content, dict):
            return parsed_content
        return {"result": parsed_content}

    return {"result": content}


def _build_gemini_tool_call_extra_content(thought_signature: bytes | None) -> Dict[str, Any] | None:
    """将 Gemini thought signature 编码为内部工具调用附加信息。"""
    if not thought_signature:
        return None
    return {
        GEMINI_EXTRA_CONTENT_PROVIDER_KEY: {
            GEMINI_EXTRA_CONTENT_THOUGHT_SIGNATURE_KEY: base64.b64encode(thought_signature).decode("ascii")
        }
    }


def _extract_gemini_thought_signature(tool_call: ToolCall) -> bytes | None:
    """从内部工具调用附加信息中提取 Gemini thought signature。"""
    if not tool_call.extra_content:
        return None

    provider_payload = tool_call.extra_content.get(GEMINI_EXTRA_CONTENT_PROVIDER_KEY)
    if not isinstance(provider_payload, dict):
        return None

    raw_thought_signature = provider_payload.get(GEMINI_EXTRA_CONTENT_THOUGHT_SIGNATURE_KEY)
    if isinstance(raw_thought_signature, bytes):
        return raw_thought_signature
    if not isinstance(raw_thought_signature, str):
        return None

    normalized_signature = raw_thought_signature.strip()
    if not normalized_signature:
        return None

    try:
        return base64.b64decode(normalized_signature.encode("ascii"), validate=True)
    except (binascii.Error, ValueError):
        return normalized_signature.encode("utf-8")


def _build_gemini_function_call_part(
    tool_call: ToolCall,
    *,
    inject_fallback_signature: bool,
) -> Part:
    """根据内部工具调用构建 Gemini function call part。"""
    thought_signature = _extract_gemini_thought_signature(tool_call)
    if thought_signature is None and inject_fallback_signature:
        thought_signature = GEMINI_FALLBACK_THOUGHT_SIGNATURE

    return Part(
        function_call=FunctionCall(
            id=tool_call.call_id,
            name=tool_call.func_name,
            args=tool_call.args or {},
        ),
        thought_signature=thought_signature,
    )


def _extract_response_json_schema(response_format: RespFormat) -> Dict[str, object] | None:
    """从内部响应格式中提取可供 Gemini 使用的 JSON Schema。

    Args:
        response_format: 输出格式定义。

    Returns:
        Dict[str, object] | None: 可直接传给 `response_json_schema` 的 JSON Schema。
    """
    schema_payload = response_format.get_schema_object()
    if schema_payload is None:
        return None
    return cast(Dict[str, object], schema_payload)


def _convert_messages(messages: List[Message]) -> Tuple[ContentListUnion, str | None]:
    """将内部统一消息列表转换为 Gemini 内容结构。

    Args:
        messages: 内部统一消息列表。

    Returns:
        Tuple[ContentListUnion, str | None]: `contents` 与可选的 `system_instruction`。

    Raises:
        ValueError: 当消息结构无法映射到 Gemini 内容模型时抛出。
    """
    contents: List[ContentUnion] = []
    system_instruction_chunks: List[str] = []
    tool_name_by_call_id: Dict[str, str] = {}

    for message in messages:
        if message.role == RoleType.System:
            system_text = message.get_text_content().strip()
            if not system_text:
                raise ValueError("Gemini 的 system message 必须为非空文本")
            system_instruction_chunks.append(system_text)
            continue

        if message.role == RoleType.User:
            contents.append(Content(role="user", parts=_build_non_tool_parts(message)))
            continue

        if message.role == RoleType.Assistant:
            assistant_parts = _build_non_tool_parts(message)
            if message.tool_calls:
                for tool_call_index, tool_call in enumerate(message.tool_calls):
                    assistant_parts.append(
                        _build_gemini_function_call_part(
                            tool_call,
                            inject_fallback_signature=tool_call_index == 0,
                        )
                    )
                    tool_name_by_call_id[tool_call.call_id] = tool_call.func_name
            contents.append(Content(role="model", parts=assistant_parts))
            continue

        if message.role == RoleType.Tool:
            if not message.tool_call_id:
                raise ValueError("Gemini 工具结果消息缺少 tool_call_id")
            tool_name = (message.tool_name or tool_name_by_call_id.get(message.tool_call_id, "")).strip()
            if not tool_name:
                raise ValueError(
                    f"Gemini 无法根据 tool_call_id={message.tool_call_id} 找到对应的工具名称，"
                    "且消息中未携带 tool_name"
                )
            tool_name_by_call_id[message.tool_call_id] = tool_name
            function_response_part = Part(
                function_response=FunctionResponse(
                    id=message.tool_call_id,
                    name=tool_name,
                    response=_normalize_function_response_payload(message),
                )
            )
            contents.append(Content(role="tool", parts=[function_response_part]))
            continue

        raise ValueError(f"不支持的消息角色: {message.role}")

    system_instruction = "\n\n".join(chunk for chunk in system_instruction_chunks if chunk.strip()) or None
    return contents, system_instruction


def _build_tools(tool_options: List[ToolOption]) -> List[Tool]:
    """将内部工具定义转换为 Gemini `Tool` 列表。

    Args:
        tool_options: 内部统一工具定义列表。

    Returns:
        List[Tool]: Gemini 所需工具列表。
    """
    function_declarations: List[FunctionDeclaration] = []
    for tool_option in tool_options:
        payload: Dict[str, Any] = {
            "name": tool_option.name,
            "description": tool_option.description,
        }
        if tool_option.parameters_schema is not None:
            payload["parameters_json_schema"] = tool_option.parameters_schema
        function_declarations.append(FunctionDeclaration(**payload))
    return [Tool(function_declarations=function_declarations)] if function_declarations else []
