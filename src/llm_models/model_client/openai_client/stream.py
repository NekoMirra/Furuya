import asyncio
import io
from dataclasses import dataclass, field
from typing import Dict, Tuple

from openai import AsyncStream
from openai.types.chat import ChatCompletionChunk
from openai.types.chat.chat_completion_chunk import ChoiceDelta

from src.config.model_configs import ReasoningParseMode, ToolArgumentParseMode
from src.llm_models.exceptions import EmptyResponseException, ReqAbortException, RespParseException
from src.llm_models.payload_content.tool_option import (
    TOOL_CALL_SOURCE_REASONING,
    TOOL_CALL_SOURCE_RESPONSE,
    ToolCall,
)

from ..base_client import APIResponse, UsageTuple
from .response_parse import (
    _apply_xml_tool_call_fallback,
    _build_fallback_tool_call_id,
    _build_tool_call_extra_content,
    _extract_reasoning_and_content,
    _extract_reasoning_content,
    _extract_usage_record,
    _log_length_truncation,
    _parse_tool_arguments,
)

@dataclass(slots=True)
class _StreamedToolCallState:
    """流式工具调用累积状态。"""

    index: int
    call_id: str = ""
    function_name: str = ""
    arguments_buffer: io.StringIO = field(default_factory=io.StringIO)

    def append_arguments(self, arguments_chunk: str) -> None:
        """追加一段工具调用参数字符串。

        Args:
            arguments_chunk: 参数增量片段。
        """
        self.arguments_buffer.write(arguments_chunk)

    def close(self) -> None:
        """关闭内部缓存。"""
        if not self.arguments_buffer.closed:
            self.arguments_buffer.close()


class _OpenAIStreamAccumulator:
    """OpenAI 兼容流式响应累积器。"""

    def __init__(
        self,
        reasoning_parse_mode: ReasoningParseMode,
        tool_argument_parse_mode: ToolArgumentParseMode,
        reasoning_key: str,
    ) -> None:
        """初始化累积器。

        Args:
            reasoning_parse_mode: 推理内容解析模式。
            tool_argument_parse_mode: 工具参数解析模式。
            reasoning_key: 允许读取的原生推理字段名。
        """
        self.reasoning_parse_mode = reasoning_parse_mode
        self.tool_argument_parse_mode = tool_argument_parse_mode
        self.reasoning_key = reasoning_key
        self.reasoning_buffer = io.StringIO()
        self.content_buffer = io.StringIO()
        self.tool_call_states: Dict[int, _StreamedToolCallState] = {}
        self.finish_reason: str | None = None
        self.model_name: str | None = None
        self._using_native_reasoning = False

    def capture_event_metadata(self, event: ChatCompletionChunk) -> None:
        """捕获事件中的完成原因和模型名。

        Args:
            event: 当前流式事件。
        """
        if getattr(event, "model", None) and not self.model_name:
            self.model_name = event.model
        if getattr(event, "choices", None):
            finish_reason = getattr(event.choices[0], "finish_reason", None)
            if finish_reason:
                self.finish_reason = finish_reason

    def process_delta(self, delta: ChoiceDelta) -> None:
        """处理一个增量块。

        Args:
            delta: 当前增量对象。
        """
        self._process_reasoning_delta(delta)
        self._process_tool_call_delta(delta)

    def _process_reasoning_delta(self, delta: ChoiceDelta) -> None:
        """处理推理内容与正式内容。

        Args:
            delta: 当前增量对象。
        """
        native_reasoning = _extract_reasoning_content(delta, self.reasoning_key)
        if native_reasoning is not None:
            self._using_native_reasoning = True
            if self.reasoning_parse_mode != ReasoningParseMode.NONE:
                self.reasoning_buffer.write(native_reasoning)
            return

        content_chunk = getattr(delta, "content", None)
        if not isinstance(content_chunk, str) or content_chunk == "":
            return

        if self.reasoning_parse_mode == ReasoningParseMode.NONE:
            self.content_buffer.write(content_chunk)
            return

        if self.reasoning_parse_mode == ReasoningParseMode.NATIVE:
            self.content_buffer.write(content_chunk)
            return

        self.content_buffer.write(content_chunk)

    def _process_tool_call_delta(self, delta: ChoiceDelta) -> None:
        """处理工具调用增量。

        Args:
            delta: 当前增量对象。
        """
        tool_call_deltas = getattr(delta, "tool_calls", None) or []
        for tool_call_delta in tool_call_deltas:
            state = self.tool_call_states.setdefault(tool_call_delta.index, _StreamedToolCallState(index=tool_call_delta.index))
            if tool_call_delta.id:
                state.call_id = tool_call_delta.id
            function = tool_call_delta.function
            if function is not None and function.name:
                state.function_name = function.name
            if function is not None and function.arguments:
                state.append_arguments(function.arguments)

    def build_response(self) -> APIResponse:
        """构建最终 APIResponse 对象。

        Returns:
            APIResponse: 累积完成的响应对象。

        Raises:
            EmptyResponseException: 当响应中既无可见内容也无工具调用时抛出。
            RespParseException: 当工具调用结构不完整时抛出。
        """
        response = APIResponse()

        content = self.content_buffer.getvalue().strip()
        reasoning_content = self.reasoning_buffer.getvalue().strip()
        if not self._using_native_reasoning and self.reasoning_parse_mode != ReasoningParseMode.NONE and content:
            parsed_reasoning_content, parsed_content = _extract_reasoning_and_content(
                content=content,
                parse_mode=self.reasoning_parse_mode,
            )
            if parsed_reasoning_content:
                reasoning_content = parsed_reasoning_content
            content = parsed_content or ""
        if reasoning_content:
            response.reasoning_content = reasoning_content
        if content:
            response.content = content

        if self.tool_call_states:
            response.tool_calls = []
            for index in sorted(self.tool_call_states):
                state = self.tool_call_states[index]
                if not state.function_name:
                    raise RespParseException(None, f"响应解析失败，工具调用 {index} 缺少函数名。")
                raw_arguments = state.arguments_buffer.getvalue().strip()
                arguments = (
                    _parse_tool_arguments(raw_arguments, self.tool_argument_parse_mode, None)
                    if raw_arguments
                    else None
                )
                call_id = state.call_id or _build_fallback_tool_call_id(f"tool_call_{index}")
                source = TOOL_CALL_SOURCE_REASONING if reasoning_content else TOOL_CALL_SOURCE_RESPONSE
                response.tool_calls.append(
                    ToolCall(
                        call_id=call_id,
                        func_name=state.function_name,
                        args=arguments,
                        extra_content=_build_tool_call_extra_content(source),
                    )
                )

        response.raw_data = {"model": self.model_name} if self.model_name else None
        _apply_xml_tool_call_fallback(response, self.tool_argument_parse_mode, response.raw_data)

        if not response.content and not response.tool_calls:
            raise EmptyResponseException(response.raw_data)

        return response

    def close(self) -> None:
        """关闭内部缓冲区。"""
        if not self.reasoning_buffer.closed:
            self.reasoning_buffer.close()
        if not self.content_buffer.closed:
            self.content_buffer.close()
        for state in self.tool_call_states.values():
            state.close()


async def _default_stream_response_handler(
    resp_stream: AsyncStream[ChatCompletionChunk],
    interrupt_flag: asyncio.Event | None,
    *,
    reasoning_parse_mode: ReasoningParseMode,
    tool_argument_parse_mode: ToolArgumentParseMode,
    reasoning_key: str,
) -> Tuple[APIResponse, UsageTuple | None]:
    """处理 OpenAI 兼容流式响应。

    Args:
        resp_stream: OpenAI SDK 返回的流式响应对象。
        interrupt_flag: 外部中断标记。
        reasoning_parse_mode: 推理内容解析模式。
        tool_argument_parse_mode: 工具参数解析模式。
        reasoning_key: 允许读取的原生推理字段名。

    Returns:
        Tuple[APIResponse, UsageTuple | None]: 解析后的响应与 usage 统计。
    """
    accumulator = _OpenAIStreamAccumulator(
        reasoning_parse_mode=reasoning_parse_mode,
        tool_argument_parse_mode=tool_argument_parse_mode,
        reasoning_key=reasoning_key,
    )
    usage_record: UsageTuple | None = None

    try:
        async for event in resp_stream:
            if interrupt_flag and interrupt_flag.is_set():
                raise ReqAbortException("请求被外部信号中断")

            accumulator.capture_event_metadata(event)
            event_usage = _extract_usage_record(getattr(event, "usage", None))
            if event_usage is not None:
                usage_record = event_usage

            if not getattr(event, "choices", None):
                continue

            accumulator.process_delta(event.choices[0].delta)

        response = accumulator.build_response()
        model_name = None
        if isinstance(response.raw_data, dict):
            model_name = response.raw_data.get("model")
        _log_length_truncation(accumulator.finish_reason, model_name)
        return response, usage_record
    finally:
        accumulator.close()
