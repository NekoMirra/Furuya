import json
import re
from typing import Any, Dict, List, Tuple
from urllib.parse import urlparse
from uuid import uuid4

from json_repair import repair_json
from openai import APIStatusError
from openai._types import Omit, omit
from openai.types.chat import ChatCompletion

from src.common.logger import get_logger
from src.config.model_configs import APIProvider, ReasoningParseMode, ToolArgumentParseMode
from src.llm_models.exceptions import EmptyResponseException, RespParseException
from src.llm_models.payload_content.tool_option import (
    TOOL_CALL_SOURCE_EXTRA_KEY,
    TOOL_CALL_SOURCE_REASONING,
    TOOL_CALL_SOURCE_RESPONSE,
    ToolCall,
)

from ..base_client import APIResponse, UsageTuple
from .constants import (
    PROVIDER_REASONING_KEYS_BY_DOMAIN,
    THINK_CONTENT_PATTERN,
    XML_FUNCTION_CALL_PATTERN,
    XML_PARAMETER_PATTERN,
    XML_TOOL_CALL_PATTERN,
)

logger = get_logger("llm_models")

def _build_fallback_tool_call_id(prefix: str) -> str:
    """为缺失原始调用 ID 的工具调用生成唯一兜底标识。"""

    normalized_prefix = str(prefix).strip() or "tool_call"
    return f"{normalized_prefix}_{uuid4().hex}"


def _build_tool_call_extra_content(source: str) -> Dict[str, Any]:
    """构造工具调用来源元信息。"""

    return {TOOL_CALL_SOURCE_EXTRA_KEY: source}


def _set_tool_call_source(tool_call: ToolCall, source: str) -> ToolCall:
    """给工具调用补充来源标记，保留已有 provider metadata。"""

    extra_content = dict(tool_call.extra_content or {})
    extra_content[TOOL_CALL_SOURCE_EXTRA_KEY] = source
    tool_call.extra_content = extra_content
    return tool_call


def _build_reasoning_key(api_provider: APIProvider) -> str:
    """根据 provider 构建可读取的原生推理字段名。"""
    normalized_base_url = api_provider.base_url.strip()
    if not normalized_base_url:
        return "reasoning_content"
    parsed_url = urlparse(normalized_base_url if "://" in normalized_base_url else f"//{normalized_base_url}")
    provider_hostname = (parsed_url.hostname or "").lower()
    return PROVIDER_REASONING_KEYS_BY_DOMAIN.get(provider_hostname, "reasoning_content")


def _extract_reasoning_content(message_part: Any, reasoning_key: str) -> str | None:
    """从 OpenAI 兼容响应对象中读取原生推理内容。

    不同兼容服务商对推理字段命名并不完全一致。这里集中处理字段访问，
    避免解析路径里散落 provider 特判；具体字段名由 provider 决定。
    """
    native_reasoning = getattr(message_part, reasoning_key, None)
    if isinstance(native_reasoning, str) and native_reasoning:
        return native_reasoning
    return None


def _normalize_reasoning_parse_mode(parse_mode: str | ReasoningParseMode) -> ReasoningParseMode:
    """将配置中的推理解析模式收敛为枚举值。

    Args:
        parse_mode: 原始解析模式配置。

    Returns:
        ReasoningParseMode: 规范化后的解析模式；未知值会回退为 `AUTO`。
    """
    if isinstance(parse_mode, ReasoningParseMode):
        return parse_mode
    try:
        return ReasoningParseMode(parse_mode)
    except ValueError:
        logger.warning(f"未识别的推理解析模式 {parse_mode}，已回退为 auto")
        return ReasoningParseMode.AUTO


def _normalize_tool_argument_parse_mode(parse_mode: str | ToolArgumentParseMode) -> ToolArgumentParseMode:
    """将配置中的工具参数解析模式收敛为枚举值。

    Args:
        parse_mode: 原始解析模式配置。

    Returns:
        ToolArgumentParseMode: 规范化后的解析模式；未知值会回退为 `AUTO`。
    """
    if isinstance(parse_mode, ToolArgumentParseMode):
        return parse_mode
    try:
        return ToolArgumentParseMode(parse_mode)
    except ValueError:
        logger.warning(f"未识别的工具参数解析模式 {parse_mode}，已回退为 auto")
        return ToolArgumentParseMode.AUTO

def _extract_usage_record(usage: Any) -> UsageTuple | None:
    """从响应对象中提取 usage 三元组。

    Args:
        usage: OpenAI SDK 返回的 usage 对象。

    Returns:
        UsageTuple | None: `(prompt_tokens, completion_tokens, total_tokens)`。
    """
    if usage is None:
        return None
    prompt_tokens = getattr(usage, "prompt_tokens", 0) or 0
    prompt_cache_hit_tokens = getattr(usage, "prompt_cache_hit_tokens", 0) or 0
    prompt_cache_miss_tokens = getattr(usage, "prompt_cache_miss_tokens", 0) or 0
    prompt_tokens_details = getattr(usage, "prompt_tokens_details", None)
    if prompt_cache_hit_tokens == 0 and prompt_tokens_details is not None:
        prompt_cache_hit_tokens = getattr(prompt_tokens_details, "cached_tokens", 0) or 0
    if prompt_cache_miss_tokens == 0 and prompt_cache_hit_tokens > 0:
        prompt_cache_miss_tokens = max(prompt_tokens - prompt_cache_hit_tokens, 0)
    return (
        prompt_tokens,
        getattr(usage, "completion_tokens", 0) or 0,
        getattr(usage, "total_tokens", 0) or 0,
        prompt_cache_hit_tokens,
        prompt_cache_miss_tokens,
    )


def _parse_tool_arguments(
    raw_arguments: str,
    parse_mode: ToolArgumentParseMode,
    response: Any,
) -> Dict[str, Any]:
    """解析工具调用参数字符串。

    Args:
        raw_arguments: 工具调用参数原始字符串。
        parse_mode: 参数解析模式。
        response: 原始响应对象，用于异常上下文。

    Returns:
        Dict[str, Any]: 解析后的参数字典。

    Raises:
        RespParseException: 当参数无法解析为字典时抛出。
    """
    if not raw_arguments.strip():
        return {}

    try:
        if parse_mode == ToolArgumentParseMode.STRICT:
            arguments: Any = json.loads(raw_arguments)
        elif parse_mode == ToolArgumentParseMode.REPAIR:
            arguments = repair_json(raw_arguments, return_objects=True, logging=False)
        else:
            arguments = repair_json(raw_arguments, return_objects=True, logging=False)
            if isinstance(arguments, str) and parse_mode in {
                ToolArgumentParseMode.AUTO,
                ToolArgumentParseMode.DOUBLE_DECODE,
            }:
                arguments = repair_json(arguments, return_objects=True, logging=False)
    except json.JSONDecodeError as exc:
        raise RespParseException(response, f"响应解析失败，无法解析工具调用参数。原始参数：{raw_arguments}") from exc

    if not isinstance(arguments, dict):
        raise RespParseException(
            response,
            f"响应解析失败，工具调用参数必须解析为字典，实际类型为 {type(arguments).__name__}。",
        )
    return arguments


def _extract_reasoning_and_content(
    content: str,
    parse_mode: ReasoningParseMode,
) -> Tuple[str | None, str | None]:
    """从文本内容中提取推理内容与正式输出。

    Args:
        content: 模型返回的文本内容。
        parse_mode: 推理解析模式。

    Returns:
        Tuple[str | None, str | None]: `(reasoning_content, content)`。
    """
    if parse_mode in {ReasoningParseMode.NATIVE, ReasoningParseMode.NONE}:
        return None, content

    match = THINK_CONTENT_PATTERN.match(content)
    if not match:
        return None, content
    if match.group("think") is not None:
        reasoning_content = match.group("think").strip() or None
        final_content = match.group("content").strip() or None
        return reasoning_content, final_content
    if match.group("think_unclosed") is not None:
        return match.group("think_unclosed").strip() or None, None
    return None, match.group("content_only").strip() or None


def _extract_xml_tool_calls(
    raw_text: str | None,
    parse_mode: ToolArgumentParseMode,
    response: Any,
    *,
    source: str,
) -> Tuple[str | None, List[ToolCall] | None]:
    """从 XML 风格文本中兜底提取工具调用。"""
    if not isinstance(raw_text, str) or not raw_text.strip():
        return raw_text, None

    tool_calls: List[ToolCall] = []

    def _coerce_xml_parameter_value(raw_value: str) -> Any:
        normalized_value = raw_value.strip()
        if not normalized_value:
            return ""
        lowered_value = normalized_value.lower()
        if lowered_value == "true":
            return True
        if lowered_value == "false":
            return False
        if lowered_value in {"null", "none"}:
            return None
        if normalized_value.startswith(("{", "[")):
            try:
                return repair_json(normalized_value, return_objects=True, logging=False)
            except Exception:
                return normalized_value
        return normalized_value

    def _parse_xml_parameters(raw_arguments: str) -> Dict[str, Any] | None:
        parameters = {
            match.group("name").strip(): _coerce_xml_parameter_value(match.group("value"))
            for match in XML_PARAMETER_PATTERN.finditer(raw_arguments)
        }
        return parameters or None

    def _replace_tool_call(match: re.Match[str]) -> str:
        body = match.group("body")
        function_match = XML_FUNCTION_CALL_PATTERN.search(body)
        if function_match is None:
            return match.group(0)

        function_name = function_match.group("name").strip()
        raw_arguments = function_match.group("arguments").strip()
        arguments = _parse_xml_parameters(raw_arguments)
        if arguments is None:
            arguments = _parse_tool_arguments(raw_arguments, parse_mode, response) if raw_arguments else {}
        tool_calls.append(
            ToolCall(
                call_id=_build_fallback_tool_call_id("xml_tool_call"),
                func_name=function_name,
                args=arguments,
                extra_content=_build_tool_call_extra_content(source),
            )
        )
        return ""

    cleaned_text = XML_TOOL_CALL_PATTERN.sub(_replace_tool_call, raw_text).strip() or None
    return cleaned_text, tool_calls or None


def _get_content_block_value(content_block: Any, key: str) -> Any:
    """读取 OpenAI 兼容 content block 的字段，兼容 dict 与 SDK 对象。"""

    if isinstance(content_block, dict):
        return content_block.get(key)
    return getattr(content_block, key, None)


def _extract_content_block_text(content_block: Any) -> str:
    """从 content block 中提取文本字段。"""

    for key in ("text", "content", "reasoning", "summary"):
        value = _get_content_block_value(content_block, key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def _normalize_content_block_arguments(raw_arguments: Any, parse_mode: ToolArgumentParseMode, response: Any) -> Dict[str, Any]:
    """将 content block 内的工具参数规范化为字典。"""

    if raw_arguments is None:
        return {}
    if isinstance(raw_arguments, dict):
        return raw_arguments
    if isinstance(raw_arguments, str):
        normalized_arguments = raw_arguments.strip()
        if not normalized_arguments:
            return {}
        return _parse_tool_arguments(normalized_arguments, parse_mode, response)
    return {"value": raw_arguments}


def _extract_content_block_tool_call(
    content_block: Any,
    parse_mode: ToolArgumentParseMode,
    response: Any,
    *,
    source: str,
) -> ToolCall | None:
    """从 content block 中提取工具调用。"""

    block_type = str(_get_content_block_value(content_block, "type") or "").strip().lower()
    if block_type not in {"tool_use", "tool_call", "function_call"}:
        return None

    function_info = _get_content_block_value(content_block, "function")
    if function_info is not None:
        call_name = _get_content_block_value(function_info, "name")
        raw_arguments = _get_content_block_value(function_info, "arguments")
    else:
        call_name = _get_content_block_value(content_block, "name") or _get_content_block_value(content_block, "func_name")
        raw_arguments = (
            _get_content_block_value(content_block, "input")
            or _get_content_block_value(content_block, "arguments")
            or _get_content_block_value(content_block, "args")
        )

    if not isinstance(call_name, str) or not call_name.strip():
        raise RespParseException(response, "响应解析失败，content block 工具调用缺少 name 字段。")

    call_id = (
        _get_content_block_value(content_block, "id")
        or _get_content_block_value(content_block, "tool_call_id")
        or _get_content_block_value(content_block, "call_id")
        or _build_fallback_tool_call_id("content_block_tool_call")
    )
    return ToolCall(
        call_id=str(call_id),
        func_name=call_name.strip(),
        args=_normalize_content_block_arguments(raw_arguments, parse_mode, response),
        extra_content=_build_tool_call_extra_content(source),
    )


def _extract_content_blocks(
    message_content: Any,
    parse_mode: ToolArgumentParseMode,
    response: Any,
) -> tuple[str | None, str | None, List[ToolCall] | None]:
    """解析同时包含 reasoning/text/tool_use 的 content block 响应。"""

    if not isinstance(message_content, list):
        return None, None, None

    reasoning_parts: List[str] = []
    content_parts: List[str] = []
    tool_calls: List[ToolCall] = []
    for content_block in message_content:
        block_type = str(_get_content_block_value(content_block, "type") or "").strip().lower()
        if block_type in {"reasoning", "reasoning_content", "thinking", "thought"}:
            block_text = _extract_content_block_text(content_block).strip()
            if block_text:
                reasoning_parts.append(block_text)
            continue

        tool_call = _extract_content_block_tool_call(
            content_block,
            parse_mode,
            response,
            source=TOOL_CALL_SOURCE_RESPONSE,
        )
        if tool_call is not None:
            tool_calls.append(tool_call)
            continue

        if block_type in {"text", "output_text", "message"}:
            block_text = _extract_content_block_text(content_block).strip()
            if block_text:
                content_parts.append(block_text)

    tool_call_source = TOOL_CALL_SOURCE_REASONING if reasoning_parts and not content_parts else TOOL_CALL_SOURCE_RESPONSE
    tool_calls = [_set_tool_call_source(tool_call, tool_call_source) for tool_call in tool_calls]
    reasoning_content = "\n".join(reasoning_parts).strip() or None
    content = "\n".join(content_parts).strip() or None
    return reasoning_content, content, tool_calls or None


def _log_length_truncation(finish_reason: str | None, model_name: str | None) -> None:
    """记录因长度截断导致的告警日志。

    Args:
        finish_reason: OpenAI 兼容接口返回的完成原因。
        model_name: 上游返回的模型标识。
    """
    if finish_reason == "length":
        logger.info(f"模型{model_name or ''}因为超过最大 max_token 限制，可能仅输出部分内容，可视情况调整")


def _apply_xml_tool_call_fallback(
    response: APIResponse,
    parse_mode: ToolArgumentParseMode,
    raw_response: Any,
) -> None:
    """当上游未返回标准 tool_calls 时，尝试从 XML 文本兜底解析。

    这是一个暂时性处理方法，用来兼容思维链中混入工具调用的返回格式，
    后续可能随着模型或上游接口的规范化而变更。
    """
    if response.tool_calls:
        return

    reasoning_content, tool_calls = _extract_xml_tool_calls(
        response.reasoning_content,
        parse_mode,
        raw_response,
        source=TOOL_CALL_SOURCE_REASONING,
    )
    if reasoning_content != response.reasoning_content:
        response.reasoning_content = reasoning_content
    if tool_calls:
        response.tool_calls = tool_calls
        if not response.content and reasoning_content:
            response.content = reasoning_content
            response.reasoning_content = None
        logger.warning("OpenAI 兼容响应未返回标准 tool_calls，已从 XML 文本兜底解析工具调用")
        return

    cleaned_content, tool_calls = _extract_xml_tool_calls(
        response.content,
        parse_mode,
        raw_response,
        source=TOOL_CALL_SOURCE_RESPONSE,
    )
    if cleaned_content != response.content:
        response.content = cleaned_content
    if tool_calls:
        response.tool_calls = tool_calls
        logger.warning("OpenAI 兼容响应未返回标准 tool_calls，已从 XML 文本兜底解析工具调用")


def _coerce_openai_argument(value: Any) -> Any | Omit:
    """将可选参数转换为 OpenAI SDK 期望的值。

    Args:
        value: 原始参数值。

    Returns:
        Any | Omit: `None` 会被转换为 `omit`，其余值原样返回。
    """
    if value is None:
        return omit
    return value


def _snapshot_openai_argument(value: Any | Omit) -> Any | None:
    """将 OpenAI SDK 参数转换为适合写入快照的普通值。"""
    if value is omit:
        return None
    return value


def _build_api_status_message(error: APIStatusError) -> str:
    """构建更适合记录和展示的状态错误信息。

    Args:
        error: OpenAI SDK 抛出的状态错误。

    Returns:
        str: 拼装后的错误信息。
    """
    message_parts: List[str] = []
    if getattr(error, "message", None):
        message_parts.append(str(error.message))
    response_text = getattr(getattr(error, "response", None), "text", None)
    if response_text:
        message_parts.append(str(response_text))
    if message_parts:
        return " | ".join(message_parts)
    return f"上游接口返回状态码 {error.status_code}"


def _is_max_tokens_unsupported_error(error: APIStatusError) -> bool:
    """判断该 400 错误是否为「max_tokens 不被支持、应改用 max_completion_tokens」。

    以错误原文匹配为主判据（OpenAI 的报错即 "Use 'max_completion_tokens' instead."）。
    错误正文可能落在 error.message，也可能仅落在 response.text（如经代理/网关，或 SDK
    未解析到标准 error 结构时），故复用 _build_api_status_message 同时覆盖两者。

    Args:
        error: OpenAI SDK 抛出的状态错误。

    Returns:
        bool: 命中该特征返回 True。
    """
    if error.status_code != 400:
        return False
    return "max_completion_tokens" in _build_api_status_message(error).lower()

def _default_normal_response_parser(
    resp: ChatCompletion,
    *,
    reasoning_parse_mode: ReasoningParseMode,
    tool_argument_parse_mode: ToolArgumentParseMode,
    reasoning_key: str,
) -> Tuple[APIResponse, UsageTuple | None]:
    """解析 OpenAI 兼容的非流式响应。

    Args:
        resp: OpenAI SDK 返回的聊天补全响应。
        reasoning_parse_mode: 推理内容解析模式。
        tool_argument_parse_mode: 工具参数解析模式。
        reasoning_key: 允许读取的原生推理字段名。

    Returns:
        Tuple[APIResponse, UsageTuple | None]: 解析后的响应与 usage 统计。

    Raises:
        EmptyResponseException: 当 choices 为空或响应内容为空时抛出。
    """
    choices = getattr(resp, "choices", None)
    if not choices:
        raise EmptyResponseException(resp, "响应解析失败，choices 为空或缺失")

    api_response = APIResponse()
    message_part = choices[0].message
    native_reasoning = _extract_reasoning_content(message_part, reasoning_key)
    raw_message_content = message_part.content
    message_content = raw_message_content if isinstance(raw_message_content, str) else None
    content_block_reasoning, content_block_content, content_block_tool_calls = _extract_content_blocks(
        raw_message_content,
        tool_argument_parse_mode,
        resp,
    )

    if native_reasoning is not None and reasoning_parse_mode != ReasoningParseMode.NONE:
        api_response.reasoning_content = native_reasoning
        api_response.content = message_content or content_block_content
    elif isinstance(message_content, str) and message_content:
        reasoning_content, final_content = _extract_reasoning_and_content(
            content=message_content,
            parse_mode=reasoning_parse_mode,
        )
        api_response.reasoning_content = reasoning_content
        api_response.content = final_content
    else:
        api_response.reasoning_content = content_block_reasoning
        api_response.content = content_block_content
        api_response.tool_calls = content_block_tool_calls

    tool_calls = getattr(message_part, "tool_calls", None) or []
    if tool_calls:
        api_response.tool_calls = []
        for tool_call in tool_calls:
            if tool_call.type != "function":
                raise RespParseException(resp, f"响应解析失败，暂不支持工具调用类型 {tool_call.type}。")
            raw_arguments = tool_call.function.arguments or ""
            arguments = _parse_tool_arguments(raw_arguments, tool_argument_parse_mode, resp)
            api_response.tool_calls.append(
                ToolCall(
                    call_id=tool_call.id,
                    func_name=tool_call.function.name,
                    args=arguments,
                    extra_content=_build_tool_call_extra_content(
                        TOOL_CALL_SOURCE_REASONING
                        if api_response.reasoning_content
                        else TOOL_CALL_SOURCE_RESPONSE
                    ),
                )
            )
    elif content_block_tool_calls:
        api_response.tool_calls = content_block_tool_calls

    usage_record = _extract_usage_record(getattr(resp, "usage", None))
    api_response.raw_data = resp

    finish_reason = getattr(resp.choices[0], "finish_reason", None)
    _log_length_truncation(finish_reason, getattr(resp, "model", None))
    _apply_xml_tool_call_fallback(api_response, tool_argument_parse_mode, resp)

    if not api_response.content and not api_response.tool_calls:
        raise EmptyResponseException(resp)

    return api_response, usage_record
