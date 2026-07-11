"""Maisaka runtime 工具与子代理混入。"""

from __future__ import annotations

from datetime import datetime
from typing import Optional, Sequence

import json

from src.common.logger import get_logger
from src.core.tooling import ToolSpec
from src.llm_models.payload_content.resp_format import RespFormat
from src.llm_models.payload_content.tool_option import ToolDefinitionInput
from src.maisaka.builtin_tool.provider import MaisakaBuiltinToolProvider
from src.maisaka.context.history import drop_leading_orphan_tool_results
from src.maisaka.context.messages import (
    AssistantMessage,
    LLMContextMessage,
    ReferenceMessage,
    ReferenceMessageType,
    SessionBackedMessage,
    ToolResultMessage,
)
from src.plugin_runtime.tool_provider import PluginToolProvider

from ..chat_loop_service import ChatResponse, MaisakaChatLoopService

logger = get_logger("maisaka_runtime")


class MaisakaRuntimeToolMixin:
    """工具注册、deferred tools、子代理与效果评分调用。"""

    def _register_tool_providers(self) -> None:
        """注册 Maisaka 运行时默认启用的工具 Provider。"""

        self._tool_registry.register_provider(
            MaisakaBuiltinToolProvider(self._reasoning_engine.build_builtin_tool_handlers())
        )
        self._tool_registry.register_provider(PluginToolProvider())
        self._chat_loop_service.set_tool_registry(self._tool_registry)

    async def run_sub_agent(
        self,
        *,
        context_message_limit: int,
        drop_head_context_count: int = 0,
        system_prompt: str,
        request_kind: str = "sub_agent",
        extra_messages: Optional[Sequence[LLMContextMessage]] = None,
        interrupt_flag: asyncio.Event | None = None,
        model_task_name: str = "planner",
        response_format: RespFormat | None = None,
        tool_definitions: Optional[Sequence[ToolDefinitionInput]] = None,
    ) -> ChatResponse:
        """运行一个复制上下文的临时子代理，并在完成后立即销毁。"""

        selected_history, _ = MaisakaChatLoopService.select_llm_context_messages(
            self._chat_history,
            request_kind=request_kind,
            max_context_size=context_message_limit,
            is_group_chat=self.chat_stream.is_group_session,
        )
        sub_agent_history = self._drop_head_context_messages(
            selected_history,
            drop_head_context_count,
            trim_threshold_context_count=context_message_limit,
        )
        if extra_messages:
            sub_agent_history.extend(list(extra_messages))

        sub_agent = MaisakaChatLoopService(
            chat_system_prompt=system_prompt,
            session_id=self.session_id,
            is_group_chat=self.chat_stream.is_group_session,
            model_task_name=model_task_name,
        )
        sub_agent.set_interrupt_flag(interrupt_flag)
        return await sub_agent.chat_loop_step(
            sub_agent_history,
            request_kind=request_kind,
            response_format=response_format,
            tool_definitions=[] if tool_definitions is None else tool_definitions,
            max_context_size=context_message_limit,
        )

    @staticmethod
    def _drop_head_context_messages(
        chat_history: Sequence[LLMContextMessage],
        drop_context_count: int,
        *,
        trim_threshold_context_count: int | None = None,
    ) -> list[LLMContextMessage]:
        """从已选上下文头部丢弃指定数量的普通上下文消息。"""

        if drop_context_count <= 0:
            return list(chat_history)

        context_message_count = sum(1 for message in chat_history if message.count_in_context)
        if trim_threshold_context_count is not None and context_message_count <= trim_threshold_context_count:
            return list(chat_history)

        if context_message_count <= drop_context_count:
            return list(chat_history)

        first_kept_index = 0
        dropped_context_count = 0
        while first_kept_index < len(chat_history) and dropped_context_count < drop_context_count:
            message = chat_history[first_kept_index]
            if message.count_in_context:
                dropped_context_count += 1
            first_kept_index += 1

        trimmed_history = list(chat_history[first_kept_index:])
        trimmed_history, _ = drop_leading_orphan_tool_results(trimmed_history)
        return trimmed_history

    async def _run_reply_effect_judge(self, prompt: str) -> str:
        """运行回复效果观察器使用的临时 LLM 评审。"""

        judge_message = ReferenceMessage(
            content=prompt,
            timestamp=datetime.now(),
            reference_type=ReferenceMessageType.TOOL_HINT,
            remaining_uses_value=1,
            display_prefix="[回复效果评分任务]",
        )
        response = await self.run_sub_agent(
            context_message_limit=1,
            system_prompt="你是回复效果评分器。请严格按用户给出的 JSON 格式输出，不要输出 JSON 之外的内容。",
            request_kind="reply_effect_judge",
            extra_messages=[judge_message],
            tool_definitions=[],
        )
        return (response.content or "").strip()

    def set_current_action_tool_names(self, tool_names: Sequence[str]) -> None:
        """记录当前 Action Loop 已实际暴露给 planner 的工具名集合。"""

        self._current_action_tool_names = {tool_name for tool_name in tool_names if str(tool_name).strip()}

    def is_action_tool_currently_available(self, tool_name: str) -> bool:
        """判断指定工具在当前 Action Loop 轮次中是否真实可用。"""

        normalized_name = str(tool_name).strip()
        return bool(normalized_name) and normalized_name in self._current_action_tool_names

    def update_deferred_tool_specs(self, deferred_tool_specs: Sequence[ToolSpec]) -> None:
        """刷新当前会话的 deferred tools 池，并清理失效的已发现工具。"""

        next_specs_by_name: dict[str, ToolSpec] = {}
        for tool_spec in deferred_tool_specs:
            normalized_name = tool_spec.name.strip()
            if not normalized_name:
                continue
            next_specs_by_name[normalized_name] = tool_spec

        self.deferred_tool_specs_by_name = next_specs_by_name
        self.discovered_tool_names.intersection_update(next_specs_by_name.keys())

    def sync_discovered_deferred_tools_with_context(
        self,
        selected_history: Sequence[LLMContextMessage],
    ) -> None:
        """根据当前实际上下文中的 tool_search 调用链同步已发现 deferred tools。

        已激活 deferred tool 必须能在本轮上下文中找到对应的 tool_search call 与 result。
        当这条调用链被上下文窗口裁掉后，工具会重新折回 deferred tools 提示中。
        """

        visible_tool_names = self._extract_visible_tool_search_discoveries(selected_history)
        self.discovered_tool_names = visible_tool_names.intersection(self.deferred_tool_specs_by_name.keys())

    def _extract_visible_tool_search_discoveries(
        self,
        selected_history: Sequence[LLMContextMessage],
    ) -> set[str]:
        """提取当前上下文中仍有完整 tool_search call/result 支撑的工具名。"""

        tool_search_call_ids = {
            tool_call.call_id
            for message in selected_history
            if isinstance(message, AssistantMessage)
            for tool_call in message.tool_calls
            if tool_call.func_name == "tool_search" and tool_call.call_id
        }
        discovered_tool_names: set[str] = set()
        for message in selected_history:
            if isinstance(message, SessionBackedMessage) and message.source_kind == "optimized_tool_history":
                discovered_tool_names.update(self._parse_folded_tool_search_result_tool_names(message.visible_text))
                continue
            if not isinstance(message, ToolResultMessage):
                continue
            if message.tool_name != "tool_search" or message.tool_call_id not in tool_search_call_ids:
                continue
            if not message.success:
                continue
            discovered_tool_names.update(self._parse_tool_search_result_tool_names(message.content))
        return discovered_tool_names

    def _parse_tool_search_result_tool_names(self, content: str) -> set[str]:
        """从 tool_search 的历史结果文本中解析有效 deferred tool 名称。"""

        discovered_tool_names: set[str] = set()
        try:
            structured_content = json.loads(content)
        except (TypeError, ValueError):
            structured_content = None

        if isinstance(structured_content, dict):
            raw_tool_names = structured_content.get("matched_tool_names")
            if isinstance(raw_tool_names, list):
                for raw_tool_name in raw_tool_names:
                    normalized_name = str(raw_tool_name).strip()
                    if normalized_name in self.deferred_tool_specs_by_name:
                        discovered_tool_names.add(normalized_name)

        for raw_line in content.splitlines():
            normalized_line = raw_line.strip()
            if not normalized_line.startswith("- "):
                continue
            normalized_name = normalized_line[2:].split("（", 1)[0].strip()
            if normalized_name in self.deferred_tool_specs_by_name:
                discovered_tool_names.add(normalized_name)

        return discovered_tool_names

    def _parse_folded_tool_search_result_tool_names(self, content: str) -> set[str]:
        """从优化上下文折叠后的 tool_search 文本中恢复已发现工具名。"""

        discovered_tool_names: set[str] = set()
        for raw_line in content.splitlines():
            normalized_line = raw_line.strip()
            if not normalized_line.startswith("- tool_search:"):
                continue
            raw_names = normalized_line.removeprefix("- tool_search:").split("(", 1)[0]
            for raw_tool_name in raw_names.split(","):
                normalized_name = raw_tool_name.strip()
                if normalized_name in self.deferred_tool_specs_by_name:
                    discovered_tool_names.add(normalized_name)
        return discovered_tool_names

    def get_discovered_deferred_tool_specs(self) -> list[ToolSpec]:
        """返回当前会话中已发现、且仍然有效的 deferred tools。"""

        return [
            tool_spec
            for tool_name, tool_spec in self.deferred_tool_specs_by_name.items()
            if tool_name in self.discovered_tool_names
        ]

    def build_deferred_tools_reminder(self) -> str:
        """构造供 planner 使用的 deferred tools 提示消息。"""

        undiscovered_tool_specs = [
            tool_spec
            for tool_name, tool_spec in self.deferred_tool_specs_by_name.items()
            if tool_name not in self.discovered_tool_names
        ]
        if not undiscovered_tool_specs:
            return ""

        tool_lines: list[str] = []
        for index, tool_spec in enumerate(undiscovered_tool_specs, start=1):
            tool_name = tool_spec.name.strip()
            tool_description = tool_spec.description.strip()
            if tool_description:
                tool_lines.append(f"{index}. {tool_name}: {tool_description}")
            else:
                tool_lines.append(f"{index}. {tool_name}")

        reminder_lines = [
            "<system-reminder>",
            "以下工具当前未直接暴露给你，但可以通过 tool_search 工具发现并在后续轮次中使用：",
            *tool_lines,
            "",
            "如需其中某个工具，请先调用 tool_search。tool_search 只负责发现工具，不直接执行。",
            "</system-reminder>",
        ]
        return "\n".join(reminder_lines)

    def search_deferred_tool_specs(
        self,
        query: str,
        *,
        limit: int,
    ) -> list[ToolSpec]:
        """按名称或简要描述搜索 deferred tools。"""

        normalized_query = " ".join(query.lower().split()).strip()
        if not normalized_query:
            return []

        scored_matches: list[tuple[int, str, ToolSpec]] = []
        query_terms = [term for term in normalized_query.replace("_", " ").replace("-", " ").split() if term]
        for tool_name, tool_spec in self.deferred_tool_specs_by_name.items():
            lower_name = tool_name.lower()
            lower_description = tool_spec.description.lower()
            score = 0

            if normalized_query == lower_name:
                score += 1000
            if lower_name.startswith(normalized_query):
                score += 300
            if normalized_query in lower_name:
                score += 200
            if normalized_query in lower_description:
                score += 100

            for query_term in query_terms:
                if query_term in lower_name:
                    score += 25
                if query_term in lower_description:
                    score += 10

            if score <= 0:
                continue

            scored_matches.append((score, tool_name, tool_spec))

        scored_matches.sort(key=lambda item: (-item[0], item[1]))
        return [tool_spec for _, _, tool_spec in scored_matches[: max(1, limit)]]

    def discover_deferred_tools(self, tool_names: Sequence[str]) -> list[str]:
        """将指定 deferred tools 标记为已发现，并返回本次新发现的工具名。"""

        newly_discovered_tool_names: list[str] = []
        for raw_tool_name in tool_names:
            normalized_name = str(raw_tool_name).strip()
            if not normalized_name or normalized_name not in self.deferred_tool_specs_by_name:
                continue
            if normalized_name in self.discovered_tool_names:
                continue
            self.discovered_tool_names.add(normalized_name)
            newly_discovered_tool_names.append(normalized_name)
        return newly_discovered_tool_names

