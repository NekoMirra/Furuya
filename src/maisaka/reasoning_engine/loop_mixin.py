"""内部循环与周期控制混入。"""

from __future__ import annotations

from typing import Optional

import asyncio
import difflib
import time

from src.chat.heart_flow.heartFC_utils import CycleDetail
from src.chat.message_receive.message import SessionMessage
from src.common.logger import get_logger
from src.config.config import global_config
from src.llm_models.exceptions import ReqAbortException, RespNotOkException
from src.maisaka.context.messages import LLMContextMessage, ToolResultMessage
from src.maisaka.context.post_processor import process_chat_history_after_cycle
from src.maisaka.focus import focus_mode_manager
from src.maisaka.monitor.events import emit_planner_finalized

from .types import CycleEnd, CycleRuntimeState, TurnStartContext

logger = get_logger("maisaka_reasoning_engine")


class MaisakaReasoningLoopMixin:
    """主循环、轮次准备/收尾与静默处理。"""

    async def _prepare_turn_start_context(
        self,
        queued_trigger: Literal["message", "timeout", "proactive"],
    ) -> TurnStartContext:
        """消费触发信号并准备本轮初始消息与触发消息。"""

        message_triggered, timeout_triggered, proactive_triggered = self._drain_ready_turn_triggers(queued_trigger)
        if proactive_triggered:
            self._runtime._clear_focus_cooldown_wakeup_scheduled()
        silent_reply_frequency = self._runtime._is_reply_frequency_silent()

        if (
            self._runtime._agent_state == self._runtime._STATE_WAIT
            and not (timeout_triggered or proactive_triggered)
            and not silent_reply_frequency
        ):
            self._runtime._mark_message_turn_unscheduled()
            logger.debug("{self__runtime_log_prefix} 当前仍处于 wait 状态，忽略消息触发并继续等待超时", self__runtime_log_prefix=self._runtime.log_prefix)
            return TurnStartContext([], None, timeout_triggered, proactive_triggered, silent_reply_frequency)

        if message_triggered:
            await self._runtime._wait_for_message_quiet_period()
            self._runtime._mark_message_turn_unscheduled()

        cached_messages = self._runtime._collect_pending_messages() if self._runtime._has_pending_messages() else []
        if cached_messages:
            self._runtime._enter_running_state()
            self._runtime._update_stage_status(
                "消息整理",
                f"待处理消息 {len(cached_messages)} 条",
            )
            if self._runtime._has_pending_wait_tool_call():
                self._runtime._chat_history.append(self._build_wait_completed_message(has_new_messages=True))
            await self._ingest_messages(cached_messages)
            trigger_message = cached_messages[-1]
        else:
            trigger_message = (
                self._runtime._consume_proactive_trigger_message()
                if proactive_triggered
                else self._runtime.message_cache[-1]
                if self._runtime.message_cache
                else None
            )
            if trigger_message is None:
                logger.warning("{self__runtime_log_prefix} wait 超时后没有可复用的触发消息，跳过本轮", self__runtime_log_prefix=self._runtime.log_prefix)
                return TurnStartContext([], None, timeout_triggered, proactive_triggered, silent_reply_frequency)
            logger.info("{self__runtime_log_prefix} 等待结束，再看一眼！", self__runtime_log_prefix=self._runtime.log_prefix)
            if self._runtime._has_pending_wait_tool_call():
                self._runtime._chat_history.append(self._build_wait_completed_message(has_new_messages=False))

        return TurnStartContext(
            cached_messages,
            trigger_message,
            timeout_triggered,
            proactive_triggered,
            silent_reply_frequency,
        )

    async def _finalize_cycle(
        self,
        *,
        cycle_detail: CycleDetail,
        round_index: int,
        state: CycleRuntimeState,
    ) -> CycleEnd:
        """渲染并广播一次内部循环的收尾信息。"""

        completed_cycle = await self._end_cycle(cycle_detail)
        cycle_end = state.cycle_end
        if (
            round_index + 1 >= self._runtime._max_internal_rounds
            and cycle_end.reason in {"continue", "tool_continue"}
        ):
            cycle_end = self._cycle_end_for_max_rounds(self._runtime._max_internal_rounds)

        response = state.response
        self._runtime._render_context_usage_panel(
            cycle_id=cycle_detail.cycle_id,
            time_records=dict(completed_cycle.time_records),
            planner_selected_history_count=response.selected_history_count if response is not None else None,
            planner_prompt_tokens=response.prompt_tokens if response is not None else None,
            planner_model_name=response.model_name if response is not None else None,
            planner_response=(response.content or "") if response is not None else "",
            planner_tool_calls=response.tool_calls if response is not None else None,
            planner_tool_results=state.tool_result_summaries,
            planner_tool_detail_results=state.tool_monitor_results,
            planner_prompt_section=response.prompt_section if response is not None else None,
            planner_extra_lines=state.planner_extra_lines,
        )
        await emit_planner_finalized(
            session_id=self._runtime.session_id,
            cycle_id=cycle_detail.cycle_id,
            planner_request_messages=response.request_messages if response is not None else None,
            planner_selected_history_count=response.selected_history_count if response is not None else None,
            planner_tool_count=response.tool_count if response is not None else None,
            planner_content=response.content if response is not None else None,
            planner_tool_calls=response.tool_calls if response is not None else None,
            planner_prompt_tokens=response.prompt_tokens if response is not None else None,
            planner_completion_tokens=response.completion_tokens if response is not None else None,
            planner_total_tokens=response.total_tokens if response is not None else None,
            planner_duration_ms=state.planner_duration_ms if response is not None else None,
            planner_prompt_html_uri=response.prompt_html_uri if response is not None else None,
            tools=state.tool_monitor_results,
            time_records=dict(completed_cycle.time_records),
            agent_state=self._runtime._agent_state,
            planner_interrupted=state.planner_interrupted,
            end_reason=cycle_end.reason,
            end_detail=cycle_end.detail,
        )
        self._runtime._idle_backoff.record_cycle_result(cycle_end.reason)
        self._runtime.record_idle_cycle_result(cycle_end.reason)
        return cycle_end

    async def run_loop(self) -> None:
        """独立消费消息批次，并执行对应的内部思考轮次。"""
        try:
            while self._runtime._running:
                queued_trigger = await self._runtime._internal_turn_queue.get()
                if not focus_mode_manager.can_decide(
                    self._runtime.session_id,
                    is_group_chat=self._runtime.chat_stream.is_group_session,
                ):
                    self._runtime._mark_message_turn_unscheduled()
                    logger.debug("{self__runtime_log_prefix} 当前不在 focus 状态，忽略已排队的 Maisaka 触发", self__runtime_log_prefix=self._runtime.log_prefix)
                    continue

                turn_start_context = await self._prepare_turn_start_context(queued_trigger)
                if turn_start_context.trigger_message is None:
                    continue

                cached_messages = turn_start_context.cached_messages
                trigger_message = turn_start_context.trigger_message

                if turn_start_context.silent_reply_frequency:
                    await self._handle_silent_turn(
                        cached_messages=cached_messages,
                        timeout_triggered=turn_start_context.timeout_triggered,
                        proactive_triggered=turn_start_context.proactive_triggered,
                    )
                    continue

                try:
                    if force_continue_reason := self._runtime._consume_forced_turn_reason():
                        logger.info("{self__runtime_log_prefix} {force_continue_reason}", self__runtime_log_prefix=self._runtime.log_prefix, force_continue_reason=force_continue_reason)
                    planner_no_tool_count = 0
                    mid_term_reference_refreshed = False
                    round_index = 0
                    while round_index < self._runtime._max_internal_rounds:
                        pending_round_messages = await self._collect_pending_messages_before_next_round(round_index)
                        if pending_round_messages:
                            cached_messages = pending_round_messages
                            trigger_message = pending_round_messages[-1]

                        cycle_detail, round_text = await self._start_cycle_round(round_index)
                        state = CycleRuntimeState()
                        try:
                            await self._refresh_visual_placeholders_for_cycle(cycle_detail)
                            if not mid_term_reference_refreshed:
                                await self._refresh_mid_term_memory_reference_for_continuation(cycle_detail)
                                mid_term_reference_refreshed = True

                            self._runtime._start_planner_continuation()
                            await self._run_planner_request(
                                trigger_message=trigger_message,
                                source_messages=cached_messages or [trigger_message],
                                round_index=round_index,
                                round_text=round_text,
                                state=state,
                            )
                            cycle_detail.time_records["planner"] = state.planner_duration_ms / 1000
                            # logger.info(
                            #     f"{self._runtime.log_prefix} 规划器执行完成: "
                            #     f"回合={round_index + 1} "
                            #     f"耗时={cycle_detail.time_records['planner']:.3f} 秒"
                            # )
                            planner_no_tool_count, should_break_after_action = await self._handle_planner_response_actions(
                                response=state.response,
                                cycle_detail=cycle_detail,
                                state=state,
                                planner_no_tool_count=planner_no_tool_count,
                                planner_extra_lines=state.planner_extra_lines,
                            )
                            if should_break_after_action:
                                break
                            continue
                        except ReqAbortException as exc:
                            state.planner_interrupted = True
                            state.cycle_end = CycleEnd("planner_interrupted", "Planner 被新消息打断，当前轮结束。")
                            interrupt_result = await self._handle_planner_interrupt(
                                exc=exc,
                                round_index=round_index,
                                round_text=round_text,
                                current_stage_started_at=state.current_stage_started_at,
                                action_tool_count=state.action_tool_count,
                            )
                            state.response = interrupt_result.response
                            state.planner_extra_lines = interrupt_result.extra_lines
                            if not interrupt_result.retry_messages:
                                break

                            cached_messages = interrupt_result.retry_messages
                            trigger_message = interrupt_result.retry_messages[-1]
                            continue
                        finally:
                            state.cycle_end = await self._finalize_cycle(
                                cycle_detail=cycle_detail,
                                round_index=round_index,
                                state=state,
                            )
                            if not state.planner_interrupted:
                                round_index += 1
                finally:
                    if self._runtime._agent_state == self._runtime._STATE_RUNNING:
                        self._runtime._enter_stop_state()
                    if self._runtime._running:
                        self._runtime._update_stage_status("等待消息", "本轮处理结束")
        except asyncio.CancelledError:
            self._runtime._log_internal_loop_cancelled()
            raise
        except RespNotOkException as exc:
            self._runtime._update_stage_status(
                "错误",
                f"模型响应异常 HTTP {exc.status_code} - {exc}",
            )
            logger.error(
                f"{self._runtime.log_prefix} Maisaka 内部循环发生异常: "
                f"模型响应异常 HTTP {exc.status_code} - {exc}"
            )
            raise
        except Exception as exc:
            self._runtime._update_stage_status("错误", str(exc))
            logger.exception("{runtime_log_prefix} Maisaka 内部循环发生异常", runtime_log_prefix=self._runtime.log_prefix)
            raise

    async def _handle_silent_turn(
        self,
        *,
        cached_messages: list[SessionMessage],
        timeout_triggered: bool,
        proactive_triggered: bool,
    ) -> None:
        """回复频率为 0 时只消费消息和维护历史，不进入 Planner。"""

        self._runtime._clear_forced_turn_state()
        if proactive_triggered:
            self._runtime._consume_proactive_trigger_message()

        cycle_detail = CycleDetail(cycle_id=self._runtime._cycle_counter)
        await self._post_process_chat_history_after_cycle(
            cycle_detail,
            enable_mid_term_memory=False,
        )
        self._runtime._enter_stop_state()
        if self._runtime._running:
            self._runtime._update_stage_status("等待消息", "回复频率为 0，已静默接收消息")

        trigger_labels: list[str] = []
        if cached_messages:
            trigger_labels.append(f"消息={len(cached_messages)}")
        if timeout_triggered:
            trigger_labels.append("wait_timeout")
        if proactive_triggered:
            trigger_labels.append("proactive")
        trigger_text = " ".join(trigger_labels) if trigger_labels else "无新消息"
        logger.info(
            f"{self._runtime.log_prefix} 回复频率为 0，静默接收并完成历史维护，"
            f"不进入 Planner；{trigger_text}"
        )

    def _drain_ready_turn_triggers(
        self,
        queued_trigger: Literal["message", "timeout", "proactive"],
    ) -> tuple[bool, bool, bool]:
        """合并当前已就绪的消息触发信号。"""

        message_triggered = queued_trigger == "message"
        timeout_triggered = queued_trigger == "timeout"
        proactive_triggered = queued_trigger == "proactive"

        while True:
            try:
                next_trigger = self._runtime._internal_turn_queue.get_nowait()
            except asyncio.QueueEmpty:
                break

            if next_trigger == "message":
                message_triggered = True
                continue
            if next_trigger == "timeout":
                timeout_triggered = True
                continue
            if next_trigger == "proactive":
                proactive_triggered = True
                continue

        return message_triggered, timeout_triggered, proactive_triggered

    def _build_wait_completed_message(self, *, has_new_messages: bool) -> ToolResultMessage:
        """构造 wait 完成后的工具结果消息。"""
        tool_call_id, elapsed_seconds, requested_seconds = self._runtime._consume_pending_wait_state()
        elapsed_text = f"{elapsed_seconds:.1f} 秒"
        requested_text = f"，原计划等待 {requested_seconds:.1f} 秒" if requested_seconds is not None else ""
        content = (
            f"等待已结束，实际等待 {elapsed_text}{requested_text}，期间收到了新的用户输入。请结合这些新消息继续下一轮思考。"
            if has_new_messages
            else f"等待已超时，实际等待 {elapsed_text}{requested_text}，期间没有收到新的用户输入。请基于现有上下文继续下一轮思考。"
        )
        return ToolResultMessage(
            content=content,
            timestamp=datetime.now(),
            tool_call_id=tool_call_id,
            tool_name="wait",
        )

    def _start_cycle(self) -> CycleDetail:
        """开始一轮 Maisaka 思考循环。"""
        self._runtime._cycle_counter += 1
        focus_mode_manager.mark_cycle(self._runtime.session_id)
        self._runtime._arm_focus_cooldown_timer()
        self._runtime._current_cycle_detail = CycleDetail(cycle_id=self._runtime._cycle_counter)
        self._runtime._current_cycle_detail.thinking_id = f"maisaka_tid{round(time.time(), 2)}"
        return self._runtime._current_cycle_detail

    async def _end_cycle(self, cycle_detail: CycleDetail, only_long_execution: bool = True) -> CycleDetail:
        """结束并记录一轮 Maisaka 思考循环。"""
        self._runtime.history_loop.append(cycle_detail)
        await self._post_process_chat_history_after_cycle(cycle_detail)
        cycle_detail.end_time = time.time()

        timer_strings = [
            f"{name}: {duration:.2f}s"
            for name, duration in cycle_detail.time_records.items()
            if not only_long_execution or duration >= 0.1
        ]
        self._runtime._log_cycle_completed(cycle_detail, timer_strings)
        return cycle_detail

    async def _post_process_chat_history_after_cycle(
        self,
        cycle_detail: CycleDetail,
        *,
        enable_mid_term_memory: bool = True,
    ) -> None:
        """裁剪聊天历史，保证用户消息数量不超过配置限制。"""
        process_result = process_chat_history_after_cycle(
            self._runtime._chat_history,
            max_context_size=self._runtime._max_context_size,
            enable_context_optimization=global_config.chat.enable_context_optimization,
        )
        if process_result.changed_count <= 0:
            return

        final_history = process_result.history
        if (
            process_result.removed_messages
            and enable_mid_term_memory
            and bool(global_config.chat.mid_term_memory)
        ):
            logger.info(
                f"{self._runtime.log_prefix} 开始生成聊天回想: "
                f"裁切上下文消息数量={len(process_result.removed_messages)} "
                f"保留上限={global_config.chat.mid_term_memory_lenth}"
            )
            summary_started_at = time.time()
            try:
                summary_result = await build_mid_term_memory_message(
                    process_result.removed_messages,
                    session_id=self._runtime.session_id,
                    log_prefix=self._runtime.log_prefix,
                )
            except Exception:
                logger.exception("{runtime_log_prefix} 生成聊天回想失败，已跳过本次插入", runtime_log_prefix=self._runtime.log_prefix)
                summary_result = None

            cycle_detail.time_records["mid_term_memory"] = time.time() - summary_started_at
            if summary_result is not None:
                final_history = insert_mid_term_memory_message(
                    final_history,
                    summary_result.message,
                    max_summary_count=max(0, int(global_config.chat.mid_term_memory_lenth)),
                )
                logger.info(
                    f"{self._runtime.log_prefix} 已生成聊天回想: "
                    f"msg_id={summary_result.message.message_id} "
                    f"模型={summary_result.model_name or 'unknown'} "
                    f"token={summary_result.total_tokens}"
                )
            else:
                logger.debug("{self__runtime_log_prefix} 聊天回想未产生可插入内容，已跳过", self__runtime_log_prefix=self._runtime.log_prefix)
        elif process_result.removed_messages:
            logger.debug("{self__runtime_log_prefix} 聊天回想未启用，跳过生成", self__runtime_log_prefix=self._runtime.log_prefix)

        removed_behavior_reference_messages: list[ReferenceMessage] = []
        if process_result.removed_messages:
            removed_behavior_reference_messages = self._clear_behavior_reference_messages(final_history)
            try:
                reference_message = await self._select_behavior_reference_message(
                    selected_history=final_history,
                    target_history=final_history,
                )
                if reference_message is not None:
                    logger.debug("{self__runtime_log_prefix} 裁切后行为表现参考已刷新", self__runtime_log_prefix=self._runtime.log_prefix)
            except Exception as exc:
                logger.debug("{self__runtime_log_prefix} 裁切后行为表现参考刷新失败，已跳过: {exc}", self__runtime_log_prefix=self._runtime.log_prefix, exc=exc)

        self._runtime._chat_history = final_history
        if process_result.removed_count <= 0:
            return
        self._runtime._log_history_trimmed(
            process_result.removed_count,
            process_result.remaining_context_count,
        )
        if process_result.removed_messages:
            learning_messages = [
                *removed_behavior_reference_messages,
                *process_result.removed_messages,
            ]
            asyncio.create_task(
                self._runtime._trigger_trimmed_history_learning(learning_messages)
            )

    @staticmethod
    def _calculate_similarity(text1: str, text2: str) -> float:
        """计算两个文本之间的相似度。

        Args:
            text1: 第一个文本
            text2: 第二个文本

        Returns:
            float: 相似度值，范围 0-1，1 表示完全相同
        """
        return difflib.SequenceMatcher(None, text1, text2).ratio()

    def _should_replace_reasoning(self, current_content: str) -> bool:
        """判断是否需要替换推理内容。

        当当前推理内容与上一次相似度大于90%时，返回True。

        Args:
            current_content: 当前的推理内容

        Returns:
            bool: 是否需要替换
        """
        if not self._last_reasoning_content or not current_content:
            logger.debug(
                f"{self._runtime.log_prefix} 跳过思考相似度判定: "
                f"上一轮为空={not bool(self._last_reasoning_content)} "
                f"当前为空={not bool(current_content)} 相似度=0.00"
            )
            return False

        similarity = self._calculate_similarity(current_content, self._last_reasoning_content)
        logger.debug("{self__runtime_log_prefix} 思考内容相似度: {similarity}", self__runtime_log_prefix=self._runtime.log_prefix, similarity=similarity)
        return similarity > 0.9

