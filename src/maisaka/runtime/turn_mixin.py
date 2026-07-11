"""Maisaka runtime 轮次调度与状态机混入。"""

from __future__ import annotations

from typing import Optional

import asyncio
import time

from src.chat.message_receive.message import SessionMessage
from src.chat.utils.utils import is_mentioned_bot_in_message
from src.common.logger import get_logger
from src.config.config import global_config
from src.maisaka.focus import focus_mode_manager

logger = get_logger("maisaka_runtime")


class MaisakaRuntimeTurnMixin:
    """强制触发、等待状态、消息触发调度。"""

    def _cancel_deferred_message_turn_task(self) -> None:
        """取消等待空窗补偿触发的延迟任务。"""
        if self._deferred_message_turn_task is None:
            return
        self._deferred_message_turn_task.cancel()
        self._deferred_message_turn_task = None

    def _enqueue_message_turn(self) -> None:
        """投递一次消息触发的内部循环。"""
        self._cancel_deferred_message_turn_task()
        self._message_turn_scheduled = True
        self._internal_turn_queue.put_nowait("message")

    def _defer_message_turn_check(self, delay_seconds: float) -> None:
        """延迟后重新检查是否应投递消息触发。"""

        self._cancel_deferred_message_turn_task()
        self._deferred_message_turn_task = asyncio.create_task(self._schedule_deferred_message_turn(delay_seconds))

    def _mark_message_turn_unscheduled(self) -> None:
        """释放当前消息触发占位，允许后续重新调度。"""

        self._message_turn_scheduled = False

    def _mark_message_debounce_required(self) -> None:
        """标记下一轮消息处理前需要等待静默窗口。"""

        self._message_debounce_required = True

    def _clear_message_debounce_required(self) -> None:
        """清理消息静默窗口等待标记。"""

        self._message_debounce_required = False

    async def _schedule_deferred_message_turn(self, delay_seconds: float) -> None:
        """在预计满足空窗补偿条件时再次检查是否应触发循环。"""
        try:
            if delay_seconds > 0:
                await asyncio.sleep(delay_seconds)
            if not self._running:
                return
            self._schedule_message_turn()
        except asyncio.CancelledError:
            return
        finally:
            self._deferred_message_turn_task = None

    def _update_message_trigger_state(self, message: SessionMessage) -> None:
        """补齐消息中的 @/提及 标记，并在命中时启用强制触发。"""

        detected_mentioned, detected_at, reply_probability_boost = is_mentioned_bot_in_message(message)
        if detected_at:
            message.is_at = True
        if detected_mentioned:
            message.is_mentioned = True

        should_force_reply = (
            reply_probability_boost >= 1.0
            or (message.is_at and global_config.chat.reply_timing.inevitable_at_reply)
            or (message.is_mentioned and global_config.chat.reply_timing.mentioned_bot_reply)
        )
        if not should_force_reply or (not message.is_at and not message.is_mentioned):
            return

        self._arm_forced_turn(
            message,
            is_at=message.is_at,
            is_mentioned=message.is_mentioned,
        )

    def _arm_forced_turn(
        self,
        message: SessionMessage,
        *,
        is_at: bool,
        is_mentioned: bool,
    ) -> None:
        """在检测到 @ 或提及时，强制下一轮思考绕过普通频率阈值。"""

        trigger_reason = "@消息" if is_at else "提及消息" if is_mentioned else "触发消息"
        was_armed = self._arm_forced_turn_state(message_id=message.message_id, reason=trigger_reason)
        self._idle_backoff.reset()

        if was_armed:
            logger.info(
                f"{self.log_prefix} 检测到新的{trigger_reason}，刷新强制 continue 状态；消息编号={message.message_id}"
            )
            return

        logger.info(
            f"{self.log_prefix} 检测到{trigger_reason}，下一轮 Planner 将强制触发；"
            f"消息编号={message.message_id}"
        )

    def _arm_forced_turn_state(self, *, message_id: str, reason: str) -> bool:
        """启用一次强制触发，并返回启用前是否已存在强制触发。"""

        was_armed = self._forced_turn_enabled
        self._forced_turn_enabled = True
        self._forced_turn_message_id = str(message_id or "")
        self._forced_turn_reason = str(reason or "")
        return was_armed

    def _consume_forced_turn_reason(self) -> str | None:
        """消费一次性强制触发状态，并返回原因描述。"""

        if not self._forced_turn_enabled:
            return None

        trigger_reason = self._forced_turn_reason or "@/提及消息"
        trigger_message_id = self._forced_turn_message_id or "unknown"
        reason = f"检测到新的{trigger_reason}（消息编号={trigger_message_id}），本轮直接进入 Planner。"
        logger.info(
            f"{self.log_prefix} 已结束本次强制触发状态；"
            f"触发原因={trigger_reason} "
            f"触发消息编号={trigger_message_id}"
        )
        self._clear_forced_turn_state()
        return reason

    def _clear_forced_turn_state(self) -> None:
        """清理一次性强制触发状态，不产生伪门控提示。"""
        self._forced_turn_enabled = False
        self._forced_turn_message_id = ""
        self._forced_turn_reason = ""

    def _has_forced_turn_trigger(self) -> bool:
        """判断是否已有 @/提及必回触发，需绕过普通频率阈值。"""

        return self._forced_turn_enabled

    def _start_planner_continuation(self) -> None:
        """标记已进入连续 Planner 状态。"""

        self._planner_continuation_active = True

    def _end_planner_continuation(self) -> None:
        """结束连续 Planner 状态。"""

        self._planner_continuation_active = False

    def _is_planner_continuation_active(self) -> bool:
        """判断当前是否保持连续 Planner 状态。"""

        return self._planner_continuation_active

    def _bind_planner_interrupt_flag(self, interrupt_flag: asyncio.Event) -> None:
        """绑定当前可打断请求使用的中断标记。"""
        self._planner_interrupt.bind(interrupt_flag)

    def _unbind_planner_interrupt_flag(
        self,
        interrupt_flag: asyncio.Event,
        *,
        interrupted: bool,
    ) -> None:
        """解绑当前可打断请求的中断标记，并维护连续打断计数。"""
        self._planner_interrupt.unbind(interrupt_flag, interrupted=interrupted)

    def _has_pending_messages(self) -> bool:
        return self._last_processed_index < len(self.message_cache)

    def _schedule_message_turn(self) -> None:
        """为当前待处理消息安排一次内部 turn。"""
        self._message_turn_scheduler.schedule_message_turn()

    def _collect_pending_messages(self) -> list[SessionMessage]:
        """从消息缓存中收集一批尚未处理的消息。"""
        start_index = self._last_processed_index
        pending_messages = self.message_cache[start_index:]
        if not pending_messages:
            return []

        self._last_processed_index = len(self.message_cache)
        if pending_messages:
            focus_mode_manager.mark_read(self.session_id)
        # logger.info(
        # f"{self.log_prefix} 已从消息缓存区[{start_index}:{self._last_processed_index}] "
        # f"收集 {len(pending_messages)} 条新消息"
        # )
        return pending_messages

    async def _wait_for_message_quiet_period(self) -> None:
        """等待消息静默窗口结束后，再启动由打断触发的新一轮。"""
        if not self._message_debounce_required:
            return

        if self._message_debounce_seconds <= 0:
            self._clear_message_debounce_required()
            return

        while self._running:
            elapsed = time.time() - self._last_message_received_at
            remaining = self._message_debounce_seconds - elapsed
            if remaining <= 0:
                break
            await asyncio.sleep(remaining)

        self._clear_message_debounce_required()

    def _enter_stop_state(self) -> None:
        """切换到停止状态。"""
        self._agent_state = self._STATE_STOP
        self._reset_consecutive_wait_count("stop_state")
        self._clear_wait_state()

    def _enter_running_state(self) -> None:
        """切换到运行状态，不清理 wait 工具挂起信息。"""

        self._agent_state = self._STATE_RUNNING

    def _clear_wait_state(self) -> None:
        """清理 wait 工具挂起状态与超时任务。"""

        self._pending_wait_tool_call_id = None
        self._pending_wait_started_at = None
        self._pending_wait_seconds = None
        self._cancel_wait_timeout_task()

    def _reset_consecutive_wait_count(self, reason: str) -> None:
        """重置连续 wait 计数。"""

        if self._consecutive_wait_count <= 0:
            return
        logger.debug(
            f"{self.log_prefix} 连续 wait 计数已重置: "
            f"原计数={self._consecutive_wait_count} 原因={reason}"
        )
        self._consecutive_wait_count = 0

    def _try_enter_wait_state(self, seconds: Optional[float] = None, tool_call_id: Optional[str] = None) -> tuple[bool, int, int]:
        """尝试进入 wait 状态，并返回是否成功、当前连续次数和上限。"""

        max_count = max(1, int(global_config.chat.reply_timing.max_consecutive_wait_count))
        if self._consecutive_wait_count >= max_count:
            return False, self._consecutive_wait_count, max_count

        self._consecutive_wait_count += 1
        self._enter_wait_state(seconds=seconds, tool_call_id=tool_call_id)
        return True, self._consecutive_wait_count, max_count

    def _resume_from_wait_for_proactive_trigger(self) -> None:
        """主动触发到来时从 wait 状态恢复运行。"""

        if self._agent_state != self._STATE_WAIT:
            return

        self._enter_running_state()
        self._clear_wait_state()

    def _enter_wait_state(self, seconds: Optional[float] = None, tool_call_id: Optional[str] = None) -> None:
        """切换到等待状态。"""
        self._agent_state = self._STATE_WAIT
        self._pending_wait_tool_call_id = tool_call_id
        self._pending_wait_started_at = time.time()
        self._pending_wait_seconds = seconds
        self._mark_message_turn_unscheduled()
        self._cancel_deferred_message_turn_task()
        self._cancel_wait_timeout_task()
        if seconds is not None:
            self._wait_timeout_task = asyncio.create_task(
                self._schedule_wait_timeout(seconds=seconds, tool_call_id=tool_call_id)
            )

    def _cancel_wait_timeout_task(self) -> None:
        """取消当前 wait 对应的超时任务。"""
        if self._wait_timeout_task is None:
            return
        self._wait_timeout_task.cancel()
        self._wait_timeout_task = None

    async def _schedule_wait_timeout(self, seconds: float, tool_call_id: Optional[str]) -> None:
        """在 wait 到期后向内部循环投递 timeout 触发。"""
        try:
            if seconds > 0:
                await asyncio.sleep(seconds)
            if not self._running:
                return
            if self._agent_state != self._STATE_WAIT:
                return
            if self._pending_wait_tool_call_id != tool_call_id:
                return

            logger.debug("{self_log_prefix} Maisaka 等待已超时", self_log_prefix=self.log_prefix)
            self._enter_running_state()
            await self._internal_turn_queue.put("timeout")
        except asyncio.CancelledError:
            return
        finally:
            if self._wait_timeout_task is not None and self._pending_wait_tool_call_id == tool_call_id:
                self._wait_timeout_task = None

    def _consume_pending_wait_state(self) -> tuple[str, float, Optional[float]]:
        """消费当前 wait 挂起状态，供 wait 完成消息回填。"""

        tool_call_id = self._pending_wait_tool_call_id or "wait_timeout"
        started_at = self._pending_wait_started_at
        requested_seconds = self._pending_wait_seconds
        elapsed_seconds = max(0.0, time.time() - started_at) if started_at is not None else 0.0
        self._pending_wait_tool_call_id = None
        self._pending_wait_started_at = None
        self._pending_wait_seconds = None
        return tool_call_id, elapsed_seconds, requested_seconds

    def _has_pending_wait_tool_call(self) -> bool:
        """返回当前是否存在等待完成后需要回填的 wait 工具调用。"""

        return self._pending_wait_tool_call_id is not None

