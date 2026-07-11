"""Planner 请求与响应处理混入。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Optional

import asyncio

from src.chat.heart_flow.heartFC_utils import CycleDetail
from src.chat.message_receive.message import SessionMessage
from src.common.logger import get_logger
from src.config.config import global_config
from src.llm_models.exceptions import ReqAbortException
from src.maisaka.builtin_tool import (
    build_builtin_tool_handlers as build_split_builtin_tool_handlers,
    get_builtin_tool_visibility,
    is_builtin_tool_in_action_stage,
)
from src.maisaka.builtin_tool.context import BuiltinToolRuntimeContext
from src.maisaka.context.messages import LLMContextMessage, ReferenceMessage, ReferenceMessageType
from src.maisaka.jargon_context_matcher import (
    build_jargon_reference_message,
    extract_jargon_reference_contents,
)
from src.maisaka.memory.heuristic_injector import heuristic_memory_injector
from src.maisaka.memory.mid_term import (
    build_mid_term_memory_message,
    build_mid_term_memory_reference_message,
    insert_mid_term_memory_message,
    is_mid_term_memory_reference_message,
)
from src.maisaka.memory.person_profile import build_person_profile_injection_messages
from src.maisaka.visual.mode_utils import resolve_enable_visual_planner

from ..chat_loop_service import ChatResponse
from .types import CycleEnd, PlannerInterruptResult

if TYPE_CHECKING:
    from src.maisaka.builtin_tool.provider import BuiltinToolHandler

logger = get_logger("maisaka_reasoning_engine")


class MaisakaReasoningPlannerMixin:
    """Planner 调用、工具定义、中断与记忆注入。"""

    def build_builtin_tool_handlers(self) -> dict[str, "BuiltinToolHandler"]:
        """构造 Maisaka 内置工具处理器映射。

        Returns:
            dict[str, BuiltinToolHandler]: 工具名到处理器的映射。
        """

        return build_split_builtin_tool_handlers(BuiltinToolRuntimeContext(self, self._runtime))

    async def _run_interruptible_planner(
        self,
        *,
        injected_user_messages: Optional[list[str]] = None,
        tail_user_messages: Optional[list[str]] = None,
        tool_definitions: Optional[list[dict[str, Any]]] = None,
    ) -> Any:
        """运行一轮可被新消息打断的主 planner 请求。"""

        interrupt_flag = asyncio.Event()
        interrupted = False
        self._runtime._bind_planner_interrupt_flag(interrupt_flag)
        self._runtime._chat_loop_service.set_interrupt_flag(interrupt_flag)
        try:
            return await self._runtime._chat_loop_service.chat_loop_step(
                self._runtime._chat_history,
                injected_user_messages=injected_user_messages,
                tail_user_messages=tail_user_messages,
                tool_definitions=tool_definitions,
                max_context_size=self._runtime._max_context_size,
            )
        except ReqAbortException:
            interrupted = True
            raise
        finally:
            self._runtime._unbind_planner_interrupt_flag(
                interrupt_flag,
                interrupted=interrupted,
            )
            self._runtime._chat_loop_service.set_interrupt_flag(None)

    async def _build_action_tool_definitions(self) -> tuple[list[dict[str, Any]], str]:
        """构造 Action Loop 阶段可见的工具定义与 deferred tools 提示。"""

        if self._runtime._tool_registry is None:
            self._runtime.update_deferred_tool_specs([])
            self._runtime.set_current_action_tool_names([])
            return [], ""

        availability_context = self._build_tool_availability_context()
        tool_specs = await self._runtime._tool_registry.list_tools(availability_context)
        visible_builtin_tool_specs: list[ToolSpec] = []
        deferred_tool_specs: list[ToolSpec] = []
        for tool_spec in tool_specs:
            if tool_spec.provider_name == "maisaka_builtin":
                if not is_builtin_tool_in_action_stage(tool_spec):
                    continue
                visibility = get_builtin_tool_visibility(tool_spec)
                if visibility == "visible":
                    visible_builtin_tool_specs.append(tool_spec)
                elif visibility == "deferred":
                    deferred_tool_specs.append(tool_spec)
                continue
            if str(tool_spec.metadata.get("visibility") or "").strip().lower() == "visible":
                visible_builtin_tool_specs.append(tool_spec)
                continue
            deferred_tool_specs.append(tool_spec)

        self._runtime.update_deferred_tool_specs(deferred_tool_specs)
        selected_history, _ = self._runtime._chat_loop_service.select_llm_context_messages(
            self._runtime._chat_history,
            request_kind="planner",
            max_context_size=self._runtime._max_context_size,
            is_group_chat=self._runtime.chat_stream.is_group_session,
        )
        self._runtime.sync_discovered_deferred_tools_with_context(selected_history)
        discovered_deferred_tool_specs = self._runtime.get_discovered_deferred_tool_specs()
        visible_tool_specs = [*visible_builtin_tool_specs, *discovered_deferred_tool_specs]
        self._runtime.set_current_action_tool_names([tool_spec.name for tool_spec in visible_tool_specs])
        return (
            [tool_spec.to_llm_definition() for tool_spec in visible_tool_specs],
            self._runtime.build_deferred_tools_reminder(),
        )

    async def _build_planner_injected_user_messages(
        self,
        *,
        profile_message: SessionMessage,
        source_messages: list[SessionMessage],
        deferred_tools_reminder: str,
    ) -> list[str]:
        """构造本轮 planner 的一次性注入消息。"""

        injected_messages: list[str] = []
        if deferred_tools_reminder:
            injected_messages.append(deferred_tools_reminder)

        async def build_heuristic_memory_message() -> str:
            try:
                return await heuristic_memory_injector.build_injection_message(
                    session_id=str(self._runtime.session_id or ""),
                )
            except Exception as exc:
                logger.debug("{self__runtime_log_prefix} 启发式记忆自然拉起失败，已跳过: {exc}", self__runtime_log_prefix=self._runtime.log_prefix, exc=exc)
                return ""

        async def build_profile_messages() -> list[str]:
            try:
                return await build_person_profile_injection_messages(
                    anchor_message=profile_message,
                    pending_messages=source_messages,
                )
            except Exception as exc:
                logger.debug("{self__runtime_log_prefix} 人物画像自动注入失败，已跳过: {exc}", self__runtime_log_prefix=self._runtime.log_prefix, exc=exc)
                return []

        heuristic_memory_message, profile_messages = await asyncio.gather(
            build_heuristic_memory_message(),
            build_profile_messages(),
        )
        if heuristic_memory_message:
            injected_messages.append(heuristic_memory_message)
        injected_messages.extend(profile_messages)
        return injected_messages

    def _refresh_jargon_reference_message(self) -> Optional[ReferenceMessage]:
        """基于当前 planner 上下文刷新黑话参考消息。"""

        existing_jargon_contents = extract_jargon_reference_contents(self._runtime._chat_history)
        selected_history, _ = self._runtime._chat_loop_service.select_llm_context_messages(
            self._runtime._chat_history,
            request_kind="planner",
            max_context_size=self._runtime._max_context_size,
            is_group_chat=self._runtime.chat_stream.is_group_session,
        )
        reference_message = build_jargon_reference_message(
            session_id=str(self._runtime.session_id or ""),
            context_messages=selected_history,
            excluded_contents=existing_jargon_contents,
        )
        if reference_message is None:
            return None
        self._runtime._chat_history.append(reference_message)
        return reference_message

    async def _refresh_mid_term_memory_reference_message(self) -> Optional[ReferenceMessage]:
        """基于当前 planner 上下文刷新聊天回想参考消息。"""

        if not bool(global_config.chat.mid_term_memory):
            return None

        selected_history, _ = self._runtime._chat_loop_service.select_llm_context_messages(
            self._runtime._chat_history,
            request_kind="planner",
            max_context_size=self._runtime._max_context_size,
            is_group_chat=self._runtime.chat_stream.is_group_session,
        )
        reference_message = await build_mid_term_memory_reference_message(
            history=self._runtime._chat_history,
            selected_history=selected_history,
            session_id=str(self._runtime.session_id or ""),
            log_prefix=self._runtime.log_prefix,
        )
        if reference_message is None:
            return None

        if self._has_mid_term_memory_reference_message(reference_message):
            return None

        self._runtime._chat_history.append(reference_message)
        return reference_message

    def _has_mid_term_memory_reference_message(self, reference_message: ReferenceMessage) -> bool:
        """判断历史中是否已经存在相同的聊天回想参考。"""

        normalized_content = " ".join(reference_message.content.split()).strip()
        if not normalized_content:
            return False

        for history_message in self._runtime._chat_history:
            if not is_mid_term_memory_reference_message(history_message):
                continue
            history_content = " ".join(str(history_message.content or "").split()).strip()
            if history_content == normalized_content:
                return True
        return False

    @staticmethod
    def _is_planner_no_tool_hint_message(message: LLMContextMessage) -> bool:
        """判断是否为 Planner 无工具重试提示。"""

        return (
            isinstance(message, ReferenceMessage)
            and message.reference_type == ReferenceMessageType.PLANNER_TOOL_HINT
        )

    def _clear_planner_no_tool_hints(self) -> None:
        """移除已过期的 Planner 无工具重试提示。"""

        self._runtime._chat_history = [
            message
            for message in self._runtime._chat_history
            if not self._is_planner_no_tool_hint_message(message)
        ]

    def _handle_planner_no_tool_retry(
        self,
        planner_no_tool_count: int,
        planner_extra_lines: list[str],
    ) -> tuple[int, CycleEnd, bool]:
        """处理 Planner 未调用工具时的终止策略。"""

        planner_no_tool_count += 1
        cycle_end = CycleEnd("planner_no_tool_end", "Planner本轮思考结束。")
        self._end_planner_no_tool_cycle(
            planner_extra_lines,
            status_line="状态：已结束本轮思考",
        )
        logger.info("{self__runtime_log_prefix} Planner 已结束本轮思考", self__runtime_log_prefix=self._runtime.log_prefix)
        return planner_no_tool_count, cycle_end, True

    def _end_planner_no_tool_cycle(
        self,
        planner_extra_lines: list[str],
        *,
        status_line: str,
    ) -> None:
        """结束 Planner 无工具输出导致的当前思考轮。"""

        self._clear_planner_no_tool_hints()
        self._runtime._end_planner_continuation()
        self._runtime._reset_consecutive_wait_count("planner_no_tool_end")
        self._runtime._enter_stop_state()
        planner_extra_lines.append(status_line)

    async def _handle_planner_response_actions(
        self,
        *,
        response: ChatResponse,
        cycle_detail: CycleDetail,
        state: CycleRuntimeState,
        planner_no_tool_count: int,
        planner_extra_lines: list[str],
    ) -> tuple[int, bool]:
        """处理 Planner 响应中的工具调用，或无工具输出策略。"""

        reasoning_content = self._get_effective_planner_thought(response)
        if self._should_replace_reasoning(reasoning_content):
            reasoning_content = "我应该根据我上面思考的内容进行反思，重新思考我下一步的行动，我需要分析当前场景，对话，然后直接输出我的想法："
            response.content = reasoning_content
            response.reasoning = reasoning_content
            response.raw_message.content = reasoning_content
            logger.info("{self__runtime_log_prefix} 当前思考与上一轮过于相似，已替换为重新思考提示", self__runtime_log_prefix=self._runtime.log_prefix)

        self._last_reasoning_content = reasoning_content
        self._runtime._chat_history.append(response.raw_message)

        if response.tool_calls:
            planner_no_tool_count = 0
            self._clear_planner_no_tool_hints()
            tool_started_at = time.time()
            (
                should_pause,
                pause_tool_name,
                tool_result_summaries,
                tool_monitor_results,
            ) = await self._handle_tool_calls(
                response.tool_calls,
                reasoning_content,
            )
            cycle_detail.time_records["tool_calls"] = time.time() - tool_started_at
            state.tool_result_summaries = tool_result_summaries
            state.tool_monitor_results = tool_monitor_results
            if should_pause:
                state.cycle_end = self._cycle_end_for_pause_tool(pause_tool_name)
                return planner_no_tool_count, True
            state.cycle_end = CycleEnd("tool_continue", "Planner 工具执行完成，继续下一轮内部思考。")
            return planner_no_tool_count, False

        planner_no_tool_count, cycle_end, should_end_after_no_tool = self._handle_planner_no_tool_retry(
            planner_no_tool_count,
            planner_extra_lines,
        )
        state.cycle_end = cycle_end
        state.tool_result_summaries = []
        state.tool_monitor_results = []
        return planner_no_tool_count, should_end_after_no_tool

    async def _run_planner_request(
        self,
        *,
        trigger_message: SessionMessage,
        source_messages: list[SessionMessage],
        round_index: int,
        round_text: str,
        state: CycleRuntimeState,
    ) -> None:
        """准备上下文并执行一次 Planner 请求。"""

        planner_started_at = time.time()
        self._runtime._update_stage_status("Planner", "组织上下文并请求模型", round_text=round_text)
        action_tool_definitions, deferred_tools_reminder = await self._build_action_tool_definitions()
        try:
            jargon_reference_message = self._refresh_jargon_reference_message()
            if jargon_reference_message is not None:
                logger.debug("{self__runtime_log_prefix} 已刷新黑话参考消息", self__runtime_log_prefix=self._runtime.log_prefix)
        except Exception as exc:
            logger.debug("{self__runtime_log_prefix} 黑话参考消息刷新失败，已跳过: {exc}", self__runtime_log_prefix=self._runtime.log_prefix, exc=exc)
        injected_user_messages = await self._build_planner_injected_user_messages(
            profile_message=trigger_message,
            source_messages=source_messages,
            deferred_tools_reminder=deferred_tools_reminder,
        )
        if not resolve_enable_visual_planner():
            log_pending_image_recognition_before_text_planner(
                self._runtime._chat_history,
                log_prefix=self._runtime.log_prefix,
            )
        logger.info(
            f"{self._runtime.log_prefix} 开始思考: "
            f"第 {round_index + 1} 轮"
            f"消息数={len(self._runtime._chat_history)} "
            f"开始时间={planner_started_at:.3f}"
        )
        state.current_stage_started_at = planner_started_at
        state.action_tool_count = len(action_tool_definitions)
        response = await self._run_interruptible_planner(
            injected_user_messages=injected_user_messages or None,
            tail_user_messages=self._runtime.build_focus_tail_user_messages() or None,
            tool_definitions=action_tool_definitions,
        )
        state.response = response
        state.planner_duration_ms = (time.time() - planner_started_at) * 1000

    async def _refresh_mid_term_memory_reference_for_continuation(self, cycle_detail: CycleDetail) -> None:
        """在一次连续 Planner 循环开始前刷新一次聊天回想参考。"""

        started_at = time.time()
        try:
            mid_term_reference_message = await self._refresh_mid_term_memory_reference_message()
            if mid_term_reference_message is not None:
                logger.debug("{self__runtime_log_prefix} 已刷新聊天回想参考消息", self__runtime_log_prefix=self._runtime.log_prefix)
        except Exception as exc:
            logger.debug("{self__runtime_log_prefix} 聊天回想参考刷新失败，已跳过: {exc}", self__runtime_log_prefix=self._runtime.log_prefix, exc=exc, exc_info=True)
        finally:
            cycle_detail.time_records["mid_term_memory_recall"] = time.time() - started_at

    async def _handle_planner_interrupt(
        self,
        *,
        exc: ReqAbortException,
        round_index: int,
        round_text: str,
        current_stage_started_at: float,
        action_tool_count: int,
    ) -> PlannerInterruptResult:
        """处理 Planner 流式请求被新消息打断后的监控响应与重试消息。"""

        self._runtime._update_stage_status(
            "Planner 已打断",
            str(exc) or "收到外部中断信号",
            round_text=round_text,
        )
        interrupted_at = time.time()
        interrupted_text = "Planner 收到新消息，开始重新决策"
        interrupted_response = ChatResponse(
            content=interrupted_text,
            tool_calls=[],
            request_messages=[],
            raw_message=AssistantMessage(
                content=interrupted_text,
                timestamp=datetime.now(),
                tool_calls=[],
                source_kind="perception",
            ),
            selected_history_count=len(self._runtime._chat_history),
            tool_count=action_tool_count,
            prompt_tokens=0,
            built_message_count=0,
            completion_tokens=0,
            total_tokens=0,
            model_name="",
            prompt_section=None,
            reasoning="",
        )
        extra_lines = [
            "状态：已被新消息打断",
            "打断位置：Planner 请求流式响应阶段",
            f"打断耗时：{interrupted_at - current_stage_started_at:.3f} 秒",
        ]
        logger.info(
            f"{self._runtime.log_prefix} Planner 打断成功: "
            f"回合={round_index + 1} "
            f"开始时间={current_stage_started_at:.3f} "
            f"打断时间={interrupted_at:.3f} "
            f"耗时={interrupted_at - current_stage_started_at:.3f} 秒"
        )
        if not self._runtime._has_pending_messages() or round_index >= self._runtime._max_internal_rounds:
            return PlannerInterruptResult(interrupted_response, extra_lines, [])

        await self._runtime._wait_for_message_quiet_period()
        self._runtime._mark_message_turn_unscheduled()
        interrupted_messages = self._runtime._collect_pending_messages()
        if not interrupted_messages:
            return PlannerInterruptResult(interrupted_response, extra_lines, [])

        await self._ingest_messages(interrupted_messages)
        logger.info(
            f"{self._runtime.log_prefix} 保持活跃状态，直接重试 Planner: "
            f"回合={round_index + 2}"
        )
        return PlannerInterruptResult(interrupted_response, extra_lines, interrupted_messages)

    @staticmethod
    def _get_effective_planner_thought(response: ChatResponse) -> str:
        """获取本轮 planner 可用于工具上下文的思考文本。"""

        reasoning_content = str(response.reasoning or "").strip()
        if reasoning_content:
            return reasoning_content
        return str(response.content or "").strip()

    @staticmethod
    def _cycle_end_for_pause_tool(pause_tool_name: Optional[str]) -> CycleEnd:
        """返回工具要求暂停时对应的结束原因。"""

        if pause_tool_name == "wait":
            return CycleEnd("tool_pause:wait", "Planner 调用 wait，本轮暂停并在等待结束后继续判断。")
        if pause_tool_name == "wait_rest":
            return CycleEnd("planner_wait_rest", "Planner 连续 wait 达到上限，本轮进入休息并等待新消息。")
        if pause_tool_name:
            return CycleEnd(f"tool_pause:{pause_tool_name}", f"工具 {pause_tool_name} 要求暂停当前思考循环。")
        return CycleEnd("tool_pause", "工具要求暂停当前思考循环。")

    @staticmethod
    def _cycle_end_for_max_rounds(max_internal_rounds: int) -> CycleEnd:
        """返回达到内部思考轮次上限时的结束原因。"""

        return CycleEnd("max_rounds", f"已达到内部思考轮次上限 {max_internal_rounds}，本轮处理结束。")

    async def _collect_pending_messages_before_next_round(self, round_index: int) -> list[SessionMessage]:
        """在后续内部轮次开始前合并新消息。"""

        if round_index <= 0 or not self._runtime._has_pending_messages():
            return []

        await self._runtime._wait_for_message_quiet_period()
        self._runtime._mark_message_turn_unscheduled()
        pending_round_messages = self._runtime._collect_pending_messages()
        if pending_round_messages:
            await self._ingest_messages(pending_round_messages)
            logger.info(
                f"{self._runtime.log_prefix} 内部轮次开始前已合并新消息: "
                f"消息数={len(pending_round_messages)} 回合={round_index + 1}"
            )
        return pending_round_messages

    async def _start_cycle_round(self, round_index: int) -> tuple[CycleDetail, str]:
        """启动一轮内部循环。"""

        cycle_detail = self._start_cycle()
        round_text = f"第 {round_index + 1}/{self._runtime._max_internal_rounds} 轮"
        self._runtime._log_cycle_started(cycle_detail, round_index)
        self._runtime._update_stage_status("启动循环", f"循环 {cycle_detail.cycle_id}", round_text=round_text)
        return cycle_detail, round_text

    async def _refresh_visual_placeholders_for_cycle(self, cycle_detail: CycleDetail) -> None:
        """刷新本轮开始前可用的视觉占位消息。"""

        visual_refresh_started_at = time.time()
        refreshed_message_count = await self._refresh_chat_history_visual_placeholders()
        cycle_detail.time_records["visual_refresh"] = time.time() - visual_refresh_started_at
        if refreshed_message_count > 0:
            logger.info("{self__runtime_log_prefix} 本轮思考前已刷新 {refreshed_message_count} 条视觉占位历史消息", self__runtime_log_prefix=self._runtime.log_prefix, refreshed_message_count=refreshed_message_count)

