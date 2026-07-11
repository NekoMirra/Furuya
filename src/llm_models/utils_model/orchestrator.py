from typing import Any, Awaitable, Callable, Dict, List, Optional, Set, Tuple
import asyncio
import inspect
import random

from rich.traceback import install

from src.common.logger import get_logger
from src.config.config import config_manager
from src.config.model_configs import APIProvider, ModelInfo, TaskConfig
from src.llm_models.exceptions import ModelAttemptFailed, ReqAbortException, RespNotOkException
from src.llm_models.model_client import ensure_configured_clients_loaded
from src.llm_models.model_client.base_client import (
    BaseClient,
    ClientRequest,
    client_registry,
)
from src.llm_models.payload_content.message import Message
from src.llm_models.payload_content.resp_format import RespFormat
from src.llm_models.payload_content.tool_option import ToolOption
from src.llm_models.utils_model.config_lookup import TempMethodsLLMUtils
from src.llm_models.utils_model.generation import LLMGenerationMixin
from src.llm_models.utils_model.request_builder import LLMRequestBuildMixin
from src.llm_models.utils_model.retry import LLMRetryMixin
from src.llm_models.utils_model.types import EMPTY_TASK_FALLBACKS, LLMExecutionResult, RequestType
from src.llm_models.circuit_breaker import get_llm_circuit_breaker

install(extra_lines=3)

logger = get_logger("model_utils")


class LLMOrchestrator(LLMGenerationMixin, LLMRetryMixin, LLMRequestBuildMixin):
    """LLM 编排调度器。"""

    def __init__(self, task_name: str, request_type: str = "", session_id: str = "") -> None:
        """初始化 LLM 请求调度器。

        Args:
            task_name: 任务配置名称，对应 `model_task_config` 下的字段名。
            request_type: 当前请求的业务类型标识。
            session_id: 当前请求归属的真实聊天流 ID；非聊天上下文为空。
        """
        self.task_name = task_name.strip()
        self.request_type = request_type
        self.session_id = str(session_id or "").strip()
        self.model_for_task = self._get_task_config_or_raise()
        self.model_usage: Dict[str, Tuple[int, int, int]] = {
            model: (0, 0, 0) for model in self.model_for_task.model_list
        }
        """模型使用量记录，用于进行负载均衡，对应为(total_tokens, penalty, usage_penalty)，惩罚值是为了能在某个模型请求不给力或正在被使用的时候进行调整"""

    def _get_task_config_or_raise(self) -> TaskConfig:
        """获取当前任务名对应的最新任务配置。

        Returns:
            TaskConfig: 当前任务对应的最新任务配置对象。

        Raises:
            ValueError: 当任务名为空或对应配置不存在时抛出。
        """
        if not self.task_name:
            raise ValueError("任务配置名称不能为空")

        model_task_config = config_manager.get_model_config().model_task_config
        task_config = getattr(model_task_config, self.task_name, None)
        if not isinstance(task_config, TaskConfig):
            raise ValueError(f"未找到名为 '{self.task_name}' 的任务配置")
        if not any(str(model_name).strip() for model_name in task_config.model_list):
            fallback_task_name = EMPTY_TASK_FALLBACKS.get(self.task_name, "")
            if fallback_task_name:
                fallback_task_config = getattr(model_task_config, fallback_task_name, None)
                if isinstance(fallback_task_config, TaskConfig):
                    return fallback_task_config
        return task_config

    def _refresh_task_config(self) -> TaskConfig:
        """刷新并同步任务配置缓存。

        Returns:
            TaskConfig: 刷新后的任务配置对象。
        """
        latest = self._get_task_config_or_raise()
        if latest is not self.model_for_task:
            self.model_for_task = latest
        if list(self.model_usage.keys()) != latest.model_list:
            self.model_usage = {model: self.model_usage.get(model, (0, 0, 0)) for model in latest.model_list}
        return self.model_for_task

    def _select_model(
        self,
        exclude_models: Optional[Set[str]] = None,
        model_name: Optional[str] = None,
    ) -> Tuple[ModelInfo, APIProvider, BaseClient]:
        """根据策略选择一个可用模型。

        Args:
            exclude_models: 本次请求中需要排除的模型名称集合。

        Returns:
            Tuple[ModelInfo, APIProvider, BaseClient]: 选中的模型、提供商与客户端实例。
        """
        self._refresh_task_config()
        available_models = {
            model: scores
            for model, scores in self.model_usage.items()
            if not exclude_models or model not in exclude_models
        }
        requested_model_name = str(model_name or "").strip()
        if requested_model_name:
            if exclude_models and requested_model_name in exclude_models:
                raise RuntimeError(f"指定模型 '{requested_model_name}' 已在本次请求中尝试失败")
            TempMethodsLLMUtils.get_model_info_by_name(requested_model_name)
            if requested_model_name not in self.model_usage:
                self.model_usage[requested_model_name] = (0, 0, 0)
            available_models = {requested_model_name: self.model_usage.get(requested_model_name, (0, 0, 0))}

        if not available_models:
            raise RuntimeError("没有可用的模型可供选择。所有模型均已尝试失败。")

        ensure_configured_clients_loaded()

        strategy = self.model_for_task.selection_strategy.strip().lower()

        if requested_model_name:
            selected_model_name = requested_model_name
        elif strategy == "random":
            # 随机选择策略
            selected_model_name = random.choice(list(available_models.keys()))
        elif strategy == "sequential":
            # 顺序优先策略：按照配置顺序选择第一个尚未失败的模型。
            selected_model_name = next(
                model_name for model_name in self.model_for_task.model_list if model_name in available_models
            )
        elif strategy == "balance":
            # 负载均衡策略：根据总tokens和惩罚值选择
            selected_model_name = min(
                available_models,
                key=lambda k: available_models[k][0] + available_models[k][1] * 300 + available_models[k][2] * 1000,
            )
        else:
            # 默认使用负载均衡策略
            logger.warning(f"未知的选择策略 '{strategy}'，使用默认的负载均衡策略")
            selected_model_name = min(
                available_models,
                key=lambda k: available_models[k][0] + available_models[k][1] * 300 + available_models[k][2] * 1000,
            )

        model_info = TempMethodsLLMUtils.get_model_info_by_name(selected_model_name)
        api_provider = TempMethodsLLMUtils.get_provider_by_name(model_info.api_provider)
        force_new_client = self.request_type == "embedding"
        client = client_registry.get_client_class_instance(api_provider, force_new=force_new_client)
        logger.debug(f"选择请求模型: {model_info.name} (策略: {strategy})")
        total_tokens, penalty, usage_penalty = self.model_usage[model_info.name]
        self.model_usage[model_info.name] = (total_tokens, penalty, usage_penalty + 1)
        return model_info, api_provider, client

    async def _execute_request(
        self,
        request_type: RequestType,
        message_factory: Optional[Callable[..., List[Message] | Awaitable[List[Message]]]] = None,
        tool_options: List[ToolOption] | None = None,
        response_format: RespFormat | None = None,
        stream_response_handler: Optional[Callable[..., Any]] = None,
        async_response_parser: Optional[Callable[..., Any]] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        model_name: Optional[str] = None,
        embedding_input: str | None = None,
        audio_base64: str | None = None,
        interrupt_flag: asyncio.Event | None = None,
    ) -> LLMExecutionResult:
        """执行一次完整的模型调度请求。

        Args:
            request_type: 请求类型。
            message_factory: 消息工厂，仅在响应请求中使用。
            tool_options: 工具定义列表。
            response_format: 响应格式定义。
            stream_response_handler: 流式响应处理函数。
            async_response_parser: 非流式响应解析函数。
            temperature: 显式指定的温度参数。
            max_tokens: 显式指定的最大输出 token 数。
            embedding_input: 嵌入输入文本。
            audio_base64: Base64 编码的音频数据。
            interrupt_flag: 外部中断标记。

        Returns:
            LLMExecutionResult: 单次模型执行结果对象。
        """
        failed_models_this_request: Set[str] = set()
        max_attempts = 1 if str(model_name or "").strip() else len(self.model_for_task.model_list)
        last_exception: Optional[Exception] = None
        last_model_name = ""

        for _ in range(max_attempts):
            model_info, api_provider, client = self._select_model(
                exclude_models=failed_models_this_request,
                model_name=model_name,
            )
            last_model_name = model_info.name
            provider_key = str(getattr(api_provider, "name", "") or model_info.name)
            circuit_permit = get_llm_circuit_breaker().try_acquire(provider_key, model_info.name)
            if not circuit_permit.allowed:
                logger.warning(
                    "跳过熔断中的 API Provider",
                    provider=provider_key,
                    model=model_info.name,
                    reason=circuit_permit.reason,
                )
                failed_models_this_request.add(model_info.name)
                last_exception = RuntimeError(
                    f"API Provider '{provider_key}' 熔断中: {circuit_permit.reason}"
                )
                continue
            message_list = []
            if message_factory:
                parameter_count = len(inspect.signature(message_factory).parameters)
                if parameter_count >= 2:
                    message_result = message_factory(client, model_info)
                else:
                    message_result = message_factory(client)
                if inspect.isawaitable(message_result):
                    message_list = await message_result
                else:
                    message_list = message_result
            try:
                request = self._build_client_request(
                    request_type=request_type,
                    model_info=model_info,
                    message_list=message_list,
                    tool_options=tool_options,
                    response_format=response_format,
                    stream_response_handler=stream_response_handler,
                    async_response_parser=async_response_parser,
                    interrupt_flag=interrupt_flag,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    embedding_input=embedding_input,
                    audio_base64=audio_base64,
                )
                if self.request_type.startswith("maisaka."):
                    logger.debug(
                        f"LLMOrchestrator[{self.request_type}] 正在向模型 model={model_info.name} 发送请求 "
                        f"(tool_options={len(tool_options or [])})"
                    )
                response = await self._attempt_request_on_model_with_timeout(
                    api_provider,
                    client,
                    request,
                    model_info.name,
                )
                if self.request_type.startswith("maisaka."):
                    logger.debug(f"LLMOrchestrator[{self.request_type}] 模型 model={model_info.name} 已返回 API 响应")
                total_tokens, penalty, usage_penalty = self.model_usage[model_info.name]
                if response_usage := response.usage:
                    total_tokens += response_usage.total_tokens
                self.model_usage[model_info.name] = (total_tokens, penalty, usage_penalty - 1)
                get_llm_circuit_breaker().record_success(circuit_permit)
                return LLMExecutionResult(api_response=response, model_info=model_info)

            except ReqAbortException as e:
                total_tokens, penalty, usage_penalty = self.model_usage[model_info.name]
                self.model_usage[model_info.name] = (total_tokens, penalty, usage_penalty - 1)
                if self.request_type.startswith("maisaka."):
                    logger.debug(
                        f"LLMOrchestrator[{self.request_type}] 模型 model={model_info.name} 的请求已被外部信号中断"
                    )
                raise e

            except ModelAttemptFailed as e:
                last_exception = e.original_exception or e
                get_llm_circuit_breaker().record_failure(circuit_permit, str(e))
                logger.warning(f"模型 '{model_info.name}' 尝试失败，切换到下一个模型。原因: {e}")
                total_tokens, penalty, usage_penalty = self.model_usage[model_info.name]
                self.model_usage[model_info.name] = (total_tokens, penalty + 1, usage_penalty - 1)
                failed_models_this_request.add(model_info.name)

                if isinstance(last_exception, RespNotOkException) and last_exception.status_code == 400:
                    logger.warning("收到客户端错误 (400)，跳过当前模型并继续尝试其他模型。")
                    continue

        logger.error(f"所有 {max_attempts} 个模型均尝试失败。")
        if last_exception:
            self._schedule_llm_error_event(
                model_name=last_model_name,
                message=str(last_exception),
            )
            raise last_exception
        self._schedule_llm_error_event(
            model_name=last_model_name,
            message="请求失败，所有可用模型均已尝试失败。",
        )
        raise RuntimeError("请求失败，所有可用模型均已尝试失败。")

