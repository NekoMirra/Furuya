from typing import Optional, Tuple
import asyncio
import traceback

from src.common.logger import get_logger
from src.config.model_configs import APIProvider
from src.llm_models.exceptions import (
    EmptyResponseException,
    LLMTaskTimeoutError,
    ModelAttemptFailed,
    NetworkConnectionError,
    ReqAbortException,
    RespNotOkException,
    RespParseException,
)
from src.llm_models.model_client.base_client import (
    APIResponse,
    BaseClient,
    ClientRequest,
    EmbeddingRequest,
    ResponseRequest,
)
from src.llm_models.utils import compress_messages
from src.llm_models.utils_model.helpers import (
    build_data_uri_retry_target_size,
    extract_data_uri_limit_bytes,
    extract_reasoning,
    get_original_error_info,
)

logger = get_logger("model_utils")


class LLMRetryMixin:
    """LLMOrchestrator 的单模型重试与错误处理混入。"""

    @staticmethod
    def _can_retry_with_compressed_images(
        active_request: ClientRequest,
        original_response_request: ResponseRequest | None,
    ) -> bool:
        """判断当前请求是否还可以通过压缩图片进行一次兜底重试。"""
        return (
            isinstance(active_request, ResponseRequest)
            and bool(active_request.message_list)
            and original_response_request is not None
            and active_request.message_list == original_response_request.message_list
        )

    @staticmethod
    def _extract_data_uri_limit_bytes(error: RespNotOkException) -> int | None:
        """从兼容 OpenAI 的错误文本中提取 data URI 单项大小限制。"""
        return extract_data_uri_limit_bytes(error)

    @staticmethod
    def _build_data_uri_retry_target_size(limit_bytes: int) -> int:
        """根据上游返回的 data URI 上限，计算压缩重试的安全目标值。"""
        return build_data_uri_retry_target_size(limit_bytes)

    def _schedule_llm_retry_event(
        self,
        *,
        model_name: str,
        attempt: int,
        max_attempts: int,
        reason: str,
        retry_interval: float,
    ) -> None:
        """异步广播模型重试进度；非聊天上下文没有 session_id 时跳过。"""

        session_id = self._resolve_effective_session_id()
        if not session_id:
            return

        try:
            from src.maisaka.monitor.events import emit_llm_retry

            asyncio.get_running_loop().create_task(
                emit_llm_retry(
                    session_id=session_id,
                    task_name=self.task_name,
                    request_type=self.request_type,
                    model_name=model_name,
                    attempt=attempt,
                    max_attempts=max_attempts,
                    reason=reason,
                    retry_interval=retry_interval,
                )
            )
        except RuntimeError:
            return

    def _schedule_llm_error_event(
        self,
        *,
        model_name: str,
        message: str,
    ) -> None:
        """异步广播模型最终失败；非聊天上下文没有 session_id 时跳过。"""

        session_id = self._resolve_effective_session_id()
        if not session_id:
            return

        try:
            from src.maisaka.monitor.events import emit_llm_error

            asyncio.get_running_loop().create_task(
                emit_llm_error(
                    session_id=session_id,
                    task_name=self.task_name,
                    request_type=self.request_type,
                    model_name=model_name,
                    message=message,
                )
            )
        except RuntimeError:
            return

    async def _attempt_request_on_model(
        self,
        api_provider: APIProvider,
        client: BaseClient,
        request: ClientRequest,
        retry_limit: Optional[int] = None,
    ) -> APIResponse:
        """在单个模型上执行请求，并处理重试逻辑。

        Args:
            api_provider: 当前请求对应的 API 提供商配置。
            client: 已初始化的客户端实例。
            request: 统一客户端请求对象。
            retry_limit: 显式指定的重试次数；未指定时使用 Provider 配置。

        Returns:
            APIResponse: 统一响应对象。

        Raises:
            ModelAttemptFailed: 当当前模型重试耗尽或遇到硬错误时抛出。
        """
        retry_remain = retry_limit if retry_limit is not None else api_provider.max_retry
        retry_remain = max(1, retry_remain)
        max_attempts = retry_remain
        model_info = request.model_info
        original_response_request = request if isinstance(request, ResponseRequest) else None
        active_request: ClientRequest = request

        while retry_remain > 0:
            try:
                if isinstance(active_request, ResponseRequest):
                    return await client.get_response(active_request)
                if isinstance(active_request, EmbeddingRequest):
                    return await client.get_embedding(active_request)
                return await client.get_audio_transcriptions(active_request)
            except EmptyResponseException as e:
                # 空回复：通常为临时问题，单独记录并重试
                original_error_info = self._get_original_error_info(e)
                retry_remain -= 1
                task_display = self.request_type or "未知任务"
                if retry_remain <= 0:
                    logger.error(
                        f"任务 '{task_display}' 的模型 '{model_info.name}' 在多次出现空回复后仍然失败。{original_error_info}"
                    )
                    raise ModelAttemptFailed(f"模型 '{model_info.name}' 重试耗尽", original_exception=e) from e

                logger.warning(
                    f"任务 '{task_display}' 的模型 '{model_info.name}' 返回空回复(可重试){original_error_info}。剩余重试次数: {retry_remain}"
                )
                self._schedule_llm_retry_event(
                    model_name=model_info.name,
                    attempt=max_attempts - retry_remain + 1,
                    max_attempts=max_attempts,
                    reason="模型返回空回复",
                    retry_interval=api_provider.retry_interval,
                )
                await asyncio.sleep(api_provider.retry_interval)

            except NetworkConnectionError as e:
                # 网络错误：单独记录并重试
                # 尝试从链式异常中获取原始错误信息以诊断具体原因
                original_error_info = self._get_original_error_info(e)

                retry_remain -= 1
                task_display = self.request_type or "未知任务"
                if retry_remain <= 0:
                    logger.error(
                        f"任务 '{task_display}' 的模型 '{model_info.name}' 在网络错误重试用尽后仍然失败。{original_error_info}"
                    )
                    raise ModelAttemptFailed(f"模型 '{model_info.name}' 重试耗尽", original_exception=e) from e

                logger.warning(
                    f"任务 '{task_display}' 的模型 '{model_info.name}' 遇到网络错误(可重试): {str(e)}{original_error_info}\n"
                    f"  常见原因: 如请求的API正常但APITimeoutError类型错误过多，请尝试调整模型配置中对应API Provider的timeout值\n"
                    f"  其它可能原因: 网络波动、DNS 故障、连接超时、防火墙限制或代理问题\n"
                    f"  剩余重试次数: {retry_remain}"
                )
                self._schedule_llm_retry_event(
                    model_name=model_info.name,
                    attempt=max_attempts - retry_remain + 1,
                    max_attempts=max_attempts,
                    reason="网络错误",
                    retry_interval=api_provider.retry_interval,
                )
                await asyncio.sleep(api_provider.retry_interval)

            except RespNotOkException as e:
                original_error_info = self._get_original_error_info(e)
                task_display = self.request_type or "未知任务"

                # 可重试的HTTP错误
                can_retry_with_compression = self._can_retry_with_compressed_images(
                    active_request,
                    original_response_request,
                )

                if e.status_code == 429 or e.status_code >= 500:
                    retry_remain -= 1
                    if retry_remain <= 0:
                        logger.error(
                            f"任务 '{task_display}' 的模型 '{model_info.name}' 在遇到 {e.status_code} 错误并用尽重试次数后仍然失败。{original_error_info}"
                        )
                        raise ModelAttemptFailed(f"模型 '{model_info.name}' 重试耗尽", original_exception=e) from e

                    logger.warning(
                        f"任务 '{task_display}' 的模型 '{model_info.name}' 遇到可重试的HTTP错误: {str(e)}{original_error_info}。剩余重试次数: {retry_remain}"
                    )
                    self._schedule_llm_retry_event(
                        model_name=model_info.name,
                        attempt=max_attempts - retry_remain + 1,
                        max_attempts=max_attempts,
                        reason=f"HTTP {e.status_code}",
                        retry_interval=api_provider.retry_interval,
                    )
                    await asyncio.sleep(api_provider.retry_interval)
                    continue

                # 特殊处理413，尝试压缩
                data_uri_limit_bytes = self._extract_data_uri_limit_bytes(e)
                if data_uri_limit_bytes is not None and can_retry_with_compression:
                    target_size = self._build_data_uri_retry_target_size(data_uri_limit_bytes)
                    logger.warning(
                        f"任务 '{task_display}' 的模型 '{model_info.name}' 返回 data URI 图片过大错误，"
                        f"检测到单项上限 {data_uri_limit_bytes} 字节，尝试压缩图片后重试..."
                    )
                    compressed_messages = compress_messages(
                        active_request.message_list,
                        img_target_size=target_size,
                    )
                    active_request = active_request.copy_with(message_list=compressed_messages)
                    continue

                if e.status_code == 413 and can_retry_with_compression:
                    logger.warning(
                        f"任务 '{task_display}' 的模型 '{model_info.name}' 返回413请求体过大，尝试压缩后重试..."
                    )
                    # 压缩消息本身不消耗重试次数
                    compressed_messages = compress_messages(active_request.message_list)
                    active_request = active_request.copy_with(message_list=compressed_messages)
                    continue

                # 不可重试的HTTP错误
                logger.warning(
                    f"任务 '{task_display}' 的模型 '{model_info.name}' 遇到不可重试的HTTP错误: {str(e)}{original_error_info}"
                )
                raise ModelAttemptFailed(f"模型 '{model_info.name}' 遇到硬错误", original_exception=e) from e

            except RespParseException as e:
                original_error_info = self._get_original_error_info(e)
                retry_remain -= 1
                task_display = self.request_type or "未知任务"
                if retry_remain <= 0:
                    logger.error(
                        f"任务 '{task_display}' 的模型 '{model_info.name}' 在响应解析多次失败后仍然失败。{original_error_info}"
                    )
                    raise ModelAttemptFailed(f"模型 '{model_info.name}' 重试耗尽", original_exception=e) from e

                logger.warning(
                    f"任务 '{task_display}' 的模型 '{model_info.name}' 返回内容解析失败(可重试): {str(e)}{original_error_info}。"
                    f"剩余重试次数: {retry_remain}"
                )
                self._schedule_llm_retry_event(
                    model_name=model_info.name,
                    attempt=max_attempts - retry_remain + 1,
                    max_attempts=max_attempts,
                    reason="响应解析失败",
                    retry_interval=api_provider.retry_interval,
                )
                await asyncio.sleep(api_provider.retry_interval)

            except ReqAbortException:
                raise

            except Exception as e:
                logger.error(traceback.format_exc())

                original_error_info = self._get_original_error_info(e)
                task_display = self.request_type or "未知任务"

                logger.warning(
                    f"任务 '{task_display}' 的模型 '{model_info.name}' 遇到未知的不可重试错误: {str(e)}{original_error_info}"
                )
                raise ModelAttemptFailed(f"模型 '{model_info.name}' 遇到硬错误", original_exception=e) from e

        raise ModelAttemptFailed(
            f"任务 '{self.request_type or '未知任务'}' 的模型 '{model_info.name}' 未被尝试，因为重试次数已配置为0或更少。"
        )

    async def _attempt_request_on_model_with_timeout(
        self,
        api_provider: APIProvider,
        client: BaseClient,
        request: ClientRequest,
        model_name: str,
    ) -> APIResponse:
        """对 `_attempt_request_on_model` 套一层任务级 hard_timeout。

        单次模型尝试超时时把 TimeoutError 转成 LLMTaskTimeoutError（继承 ModelAttemptFailed），
        由 `_execute_request` 内既有的 `except ModelAttemptFailed` 分支接住，按"切下一个模型"
        的既有语义处理（penalty +1、usage_penalty -1、failed_models_this_request 登记）。
        全部模型都触发 hard_timeout 时，最后一个 LLMTaskTimeoutError 上抛给调用方。
        """
        timeout_s = self.model_for_task.hard_timeout
        try:
            return await asyncio.wait_for(
                self._attempt_request_on_model(api_provider, client, request=request),
                timeout=timeout_s,
            )
        except asyncio.TimeoutError as e:
            task_display = self.request_type or self.task_name or "未知任务"
            raise LLMTaskTimeoutError(
                task_name=task_display,
                model_name=model_name,
                timeout_s=timeout_s,
            ) from e

    @staticmethod
    def _extract_reasoning(content: str) -> Tuple[str, str]:
        """提取 `<think>` 思维链内容。

        Args:
            content: 原始模型输出文本。

        Returns:
            Tuple[str, str]: `(正文内容, 推理内容)`。
        """
        return extract_reasoning(content)

    @staticmethod
    def _get_original_error_info(e: Exception) -> str:
        """提取底层异常信息。

        Args:
            e: 当前捕获的异常对象。

        Returns:
            str: 可直接拼接到日志中的底层异常描述。
        """
        return get_original_error_info(e)

