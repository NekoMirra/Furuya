"""Maisaka runtime 生命周期与配置混入。"""

from __future__ import annotations

from datetime import datetime
from math import ceil
from typing import Literal, Optional, Sequence

import asyncio

from src.chat.message_receive.message import SessionMessage
from src.chat.replyer.expression_vector_index import expression_vector_index
from src.chat.utils.utils import get_bot_account
from src.common.data_models.mai_message_data_model import GroupInfo, UserInfo
from src.common.logger import get_logger
from src.common.message_repository import find_messages
from src.common.utils.utils_config import BehaviorConfigUtils, ExpressionConfigUtils, JargonConfigUtils
from src.config.config import global_config
from src.maisaka.context.messages import LLMContextMessage, ReferenceMessage, ReferenceMessageType
from src.maisaka.display.stage_status_board import remove_stage_status, update_stage_status
from src.maisaka.focus import focus_mode_manager
from src.maisaka.monitor.events import emit_session_start
from src.mcp_module import MCPManager
from src.mcp_module.config import build_mcp_server_runtime_configs
from src.mcp_module.host_llm_bridge import MCPHostLLMBridge
from src.mcp_module.provider import MCPToolProvider

from .constants import (
    CONTEXT_RESTORE_DAY_SECONDS,
    CONTEXT_RESTORE_FILL_RATIO,
    CONTEXT_RESTORE_LONG_SLEEP_SECONDS,
    CONTEXT_RESTORE_SHORT_OFFLINE_SECONDS,
    CONTEXT_RESTORE_SHORT_RESTART_SECONDS,
    MAX_RETAINED_MESSAGE_CACHE_SIZE,
)

logger = get_logger("maisaka_runtime")


class MaisakaRuntimeLifecycleMixin:
    """启动/停止、上下文恢复、MCP 与基础配置。"""

    @property
    def _max_context_size(self) -> int:
        """返回当前会话实时生效的上下文窗口大小。"""

        configured_context_size = (
            global_config.chat.max_context_size
            if self.chat_stream.is_group_session
            else global_config.chat.max_private_context_size
        )
        return max(1, int(configured_context_size))

    @property
    def _planner_interrupt_max_consecutive_count(self) -> int:
        """返回当前实时生效的 Planner 连续打断上限。"""

        return max(0, int(global_config.chat.reply_timing.planner_interrupt_max_consecutive_count))

    @property
    def _enable_expression_learning(self) -> bool:
        """返回当前会话实时生效的表达学习开关。"""

        _, enable_learning = ExpressionConfigUtils.get_expression_config_for_chat(self.session_id)
        return enable_learning

    @property
    def _enable_behavior_learning(self) -> bool:
        """返回当前会话实时生效的行为表现学习开关，默认开启。"""

        _, enable_learning = BehaviorConfigUtils.get_behavior_config_for_chat(self.session_id)
        return enable_learning

    @property
    def _enable_jargon_learning(self) -> bool:
        """返回当前会话实时生效的黑话学习开关。"""

        _, enable_learning = JargonConfigUtils.get_jargon_config_for_chat(self.session_id)
        return enable_learning

    def _emit_monitor_session_start(self) -> None:
        """向 WebUI 监控面板同步当前会话的展示标识。"""

        try:
            self._monitor_session_start_task = asyncio.create_task(
                emit_session_start(
                    session_id=self.session_id,
                    session_name=self.session_name,
                    is_group_chat=self.chat_stream.is_group_session,
                    group_id=self.chat_stream.group_id,
                    user_id=self.chat_stream.user_id,
                    platform=self.chat_stream.platform,
                )
            )
        except RuntimeError:
            logger.debug("MaiSaka 监控会话开始事件未发送：当前没有运行中的事件循环")

    @staticmethod
    def _is_reply_effect_tracking_enabled() -> bool:
        """判断是否启用回复效果评分追踪。"""

        return bool(global_config.debug.enable_reply_effect_tracking)

    def _update_stage_status(self, stage: str, detail: str = "", *, round_text: str = "") -> None:
        """更新当前会话的阶段状态。"""

        update_stage_status(
            session_id=self.session_id,
            session_name=self.session_name,
            stage=stage,
            detail=detail,
            round_text=round_text,
            agent_state=self._agent_state,
        )

    async def start(self) -> None:
        """启动运行时主循环。"""
        if self._running:
            self._ensure_background_tasks_running()
            return

        if global_config.mcp.enable:
            await self._init_mcp()

        await self._restore_recent_context_from_db()
        self._running = True
        self._ensure_background_tasks_running()
        self._schedule_message_turn()
        self._update_stage_status("空闲", "等待消息触发")
        logger.info("{self_log_prefix} Maisaka 运行时已启动", self_log_prefix=self.log_prefix)

    async def _restore_recent_context_from_db(self) -> None:
        """启动时从消息库恢复最近上下文，避免重启后丢失短期对话窗口。"""

        if self._chat_history or self.message_cache:
            return

        try:
            recent_messages = await asyncio.to_thread(
                find_messages,
                session_id=self.session_id,
                limit=self._get_context_restore_limit(),
                limit_mode="latest",
                filter_command=True,
            )
        except Exception as exc:
            logger.warning("{self_log_prefix} 恢复最近上下文失败: {exc}", self_log_prefix=self.log_prefix, exc=exc, exc_info=True)
            return

        restored_user_messages: list[SessionMessage] = []
        restored_history: list[LLMContextMessage] = []
        for message in recent_messages:
            if message.is_notify:
                continue

            source_kind = self._resolve_restored_message_source_kind(message)
            history_message = await self._reasoning_engine._build_history_message(
                message,
                source_kind=source_kind,
            )
            if history_message is not None:
                restored_history.append(history_message)

            if source_kind == "user":
                restored_user_messages.append(message)

        if not restored_history:
            return

        self._chat_history.extend(restored_history)
        restore_reference_message = self._build_context_restore_reference_message(
            restored_history,
            now=datetime.now(),
        )
        if restore_reference_message is not None:
            self._chat_history.append(restore_reference_message)
        self.message_cache = restored_user_messages[-MAX_RETAINED_MESSAGE_CACHE_SIZE:]
        self._last_processed_index = len(self.message_cache)
        logger.info(
            f"{self.log_prefix} 已恢复最近上下文: "
            f"历史消息={len(restored_history)} 用户消息缓存={len(self.message_cache)}"
        )

    def _get_context_restore_limit(self) -> int:
        """返回启动时最多回灌的真实消息数量。"""

        return max(1, ceil(self._max_context_size * CONTEXT_RESTORE_FILL_RATIO))

    @staticmethod
    def _build_context_restore_reference_message(
        restored_history: Sequence[LLMContextMessage],
        *,
        now: datetime,
    ) -> ReferenceMessage | None:
        """构造启动上下文恢复提示，帮助模型理解离线间隔。"""

        if not restored_history:
            return None

        last_context_time = restored_history[-1].timestamp
        elapsed_seconds = max(0.0, (now - last_context_time).total_seconds())
        elapsed_text = MaisakaRuntimeLifecycleMixin._format_context_restore_elapsed(elapsed_seconds)
        wakeup_text = MaisakaRuntimeLifecycleMixin._build_context_restore_wakeup_text(elapsed_seconds, elapsed_text)
        content = (
            "这是启动时恢复的历史上下文提醒，不代表当前用户刚刚发来新消息。\n"
            f"距离上次关机前最后一条可恢复聊天记录已经过去 {elapsed_text}。\n"
            f"{wakeup_text}\n"
            "前面恢复出来的历史消息是你上次关机前记得的聊天内容；"
            "回复时请结合实际间隔，短间隔自然续聊，长间隔可以表现出刚醒来或重新上线后的状态。"
        )
        return ReferenceMessage(
            content=content,
            timestamp=now,
            reference_type=ReferenceMessageType.CONTEXT_RESTORE,
            remaining_uses_value=None,
            display_prefix="[上下文恢复]",
        )

    @staticmethod
    def _format_context_restore_elapsed(elapsed_seconds: float) -> str:
        """将上下文恢复间隔格式化为适合 Prompt 阅读的中文时间。"""

        total_seconds = max(0, int(elapsed_seconds))
        if total_seconds < 60:
            return "不到 1 分钟"

        total_minutes = total_seconds // 60
        if total_minutes < 60:
            seconds = total_seconds % 60
            if seconds == 0:
                return f"{total_minutes} 分钟"
            return f"{total_minutes} 分 {seconds} 秒"

        total_hours = total_minutes // 60
        minutes = total_minutes % 60
        if total_hours < 24:
            if minutes == 0:
                return f"{total_hours} 小时"
            return f"{total_hours} 小时 {minutes} 分钟"

        days = total_hours // 24
        hours = total_hours % 24
        if hours == 0:
            return f"{days} 天"
        return f"{days} 天 {hours} 小时"

    @staticmethod
    def _build_context_restore_wakeup_text(elapsed_seconds: float, elapsed_text: str) -> str:
        """根据离线间隔生成不同强度的恢复描述。"""

        if elapsed_seconds < CONTEXT_RESTORE_SHORT_RESTART_SECONDS:
            return "你只是短暂重启了一下，几乎没有明显中断，可以自然接上刚才的话题。"
        if elapsed_seconds < CONTEXT_RESTORE_SHORT_OFFLINE_SECONDS:
            return f"你短暂离线了 {elapsed_text}，仍然清楚记得刚才的聊天内容。"
        if elapsed_seconds < CONTEXT_RESTORE_LONG_SLEEP_SECONDS:
            return f"你离线休息了 {elapsed_text}，醒来后仍记得上次关机前的聊天内容。"
        if elapsed_seconds < CONTEXT_RESTORE_DAY_SECONDS:
            return f"你沉睡了 {elapsed_text}，重新上线后仍记得上次关机前的聊天内容。"
        return f"你已经离线了 {elapsed_text}，像沉睡了一段时间；恢复后仍记得上次关机前的聊天内容。"

    @staticmethod
    def _resolve_restored_message_source_kind(message: SessionMessage) -> str:
        """根据发送者身份区分恢复消息来自用户还是麦麦自己。"""

        user_info = message.message_info.user_info
        bot_account = get_bot_account(message.platform)
        if bot_account and user_info.user_id == bot_account:
            return "guided_reply"
        return "user"

    async def stop(self) -> None:
        """停止运行时主循环。"""
        if not self._running:
            return

        self._running = False
        self._mark_message_turn_unscheduled()
        self._clear_message_debounce_required()
        self._cancel_deferred_message_turn_task()
        self._cancel_focus_cooldown_timer_task()
        self._cancel_wait_timeout_task()
        await self._cancel_trimmed_history_learning_task()
        while not self._internal_turn_queue.empty():
            _ = self._internal_turn_queue.get_nowait()

        if self._internal_loop_task is not None:
            self._internal_loop_task.cancel()
            try:
                await self._internal_loop_task
            except asyncio.CancelledError:
                pass
            finally:
                self._internal_loop_task = None

        if self._is_reply_effect_tracking_enabled():
            await self._reply_effect_tracker.finalize_all("runtime_stop")
        focus_mode_manager.release_focus(self.session_id)
        await self._tool_registry.close()
        if self._mcp_manager is not None:
            try:
                await self._mcp_manager.close()
            except Exception as exc:
                logger.warning("{self_log_prefix} 关闭 MCP 连接失败: {exc}", self_log_prefix=self.log_prefix, exc=exc)
        self._mcp_manager = None
        self._mcp_host_bridge = None
        remove_stage_status(self.session_id)

        logger.info("{self_log_prefix} Maisaka 运行时已停止", self_log_prefix=self.log_prefix)

    def adjust_talk_frequency(self, frequency: float) -> None:
        """调整当前会话的回复频率倍率。"""
        self._talk_frequency_adjust = max(0.0, float(frequency))
        self._schedule_message_turn()

    def _ensure_background_tasks_running(self) -> None:
        """确保后台任务仍在运行，若崩溃则自动拉起。"""
        if not self._running:
            return

        if self._internal_loop_task is None or self._internal_loop_task.done():
            is_restart = self._internal_loop_task is not None
            if self._internal_loop_task is not None and not self._internal_loop_task.cancelled():
                try:
                    exc = self._internal_loop_task.exception()
                except Exception:
                    exc = None
                if exc is not None:
                    logger.error("{self_log_prefix} 内部循环任务异常退出: {exc}", self_log_prefix=self.log_prefix, exc=exc)
            self._internal_loop_task = asyncio.create_task(self._reasoning_engine.run_loop())
            if is_restart:
                logger.warning("{self_log_prefix} 已重新拉起 Maisaka 内部循环任务", self_log_prefix=self.log_prefix)
            else:
                logger.debug("{self_log_prefix} 已启动 Maisaka 内部循环任务", self_log_prefix=self.log_prefix)

        self._ensure_expression_vector_history_backfill_running()

    @staticmethod
    def _should_run_expression_vector_history_backfill() -> bool:
        """判断是否需要启动表达向量历史补建任务。"""

        return global_config.expression.expression_selection_mode in {"vector", "vector_intent"}

    def _ensure_expression_vector_history_backfill_running(self) -> None:
        """在向量表达模式下拉起全局历史表达向量补建任务。"""

        if not self._should_run_expression_vector_history_backfill():
            return

        expression_config = global_config.expression
        expression_vector_index.ensure_history_backfill_task(
            index_path=expression_config.expression_vector_index_path,
        )

    async def _init_mcp(self) -> None:
        """初始化 MCP 工具并注册到统一工具层。"""
        if not build_mcp_server_runtime_configs(global_config.mcp):
            logger.debug("{self_log_prefix} 未配置可用的 MCP 服务，跳过 Maisaka MCP 初始化", self_log_prefix=self.log_prefix)
            return

        self._mcp_host_bridge = MCPHostLLMBridge(
            sampling_task_name=global_config.mcp.client.sampling.task_name,
        )
        self._mcp_manager = await MCPManager.from_app_config(
            global_config.mcp,
            host_callbacks=self._mcp_host_bridge.build_callbacks(),
        )
        if self._mcp_manager is None:
            logger.warning("{self_log_prefix} Maisaka MCP 管理器初始化失败，MCP 工具不会注册", self_log_prefix=self.log_prefix)
            return

        mcp_tool_specs = self._mcp_manager.get_tool_specs()
        if not mcp_tool_specs:
            logger.info("{self_log_prefix} Maisaka 没有可供使用的 MCP 工具", self_log_prefix=self.log_prefix)
            return

        self._tool_registry.register_provider(MCPToolProvider(self._mcp_manager))
        logger.info(
            f"{self.log_prefix} 已向 Maisaka 加载 {len(mcp_tool_specs)} 个 MCP 工具。\n"
            f"{self._mcp_manager.get_feature_summary()}"
        )

    def _build_runtime_user_info(self) -> UserInfo:
        if self.chat_stream.user_id:
            user_nickname = "用户"
            if self.chat_stream.context and self.chat_stream.context.message:
                context_user_info = self.chat_stream.context.message.message_info.user_info
                user_nickname = context_user_info.user_nickname or context_user_info.user_id or user_nickname
            return UserInfo(
                user_id=self.chat_stream.user_id,
                user_nickname=user_nickname,
                user_cardname=None,
            )
        return UserInfo(user_id="maisaka_user", user_nickname="用户", user_cardname=None)

    def _build_group_info(self, message: Optional[SessionMessage] = None) -> Optional[GroupInfo]:
        group_info = None
        if message is not None:
            group_info = message.message_info.group_info
        elif self.chat_stream.context and self.chat_stream.context.message:
            group_info = self.chat_stream.context.message.message_info.group_info

        if group_info is None:
            return None

        return GroupInfo(group_id=group_info.group_id, group_name=group_info.group_name)

