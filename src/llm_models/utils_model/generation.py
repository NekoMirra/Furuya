from typing import Any, Awaitable, Callable, List, Optional
import asyncio
import time

from src.common.data_models.llm_service_data_models import (
    LLMAudioTranscriptionResult,
    LLMEmbeddingResult,
    LLMResponseResult,
)
from src.common.logger import get_logger
from src.llm_models.model_client.base_client import BaseClient, UsageRecord
from src.llm_models.payload_content.message import Message, MessageBuilder
from src.llm_models.payload_content.resp_format import RespFormat
from src.llm_models.payload_content.tool_option import (
    ToolCall,
    ToolDefinitionInput,
    ToolOption,
    normalize_tool_options,
)
from src.llm_models.utils import llm_usage_recorder
from src.llm_models.utils_model.types import RequestType

logger = get_logger("model_utils")


class LLMGenerationMixin:
    """LLMOrchestrator 的对外生成接口与结果组装混入。"""

    def _resolve_effective_session_id(self, session_id: str = "") -> str:
        """解析本次请求用于统计归属的聊天流 ID。"""

        return str(session_id or self.session_id or "").strip()

    def _check_slow_request(self, time_cost: float, model_name: str) -> None:
        """检查请求是否过慢并输出警告日志。

        Args:
            time_cost: 请求耗时（秒）。
            model_name: 使用的模型名称。
        """
        threshold = self.model_for_task.slow_threshold
        if time_cost > threshold:
            request_type_display = self.request_type or "未知任务"
            logger.warning(
                f"LLM请求耗时过长: {request_type_display} 使用模型 {model_name} 耗时 {time_cost:.1f}s（阈值: {threshold}s），请考虑使用更快的模型\n"
                f"  如果你认为该警告出现得过于频繁，请调整model_config.toml中对应任务的slow_threshold至符合你实际情况的合理值"
            )

    @staticmethod
    def _build_generation_result(
        content: str,
        reasoning_content: str,
        model_name: str,
        tool_calls: List[ToolCall] | None,
        usage: UsageRecord | None = None,
    ) -> LLMResponseResult:
        """构建统一的文本响应结果。

        Args:
            content: 模型返回的正文内容。
            reasoning_content: 模型返回的推理内容。
            model_name: 实际使用的模型名称。
            tool_calls: 模型返回的工具调用列表。

        Returns:
            LLMResponseResult: 统一文本响应结果对象。
        """
        return LLMResponseResult(
            response=content,
            reasoning=reasoning_content,
            model_name=model_name,
            tool_calls=tool_calls,
            prompt_tokens=usage.prompt_tokens if usage is not None else 0,
            completion_tokens=usage.completion_tokens if usage is not None else 0,
            total_tokens=usage.total_tokens if usage is not None else 0,
            prompt_cache_hit_tokens=usage.prompt_cache_hit_tokens if usage is not None else 0,
            prompt_cache_miss_tokens=usage.prompt_cache_miss_tokens if usage is not None else 0,
        )

    async def generate_response_for_image(
        self,
        prompt: str,
        image_base64: str,
        image_format: str,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        interrupt_flag: asyncio.Event | None = None,
        session_id: str = "",
    ) -> LLMResponseResult:
        """为图像生成响应。

        Args:
            prompt: 文本提示词。
            image_base64: 图像的 Base64 编码字符串。
            image_format: 图像格式，例如 `png`、`jpeg`。
            temperature: 显式指定的温度参数。
            max_tokens: 显式指定的最大输出 token 数。
            interrupt_flag: 外部中断标记；被设置时会尽快终止请求。

        Returns:
            LLMResponseResult: 统一文本响应结果对象。
        """
        self._refresh_task_config()
        start_time = time.time()

        def message_factory(client: BaseClient) -> List[Message]:
            message_builder = MessageBuilder()
            message_builder.add_text_content(prompt)
            message_builder.add_image_content(
                image_base64=image_base64, image_format=image_format, support_formats=client.get_support_image_formats()
            )
            return [message_builder.build()]

        execution_result = await self._execute_request(
            request_type=RequestType.RESPONSE,
            message_factory=message_factory,
            temperature=temperature,
            max_tokens=max_tokens,
            interrupt_flag=interrupt_flag,
        )
        response = execution_result.api_response
        model_info = execution_result.model_info
        content = response.content or ""
        reasoning_content = response.reasoning_content or ""
        tool_calls = response.tool_calls
        if not reasoning_content and content:
            content, extracted_reasoning = self._extract_reasoning(content)
            reasoning_content = extracted_reasoning
        time_cost = time.time() - start_time
        self._check_slow_request(time_cost, model_info.name)
        if usage := response.usage:
            llm_usage_recorder.record_usage_to_database(
                model_info=model_info,
                model_usage=usage,
                user_id="system",
                request_type=self.request_type,
                task_name=self.task_name,
                session_id=self._resolve_effective_session_id(session_id),
                time_cost=time_cost,
            )
        return self._build_generation_result(
            content,
            reasoning_content,
            model_info.name,
            tool_calls,
            response.usage,
        )

    async def generate_response_for_voice(self, voice_base64: str) -> LLMAudioTranscriptionResult:
        """为语音生成转录响应。

        Args:
            voice_base64: 语音的 Base64 编码字符串。

        Returns:
            LLMAudioTranscriptionResult: 语音转写结果对象。
        """
        self._refresh_task_config()
        execution_result = await self._execute_request(
            request_type=RequestType.AUDIO,
            audio_base64=voice_base64,
        )
        return LLMAudioTranscriptionResult(text=execution_result.api_response.content or None)

    async def generate_response_async(
        self,
        prompt: str,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        model_name: Optional[str] = None,
        tools: List[ToolDefinitionInput] | None = None,
        response_format: RespFormat | None = None,
        raise_when_empty: bool = True,
        interrupt_flag: asyncio.Event | None = None,
        session_id: str = "",
    ) -> LLMResponseResult:
        """异步生成文本响应。

        Args:
            prompt: 提示词。
            temperature: 显式指定的温度参数。
            max_tokens: 显式指定的最大输出 token 数。
            tools: 原始工具定义列表。
            response_format: 响应格式约束。
            raise_when_empty: 保留字段，当前版本暂未单独使用。
            interrupt_flag: 外部中断标记；被设置时会尽快终止请求。

        Returns:
            LLMResponseResult: 统一文本响应结果对象。
        """
        del raise_when_empty
        self._refresh_task_config()
        start_time = time.time()

        def message_factory(client: BaseClient) -> List[Message]:
            message_builder = MessageBuilder()
            message_builder.add_text_content(prompt)
            return [message_builder.build()]

        tool_built = self._build_tool_options(tools)

        execution_result = await self._execute_request(
            request_type=RequestType.RESPONSE,
            message_factory=message_factory,
            temperature=temperature,
            max_tokens=max_tokens,
            model_name=model_name,
            tool_options=tool_built,
            response_format=response_format,
            interrupt_flag=interrupt_flag,
        )
        response = execution_result.api_response
        model_info = execution_result.model_info

        logger.debug(f"LLM请求总耗时: {time.time() - start_time}")
        logger.debug(f"LLM生成内容: {response}")

        content = response.content
        reasoning_content = response.reasoning_content or ""
        tool_calls = response.tool_calls
        if not reasoning_content and content:
            content, extracted_reasoning = self._extract_reasoning(content)
            reasoning_content = extracted_reasoning
        if usage := response.usage:
            llm_usage_recorder.record_usage_to_database(
                model_info=model_info,
                model_usage=usage,
                user_id="system",
                request_type=self.request_type,
                task_name=self.task_name,
                session_id=self._resolve_effective_session_id(session_id),
                time_cost=time.time() - start_time,
            )
        return self._build_generation_result(
            content or "",
            reasoning_content,
            model_info.name,
            tool_calls,
            response.usage,
        )

    async def generate_response_with_message_async(
        self,
        message_factory: Callable[..., List[Message] | Awaitable[List[Message]]],
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        model_name: Optional[str] = None,
        tools: List[ToolDefinitionInput] | None = None,
        response_format: RespFormat | None = None,
        raise_when_empty: bool = True,
        interrupt_flag: asyncio.Event | None = None,
        session_id: str = "",
    ) -> LLMResponseResult:
        """基于外部消息工厂异步生成响应。

        Args:
            message_factory: 消息工厂，会根据客户端能力构建消息列表。
            temperature: 显式指定的温度参数。
            max_tokens: 显式指定的最大输出 token 数。
            tools: 原始工具定义列表。
            response_format: 响应格式约束。
            raise_when_empty: 保留字段，当前版本暂未单独使用。
            interrupt_flag: 外部中断标记；被设置时会尽快终止请求。

        Returns:
            LLMResponseResult: 统一文本响应结果对象。
        """
        del raise_when_empty
        self._refresh_task_config()
        start_time = time.time()

        tool_built = self._build_tool_options(tools)

        execution_result = await self._execute_request(
            request_type=RequestType.RESPONSE,
            message_factory=message_factory,
            temperature=temperature,
            max_tokens=max_tokens,
            model_name=model_name,
            tool_options=tool_built,
            response_format=response_format,
            interrupt_flag=interrupt_flag,
        )
        response = execution_result.api_response
        model_info = execution_result.model_info

        time_cost = time.time() - start_time
        logger.debug(f"LLM请求总耗时: {time_cost}")
        logger.debug(f"LLM生成内容: {response}")

        content = response.content
        reasoning_content = response.reasoning_content or ""
        tool_calls = response.tool_calls
        if not reasoning_content and content:
            content, extracted_reasoning = self._extract_reasoning(content)
            reasoning_content = extracted_reasoning
        self._check_slow_request(time_cost, model_info.name)
        if usage := response.usage:
            llm_usage_recorder.record_usage_to_database(
                model_info=model_info,
                model_usage=usage,
                user_id="system",
                request_type=self.request_type,
                task_name=self.task_name,
                session_id=self._resolve_effective_session_id(session_id),
                time_cost=time_cost,
            )
        return self._build_generation_result(
            content or "",
            reasoning_content,
            model_info.name,
            tool_calls,
            response.usage,
        )

    async def get_embedding(self, embedding_input: str, *, session_id: str = "") -> LLMEmbeddingResult:
        """获取嵌入向量。

        Args:
            embedding_input: 待编码的文本。

        Returns:
            LLMEmbeddingResult: 向量生成结果对象。
        """
        self._refresh_task_config()
        start_time = time.time()
        execution_result = await self._execute_request(
            request_type=RequestType.EMBEDDING,
            embedding_input=embedding_input,
        )
        response = execution_result.api_response
        model_info = execution_result.model_info
        embedding = response.embedding
        if usage := response.usage:
            llm_usage_recorder.record_usage_to_database(
                model_info=model_info,
                model_usage=usage,
                user_id="system",
                request_type=self.request_type,
                task_name=self.task_name,
                session_id=self._resolve_effective_session_id(session_id),
                time_cost=time.time() - start_time,
            )
        if not embedding:
            raise RuntimeError("获取embedding失败")
        return LLMEmbeddingResult(embedding=embedding, model_name=model_info.name)

    def _build_tool_options(self, tools: List[ToolDefinitionInput] | None) -> List[ToolOption] | None:
        """将任意输入工具定义列表规范化为内部工具选项。

        Args:
            tools: 原始工具定义列表。

        Returns:
            List[ToolOption] | None: 规范化后的工具选项列表。
        """
        return normalize_tool_options(tools)

