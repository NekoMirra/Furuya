"""工具执行与结果回写混入。"""

from __future__ import annotations

from base64 import b64decode
from binascii import Error as BinasciiError
from datetime import datetime
from html import escape
from typing import Any, Optional

import asyncio

from src.common.data_models.message_component_data_model import EmojiComponent, ImageComponent, MessageSequence, TextComponent
from src.common.logger import get_logger
from src.config.config import global_config
from src.core.tooling import ToolAvailabilityContext, ToolExecutionContext, ToolExecutionResult, ToolInvocation
from src.llm_models.payload_content.tool_option import ToolCall
from src.services import database_service as database_api
from src.maisaka.display.display_utils import format_tool_call_for_display
from src.maisaka.utils.tool_post_execution import handle_tool_post_execution_effects
from src.maisaka.utils.tool_record_payload import build_tool_record_payload, normalize_tool_record_value
from src.maisaka.context.history import (
    TOOL_RESULT_MEDIA_SOURCE_KIND,
    build_prefixed_message_sequence,
    build_session_message_visible_text,
)
from src.maisaka.context.messages import LLMContextMessage, ToolResultMessage

from .types import HISTORY_DEFERRED_TOOL_RESULT_NAMES, TOOL_RESULT_MEDIA_TYPES

logger = get_logger("maisaka_reasoning_engine")


class MaisakaReasoningToolExecutionMixin:
    """工具调用执行、媒体结果与监控记录。"""

    def _build_tool_invocation(self, tool_call: ToolCall, latest_thought: str) -> ToolInvocation:
        """将模型输出的工具调用转换为统一调用对象。

        Args:
            tool_call: 模型返回的工具调用。
            latest_thought: 当前轮的最新思考文本。

        Returns:
            ToolInvocation: 统一工具调用对象。
        """

        return ToolInvocation(
            tool_name=tool_call.func_name,
            arguments=dict(tool_call.args or {}),
            call_id=tool_call.call_id,
            session_id=self._runtime.session_id,
            stream_id=self._runtime.session_id,
            reasoning=latest_thought,
        )

    def _log_tool_call_source(self, tool_call: ToolCall, *, stage: str) -> None:
        """记录工具调用来自正文还是推理内容。"""

        normalized_tool_call = format_tool_call_for_display(tool_call)
        source = str(normalized_tool_call.get("source") or "").strip()
        source_label = str(normalized_tool_call.get("source_label") or "").strip() or "未知来源"
        if source == "reasoning":
            logger.info(
                f"{self._runtime.log_prefix} [推理中工具调用] {stage}: "
                f"工具={tool_call.func_name} 调用ID={tool_call.call_id}"
            )
            return
        if source == "response":
            logger.info(
                f"{self._runtime.log_prefix} [正文工具调用] {stage}: "
                f"工具={tool_call.func_name} 调用ID={tool_call.call_id}"
            )
            return
        logger.info(
            f"{self._runtime.log_prefix} [工具调用来源:{source_label}] {stage}: "
            f"工具={tool_call.func_name} 调用ID={tool_call.call_id}"
        )

    def _build_tool_availability_context(self) -> ToolAvailabilityContext:
        """构造当前聊天的工具暴露上下文。"""

        chat_stream = self._runtime.chat_stream
        return ToolAvailabilityContext(
            session_id=self._runtime.session_id,
            stream_id=self._runtime.session_id,
            is_group_chat=chat_stream.is_group_session,
            group_id=str(getattr(chat_stream, "group_id", "") or "").strip(),
            user_id=str(getattr(chat_stream, "user_id", "") or "").strip(),
            platform=str(getattr(chat_stream, "platform", "") or "").strip(),
        )

    def _build_tool_execution_context(
        self,
        latest_thought: str,
    ) -> ToolExecutionContext:
        """构造统一工具执行上下文。

        Args:
            latest_thought: 当前轮的最新思考文本。

        Returns:
            ToolExecutionContext: 统一工具执行上下文。
        """

        chat_stream = self._runtime.chat_stream
        return ToolExecutionContext(
            session_id=self._runtime.session_id,
            stream_id=self._runtime.session_id,
            reasoning=latest_thought,
            is_group_chat=chat_stream.is_group_session,
            group_id=str(getattr(chat_stream, "group_id", "") or "").strip(),
            user_id=str(getattr(chat_stream, "user_id", "") or "").strip(),
            platform=str(getattr(chat_stream, "platform", "") or "").strip(),
        )

    @staticmethod
    def _truncate_tool_record_text(text: str, max_length: int = 180) -> str:
        """截断工具记录中的展示文本。

        Args:
            text: 原始文本。
            max_length: 最长保留字符数。

        Returns:
            str: 截断后的文本。
        """

        normalized_text = text.strip()
        if len(normalized_text) <= max_length:
            return normalized_text
        return f"{normalized_text[: max_length - 1]}…"

    async def _store_tool_execution_record(
        self,
        invocation: ToolInvocation,
        result: ToolExecutionResult,
        tool_spec: Optional[ToolSpec],
    ) -> Optional[dict[str, Any]]:
        """将工具执行结果落库到统一工具记录表。

        Args:
            invocation: 工具调用对象。
            result: 工具执行结果。
            tool_spec: 对应的工具声明。

        Returns:
            数据库保存后的工具记录；保存失败时返回 None。
        """

        if self._runtime.chat_stream is None:
            logger.debug(
                f"{self._runtime.log_prefix} 当前没有 chat_stream，跳过工具记录存储: "
                f"工具={invocation.tool_name}"
            )
            return None

        try:
            tool_record_payload = build_tool_record_payload(invocation, result, tool_spec)
            saved_record = await database_api.store_tool_info(
                chat_stream=self._runtime.chat_stream,
                tool_id=invocation.call_id,
                tool_data=tool_record_payload,
                tool_name=invocation.tool_name,
                tool_reasoning=invocation.reasoning,
            )
        except Exception:
            logger.exception(
                f"{self._runtime.log_prefix} 写入工具记录失败: 工具={invocation.tool_name} 调用编号={invocation.call_id}"
            )
            return None

        return saved_record if isinstance(saved_record, dict) else None

    async def _record_tool_execution_effects(
        self,
        invocation: ToolInvocation,
        result: ToolExecutionResult,
        tool_spec: Optional[ToolSpec],
    ) -> None:
        """落库工具记录并执行工具后置副作用。"""

        saved_record = await self._store_tool_execution_record(invocation, result, tool_spec)
        await handle_tool_post_execution_effects(
            invocation=invocation,
            result=result,
            saved_record=saved_record,
            chat_stream=self._runtime.chat_stream,
            log_prefix=self._runtime.log_prefix,
        )

    def _append_tool_execution_result(
        self,
        tool_call: ToolCall,
        result: ToolExecutionResult,
        *,
        append_post_history: bool = True,
    ) -> None:
        """将统一工具执行结果写回 Maisaka 历史。

        Args:
            tool_call: 原始工具调用对象。
            result: 统一工具执行结果。
        """

        if (
            tool_call.func_name in HISTORY_DEFERRED_TOOL_RESULT_NAMES
            and result.success
            and bool(result.metadata.get("pause_execution", False))
        ):
            return

        history_content = self._build_tool_result_history_content(tool_call, result)
        if not history_content:
            history_content = "工具执行成功。" if result.success else f"工具 {tool_call.func_name} 执行失败。"

        normalized_metadata = normalize_tool_record_value(result.metadata)
        if not isinstance(normalized_metadata, dict):
            normalized_metadata = {}

        self._runtime._chat_history.append(
            ToolResultMessage(
                content=history_content,
                timestamp=datetime.now(),
                tool_call_id=tool_call.call_id,
                tool_name=tool_call.func_name,
                success=result.success,
                metadata=normalized_metadata,
            )
        )
        self._append_tool_result_media_messages(tool_call, result)
        if append_post_history:
            self._append_tool_post_history_messages(result.post_history_messages)

    def _append_tool_post_history_messages(self, messages: list[Any]) -> None:
        """Append tool-provided normal user messages after tool results."""

        seen_message_ids = {
            str(getattr(history_message, "message_id", "") or "").strip()
            for history_message in self._runtime._chat_history
            if str(getattr(history_message, "message_id", "") or "").strip()
        }
        for message in messages:
            if not isinstance(message, LLMContextMessage):
                continue
            message_id = str(getattr(message, "message_id", "") or "").strip()
            if message_id and message_id in seen_message_ids:
                continue
            self._runtime._chat_history.append(message)
            if message_id:
                seen_message_ids.add(message_id)

    @staticmethod
    def _iter_tool_result_media_items(result: ToolExecutionResult) -> list[tuple[int, Any]]:
        """获取需要从 tool result 拆分成普通上下文消息的媒体内容。"""

        media_items: list[tuple[int, Any]] = []
        for index, item in enumerate(result.content_items, start=1):
            content_type = str(getattr(item, "content_type", "") or "").strip()
            if content_type not in TOOL_RESULT_MEDIA_TYPES:
                continue
            if not any(
                str(getattr(item, field_name, "") or "").strip()
                for field_name in ("data", "uri", "name", "description", "mime_type")
            ):
                continue
            media_items.append((index, item))
        return media_items

    @staticmethod
    def _build_tool_result_media_index(tool_call: ToolCall, item_index: int) -> str:
        """构造 tool result 与媒体 user message 对齐的稳定索引。"""

        call_id = str(tool_call.call_id or "").strip() or str(tool_call.func_name or "tool").strip() or "tool"
        return f"tool_result:{call_id}:{item_index}"

    @staticmethod
    def _get_tool_result_media_metadata_value(item: Any, key: str) -> str:
        """读取工具媒体 metadata 中适合展示的简单字符串值。"""

        metadata = getattr(item, "metadata", None)
        if not isinstance(metadata, dict):
            return ""
        value = metadata.get(key)
        if isinstance(value, (dict, list, tuple, set)):
            return ""
        return str(value or "").strip()

    @staticmethod
    def _build_xml_attrs(attrs: list[tuple[str, str]]) -> str:
        """构造 XML 标签属性串。"""

        attr_parts: list[str] = []
        for key, value in attrs:
            normalized_key = str(key or "").strip()
            normalized_value = str(value or "").strip()
            if not normalized_key or not normalized_value:
                continue
            attr_parts.append(f'{normalized_key}="{escape(normalized_value, quote=True)}"')
        return " ".join(attr_parts)

    @classmethod
    def _build_tool_result_media_xml_attrs(
        cls,
        tool_call: ToolCall,
        item_index: int,
        item: Any,
    ) -> str:
        """构造工具返回媒体的精简 XML 属性。"""

        media_index = cls._build_tool_result_media_index(tool_call, item_index)
        content_type = str(getattr(item, "content_type", "") or "unknown").strip() or "unknown"
        mime_type = str(getattr(item, "mime_type", "") or "").strip()
        name = str(getattr(item, "name", "") or "").strip()
        context_key = cls._get_tool_result_media_metadata_value(item, "context_key")
        source_url = cls._get_tool_result_media_metadata_value(item, "source_url")
        return cls._build_xml_attrs(
            [
                ("msg_id", media_index),
                ("type", content_type),
                ("mime", mime_type),
                ("name", name),
                ("context_key", context_key),
                ("source_url", source_url),
            ]
        )

    @classmethod
    def _describe_tool_result_media_item(cls, item: Any) -> str:
        """生成 tool result 中的媒体索引描述。"""

        content_type = str(getattr(item, "content_type", "") or "unknown").strip() or "unknown"
        mime_type = str(getattr(item, "mime_type", "") or "").strip()
        name = str(getattr(item, "name", "") or "").strip()
        context_key = cls._get_tool_result_media_metadata_value(item, "context_key")
        source_url = cls._get_tool_result_media_metadata_value(item, "source_url")
        label_parts = [content_type]
        if mime_type:
            label_parts.append(mime_type)
        if name:
            label_parts.append(name)
        if context_key:
            label_parts.append(f"context_key={context_key}")
        if source_url:
            label_parts.append(f"source_url={source_url}")
        return " / ".join(label_parts)

    def _build_tool_result_history_content(self, tool_call: ToolCall, result: ToolExecutionResult) -> str:
        """构造纯文本 tool result，并在其中引用拆分出去的媒体索引。"""

        history_content = result.get_history_content()
        media_items = self._iter_tool_result_media_items(result)
        if not media_items:
            return history_content

        media_lines = ["<tool_result_media_list>"]
        for item_index, item in media_items:
            attrs = self._build_tool_result_media_xml_attrs(tool_call, item_index, item)
            media_lines.append(f"  <media {attrs} />" if attrs else "  <media />")
        media_lines.append("</tool_result_media_list>")

        if not history_content.strip():
            return "\n".join(media_lines).strip()
        return f"{history_content.strip()}\n\n" + "\n".join(media_lines).strip()

    @staticmethod
    def _decode_tool_result_base64_data(raw_data: str) -> bytes:
        """解析 tool result content_item 中的 base64 或 data URL 数据。"""

        normalized_data = raw_data.strip()
        if not normalized_data:
            return b""
        if normalized_data.startswith("data:") and "," in normalized_data:
            normalized_data = normalized_data.split(",", 1)[1].strip()
        try:
            return b64decode(normalized_data, validate=True)
        except (BinasciiError, ValueError):
            padded_data = normalized_data + "=" * (-len(normalized_data) % 4)
            try:
                return b64decode(padded_data)
            except (BinasciiError, ValueError):
                return b""

    def _build_tool_result_media_message_sequence(
        self,
        tool_call: ToolCall,
        item_index: int,
        item: Any,
    ) -> MessageSequence:
        """将单个 tool result 媒体项转成普通 user message 的组件序列。"""

        content_type = str(getattr(item, "content_type", "") or "unknown").strip() or "unknown"
        mime_type = str(getattr(item, "mime_type", "") or "").strip()
        uri = str(getattr(item, "uri", "") or "").strip()
        raw_data = str(getattr(item, "data", "") or "").strip()
        if not raw_data and uri.startswith("data:"):
            raw_data = uri

        attrs = self._build_tool_result_media_xml_attrs(tool_call, item_index, item)
        header_text = f"<tool_result_media {attrs} />" if attrs else "<tool_result_media />"

        message_sequence = MessageSequence([TextComponent(header_text)])
        if content_type == "image" or (content_type == "binary" and mime_type.startswith("image/")):
            image_binary = self._decode_tool_result_base64_data(raw_data)
            if image_binary:
                message_sequence.image(image_binary, content="")
        return message_sequence

    def _build_tool_result_media_visible_text(
        self,
        tool_call: ToolCall,
        item_index: int,
        item: Any,
        media_sequence: MessageSequence,
    ) -> str:
        """构造媒体 user message 在历史/监控中的可读文本。"""

        media_index = self._build_tool_result_media_index(tool_call, item_index)
        visible_parts = [f"<tool_result_media msg_id=\"{escape(media_index, quote=True)}\" />"]
        media_description = self._describe_tool_result_media_item(item)
        if media_description:
            visible_parts.append(media_description)
        if any(isinstance(component, ImageComponent) for component in media_sequence.components):
            visible_parts.append("[图片]")
        return "\n".join(part for part in visible_parts if part).strip()

    def _append_tool_result_media_messages(self, tool_call: ToolCall, result: ToolExecutionResult) -> None:
        """将 tool result 中的媒体项拆分为紧跟其后的 user context message。"""

        for item_index, item in self._iter_tool_result_media_items(result):
            media_sequence = self._build_tool_result_media_message_sequence(tool_call, item_index, item)
            visible_text = self._build_tool_result_media_visible_text(tool_call, item_index, item, media_sequence)
            media_index = self._build_tool_result_media_index(tool_call, item_index)
            self._schedule_tool_result_media_image_recognition(media_sequence, media_index)
            self._runtime._chat_history.append(
                SessionBackedMessage(
                    raw_message=media_sequence,
                    visible_text=visible_text,
                    timestamp=datetime.now(),
                    message_id=media_index,
                    source_kind=TOOL_RESULT_MEDIA_SOURCE_KIND,
                )
            )

    def _schedule_tool_result_media_image_recognition(self, media_sequence: MessageSequence, media_index: str) -> None:
        """为 tool result 拆出的图片消息调度后台识图。"""

        images = [component for component in media_sequence.components if isinstance(component, ImageComponent)]
        readable_images = [image for image in images if image.binary_data]
        if not readable_images:
            return

        try:
            asyncio.get_running_loop().create_task(self._recognize_tool_result_media_images(readable_images, media_index))
        except RuntimeError:
            runtime_log_prefix = self._runtime.log_prefix if hasattr(self._runtime, "log_prefix") else ""
            logger.debug("{runtime_log_prefix} 当前无运行中的事件循环，跳过 tool result 图片识别调度", runtime_log_prefix=runtime_log_prefix)

    async def _recognize_tool_result_media_images(self, images: list[ImageComponent], media_index: str) -> None:
        """后台触发 tool result 图片描述构建，不阻塞工具执行链路。"""

        from src.chat.image_system.image_manager import image_manager

        for image in images:
            try:
                await image_manager.get_image_description(
                    image_hash=image.binary_hash,
                    image_bytes=image.binary_data,
                    wait_for_build=False,
                )
            except Exception as exc:
                logger.debug(
                    f"{self._runtime.log_prefix} 调度 tool result 图片识别失败: "
                    f"media_index={media_index} image_hash={image.binary_hash} error={exc}"
                )

    def _build_tool_result_summary(self, tool_call: ToolCall, result: ToolExecutionResult) -> str:
        """构建用于终端展示的工具结果摘要。"""

        normalized_tool_call = format_tool_call_for_display(tool_call)
        source_label = str(normalized_tool_call.get("source_label") or "").strip()
        source_text = f" [{source_label}]" if source_label else ""
        history_content = result.get_history_content().strip()
        if not history_content:
            history_content = result.error_message.strip()
        if not history_content:
            history_content = "执行成功" if result.success else "执行失败"

        summary_prefix = "[成功]" if result.success else "[失败]"
        normalized_content = self._truncate_tool_record_text(history_content, max_length=200)
        return f"- {tool_call.func_name}{source_text} {summary_prefix}: {normalized_content}"

    @staticmethod
    def _append_deferred_tool_parameter_hint(result: ToolExecutionResult) -> ToolExecutionResult:
        """给未展开工具的失败结果补充参数查看提示。"""

        hint = "请通过 tool_search 查看具体的工具参数后再重试。"
        if result.success:
            return result
        if result.error_message:
            if hint not in result.error_message:
                result.error_message = f"{result.error_message}\n{hint}"
            return result
        if result.content:
            if hint not in result.content:
                result.content = f"{result.content}\n{hint}"
            return result
        result.error_message = hint
        return result

    def _build_tool_monitor_result(
        self,
        tool_call: ToolCall,
        invocation: ToolInvocation,
        result: ToolExecutionResult,
        duration_ms: float,
        tool_spec: Optional[ToolSpec] = None,
    ) -> dict[str, Any]:
        """构建 planner.finalized 中单个工具的监控结果。"""

        monitor_detail = result.metadata.get("monitor_detail")
        normalized_detail = None
        if monitor_detail is not None:
            normalized_detail = normalize_tool_record_value(monitor_detail)

        monitor_card = result.metadata.get("monitor_card")
        normalized_card = None
        if monitor_card is not None:
            normalized_card = normalize_tool_record_value(monitor_card)

        monitor_sub_cards = result.metadata.get("monitor_sub_cards")
        normalized_sub_cards = None
        if monitor_sub_cards is not None:
            normalized_sub_cards = normalize_tool_record_value(monitor_sub_cards)

        normalized_tool_call = format_tool_call_for_display(tool_call)
        tool_call_source = str(normalized_tool_call.get("source") or "").strip()
        tool_call_source_label = str(normalized_tool_call.get("source_label") or "").strip()
        tool_monitor_result = {
            "tool_call_id": tool_call.call_id,
            "tool_name": tool_call.func_name,
            "tool_title": tool_spec.title.strip() if tool_spec is not None and tool_spec.title.strip() else "",
            "tool_args": normalize_tool_record_value(
                invocation.arguments if isinstance(invocation.arguments, dict) else {}
            ),
            "tool_call_source": tool_call_source,
            "tool_call_source_label": tool_call_source_label,
            "success": result.success,
            "duration_ms": round(duration_ms, 2),
            "summary": self._build_tool_result_summary(tool_call, result),
            "detail": normalized_detail,
            "card": normalized_card,
            "sub_cards": normalized_sub_cards,
        }
        prompt_html_uri = str(result.metadata.get("prompt_html_uri") or "").strip()
        if not prompt_html_uri and isinstance(normalized_detail, dict):
            prompt_html_uri = str(normalized_detail.get("prompt_html_uri") or "").strip()
        if prompt_html_uri:
            tool_monitor_result["prompt_html_uri"] = prompt_html_uri
        return tool_monitor_result

    def _append_tool_display_results(
        self,
        *,
        tool_result_summaries: list[str],
        tool_monitor_results: list[dict[str, Any]],
        tool_call: ToolCall,
        invocation: ToolInvocation,
        result: ToolExecutionResult,
        duration_ms: float,
        tool_spec: Optional[ToolSpec],
    ) -> None:
        """追加终端摘要和监控详情。"""

        tool_result_summaries.append(self._build_tool_result_summary(tool_call, result))
        tool_monitor_results.append(
            self._build_tool_monitor_result(
                tool_call,
                invocation,
                result,
                duration_ms,
                tool_spec=tool_spec,
            )
        )

    async def _handle_tool_calls(
        self,
        tool_calls: list[ToolCall],
        latest_thought: str,
    ) -> tuple[bool, str, list[str], list[dict[str, Any]]]:
        """执行一批统一工具调用。

        Args:
            tool_calls: 模型返回的工具调用列表。
            latest_thought: 当前轮的最新思考文本。

        Returns:
            tuple[bool, str, list[str], list[dict[str, Any]]]: 是否需要暂停当前思考循环、
            触发暂停的工具名、工具结果摘要列表，以及最终监控事件使用的工具详情列表。
        """

        tool_result_summaries: list[str] = []
        tool_monitor_results: list[dict[str, Any]] = []
        deferred_post_history_messages: list[LLMContextMessage] = []

        if self._runtime._tool_registry is None:
            total_tool_count = len(tool_calls)
            for tool_index, tool_call in enumerate(tool_calls, start=1):
                self._log_tool_call_source(tool_call, stage=f"Planner {tool_index}/{total_tool_count}")
                invocation = self._build_tool_invocation(tool_call, latest_thought)
                result = ToolExecutionResult(
                    tool_name=tool_call.func_name,
                    success=False,
                    error_message="统一工具注册表尚未初始化。",
                )
                await self._record_tool_execution_effects(invocation, result, None)
                self._append_tool_execution_result(tool_call, result)
                self._append_tool_display_results(
                    tool_result_summaries=tool_result_summaries,
                    tool_monitor_results=tool_monitor_results,
                    tool_call=tool_call,
                    invocation=invocation,
                    result=result,
                    duration_ms=0.0,
                    tool_spec=None,
                )
            return False, "", tool_result_summaries, tool_monitor_results

        execution_context = self._build_tool_execution_context(latest_thought)
        availability_context = self._build_tool_availability_context()
        tool_spec_map = {
            tool_spec.name: tool_spec
            for tool_spec in await self._runtime._tool_registry.list_tools(availability_context)
        }
        total_tool_count = len(tool_calls)
        for tool_index, tool_call in enumerate(tool_calls, start=1):
            self._log_tool_call_source(tool_call, stage=f"Planner {tool_index}/{total_tool_count}")
            invocation = self._build_tool_invocation(tool_call, latest_thought)
            self._runtime._update_stage_status(
                f"工具执行 · {invocation.tool_name}",
                f"第 {tool_index}/{total_tool_count} 个工具",
            )
            tool_started_at = time.time()
            is_unexpanded_tool = not self._runtime.is_action_tool_currently_available(invocation.tool_name)
            result = await self._runtime._tool_registry.invoke(invocation, execution_context)
            if invocation.tool_name != "wait":
                self._runtime._reset_consecutive_wait_count(f"tool:{invocation.tool_name}")
            if is_unexpanded_tool and not result.success:
                result = self._append_deferred_tool_parameter_hint(result)
            tool_duration_ms = (time.time() - tool_started_at) * 1000
            await self._record_tool_execution_effects(
                invocation,
                result,
                tool_spec_map.get(invocation.tool_name),
            )
            self._append_tool_execution_result(tool_call, result, append_post_history=False)
            deferred_post_history_messages.extend(
                message
                for message in result.post_history_messages
                if isinstance(message, LLMContextMessage)
            )
            self._append_tool_display_results(
                tool_result_summaries=tool_result_summaries,
                tool_monitor_results=tool_monitor_results,
                tool_call=tool_call,
                invocation=invocation,
                result=result,
                duration_ms=tool_duration_ms,
                tool_spec=tool_spec_map.get(invocation.tool_name),
            )

            if not result.success and tool_call.func_name == "reply":
                logger.warning("{self__runtime_log_prefix} 回复工具未生成可见消息，将继续下一轮循环", self__runtime_log_prefix=self._runtime.log_prefix)

            if bool(result.metadata.get("wait_rest", False)):
                self._runtime._reset_consecutive_wait_count("wait_limit_rest")
                self._runtime._enter_stop_state()
                self._append_tool_post_history_messages(deferred_post_history_messages)
                return True, "wait_rest", tool_result_summaries, tool_monitor_results

            if bool(result.metadata.get("pause_execution", False)):
                self._append_tool_post_history_messages(deferred_post_history_messages)
                return True, invocation.tool_name, tool_result_summaries, tool_monitor_results

        self._append_tool_post_history_messages(deferred_post_history_messages)
        return False, "", tool_result_summaries, tool_monitor_results

