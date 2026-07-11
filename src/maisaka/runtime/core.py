"""Maisaka 会话级运行时核心。"""

from __future__ import annotations

from collections import deque
from typing import TYPE_CHECKING, Literal, Optional

import asyncio

from src.chat.message_receive.chat_manager import BotChatSession, chat_manager
from src.chat.message_receive.message import SessionMessage
from src.common.logger import get_logger
from src.core.tooling import ToolRegistry, ToolSpec
from src.learners.behavior_learner import BehaviorLearner
from src.learners.expression_learner import ExpressionLearner
from src.learners.jargon_learner import JargonLearner
from src.learners.jargon_miner import JargonMiner
from src.maisaka.context.messages import LLMContextMessage
from src.maisaka.display.runtime_mixin import MaisakaRuntimeDisplayMixin
from src.maisaka.focus import MaisakaFocusRuntimeMixin
from src.maisaka.idle_backoff import IdleBackoffController
from src.maisaka.reply_effect import ReplyEffectTracker
from src.maisaka.turn_scheduler import MessageTurnScheduler
from src.mcp_module import MCPManager
from src.mcp_module.host_llm_bridge import MCPHostLLMBridge

from ..chat_loop_service import MaisakaChatLoopService
from ..reasoning_engine import MaisakaReasoningEngine
from .constants import MAX_INTERNAL_ROUNDS
from .learning_mixin import MaisakaRuntimeLearningMixin
from .lifecycle_mixin import MaisakaRuntimeLifecycleMixin
from .message_mixin import MaisakaRuntimeMessageMixin
from .planner_interrupt import PlannerInterruptController
from .tool_mixin import MaisakaRuntimeToolMixin
from .turn_mixin import MaisakaRuntimeTurnMixin

if TYPE_CHECKING:
    from src.chat.heart_flow.heartFC_utils import CycleDetail

logger = get_logger("maisaka_runtime")


class MaisakaHeartFlowChatting(
    MaisakaFocusRuntimeMixin,
    MaisakaRuntimeDisplayMixin,
    MaisakaRuntimeLifecycleMixin,
    MaisakaRuntimeMessageMixin,
    MaisakaRuntimeTurnMixin,
    MaisakaRuntimeToolMixin,
    MaisakaRuntimeLearningMixin,
):
    """会话级别的 Maisaka 运行时。"""

    _STATE_RUNNING: Literal["running"] = "running"
    _STATE_WAIT: Literal["wait"] = "wait"
    _STATE_STOP: Literal["stop"] = "stop"

    def __init__(self, session_id: str):
        self.session_id = session_id
        chat_stream = chat_manager.get_session_by_session_id(session_id)
        if chat_stream is None:
            raise ValueError(f"未找到会话 {session_id} 对应的 Maisaka 运行时")
        self.chat_stream: BotChatSession = chat_stream

        session_name = chat_manager.get_session_name(session_id) or session_id
        self.session_name = session_name
        self.log_prefix = f"[{session_name}]"
        self._chat_loop_service = MaisakaChatLoopService(
            session_id=session_id,
            is_group_chat=self.chat_stream.is_group_session,
        )
        self._chat_history: list[LLMContextMessage] = []
        self.history_loop: list[CycleDetail] = []

        # Keep all original messages for batching and later learning.
        self.message_cache: list[SessionMessage] = []
        self._last_processed_index = 0
        self._internal_turn_queue: asyncio.Queue[Literal["message", "timeout", "proactive"]] = asyncio.Queue()
        self._proactive_trigger_message: Optional[SessionMessage] = None
        self._focus_cooldown_wakeup_scheduled = False
        self._focus_cooldown_timer_task: Optional[asyncio.Task[None]] = None

        self._mcp_manager: Optional[MCPManager] = None
        self._mcp_host_bridge: Optional[MCPHostLLMBridge] = None
        self._current_cycle_detail: Optional[CycleDetail] = None
        self._running = False
        self._cycle_counter = 0
        self._internal_loop_task: Optional[asyncio.Task] = None
        self._message_turn_scheduled = False
        self._deferred_message_turn_task: Optional[asyncio.Task[None]] = None
        self._message_debounce_seconds = 1.0
        self._message_debounce_required = False
        self._last_message_received_at = 0.0
        self._last_external_message_received_at: Optional[float] = None
        self._talk_frequency_adjust = 1.0
        self._recent_external_message_intervals: deque[tuple[float, float]] = deque()
        self._wait_timeout_task: Optional[asyncio.Task[None]] = None
        self._max_internal_rounds = MAX_INTERNAL_ROUNDS
        self._agent_state: Literal["running", "wait", "stop"] = self._STATE_STOP
        self._pending_wait_tool_call_id: Optional[str] = None
        self._pending_wait_started_at: Optional[float] = None
        self._pending_wait_seconds: Optional[float] = None
        self._consecutive_wait_count = 0
        self._consecutive_idle_count = 0
        self._current_action_tool_names: set[str] = set()
        self.discovered_tool_names: set[str] = set()
        self.deferred_tool_specs_by_name: dict[str, ToolSpec] = {}

        self._min_extraction_interval = 30
        self._last_expression_extraction_time = 0.0
        self._trimmed_history_learning_task: Optional[asyncio.Task[None]] = None
        self._behavior_learner = BehaviorLearner(session_id)
        self._expression_learner = ExpressionLearner(session_id)
        self._jargon_learner = JargonLearner(session_id)
        self._jargon_miner = JargonMiner(session_id, session_name=session_name)

        self._reasoning_engine = MaisakaReasoningEngine(self)
        self._message_turn_scheduler = MessageTurnScheduler(self)
        self._idle_backoff = IdleBackoffController(self)
        self._forced_turn_enabled = False
        self._forced_turn_message_id = ""
        self._forced_turn_reason = ""
        self._planner_continuation_active = False
        self._planner_interrupt = PlannerInterruptController()
        self._monitor_session_start_task: Optional[asyncio.Task[None]] = None
        self._monitor_visual_refresh_keys: set[tuple[str, str]] = set()
        self._tool_registry = ToolRegistry()
        self._reply_effect_tracker = ReplyEffectTracker(
            session_id=self.session_id,
            session_name=self.session_name,
            chat_stream=self.chat_stream,
            judge_runner=self._run_reply_effect_judge,
        )
        self._register_tool_providers()
        self._emit_monitor_session_start()

