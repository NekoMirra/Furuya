"""Maisaka 推理引擎共享类型与常量。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from src.chat.message_receive.message import SessionMessage

HISTORY_DEFERRED_TOOL_RESULT_NAMES = {"wait"}
TOOL_RESULT_MEDIA_TYPES = {"image", "audio", "resource_link", "resource", "binary"}
BEHAVIOR_SELECTOR_CONTEXT_MESSAGE_LIMIT = 8
BEHAVIOR_SELECTOR_CONTEXT_TEXT_LIMIT = 1800
BEHAVIOR_SCENARIO_CONSTRAINT_TEXT = (
    "【行为表现情景分析任务约束】\n"
    "你现在不是主 planner，不要续写聊天、不要判断是否需要回复、不要选择行为表现。\n"
    "你只负责把当前上下文抽象成行为表现检索用的场景画像。\n"
    "只能输出 JSON 对象，字段必须包含 summary、tag_clusters、need、other_traits、confidence；"
    "tag_clusters 只表示领域概念，每项只能包含 tag_name、tag_aliases；"
    "need 单独输出为包含 tag_name、tag_aliases 的对象；"
    "other_traits 表示他人的特点和态度，输出 tag_name、tag_aliases 数组；"
    "不要输出 kind、phase、risk、tags、name 或 cluster_key。"
)



@dataclass(frozen=True, slots=True)
class CycleEnd:
    """内部循环结束原因。"""

    reason: str
    detail: str


@dataclass(frozen=True, slots=True)
class TurnStartContext:
    """一次内部循环触发的前置上下文。"""

    cached_messages: list[SessionMessage]
    trigger_message: Optional[SessionMessage]
    timeout_triggered: bool
    proactive_triggered: bool
    silent_reply_frequency: bool


@dataclass(slots=True)
class CycleRuntimeState:
    """一轮内部循环中逐步积累的运行产物。"""

    planner_duration_ms: float = 0.0
    current_stage_started_at: float = 0.0
    action_tool_count: int = 0
    response: Optional[ChatResponse] = None
    planner_extra_lines: list[str] = field(default_factory=list)
    planner_interrupted: bool = False
    cycle_end: CycleEnd = field(default_factory=lambda: CycleEnd("continue", "本轮思考完成，继续后续内部轮次。"))
    tool_result_summaries: list[str] = field(default_factory=list)
    tool_monitor_results: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class PlannerInterruptResult:
    """Planner 打断后的收尾信息。"""

    response: ChatResponse
    extra_lines: list[str]
    retry_messages: list[SessionMessage]
