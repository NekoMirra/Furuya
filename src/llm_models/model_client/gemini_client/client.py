from typing import Any, AsyncIterator, Dict, List, Optional, Tuple, cast

import asyncio
import base64

from google import genai
from google.genai.errors import (
    ClientError,
    FunctionInvocationError,
    ServerError,
    UnknownFunctionCallArgumentError,
    UnsupportedFunctionError,
)
from google.genai.types import (
    Content,
    ContentUnion,
    EmbedContentResponse,
    GenerateContentConfig,
    GenerateContentResponse,
    GoogleSearch,
    Part,
    ThinkingConfig,
    Tool,
)

from src.common.logger import get_logger
from src.config.model_configs import APIProvider
from src.llm_models.exceptions import (
    EmptyResponseException,
    NetworkConnectionError,
    ReqAbortException,
    RespNotOkException,
    RespParseException,
)
from src.llm_models.payload_content.resp_format import RespFormat, RespFormatType
from src.llm_models.payload_content.tool_option import ToolOption

from ..adapter_base import (
    AdapterClient,
    ProviderResponseParser,
    ProviderStreamResponseHandler,
    await_task_with_interrupt,
)
from ..base_client import (
    APIResponse,
    AudioTranscriptionRequest,
    EmbeddingRequest,
    ResponseRequest,
    UsageTuple,
    client_registry,
)
from ...request_snapshot import (
    attach_request_snapshot,
    has_request_snapshot,
    save_failed_request_snapshot,
    serialize_audio_request_snapshot,
    serialize_embedding_request_snapshot,
    serialize_response_request_snapshot,
)
from .config import (
    _build_embed_content_config,
    _build_http_options,
    _filter_generate_content_extra_params,
)
from .constants import (
    GEMINI_SAFE_SETTINGS,
    THINKING_BUDGET_AUTO,
    THINKING_BUDGET_DISABLED,
    THINKING_BUDGET_LIMITS,
)
from .message_convert import _build_tools, _convert_messages, _extract_response_json_schema
from .response_parse import _default_normal_response_parser, _default_stream_response_handler

logger = get_logger("Gemini客户端")

@client_registry.register_client_class("gemini")
class GeminiClient(AdapterClient[AsyncIterator[GenerateContentResponse], GenerateContentResponse]):
    """Gemini 官方 SDK 客户端适配器。"""

    client: genai.Client

    def __init__(self, api_provider: APIProvider) -> None:
        """初始化 Gemini 客户端。

        Args:
            api_provider: API 提供商配置。
        """
        super().__init__(api_provider)
        self.client = genai.Client(
            api_key=api_provider.api_key,
            http_options=_build_http_options(api_provider),
        )

    @staticmethod
    def clamp_thinking_budget(extra_params: Dict[str, Any] | None, model_id: str) -> int:
        """将思考预算裁剪到模型允许的范围内。

        Args:
            extra_params: 请求额外参数。
            model_id: 当前模型标识。

        Returns:
            int: 裁剪后的思考预算值。
        """
        thinking_budget = THINKING_BUDGET_AUTO
        if extra_params and "thinking_budget" in extra_params:
            try:
                thinking_budget = int(extra_params["thinking_budget"])
            except (TypeError, ValueError):
                logger.warning(f"无效的 thinking_budget={extra_params['thinking_budget']}，已回退为自动模式")

        limits: Dict[str, int | bool] | None = None
        if model_id in THINKING_BUDGET_LIMITS:
            limits = THINKING_BUDGET_LIMITS[model_id]
        else:
            for candidate_prefix in sorted(THINKING_BUDGET_LIMITS.keys(), key=len, reverse=True):
                if model_id == candidate_prefix or model_id.startswith(f"{candidate_prefix}-"):
                    limits = THINKING_BUDGET_LIMITS[candidate_prefix]
                    break

        if thinking_budget == THINKING_BUDGET_AUTO:
            return THINKING_BUDGET_AUTO

        if thinking_budget == THINKING_BUDGET_DISABLED:
            if limits and bool(limits.get("can_disable", False)):
                return THINKING_BUDGET_DISABLED
            if limits:
                minimum_value = int(limits["min"])
                logger.warning(f"模型 {model_id} 不支持禁用思考预算，已回退为最小值 {minimum_value}")
                return minimum_value
            return THINKING_BUDGET_AUTO

        if limits is None:
            logger.warning(f"模型 {model_id} 未配置思考预算范围，已回退为自动模式")
            return THINKING_BUDGET_AUTO

        minimum_value = int(limits["min"])
        maximum_value = int(limits["max"])
        if thinking_budget < minimum_value:
            logger.warning(f"模型 {model_id} 的 thinking_budget={thinking_budget} 过小，已调整为 {minimum_value}")
            return minimum_value
        if thinking_budget > maximum_value:
            logger.warning(f"模型 {model_id} 的 thinking_budget={thinking_budget} 过大，已调整为 {maximum_value}")
            return maximum_value
        return thinking_budget

    @staticmethod
    def _resolve_model_identifier(model_identifier: str, extra_params: Dict[str, Any]) -> Tuple[str, bool]:
        """解析请求实际使用的 Gemini 模型标识。

        Args:
            model_identifier: 原始模型标识。
            extra_params: 模型级额外参数。

        Returns:
            Tuple[str, bool]: `(实际模型标识, 是否启用 Google Search)`。
        """
        enable_google_search = bool(extra_params.get("enable_google_search", False))
        resolved_model_identifier = model_identifier
        if resolved_model_identifier.endswith("-search"):
            resolved_model_identifier = resolved_model_identifier.removesuffix("-search")
            enable_google_search = True
        return resolved_model_identifier, enable_google_search

    def _build_generation_config(
        self,
        *,
        model_identifier: str,
        system_instruction: str | None,
        tool_options: List[ToolOption] | None,
        response_format: RespFormat | None,
        max_tokens: int | None,
        temperature: float | None,
        extra_params: Dict[str, Any],
        enable_google_search: bool,
    ) -> GenerateContentConfig:
        """构建 Gemini 生成配置。

        Args:
            model_identifier: 当前请求实际使用的模型标识。
            system_instruction: 系统指令文本。
            tool_options: 内部工具定义列表。
            response_format: 输出格式定义。
            max_tokens: 最大输出 token 数。
            temperature: 温度参数。
            extra_params: 模型级额外参数。
            enable_google_search: 是否自动追加 Google Search 工具。

        Returns:
            GenerateContentConfig: Gemini 生成配置对象。
        """
        config_payload = _filter_generate_content_extra_params(extra_params)

        if max_tokens is not None and "max_output_tokens" not in config_payload:
            config_payload["max_output_tokens"] = max_tokens
        if temperature is not None and "temperature" not in config_payload:
            config_payload["temperature"] = temperature
        if system_instruction and "system_instruction" not in config_payload:
            config_payload["system_instruction"] = system_instruction
        if "response_modalities" not in config_payload:
            config_payload["response_modalities"] = ["TEXT"]
        if "safety_settings" not in config_payload:
            config_payload["safety_settings"] = GEMINI_SAFE_SETTINGS
        if "thinking_config" not in config_payload:
            config_payload["thinking_config"] = ThinkingConfig(
                include_thoughts=bool(extra_params.get("include_thoughts", True)),
                thinking_budget=self.clamp_thinking_budget(extra_params, model_identifier),
            )

        tools = _build_tools(tool_options) if tool_options else []
        if enable_google_search:
            tools.append(Tool(google_search=GoogleSearch()))
        if tools:
            if "tools" in config_payload:
                existing_tools = config_payload["tools"]
                if isinstance(existing_tools, list):
                    config_payload["tools"] = [*existing_tools, *tools]
                else:
                    config_payload["tools"] = [existing_tools, *tools]
            else:
                config_payload["tools"] = tools

        if response_format is not None:
            if response_format.format_type == RespFormatType.TEXT:
                config_payload.setdefault("response_mime_type", "text/plain")
            elif response_format.format_type == RespFormatType.JSON_OBJ:
                config_payload.setdefault("response_mime_type", "application/json")
            elif response_format.format_type == RespFormatType.JSON_SCHEMA:
                config_payload.setdefault("response_mime_type", "application/json")
                response_json_schema = _extract_response_json_schema(response_format)
                if (
                    response_json_schema is not None
                    and "response_json_schema" not in config_payload
                    and "response_schema" not in config_payload
                ):
                    config_payload["response_json_schema"] = response_json_schema

        return GenerateContentConfig(**config_payload)

    def _build_default_stream_response_handler(
        self,
        request: ResponseRequest,
    ) -> ProviderStreamResponseHandler[AsyncIterator[GenerateContentResponse]]:
        """构建 Gemini 默认流式响应处理器。

        Args:
            request: 统一响应请求对象。

        Returns:
            ProviderStreamResponseHandler[AsyncIterator[GenerateContentResponse]]: 默认流式处理器。
        """
        del request
        return _default_stream_response_handler

    def _build_default_response_parser(
        self,
        request: ResponseRequest,
    ) -> ProviderResponseParser[GenerateContentResponse]:
        """构建 Gemini 默认非流式响应解析器。

        Args:
            request: 统一响应请求对象。

        Returns:
            ProviderResponseParser[GenerateContentResponse]: 默认非流式解析器。
        """
        del request
        return _default_normal_response_parser

    async def _execute_response_request(
        self,
        request: ResponseRequest,
        stream_response_handler: ProviderStreamResponseHandler[AsyncIterator[GenerateContentResponse]],
        response_parser: ProviderResponseParser[GenerateContentResponse],
    ) -> Tuple[APIResponse, UsageTuple | None]:
        """执行 Gemini 的文本/多模态响应请求。

        Args:
            request: 统一响应请求对象。
            stream_response_handler: 流式响应处理器。
            response_parser: 非流式响应解析器。

        Returns:
            Tuple[APIResponse, UsageTuple | None]: 统一响应对象与可选使用量信息。
        """
        model_info = request.model_info
        snapshot_provider_request = {
            "base_url": self.api_provider.base_url,
            "endpoint": "/models/{model}:generateContent",
            "method": "POST",
            "operation": "models.generate_content",
            "request_kwargs": {},
        }

        try:
            contents, system_instruction = _convert_messages(request.message_list)
            model_identifier, enable_google_search = self._resolve_model_identifier(
                model_info.model_identifier,
                request.extra_params,
            )
            generation_config = self._build_generation_config(
                model_identifier=model_identifier,
                system_instruction=system_instruction,
                tool_options=request.tool_options,
                response_format=request.response_format,
                max_tokens=request.max_tokens,
                temperature=request.temperature,
                extra_params=request.extra_params,
                enable_google_search=enable_google_search,
            )
            snapshot_provider_request["request_kwargs"] = {
                "config": generation_config,
                "contents": contents,
                "enable_google_search": enable_google_search,
                "model": model_identifier,
                "system_instruction": system_instruction,
            }
            if model_info.force_stream_mode:
                stream_task: asyncio.Task[AsyncIterator[GenerateContentResponse]] = asyncio.create_task(
                    self.client.aio.models.generate_content_stream(
                        model=model_identifier,
                        contents=contents,
                        config=generation_config,
                    )
                )
                raw_response_stream = cast(
                    AsyncIterator[GenerateContentResponse],
                    await await_task_with_interrupt(stream_task, request.interrupt_flag),
                )
                return await stream_response_handler(raw_response_stream, request.interrupt_flag)

            completion_task: asyncio.Task[GenerateContentResponse] = asyncio.create_task(
                self.client.aio.models.generate_content(
                    model=model_identifier,
                    contents=contents,
                    config=generation_config,
                )
            )
            raw_response = cast(
                GenerateContentResponse,
                await await_task_with_interrupt(completion_task, request.interrupt_flag),
            )
            return response_parser(raw_response)
        except ReqAbortException:
            raise
        except (ClientError, ServerError) as exc:
            status_code = int(getattr(exc, "code", 500) or 500)
            snapshot_path = save_failed_request_snapshot(
                api_provider=self.api_provider,
                client_type="gemini",
                error=exc,
                internal_request=serialize_response_request_snapshot(request),
                model_info=model_info,
                operation="models.generate_content",
                provider_request=snapshot_provider_request,
            )
            wrapped_error = RespNotOkException(status_code, str(exc))
            attach_request_snapshot(wrapped_error, snapshot_path)
            raise wrapped_error from exc
        except (UnknownFunctionCallArgumentError, UnsupportedFunctionError, FunctionInvocationError) as exc:
            wrapped_error = RespParseException(None, f"Gemini 工具调用参数错误: {exc}")
            snapshot_path = save_failed_request_snapshot(
                api_provider=self.api_provider,
                client_type="gemini",
                error=wrapped_error,
                internal_request=serialize_response_request_snapshot(request),
                model_info=model_info,
                operation="models.generate_content",
                provider_request=snapshot_provider_request,
            )
            attach_request_snapshot(wrapped_error, snapshot_path)
            raise wrapped_error from exc
        except EmptyResponseException as exc:
            snapshot_path = save_failed_request_snapshot(
                api_provider=self.api_provider,
                client_type="gemini",
                error=exc,
                internal_request=serialize_response_request_snapshot(request),
                model_info=model_info,
                operation="models.generate_content",
                provider_request=snapshot_provider_request,
            )
            attach_request_snapshot(exc, snapshot_path)
            raise
        except Exception as exc:
            if has_request_snapshot(exc):
                raise
            snapshot_path = save_failed_request_snapshot(
                api_provider=self.api_provider,
                client_type="gemini",
                error=exc,
                internal_request=serialize_response_request_snapshot(request),
                model_info=model_info,
                operation="models.generate_content",
                provider_request=snapshot_provider_request,
            )
            wrapped_error = (
                exc if isinstance(exc, (EmptyResponseException, RespParseException)) else NetworkConnectionError(str(exc))
            )
            attach_request_snapshot(wrapped_error, snapshot_path)
            if wrapped_error is exc:
                raise
            raise wrapped_error from exc
        except (UnknownFunctionCallArgumentError, UnsupportedFunctionError, FunctionInvocationError) as exc:
            raise RespParseException(None, f"Gemini 工具调用参数错误: {exc}") from exc
        except EmptyResponseException:
            raise
        except Exception as exc:
            raise NetworkConnectionError(str(exc)) from exc

    async def _execute_embedding_request(
        self,
        request: EmbeddingRequest,
    ) -> Tuple[APIResponse, UsageTuple | None]:
        """执行 Gemini 文本嵌入请求。

        Args:
            request: 统一嵌入请求对象。

        Returns:
            Tuple[APIResponse, UsageTuple | None]: 统一响应对象与可选使用量信息。
        """
        model_info = request.model_info
        embedding_input = request.embedding_input
        extra_params = request.extra_params
        snapshot_provider_request = {
            "base_url": self.api_provider.base_url,
            "endpoint": "/models/{model}:embedContent",
            "method": "POST",
            "operation": "models.embed_content",
            "request_kwargs": {},
        }

        try:
            embed_config = _build_embed_content_config(extra_params)
            snapshot_provider_request["request_kwargs"] = {
                "config": embed_config,
                "contents": embedding_input,
                "model": model_info.model_identifier,
            }
            raw_response: EmbedContentResponse = await self.client.aio.models.embed_content(
                model=model_info.model_identifier,
                contents=embedding_input,
                config=embed_config,
            )
        except (ClientError, ServerError) as exc:
            status_code = int(getattr(exc, "code", 500) or 500)
            snapshot_path = save_failed_request_snapshot(
                api_provider=self.api_provider,
                client_type="gemini",
                error=exc,
                internal_request=serialize_embedding_request_snapshot(request),
                model_info=model_info,
                operation="models.embed_content",
                provider_request=snapshot_provider_request,
            )
            wrapped_error = RespNotOkException(status_code, str(exc))
            attach_request_snapshot(wrapped_error, snapshot_path)
            raise wrapped_error from exc
        except Exception as exc:
            if has_request_snapshot(exc):
                raise
            snapshot_path = save_failed_request_snapshot(
                api_provider=self.api_provider,
                client_type="gemini",
                error=exc,
                internal_request=serialize_embedding_request_snapshot(request),
                model_info=model_info,
                operation="models.embed_content",
                provider_request=snapshot_provider_request,
            )
            wrapped_error = (
                exc if isinstance(exc, (EmptyResponseException, RespParseException)) else NetworkConnectionError(str(exc))
            )
            attach_request_snapshot(wrapped_error, snapshot_path)
            if wrapped_error is exc:
                raise
            raise wrapped_error from exc

        response = APIResponse(raw_data=raw_response)
        if not raw_response.embeddings:
            exc = RespParseException(raw_response, "Gemini 嵌入响应解析失败，缺少 embeddings 字段。")
            snapshot_path = save_failed_request_snapshot(
                api_provider=self.api_provider,
                client_type="gemini",
                error=exc,
                internal_request=serialize_embedding_request_snapshot(request),
                model_info=model_info,
                operation="models.embed_content",
                provider_request=snapshot_provider_request,
            )
            attach_request_snapshot(exc, snapshot_path)
            raise exc
        if raw_response.embeddings:
            response.embedding = raw_response.embeddings[0].values
        else:
            raise RespParseException(raw_response, "响应解析失败，缺失 embeddings 字段")

        billable_character_count = 0
        if raw_response.metadata is not None:
            billable_character_count = getattr(raw_response.metadata, "billable_character_count", 0) or 0
        usage_record: UsageTuple = (
            billable_character_count or len(embedding_input),
            0,
            billable_character_count or len(embedding_input),
        )
        return response, usage_record

    async def _execute_audio_transcription_request(
        self,
        request: AudioTranscriptionRequest,
    ) -> Tuple[APIResponse, UsageTuple | None]:
        """执行 Gemini 音频转录请求。

        Args:
            request: 统一音频转录请求对象。

        Returns:
            Tuple[APIResponse, UsageTuple | None]: 统一响应对象与可选使用量信息。
        """
        model_info = request.model_info
        audio_base64 = request.audio_base64
        max_tokens = request.max_tokens
        extra_params = request.extra_params
        snapshot_provider_request = {
            "base_url": self.api_provider.base_url,
            "endpoint": "/models/{model}:generateContent",
            "method": "POST",
            "operation": "models.generate_content",
            "request_kwargs": {},
        }

        transcription_prompt = str(
            extra_params.get(
                "transcription_prompt",
                "Generate a transcript of the speech. The language of the transcript should match the speech.",
            )
        )
        audio_mime_type = str(extra_params.get("audio_mime_type", "audio/wav"))

        try:
            model_identifier, _ = self._resolve_model_identifier(model_info.model_identifier, extra_params)
            contents: List[ContentUnion] = [
                Content(
                    role="user",
                    parts=[
                        Part.from_text(text=transcription_prompt),
                        Part.from_bytes(data=base64.b64decode(audio_base64), mime_type=audio_mime_type),
                    ],
                )
            ]
            generation_config = self._build_generation_config(
                model_identifier=model_identifier,
                system_instruction=None,
                tool_options=None,
                response_format=None,
                max_tokens=max_tokens,
                temperature=None,
                extra_params=extra_params,
                enable_google_search=False,
            )
            snapshot_provider_request["request_kwargs"] = {
                "audio_base64": audio_base64,
                "audio_mime_type": audio_mime_type,
                "config": generation_config,
                "contents": contents,
                "model": model_identifier,
                "transcription_prompt": transcription_prompt,
            }
            raw_response: GenerateContentResponse = await self.client.aio.models.generate_content(
                model=model_identifier,
                contents=contents,
                config=generation_config,
            )
            response, usage_record = _default_normal_response_parser(raw_response)
        except (ClientError, ServerError) as exc:
            status_code = int(getattr(exc, "code", 500) or 500)
            snapshot_path = save_failed_request_snapshot(
                api_provider=self.api_provider,
                client_type="gemini",
                error=exc,
                internal_request=serialize_audio_request_snapshot(request),
                model_info=model_info,
                operation="models.generate_content",
                provider_request=snapshot_provider_request,
            )
            wrapped_error = RespNotOkException(status_code, str(exc))
            attach_request_snapshot(wrapped_error, snapshot_path)
            raise wrapped_error from exc
        except Exception as exc:
            if has_request_snapshot(exc):
                raise
            snapshot_path = save_failed_request_snapshot(
                api_provider=self.api_provider,
                client_type="gemini",
                error=exc,
                internal_request=serialize_audio_request_snapshot(request),
                model_info=model_info,
                operation="models.generate_content",
                provider_request=snapshot_provider_request,
            )
            wrapped_error = (
                exc if isinstance(exc, (EmptyResponseException, RespParseException)) else NetworkConnectionError(str(exc))
            )
            attach_request_snapshot(wrapped_error, snapshot_path)
            if wrapped_error is exc:
                raise
            raise wrapped_error from exc

        return response, usage_record

    def get_support_image_formats(self) -> List[str]:
        """获取 Gemini 当前支持的图片格式列表。

        Returns:
            List[str]: 当前客户端支持的图片格式列表。
        """
        return ["png", "jpg", "jpeg", "webp", "heic", "heif"]
