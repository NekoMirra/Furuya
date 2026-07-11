import asyncio
import io
from typing import AsyncIterator, List, Optional, Tuple

from google.genai.types import Candidate, GenerateContentResponse

from src.common.logger import get_logger
from src.llm_models.exceptions import EmptyResponseException, ReqAbortException, RespParseException
from src.llm_models.payload_content.tool_option import ToolCall

from ..base_client import APIResponse, UsageTuple
from .message_convert import _build_gemini_tool_call_extra_content

logger = get_logger("Gemini客户端")

def _get_candidates(response: GenerateContentResponse) -> List[Candidate]:
    """安全获取 Gemini 响应中的候选列表。

    Args:
        response: Gemini 响应对象。

    Returns:
        List[Candidate]: 非空时返回原候选列表，否则返回空列表。
    """
    return response.candidates or []


def _extract_usage_record(response: GenerateContentResponse) -> Optional[UsageTuple]:
    """从 Gemini 响应中提取使用量信息。

    Args:
        response: Gemini 响应对象。

    Returns:
        Optional[UsageTuple]: 统一的使用量三元组；缺失时返回 `None`。
    """
    usage_metadata = getattr(response, "usage_metadata", None)
    if usage_metadata is None:
        return None
    prompt_tokens = getattr(usage_metadata, "prompt_token_count", 0) or 0
    completion_tokens = (
        (getattr(usage_metadata, "candidates_token_count", 0) or 0)
        + (getattr(usage_metadata, "thoughts_token_count", 0) or 0)
    )
    total_tokens = getattr(usage_metadata, "total_token_count", 0) or 0
    return prompt_tokens, completion_tokens, total_tokens


def _extract_finish_reason(response: GenerateContentResponse | None) -> str | None:
    """提取 Gemini 响应的结束原因。

    Args:
        response: Gemini 响应对象。

    Returns:
        str | None: 结束原因字符串；获取失败时返回 `None`。
    """
    if response is None:
        return None
    candidates = _get_candidates(response)
    if not candidates:
        return None
    for candidate in candidates:
        finish_reason = getattr(candidate, "finish_reason", None) or getattr(candidate, "finishReason", None)
        if finish_reason:
            return str(finish_reason)
    return None


def _warn_if_max_tokens_truncated(
    response: GenerateContentResponse | None,
    content: str | None,
    tool_calls: List[ToolCall] | None,
) -> None:
    """在 Gemini 因 token 限制截断时输出警告。

    Args:
        response: Gemini 响应对象。
        content: 已解析的可见文本内容。
        tool_calls: 已解析的工具调用列表。
    """
    finish_reason = _extract_finish_reason(response)
    if finish_reason is None or "MAX_TOKENS" not in finish_reason:
        return
    has_visible_output = bool((content and content.strip()) or tool_calls)
    if has_visible_output:
        logger.warning(
            "Gemini 响应因达到 max_tokens 限制被部分截断，可能影响回复完整性，建议调整模型 max_tokens 配置。"
        )
        return
    logger.warning("Gemini 响应因达到 max_tokens 限制被截断，且未返回可见输出，请检查模型 max_tokens 配置。")


def _collect_function_calls(response: GenerateContentResponse) -> List[ToolCall]:
    """从 Gemini 响应中提取工具调用列表。

    Args:
        response: Gemini 响应对象。

    Returns:
        List[ToolCall]: 规范化后的工具调用列表。

    Raises:
        RespParseException: 当函数调用结构不合法时抛出。
    """
    candidates = _get_candidates(response)
    tool_calls: List[ToolCall] = []

    for candidate in candidates:
        content = getattr(candidate, "content", None)
        parts = getattr(content, "parts", None) or []
        for part in parts:
            function_call = getattr(part, "function_call", None)
            if function_call is None:
                continue

            call_name = getattr(function_call, "name", None)
            call_id = getattr(function_call, "id", None) or f"gemini-tool-call-{len(tool_calls) + 1}"
            call_args = getattr(function_call, "args", None) or {}
            if not isinstance(call_name, str) or not call_name:
                raise RespParseException(response, "响应解析失败，Gemini 工具调用缺少 name 字段")
            if not isinstance(call_args, dict):
                raise RespParseException(response, "响应解析失败，Gemini 工具调用参数无法解析为字典")

            tool_calls.append(
                ToolCall(
                    call_id=call_id,
                    func_name=call_name,
                    args=call_args,
                    extra_content=_build_gemini_tool_call_extra_content(getattr(part, "thought_signature", None)),
                )
            )

    if tool_calls:
        return tool_calls

    raw_function_calls = getattr(response, "function_calls", None)
    if not raw_function_calls:
        return []

    for index, function_call in enumerate(raw_function_calls, start=1):
        call_name = getattr(function_call, "name", None)
        call_id = getattr(function_call, "id", None) or f"gemini-tool-call-{index}"
        call_args = getattr(function_call, "args", None) or {}
        if not isinstance(call_name, str) or not call_name:
            raise RespParseException(response, "响应解析失败，Gemini 工具调用缺少 name 字段")
        if not isinstance(call_args, dict):
            raise RespParseException(response, "响应解析失败，Gemini 工具调用参数无法解析为字典")
        tool_calls.append(ToolCall(call_id=call_id, func_name=call_name, args=call_args))
    return tool_calls


def _process_stream_chunk(
    chunk: GenerateContentResponse,
    content_buffer: io.StringIO,
    tool_calls_buffer: List[ToolCall],
    response: APIResponse,
) -> None:
    """处理单个 Gemini 流式响应块。

    Args:
        chunk: 当前流式响应块。
        content_buffer: 正文缓冲区。
        tool_calls_buffer: 工具调用缓冲区。
        response: 当前累积的统一响应对象。
    """
    candidates = _get_candidates(chunk)
    for candidate in candidates:
        content = getattr(candidate, "content", None)
        parts = getattr(content, "parts", None) or []
        for part in parts:
            part_text = getattr(part, "text", None)
            if not part_text:
                continue
            if getattr(part, "thought", False):
                response.reasoning_content = (response.reasoning_content or "") + part_text
            else:
                content_buffer.write(part_text)

    tool_calls_buffer.extend(_collect_function_calls(chunk))


def _build_stream_api_response(
    content_buffer: io.StringIO,
    tool_calls_buffer: List[ToolCall],
    last_response: GenerateContentResponse | None,
    response: APIResponse,
) -> APIResponse:
    """根据流式缓冲区内容构建统一响应对象。

    Args:
        content_buffer: 正文缓冲区。
        tool_calls_buffer: 工具调用缓冲区。
        last_response: 最后一个 Gemini 响应块。
        response: 已累积的响应对象。

    Returns:
        APIResponse: 构建完成的统一响应对象。

    Raises:
        EmptyResponseException: 响应中既无正文也无工具调用且无思考内容时抛出。
    """
    if content_buffer.tell() > 0:
        response.content = content_buffer.getvalue()
    content_buffer.close()

    if tool_calls_buffer:
        response.tool_calls = list(tool_calls_buffer)
    response.raw_data = last_response

    _warn_if_max_tokens_truncated(last_response, response.content, response.tool_calls)
    if not response.content and not response.tool_calls and not response.reasoning_content:
        raise EmptyResponseException(last_response)
    return response


async def _default_stream_response_handler(
    response_stream: AsyncIterator[GenerateContentResponse],
    interrupt_flag: asyncio.Event | None,
) -> Tuple[APIResponse, Optional[UsageTuple]]:
    """处理 Gemini 流式响应。

    Args:
        response_stream: Gemini 异步流式响应迭代器。
        interrupt_flag: 外部中断标记。

    Returns:
        Tuple[APIResponse, Optional[UsageTuple]]: 统一响应对象与可选的使用量信息。
    """
    content_buffer = io.StringIO()
    tool_calls_buffer: List[ToolCall] = []
    api_response = APIResponse()
    usage_record: Optional[UsageTuple] = None
    last_response: GenerateContentResponse | None = None

    try:
        async for chunk in response_stream:
            last_response = chunk
            if interrupt_flag and interrupt_flag.is_set():
                raise ReqAbortException("请求被外部信号中断")
            _process_stream_chunk(chunk, content_buffer, tool_calls_buffer, api_response)
            usage_record = _extract_usage_record(chunk) or usage_record
        return _build_stream_api_response(content_buffer, tool_calls_buffer, last_response, api_response), usage_record
    except Exception:
        if not content_buffer.closed:
            content_buffer.close()
        raise


def _default_normal_response_parser(
    response: GenerateContentResponse,
) -> Tuple[APIResponse, Optional[UsageTuple]]:
    """解析 Gemini 非流式响应。

    Args:
        response: Gemini 响应对象。

    Returns:
        Tuple[APIResponse, Optional[UsageTuple]]: 统一响应对象与可选的使用量信息。

    Raises:
        EmptyResponseException: 响应中既无正文也无工具调用且无思考内容时抛出。
    """
    api_response = APIResponse(raw_data=response)
    visible_parts: List[str] = []

    for candidate in _get_candidates(response):
        content = getattr(candidate, "content", None)
        parts = getattr(content, "parts", None) or []
        for part in parts:
            part_text = getattr(part, "text", None)
            if not part_text:
                continue
            if getattr(part, "thought", False):
                api_response.reasoning_content = (api_response.reasoning_content or "") + part_text
            else:
                visible_parts.append(part_text)

    api_response.content = "".join(visible_parts).strip() or getattr(response, "text", None)

    tool_calls = _collect_function_calls(response)
    if tool_calls:
        api_response.tool_calls = tool_calls

    usage_record = _extract_usage_record(response)
    _warn_if_max_tokens_truncated(response, api_response.content, api_response.tool_calls)
    if not api_response.content and not api_response.tool_calls and not api_response.reasoning_content:
        raise EmptyResponseException(response, "响应中既无文本内容也无工具调用")
    return api_response, usage_record
