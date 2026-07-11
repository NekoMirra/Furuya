"""Maisaka runtime 消息管线与监控混入。"""

from __future__ import annotations

from datetime import datetime
from math import ceil
from typing import Any, Optional, Sequence

import asyncio
import json
import time

from src.chat.message_receive.message import SessionMessage
from src.chat.utils.utils import is_bot_self, is_mentioned_bot_in_message
from src.common.data_models.mai_message_data_model import MessageInfo
from src.common.data_models.message_component_data_model import (
    ForwardNodeComponent,
    ImageComponent,
    MessageSequence,
    TextComponent,
)
from src.common.logger import get_logger
from src.common.utils.utils_config import ChatConfigUtils
from src.config.config import global_config
from src.maisaka.context.messages import LLMContextMessage, SessionBackedMessage
from src.maisaka.focus import focus_mode_manager
from src.maisaka.mode_policy import is_reply_necessity_trigger_enabled
from src.maisaka.monitor.events import emit_message_ingested, emit_message_sent, emit_message_updated
from src.maisaka.monitor.message_payload import (
    build_monitor_message_content,
    build_monitor_message_media,
    build_monitor_reply_preview,
)
from src.maisaka.reply_effect.image_utils import extract_visual_attachments_from_sequence
from src.maisaka.reply_effect.quote_utils import extract_quote_target_ids, message_id_from_context_message

from .constants import (
    EXTERNAL_MESSAGE_BURST_INTERVAL_SECONDS,
    EXTERNAL_MESSAGE_INTERVAL_SAMPLE_WINDOW_SECONDS,
    IDLE_COMPENSATION_MIN_AVERAGE_INTERVAL_SECONDS,
    MAX_RETAINED_MESSAGE_CACHE_SIZE,
)

logger = get_logger("maisaka_runtime")


class MaisakaRuntimeMessageMixin:
    """消息收发、监控广播、主动任务与频率相关逻辑。"""

    def append_sent_message_to_chat_history(
        self,
        message: SessionMessage,
        *,
        source_kind: str = "guided_reply",
    ) -> bool:
        """将一条已发送成功的消息同步到 Maisaka 内部历史。"""

        try:
            from src.maisaka.context.history import build_prefixed_message_sequence, build_session_message_visible_text
            from src.maisaka.context.messages import SessionBackedMessage
            from src.maisaka.context.planner_messages import (
                build_planner_prefix,
                extract_quote_ids_from_message_sequence,
            )

            user_info = message.message_info.user_info
            speaker_name = user_info.user_cardname or user_info.user_nickname or user_info.user_id
            include_chat_id = self._is_focus_mode_active_for_current_chat()
            planner_prefix = build_planner_prefix(
                timestamp=message.timestamp,
                user_name=speaker_name,
                group_card=user_info.user_cardname or "",
                message_id=message.message_id,
                chat_id=message.session_id,
                quote_ids=extract_quote_ids_from_message_sequence(message.raw_message),
                include_message_id=not message.is_notify and bool(message.message_id),
                include_chat_id=include_chat_id,
                is_self_message=source_kind == "guided_reply" and global_config.chat.self_message_special_mark,
            )
            history_message = SessionBackedMessage.from_session_message(
                message,
                raw_message=build_prefixed_message_sequence(message.raw_message, planner_prefix),
                visible_text=build_session_message_visible_text(
                    message,
                    include_reply_components=source_kind != "guided_reply",
                ),
                source_kind=source_kind,
            )
            self._chat_history.append(history_message)
            self._schedule_sent_image_recognition(message)
            self._emit_monitor_message_sent(
                message=message,
                speaker_name=speaker_name,
                source_kind=source_kind,
            )
            return True
        except Exception as exc:
            logger.warning(
                f"{self.log_prefix} 同步已发送消息到 Maisaka 历史失败: message_id={message.message_id} error={exc}"
            )
            return False

    def _schedule_sent_image_recognition(self, message: SessionMessage) -> None:
        """为已发送并同步进历史的图片消息调度后台识图。"""

        images = self._collect_sent_image_components(message.raw_message.components)
        readable_images = [image for image in images if image.binary_data]
        if not readable_images:
            return

        try:
            asyncio.get_running_loop().create_task(self._recognize_sent_images(readable_images, message.message_id))
        except RuntimeError:
            logger.debug("{self_log_prefix} 当前无运行中的事件循环，跳过已发送图片后台识图调度", self_log_prefix=self.log_prefix)

    def _collect_sent_image_components(self, components: Sequence[object]) -> list[ImageComponent]:
        """递归收集消息序列中的图片组件。"""

        images: list[ImageComponent] = []
        for component in components:
            if isinstance(component, ImageComponent):
                images.append(component)
                continue
            if not isinstance(component, ForwardNodeComponent):
                continue
            for forward_component in component.forward_components:
                images.extend(self._collect_sent_image_components(forward_component.content))
        return images

    async def _recognize_sent_images(self, images: list[ImageComponent], message_id: str) -> None:
        """后台触发已发送图片的描述构建，不阻塞发送链路。"""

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
                    f"{self.log_prefix} 调度已发送图片识别失败: "
                    f"message_id={message_id} image_hash={image.binary_hash} error={exc}"
                )

    async def enqueue_proactive_task(
        self,
        *,
        plugin_id: str,
        intent: str,
        reason: str = "",
        priority: str = "",
        metadata: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """追加一个插件主动聊天任务，并唤醒 Maisaka 主循环。"""

        normalized_plugin_id = str(plugin_id or "").strip() or "unknown"
        normalized_intent = str(intent or "").strip()
        if not normalized_intent:
            raise ValueError("主动聊天任务缺少 intent")

        task_id = f"proactive:{normalized_plugin_id}:{int(time.time() * 1000)}"
        detail_lines = [
            f'<plugin_proactive_task id="{task_id}" plugin_id="{normalized_plugin_id}">',
            f"插件请求你主动处理一轮聊天：{normalized_intent}",
        ]
        if reason:
            detail_lines.append(f"触发原因：{reason}")
        if priority:
            detail_lines.append(f"优先级：{priority}")
        if metadata:
            detail_lines.append(f"附加信息：{json.dumps(metadata, ensure_ascii=False, default=str)}")
        detail_lines.extend(
            [
                "请结合当前聊天关系、记忆和上下文，自行决定是否回复以及如何表达。",
                "</plugin_proactive_task>",
            ]
        )
        visible_text = "\n".join(detail_lines)
        self._chat_history.append(
            SessionBackedMessage(
                raw_message=MessageSequence([TextComponent(visible_text)]),
                visible_text=visible_text,
                timestamp=datetime.now(),
                message_id=task_id,
                source_kind=f"plugin_proactive:{normalized_plugin_id}",
            )
        )
        proactive_trigger_message = self._build_proactive_trigger_message(task_id)
        self._arm_forced_turn_state(message_id=task_id, reason="插件主动聊天任务")
        self._queue_proactive_turn(proactive_trigger_message)
        logger.info("{self_log_prefix} 已接收插件主动聊天任务: plugin_id={normalized_plugin_id} task_id={task_id}", self_log_prefix=self.log_prefix, normalized_plugin_id=normalized_plugin_id, task_id=task_id)
        return {
            "stream_id": self.session_id,
            "task_id": task_id,
            "queued": True,
        }

    def _build_proactive_trigger_message(self, task_id: str) -> SessionMessage:
        """构造主动任务触发消息，不写入消息数据库。"""

        message = SessionMessage(
            message_id=task_id,
            timestamp=datetime.now(),
            platform=self.chat_stream.platform,
        )
        message.session_id = self.session_id
        message.message_info = MessageInfo(
            user_info=self._build_runtime_user_info(),
            group_info=self._build_group_info(),
            additional_config={},
        )
        message.raw_message = MessageSequence([TextComponent("插件主动聊天任务")])
        message.processed_plain_text = "插件主动聊天任务"
        return message

    def _queue_proactive_turn(self, trigger_message: SessionMessage) -> None:
        """设置主动触发消息，并投递 proactive 内部循环。"""

        self._proactive_trigger_message = trigger_message
        self._resume_from_wait_for_proactive_trigger()
        self._internal_turn_queue.put_nowait("proactive")

    def _consume_proactive_trigger_message(self) -> Optional[SessionMessage]:
        """消费当前主动触发消息。"""

        trigger_message = self._proactive_trigger_message
        self._proactive_trigger_message = None
        return trigger_message

    def _clear_focus_cooldown_wakeup_scheduled(self) -> None:
        """清理 focus 冷却唤醒排队标记。"""

        self._focus_cooldown_wakeup_scheduled = False

    def _emit_monitor_message_sent(
        self,
        *,
        message: SessionMessage,
        speaker_name: str,
        source_kind: str,
    ) -> None:
        """异步广播 MaiSaka 自己发出的消息，供 WebUI 实时展示。"""

        try:
            asyncio.create_task(
                emit_message_sent(
                    session_id=self.session_id,
                    speaker_name=speaker_name,
                    content=self._build_monitor_message_content(message),
                    message_id=message.message_id,
                    timestamp=message.timestamp.timestamp(),
                    source_kind=source_kind,
                    platform=message.platform,
                    user_id=message.message_info.user_info.user_id,
                    group_id=message.message_info.group_info.group_id if message.message_info.group_info else "",
                    reply_to=self._build_monitor_reply_preview(message),
                    media=self._build_monitor_message_media(message),
                )
            )
        except RuntimeError as exc:
            logger.debug("{self_log_prefix} 广播已发送消息到监控面板失败: {exc}", self_log_prefix=self.log_prefix, exc=exc)

    def _build_monitor_message_content(self, message: SessionMessage) -> str:
        """生成监控面板使用的消息可见文本。"""

        return build_monitor_message_content(
            message,
            refresh_visual_components=self._refresh_monitor_visual_components,
            log_prefix=self.log_prefix,
        )

    def _refresh_monitor_visual_components(self, message: SessionMessage) -> None:
        """刷新待识别图片描述，并登记识别完成后的监控面板更新。"""

        try:
            from src.maisaka.visual.chat_history_refresher import _refresh_pending_visual_components

            _refresh_pending_visual_components(message.raw_message.components)
            self._register_monitor_visual_placeholder_refresh(message)
        except Exception as exc:
            logger.debug(
                f"{self.log_prefix} 刷新监控消息媒体描述失败: "
                f"message_id={message.message_id} error={exc}"
            )

    def _build_monitor_message_media(self, message: SessionMessage) -> list[dict[str, Any]]:
        """构造监控面板可切换展示的原始图片或表情。"""

        return build_monitor_message_media(message, log_prefix=self.log_prefix)

    def _build_monitor_reply_preview(self, message: SessionMessage) -> Optional[dict[str, str]]:
        """构造监控面板中的回复引用预览。"""

        return build_monitor_reply_preview(
            message,
            find_source_message_by_id=self.find_source_message_by_id,
            build_source_content=self._build_monitor_message_content,
        )

    def _register_monitor_visual_placeholder_refresh(self, message: SessionMessage) -> None:
        """登记监控面板中待识别图片的后续刷新。"""

        from src.maisaka.visual.chat_history_refresher import register_monitor_image_placeholder_refresh

        for image in self._collect_sent_image_components(message.raw_message.components):
            if not image.binary_hash:
                continue
            if image.content.strip() not in {"", "[图片，识别中.....]"}:
                continue

            refresh_key = (message.message_id, image.binary_hash)
            if refresh_key in self._monitor_visual_refresh_keys:
                continue

            self._monitor_visual_refresh_keys.add(refresh_key)
            register_monitor_image_placeholder_refresh(
                image.binary_hash,
                lambda _image_hash, tracked_message=message, key=refresh_key: (
                    self._schedule_monitor_visual_placeholder_refresh(tracked_message, key)
                ),
            )

    def _schedule_monitor_visual_placeholder_refresh(
        self,
        message: SessionMessage,
        refresh_key: tuple[str, str],
    ) -> None:
        try:
            asyncio.create_task(self._emit_monitor_message_updated(message, refresh_key))
        except RuntimeError as exc:
            self._monitor_visual_refresh_keys.discard(refresh_key)
            logger.debug("{self_log_prefix} 调度监控消息图片刷新失败: {exc}", self_log_prefix=self.log_prefix, exc=exc)

    async def _emit_monitor_message_updated(
        self,
        message: SessionMessage,
        refresh_key: tuple[str, str],
    ) -> None:
        """图片识别完成后，原地刷新监控面板中的消息内容。"""

        try:
            from src.maisaka.visual.chat_history_refresher import _refresh_pending_visual_components

            if not _refresh_pending_visual_components(message.raw_message.components):
                return

            user_info = message.message_info.user_info
            group_info = message.message_info.group_info
            speaker_name = user_info.user_cardname or user_info.user_nickname or user_info.user_id
            await emit_message_updated(
                session_id=self.session_id,
                speaker_name=speaker_name,
                content=self._build_monitor_message_content(message),
                message_id=message.message_id,
                timestamp=message.timestamp.timestamp(),
                platform=message.platform,
                user_id=user_info.user_id,
                group_id=group_info.group_id if group_info else "",
                reply_to=self._build_monitor_reply_preview(message),
                media=self._build_monitor_message_media(message),
            )
        finally:
            self._monitor_visual_refresh_keys.discard(refresh_key)

    def _emit_monitor_message_ingested(self, message: SessionMessage) -> None:
        """异步广播收到的新消息，供 WebUI 实时展示。"""

        try:
            user_info = message.message_info.user_info
            group_info = message.message_info.group_info
            speaker_name = user_info.user_cardname or user_info.user_nickname or user_info.user_id
            asyncio.create_task(
                emit_message_ingested(
                    session_id=self.session_id,
                    speaker_name=speaker_name,
                    content=self._build_monitor_message_content(message),
                    message_id=message.message_id,
                    timestamp=message.timestamp.timestamp(),
                    platform=message.platform,
                    user_id=user_info.user_id,
                    group_id=group_info.group_id if group_info else "",
                    reply_to=self._build_monitor_reply_preview(message),
                    media=self._build_monitor_message_media(message),
                )
            )
        except RuntimeError as exc:
            logger.debug("{self_log_prefix} 广播收到消息到监控面板失败: {exc}", self_log_prefix=self.log_prefix, exc=exc)

    async def register_message(self, message: SessionMessage) -> None:
        """缓存一条新消息并唤醒主循环。"""
        if self._running:
            self._ensure_background_tasks_running()
        received_at = time.time()
        self._last_message_received_at = received_at
        self._record_external_message_interval(message, received_at)
        self._update_message_trigger_state(message)
        self.message_cache.append(message)
        self._emit_monitor_message_ingested(message)
        self._prune_processed_message_cache()
        if self._is_reply_effect_tracking_enabled():
            asyncio.create_task(self._reply_effect_tracker.observe_user_message(message))
        if not self._should_continue_after_focus_gate(message):
            return
        if self._agent_state == self._STATE_RUNNING:
            self._mark_message_debounce_required()
        self._request_planner_interrupt_for_message(message)
        if self._running:
            self._schedule_message_turn()

    def _should_continue_after_focus_gate(self, message: SessionMessage) -> bool:
        """处理 focus 模式准入与唤醒调度，返回是否继续进入 Maisaka 决策。"""

        if not self._is_focus_mode_active_for_current_chat():
            return True

        if message.is_at and focus_mode_manager.unblock_focus_entry(self.session_id):
            logger.info("{self_log_prefix} 收到 @ 消息，已解除连续空闲退出 Focus 后的重新进入限制", self_log_prefix=self.log_prefix)
        can_enter_focus = focus_mode_manager.try_enter_focus(
            self.session_id,
            is_group_chat=self.chat_stream.is_group_session,
        )
        if not can_enter_focus and message.is_at:
            self._maybe_schedule_focus_at_wakeup(trigger_session_id=self.session_id)
        else:
            self._maybe_schedule_focus_cooldown_wakeup(trigger_session_id=self.session_id)
        if can_enter_focus:
            return True

        logger.debug(
            f"{self.log_prefix} focus_mode 已启用且当前会话未获得关注槽，"
            f"仅缓存消息不进入 Maisaka 决策；消息编号={message.message_id}"
        )
        return False

    def _request_planner_interrupt_for_message(self, message: SessionMessage) -> None:
        """在运行中的 Planner 可打断时，按连续打断限制发起一次中断。"""

        if self._agent_state != self._STATE_RUNNING:
            return

        planner_interrupt_max_count = self._planner_interrupt_max_consecutive_count
        request_result = self._planner_interrupt.request(max_consecutive_count=planner_interrupt_max_count)
        if request_result == "idle":
            return

        consecutive_count = self._planner_interrupt.consecutive_count
        if request_result == "duplicate":
            logger.info(
                f"{self.log_prefix} 收到新消息，但当前请求已发起过一次规划器打断，"
                f"本次不重复打断; 消息编号={message.message_id} "
                f"连续打断次数={consecutive_count}/"
                f"{planner_interrupt_max_count}"
            )
            return

        if request_result == "limit":
            logger.info(
                f"{self.log_prefix} 收到新消息，但已达到规划器连续打断上限，"
                f"将等待当前请求自然完成; 消息编号={message.message_id} "
                f"连续打断次数={consecutive_count}/"
                f"{planner_interrupt_max_count}"
            )
            return

        logger.info(
            f"{self.log_prefix} 收到新消息，发起规划器打断; "
            f"消息编号={message.message_id} 缓存条数={len(self.message_cache)} "
            f"时间戳={time.time():.3f} "
            f"连续打断次数={consecutive_count}/"
            f"{planner_interrupt_max_count}"
        )

    def _get_effective_reply_frequency(self) -> float:
        """返回当前会话生效的回复频率。"""
        if self._is_focus_mode_active_for_current_chat():
            return 1.0

        base_talk_value = self._get_base_reply_frequency()
        if base_talk_value <= 0 or self._talk_frequency_adjust <= 0:
            return 0.0

        talk_value = float(
            ChatConfigUtils.get_talk_value(
                self.session_id,
                is_group_chat=self.chat_stream.is_group_session,
            )
        )
        if talk_value <= 0:
            return 0.0
        return max(0.0, talk_value * self._talk_frequency_adjust)

    @staticmethod
    def _format_reply_frequency_for_display(frequency: float) -> str:
        """将回复频率格式化为日志中易读的数值。"""
        normalized_frequency = max(0.0, float(frequency))
        return f"{normalized_frequency:.3f}（{normalized_frequency * 100:.1f}%）"

    def _get_base_reply_frequency(self) -> float:
        """返回当前会话类型对应的基础回复频率。"""
        if self.chat_stream.is_group_session:
            return float(global_config.chat.reply_timing.talk_value)
        return float(global_config.chat.reply_timing.private_talk_value)

    def _is_reply_frequency_silent(self) -> bool:
        """判断当前会话是否处于回复频率为 0 的静默接收模式。"""
        return self._get_effective_reply_frequency() <= 0.0

    async def track_reply_effect(
        self,
        *,
        tool_call_id: str,
        target_message: SessionMessage,
        set_quote: bool,
        reply_text: str,
        reply_segments: list[str],
        planner_reasoning: str,
        tool_context: Optional[dict[str, Any]] = None,
        send_results: Optional[list[dict[str, Any]]] = None,
        reply_metadata: Optional[dict[str, Any]] = None,
        replyer_context_messages: Optional[Sequence[LLMContextMessage]] = None,
    ) -> None:
        """登记一次已成功发送的 reply 工具回复，供后续用户反馈评分。"""

        if not self._is_reply_effect_tracking_enabled():
            return

        try:
            context_snapshot = self._build_reply_effect_context_snapshot(
                context_messages=replyer_context_messages,
                exclude_reply_segments=reply_segments if replyer_context_messages is None else None,
            )
            enriched_reply_metadata = dict(reply_metadata or {})
            enriched_reply_metadata["replyer_context_count"] = (
                len(replyer_context_messages) if replyer_context_messages is not None else len(self._chat_history)
            )
            enriched_reply_metadata["recorded_context_count"] = len(context_snapshot)
            await self._reply_effect_tracker.record_reply(
                tool_call_id=tool_call_id,
                target_message=target_message,
                set_quote=set_quote,
                reply_text=reply_text,
                reply_segments=reply_segments,
                planner_reasoning=planner_reasoning,
                tool_context=tool_context,
                send_results=send_results,
                reply_metadata=enriched_reply_metadata,
                context_snapshot=context_snapshot,
            )
        except Exception as exc:
            logger.warning("{self_log_prefix} 创建回复效果观察记录失败: {exc}", self_log_prefix=self.log_prefix, exc=exc)

    def _build_reply_effect_context_snapshot(
        self,
        *,
        context_messages: Optional[Sequence[LLMContextMessage]] = None,
        exclude_reply_segments: Optional[Sequence[str]] = None,
    ) -> list[dict[str, Any]]:
        """构建回复效果观察使用的上下文快照。

        优先记录 replyer 当次生成时实际收到的完整上下文列表；只有旧调用未传入时才回退到当前运行时历史。
        """

        source_messages = list(context_messages) if context_messages is not None else list(self._chat_history)
        snapshot: list[dict[str, Any]] = []
        excluded_segments = [segment.strip() for segment in (exclude_reply_segments or []) if segment.strip()]
        for message in source_messages:
            text = str(message.processed_plain_text or "").strip()
            if not text:
                continue
            if message.source == "guided_reply" and any(segment in text for segment in excluded_segments):
                continue
            snapshot.append(
                {
                    "message_id": message_id_from_context_message(message),
                    "source": message.source,
                    "role": message.role,
                    "timestamp": message.timestamp.isoformat(timespec="seconds"),
                    "text": text,
                    "quote_target_ids": extract_quote_target_ids(getattr(message, "raw_message", None)),
                    "attachments": extract_visual_attachments_from_sequence(getattr(message, "raw_message", None)),
                }
            )
        return snapshot

    def find_source_message_by_id(self, message_id: str) -> Optional[SessionMessage]:
        """从 Maisaka 历史中查找指定消息编号对应的原始消息。"""
        normalized_message_id = str(message_id or "").strip()
        if not normalized_message_id:
            return None

        for history_message in reversed(self._chat_history):
            if str(getattr(history_message, "message_id", "") or "").strip() != normalized_message_id:
                continue

            original_message = getattr(history_message, "original_message", None)
            if original_message is None:
                continue
            return original_message

        return None

    def _prune_processed_message_cache(self) -> None:
        """裁剪 runtime 已经消费过的旧消息。"""
        excess_count = len(self.message_cache) - MAX_RETAINED_MESSAGE_CACHE_SIZE
        if excess_count <= 0:
            return

        removable_count = min(
            excess_count,
            self._last_processed_index,
        )
        if removable_count <= 0:
            return

        del self.message_cache[:removable_count]
        self._last_processed_index = max(0, self._last_processed_index - removable_count)
        logger.debug(
            f"{self.log_prefix} 已清理 Maisaka 旧消息缓存: "
            f"清理数量={removable_count} 保留数量={len(self.message_cache)}"
        )

    def _get_message_trigger_threshold(self) -> int:
        """根据回复触发模式和频率折算出触发一轮循环所需的消息数。"""
        effective_frequency = min(1.0, self._get_effective_reply_frequency())
        if effective_frequency <= 0:
            return 0
        if is_reply_necessity_trigger_enabled():
            return max(1, int(ceil(1.0 / (effective_frequency * effective_frequency))))
        return max(1, int(ceil(1.0 / effective_frequency)))

    def _get_pending_message_count(self) -> int:
        """统计当前尚未进入内部循环的新消息数量。"""
        pending_messages = self.message_cache[self._last_processed_index :]
        return len(pending_messages)

    def _prune_recent_external_message_intervals(self, now: Optional[float] = None) -> None:
        """仅保留最近 30 分钟内的外部消息间隔记录。"""
        current_time = time.time() if now is None else now
        expire_before = current_time - EXTERNAL_MESSAGE_INTERVAL_SAMPLE_WINDOW_SECONDS
        while self._recent_external_message_intervals and self._recent_external_message_intervals[0][0] < expire_before:
            self._recent_external_message_intervals.popleft()

    def _get_recent_average_external_message_interval(self) -> Optional[float]:
        """获取最近 30 分钟外部消息的平均接收间隔。

        返回值会施加 ``IDLE_COMPENSATION_MIN_AVERAGE_INTERVAL_SECONDS`` 下限，
        避免统计值过小导致空窗补偿把沉默时间过快折算成消息、反复触发回复。

        见过外部消息但暂无可用间隔样本时（如启动后只收到一阵全被 burst 过滤的连发、
        或样本已因超出 30 分钟窗口而全部过期），回退到下限值作为保守估计，
        确保空窗补偿与延迟自唤醒不会因返回 None 而失效、令待处理消息在
        没有新消息到来时永久挂起；从未见过外部消息时仍返回 None。
        """
        self._prune_recent_external_message_intervals()
        if not self._recent_external_message_intervals:
            if self._last_external_message_received_at is None:
                return None
            return IDLE_COMPENSATION_MIN_AVERAGE_INTERVAL_SECONDS

        total_interval = sum(interval for _, interval in self._recent_external_message_intervals)
        average_interval = total_interval / len(self._recent_external_message_intervals)
        return max(average_interval, IDLE_COMPENSATION_MIN_AVERAGE_INTERVAL_SECONDS)

    def _record_external_message_interval(self, message: SessionMessage, received_at: float) -> None:
        """记录最近外部消息之间的接收间隔，用于低频触发补偿。"""

        user_info = message.message_info.user_info
        if is_bot_self(message.platform, user_info.user_id):
            return

        previous_received_at = self._last_external_message_received_at
        self._last_external_message_received_at = received_at
        if previous_received_at is None:
            return

        message_interval = max(0.0, received_at - previous_received_at)
        if message_interval < EXTERNAL_MESSAGE_BURST_INTERVAL_SECONDS:
            # 连发抖动：同一阵内的短间隔不代表真实发言节奏，跳过以免拉低平均间隔。
            return

        self._recent_external_message_intervals.append((received_at, message_interval))
        self._prune_recent_external_message_intervals(received_at)
        logger.debug(
            f"{self.log_prefix} 已记录外部消息接收间隔: {message_interval:.2f} 秒 "
            f"最近30分钟样本数={len(self._recent_external_message_intervals)}"
        )

