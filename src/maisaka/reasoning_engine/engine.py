"""Maisaka 推理引擎核心。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.common.logger import get_logger

from .behavior_mixin import MaisakaReasoningBehaviorMixin
from .history_mixin import MaisakaReasoningHistoryMixin
from .loop_mixin import MaisakaReasoningLoopMixin
from .planner_mixin import MaisakaReasoningPlannerMixin
from .tool_execution_mixin import MaisakaReasoningToolExecutionMixin

if TYPE_CHECKING:
    from ..runtime import MaisakaHeartFlowChatting

logger = get_logger("maisaka_reasoning_engine")


class MaisakaReasoningEngine(
    MaisakaReasoningLoopMixin,
    MaisakaReasoningPlannerMixin,
    MaisakaReasoningBehaviorMixin,
    MaisakaReasoningHistoryMixin,
    MaisakaReasoningToolExecutionMixin,
):
    """会话级推理引擎。"""

    def __init__(self, runtime: "MaisakaHeartFlowChatting") -> None:
        self._runtime = runtime
        self._last_reasoning_content: str = ""

    @property
    def last_reasoning_content(self) -> str:
        """返回最近一轮思考文本。"""

        return self._last_reasoning_content

