from typing import Any, Callable, List, Optional
import asyncio

from src.config.model_configs import ModelInfo
from src.llm_models.model_client.base_client import (
    AudioTranscriptionRequest,
    ClientRequest,
    EmbeddingRequest,
    ResponseRequest,
)
from src.llm_models.payload_content.message import Message
from src.llm_models.payload_content.resp_format import RespFormat
from src.llm_models.payload_content.tool_option import ToolOption
from src.llm_models.utils_model.types import RequestType


class LLMRequestBuildMixin:
    """LLMOrchestrator 的请求构建混入。"""

    def _resolve_effective_temperature(
        self,
        model_info: ModelInfo,
        temperature: Optional[float],
    ) -> Optional[float]:
        """解析响应请求最终使用的温度参数。

        Args:
            model_info: 当前模型信息。
            temperature: 调用方显式传入的温度。

        Returns:
            Optional[float]: 最终生效的温度参数。
        """
        if temperature is not None:
            return temperature
        if model_info.temperature is not None:
            return model_info.temperature
        if "temperature" in model_info.extra_params:
            return model_info.extra_params["temperature"]
        return self.model_for_task.temperature

    def _resolve_effective_max_tokens(
        self,
        model_info: ModelInfo,
        max_tokens: Optional[int],
    ) -> Optional[int]:
        """解析响应请求最终使用的最大输出 token 数。

        Args:
            model_info: 当前模型信息。
            max_tokens: 调用方显式传入的最大 token 数。

        Returns:
            Optional[int]: 最终生效的最大 token 数。
        """
        if max_tokens is not None:
            return max_tokens
        if model_info.max_tokens is not None:
            return model_info.max_tokens
        if "max_tokens" in model_info.extra_params:
            return model_info.extra_params["max_tokens"]
        return self.model_for_task.max_tokens

    def _build_response_request(
        self,
        model_info: ModelInfo,
        message_list: List[Message],
        tool_options: List[ToolOption] | None,
        response_format: RespFormat | None,
        stream_response_handler: Optional[Callable[..., Any]],
        async_response_parser: Optional[Callable[..., Any]],
        interrupt_flag: asyncio.Event | None,
        temperature: Optional[float],
        max_tokens: Optional[int],
    ) -> ResponseRequest:
        """构建统一响应请求对象。

        Args:
            model_info: 当前模型信息。
            message_list: 请求消息列表。
            tool_options: 工具定义列表。
            response_format: 输出格式定义。
            stream_response_handler: 流式响应处理函数。
            async_response_parser: 非流式响应解析函数。
            interrupt_flag: 外部中断标记。
            temperature: 调用方显式传入的温度。
            max_tokens: 调用方显式传入的最大 token 数。

        Returns:
            ResponseRequest: 统一响应请求对象。
        """
        return ResponseRequest(
            model_info=model_info,
            message_list=list(message_list),
            tool_options=None if tool_options is None else list(tool_options),
            max_tokens=self._resolve_effective_max_tokens(model_info, max_tokens),
            temperature=self._resolve_effective_temperature(model_info, temperature),
            response_format=response_format,
            stream_response_handler=stream_response_handler,
            async_response_parser=async_response_parser,
            interrupt_flag=interrupt_flag,
            extra_params=dict(model_info.extra_params),
        )

    @staticmethod
    def _build_embedding_request(
        model_info: ModelInfo,
        embedding_input: str,
    ) -> EmbeddingRequest:
        """构建统一嵌入请求对象。

        Args:
            model_info: 当前模型信息。
            embedding_input: 嵌入输入文本。

        Returns:
            EmbeddingRequest: 统一嵌入请求对象。
        """
        return EmbeddingRequest(
            model_info=model_info,
            embedding_input=embedding_input,
            extra_params=dict(model_info.extra_params),
        )

    @staticmethod
    def _build_audio_transcription_request(
        model_info: ModelInfo,
        audio_base64: str,
        max_tokens: Optional[int] = None,
    ) -> AudioTranscriptionRequest:
        """构建统一音频转录请求对象。

        Args:
            model_info: 当前模型信息。
            audio_base64: Base64 编码的音频数据。
            max_tokens: 调用方显式传入的最大 token 数。

        Returns:
            AudioTranscriptionRequest: 统一音频转录请求对象。
        """
        return AudioTranscriptionRequest(
            model_info=model_info,
            audio_base64=audio_base64,
            max_tokens=max_tokens,
            extra_params=dict(model_info.extra_params),
        )

    def _build_client_request(
        self,
        request_type: RequestType,
        model_info: ModelInfo,
        message_list: List[Message],
        tool_options: List[ToolOption] | None,
        response_format: RespFormat | None,
        stream_response_handler: Optional[Callable[..., Any]],
        async_response_parser: Optional[Callable[..., Any]],
        interrupt_flag: asyncio.Event | None,
        temperature: Optional[float],
        max_tokens: Optional[int],
        embedding_input: str | None,
        audio_base64: str | None,
    ) -> ClientRequest:
        """按请求类型构建统一客户端请求对象。

        Args:
            request_type: 请求类型。
            model_info: 当前模型信息。
            message_list: 请求消息列表。
            tool_options: 工具定义列表。
            response_format: 响应格式定义。
            stream_response_handler: 流式响应处理函数。
            async_response_parser: 非流式响应解析函数。
            interrupt_flag: 外部中断标记。
            temperature: 调用方显式传入的温度。
            max_tokens: 调用方显式传入的最大 token 数。
            embedding_input: 嵌入输入文本。
            audio_base64: Base64 编码的音频数据。

        Returns:
            ClientRequest: 对应请求类型的统一请求对象。

        Raises:
            ValueError: 请求类型未知或缺少必需字段时抛出。
        """
        if request_type == RequestType.RESPONSE:
            return self._build_response_request(
                model_info=model_info,
                message_list=message_list,
                tool_options=tool_options,
                response_format=response_format,
                stream_response_handler=stream_response_handler,
                async_response_parser=async_response_parser,
                interrupt_flag=interrupt_flag,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        if request_type == RequestType.EMBEDDING:
            if embedding_input is None:
                raise ValueError("嵌入输入不能为空")
            return self._build_embedding_request(model_info=model_info, embedding_input=embedding_input)
        if request_type == RequestType.AUDIO:
            if audio_base64 is None:
                raise ValueError("音频 Base64 不能为空")
            return self._build_audio_transcription_request(
                model_info=model_info,
                audio_base64=audio_base64,
                max_tokens=max_tokens,
            )
        raise ValueError(f"不支持的请求类型: {request_type}")

