"""历史构建与视觉占位刷新混入。"""

from __future__ import annotations

from typing import Literal, Optional

from src.chat.message_receive.message import SessionMessage
from src.common.logger import get_logger
from src.config.config import global_config
from src.maisaka.context.history import (
    build_prefixed_message_sequence,
    build_session_message_visible_text,
)
from src.maisaka.context.messages import (
    ComplexSessionMessage,
    LLMContextMessage,
    SessionBackedMessage,
    contains_complex_message,
)
from src.maisaka.context.planner_messages import build_planner_user_prefix_from_session_message
from src.maisaka.visual.chat_history_refresher import (
    has_pending_image_recognition,
    log_pending_image_recognition_before_text_planner,
    refresh_chat_history_visual_placeholders,
)

logger = get_logger("maisaka_reasoning_engine")


class MaisakaReasoningHistoryMixin:
    """消息入库、历史构造与图片占位刷新。"""

    async def _ingest_messages(self, messages: list[SessionMessage]) -> None:
        """处理传入消息列表，将其转换为历史消息并加入聊天历史缓存。"""
        for message in messages:
            history_message = await self._build_history_message(message)
            if history_message is None:
                continue

            self._insert_chat_history_message(history_message)

    async def _build_history_message(
        self,
        message: SessionMessage,
        *,
        source_kind: str = "user",
    ) -> Optional[LLMContextMessage]:
        """根据真实消息构造对应的上下文消息。"""

        source_sequence = message.raw_message
        visible_text = self._build_legacy_visible_text(message, source_sequence, source_kind=source_kind)
        include_chat_id = self._runtime._is_focus_mode_active_for_current_chat()
        planner_prefix = build_planner_user_prefix_from_session_message(
            message,
            include_chat_id=include_chat_id,
            is_self_message=source_kind == "guided_reply" and global_config.chat.self_message_special_mark,
        )
        if contains_complex_message(source_sequence):
            return ComplexSessionMessage.from_session_message(
                message,
                planner_prefix=planner_prefix,
                visible_text=visible_text,
                source_kind=source_kind,
            )

        user_sequence = await self._build_message_sequence(message, planner_prefix=planner_prefix)
        if not user_sequence.components:
            return None

        return SessionBackedMessage.from_session_message(
            message,
            raw_message=user_sequence,
            visible_text=visible_text,
            source_kind=source_kind,
        )

    async def _build_message_sequence(
        self,
        message: SessionMessage,
        *,
        planner_prefix: str,
    ) -> MessageSequence:
        message_sequence = build_prefixed_message_sequence(message.raw_message, planner_prefix)
        if resolve_enable_visual_planner():
            await self._hydrate_visual_components(message_sequence.components)
        return message_sequence

    async def _hydrate_visual_components(self, planner_components: list[object]) -> None:
        """在 Maisaka 真正需要图片或表情时，按需回填二进制数据。"""
        load_tasks: list[asyncio.Task[None]] = []
        for component in planner_components:
            if isinstance(component, ImageComponent) and not component.binary_data:
                load_tasks.append(asyncio.create_task(component.load_image_binary()))
                continue
            if isinstance(component, EmojiComponent) and not component.binary_data:
                load_tasks.append(asyncio.create_task(component.load_emoji_binary()))

        if not load_tasks:
            return

        results = await asyncio.gather(*load_tasks, return_exceptions=True)
        for result in results:
            if isinstance(result, Exception):
                logger.warning("{self__runtime_log_prefix} 回填图片或表情二进制数据失败，Maisaka 将退化为文本占位: {result}", self__runtime_log_prefix=self._runtime.log_prefix, result=result)

    async def _refresh_chat_history_visual_placeholders(self) -> int:
        """在进入新一轮规划前，尝试用已完成的识图结果刷新历史占位。"""

        refreshed_count = await self._refresh_chat_history_visual_placeholders_once()
        wait_seconds = self._resolve_image_recognition_wait_seconds()
        if wait_seconds <= 0:
            return refreshed_count

        deadline = time.monotonic() + wait_seconds
        while has_pending_image_recognition(self._runtime._chat_history):
            remaining_seconds = deadline - time.monotonic()
            if remaining_seconds <= 0:
                break

            await asyncio.sleep(min(0.2, remaining_seconds))
            refreshed_count += await self._refresh_chat_history_visual_placeholders_once()

        refreshed_count += await self._refresh_chat_history_visual_placeholders_once()
        return refreshed_count

    def _resolve_image_recognition_wait_seconds(self) -> float:
        if resolve_enable_visual_planner():
            return 0.0

        try:
            wait_seconds = float(global_config.visual.wait_image_recognize_max_time)
        except (TypeError, ValueError):
            return 0.0

        return max(0.0, wait_seconds)

    async def _refresh_chat_history_visual_placeholders_once(self) -> int:
        return await refresh_chat_history_visual_placeholders(
            chat_history=self._runtime._chat_history,
            build_history_message=lambda message, source_kind: self._build_history_message(
                message,
                source_kind=source_kind,
            ),
            build_visible_text=lambda message, source_kind: self._build_legacy_visible_text(
                message,
                message.raw_message,
                source_kind=source_kind,
            ),
        )

    def _build_legacy_visible_text(
        self,
        message: SessionMessage,
        source_sequence: MessageSequence,
        *,
        source_kind: str = "user",
    ) -> str:
        return build_session_message_visible_text(
            message,
            source_sequence,
            include_reply_components=source_kind != "guided_reply",
        )

    def _insert_chat_history_message(self, message: LLMContextMessage) -> int:
        """将消息按处理顺序追加到聊天历史末尾。"""
        self._runtime._chat_history.append(message)
        return len(self._runtime._chat_history) - 1

