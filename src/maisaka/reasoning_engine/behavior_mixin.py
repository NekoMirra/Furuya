"""行为表现相关推理混入。"""

from __future__ import annotations

from typing import Any, Optional, Sequence

from rich.panel import Panel

from src.cli.console import console
from src.common.logger import get_logger
from src.config.config import global_config
from src.learners.behavior_selector import behavior_pattern_selector
from src.maisaka.context.messages import LLMContextMessage, ReferenceMessage, ReferenceMessageType
from src.maisaka.display.prompt_cli_renderer import PromptCLIVisualizer

from .types import (
    BEHAVIOR_SCENARIO_CONSTRAINT_TEXT,
    BEHAVIOR_SELECTOR_CONTEXT_MESSAGE_LIMIT,
    BEHAVIOR_SELECTOR_CONTEXT_TEXT_LIMIT,
)

logger = get_logger("maisaka_reasoning_engine")


class MaisakaReasoningBehaviorMixin:
    """行为情景分析与行为参考消息注入。"""

    async def _run_behavior_scenario_analyzer_sub_agent(
        self,
        system_prompt: str,
        *,
        context_messages: Optional[list[LLMContextMessage]] = None,
    ) -> str:
        """运行行为表现情景分析子代理，并返回文本结果。"""

        constraint_message = ReferenceMessage(
            content=BEHAVIOR_SCENARIO_CONSTRAINT_TEXT,
            timestamp=datetime.now(),
            reference_type=ReferenceMessageType.TOOL_HINT,
            remaining_uses_value=1,
            display_prefix="[行为表现情景分析约束]",
        )
        if context_messages is None:
            response = await self._runtime.run_sub_agent(
                context_message_limit=self._runtime._max_context_size,
                system_prompt=system_prompt,
                request_kind="behavior_scenario_analyzer",
                extra_messages=[constraint_message],
                interrupt_flag=None,
                tool_definitions=[],
            )
        else:
            filtered_context_messages = self._filter_behavior_scenario_context_messages(context_messages)
            sub_agent = MaisakaChatLoopService(
                chat_system_prompt=system_prompt,
                session_id=str(self._runtime.session_id or ""),
                is_group_chat=self._runtime.chat_stream.is_group_session,
                model_task_name="planner",
            )
            response = await sub_agent.chat_loop_step(
                [*filtered_context_messages, constraint_message],
                request_kind="behavior_scenario_analyzer",
                tool_definitions=[],
                max_context_size=self._runtime._max_context_size,
            )
        response_text = (response.content or "").strip()
        self._log_behavior_scenario_prompt_preview(
            response,
            output_content=response_text,
        )
        return response_text

    @staticmethod
    def _filter_behavior_scenario_context_messages(
        context_messages: list[LLMContextMessage],
    ) -> list[LLMContextMessage]:
        """场景概括只看真实聊天消息，不混入参考、assistant 或工具历史。"""

        allowed_source_kinds = {"user", "guided_reply", "outbound_send"}
        return [
            message
            for message in context_messages
            if isinstance(message, SessionBackedMessage) and message.source_kind in allowed_source_kinds
        ]

    def _log_behavior_scenario_prompt_preview(
        self,
        response: ChatResponse,
        *,
        output_content: str,
    ) -> None:
        """保存行为表现情景分析 Prompt 预览，并在控制台输出查看入口。"""

        try:
            prompt_access_panel = PromptCLIVisualizer.build_prompt_access_panel(
                response.request_messages,
                category="behavior_scenario_analyzer",
                chat_id=str(self._runtime.session_id or ""),
                request_kind="behavior_scenario_analyzer",
                selection_reason=(
                    f"会话ID: {self._runtime.session_id}\n"
                    f"会话名称: {self._runtime.session_name}\n"
                    f"模型: {response.model_name or '未知'}\n"
                    f"构建消息数: {response.built_message_count}\n"
                    f"选中历史数: {response.selected_history_count}"
                ),
                output_content=output_content,
                metadata={
                    "model_name": response.model_name,
                    "duration_ms": response.duration_ms,
                    "prompt_tokens": response.prompt_tokens,
                    "completion_tokens": response.completion_tokens,
                    "total_tokens": response.total_tokens,
                },
            )
        except Exception as exc:
            logger.warning("{self__runtime_log_prefix} 行为表现情景分析 Prompt 预览保存失败: {exc}", self__runtime_log_prefix=self._runtime.log_prefix, exc=exc)
            return

        console.print(
            Panel(
                prompt_access_panel,
                title=f"{self._runtime.log_prefix} 行为表现情景分析请求预览",
                border_style="bright_magenta",
                padding=(0, 1),
            )
        )
        logger.info("{self__runtime_log_prefix} 行为表现情景分析请求预览已生成，已在控制台显示可点击链接", self__runtime_log_prefix=self._runtime.log_prefix)

    def _clear_behavior_reference_messages(
        self,
        history: Optional[list[LLMContextMessage]] = None,
    ) -> list[ReferenceMessage]:
        """清理当前历史中的行为表现参考，下一次裁切会写入新的参考。"""

        target_history = self._runtime._chat_history if history is None else history
        retained_history: list[LLMContextMessage] = []
        removed_messages: list[ReferenceMessage] = []
        for message in target_history:
            if isinstance(message, ReferenceMessage) and message.source == "behavior_pattern":
                removed_messages.append(message)
                continue
            retained_history.append(message)
        if removed_messages:
            target_history[:] = retained_history
        return removed_messages

    def _insert_behavior_reference_message(
        self,
        reference_text: str,
        *,
        history: Optional[list[LLMContextMessage]] = None,
    ) -> Optional[ReferenceMessage]:
        """将行为表现参考插入主循环历史。"""

        normalized_text = reference_text.strip()
        if not normalized_text:
            return None

        message = ReferenceMessage(
            content=normalized_text,
            timestamp=datetime.now(),
            reference_type=ReferenceMessageType.BEHAVIOR_PATTERN,
            remaining_uses_value=None,
            display_prefix="[行为表现参考]",
        )
        if history is None:
            self._runtime._chat_history.append(message)
        else:
            history.append(message)
        return message

    @staticmethod
    def _append_behavior_selector_context_item(
        context_items: list[str],
        *,
        text: str,
        seen_texts: set[str],
    ) -> None:
        normalized_text = " ".join(str(text or "").split()).strip()
        if not normalized_text or normalized_text in seen_texts:
            return
        seen_texts.add(normalized_text)
        context_items.append(normalized_text)

    def _build_behavior_selector_context_text(
        self,
        *,
        source_messages: Optional[list[SessionMessage]] = None,
        selected_history: Optional[list[LLMContextMessage]] = None,
    ) -> str:
        """构造行为表现本地检索使用的最近上下文文本。"""

        context_items: list[str] = []
        seen_texts: set[str] = set()

        if selected_history is not None:
            for history_message in selected_history:
                if not isinstance(history_message, SessionBackedMessage):
                    continue
                if history_message.source_kind not in {"user", "guided_reply", "outbound_send"}:
                    continue
                self._append_behavior_selector_context_item(
                    context_items,
                    text=history_message.processed_plain_text,
                    seen_texts=seen_texts,
                )
        else:
            for message in (source_messages or [])[-BEHAVIOR_SELECTOR_CONTEXT_MESSAGE_LIMIT:]:
                self._append_behavior_selector_context_item(
                    context_items,
                    text=str(message.processed_plain_text or ""),
                    seen_texts=seen_texts,
                )

        if selected_history is None:
            for history_message in reversed(self._runtime._chat_history):
                if len(context_items) >= BEHAVIOR_SELECTOR_CONTEXT_MESSAGE_LIMIT:
                    break
                if not isinstance(history_message, SessionBackedMessage):
                    continue
                if history_message.source_kind not in {"user", "guided_reply", "outbound_send"}:
                    continue
                self._append_behavior_selector_context_item(
                    context_items,
                    text=history_message.processed_plain_text,
                    seen_texts=seen_texts,
                )

        context_text = "\n".join(context_items[-BEHAVIOR_SELECTOR_CONTEXT_MESSAGE_LIMIT:])
        if len(context_text) <= BEHAVIOR_SELECTOR_CONTEXT_TEXT_LIMIT:
            return context_text
        return context_text[-BEHAVIOR_SELECTOR_CONTEXT_TEXT_LIMIT:]

    async def _select_behavior_reference_message(
        self,
        *,
        source_messages: Optional[list[SessionMessage]] = None,
        selected_history: list[LLMContextMessage],
        target_history: Optional[list[LLMContextMessage]] = None,
    ) -> Optional[ReferenceMessage]:
        """基于裁切后的保留上下文刷新行为表现参考。"""

        selection = await behavior_pattern_selector.retrieve_for_planner(
            session_id=str(self._runtime.session_id or ""),
            scenario_agent_runner=lambda system_prompt: self._run_behavior_scenario_analyzer_sub_agent(
                system_prompt,
                context_messages=selected_history,
            ),
            context_text=self._build_behavior_selector_context_text(
                source_messages=source_messages,
                selected_history=selected_history,
            ),
            include_context_in_prompt=False,
        )
        return self._insert_behavior_reference_message(selection.reference_text, history=target_history)

