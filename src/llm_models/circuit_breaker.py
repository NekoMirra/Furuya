"""LLM 调用跨请求熔断器。

按 API Provider 名称隔离（与 model_config 中 provider.name 对齐）。
语义对齐插件熔断：closed → open → half_open。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Literal

import time

from src.common.logger import get_logger

logger = get_logger("llm_circuit_breaker")

CircuitStateName = Literal["closed", "open", "half_open"]

_FAILURE_THRESHOLD = 3
_BASE_COOLDOWN_SEC = 60.0
_MAX_COOLDOWN_SEC = 300.0
_STABLE_RESET_SEC = 600.0
_SKIP_LOG_INTERVAL_SEC = 30.0


@dataclass(slots=True)
class LLMCircuitPermit:
    """一次 LLM 调用的熔断许可。"""

    provider_name: str
    model_name: str
    allowed: bool
    half_open: bool = False
    reason: str = ""


@dataclass(slots=True)
class _ProviderCircuitState:
    state: CircuitStateName = "closed"
    consecutive_failures: int = 0
    cooldown_level: int = 0
    opened_until: float = 0.0
    half_open_inflight: bool = False
    last_success_at: float = 0.0
    last_skip_log_at: float = 0.0


class LLMCircuitBreaker:
    """按 API Provider 隔离的 LLM 熔断器。"""

    def __init__(
        self,
        *,
        failure_threshold: int = _FAILURE_THRESHOLD,
        base_cooldown_sec: float = _BASE_COOLDOWN_SEC,
        max_cooldown_sec: float = _MAX_COOLDOWN_SEC,
        stable_reset_sec: float = _STABLE_RESET_SEC,
    ) -> None:
        self._failure_threshold = max(int(failure_threshold), 1)
        self._base_cooldown_sec = max(float(base_cooldown_sec), 1.0)
        self._max_cooldown_sec = max(float(max_cooldown_sec), self._base_cooldown_sec)
        self._stable_reset_sec = max(float(stable_reset_sec), 1.0)
        self._states: Dict[str, _ProviderCircuitState] = {}

    def try_acquire(self, provider_name: str, model_name: str = "") -> LLMCircuitPermit:
        """尝试为一次 LLM 调用取得执行许可。"""

        key = str(provider_name or "").strip() or "unknown"
        model = str(model_name or "").strip()
        now = time.monotonic()
        state = self._states.setdefault(key, _ProviderCircuitState())

        if state.state == "open" and now < state.opened_until:
            remaining = max(state.opened_until - now, 0.0)
            self._log_skip(key, model, remaining, state, now)
            return LLMCircuitPermit(
                provider_name=key,
                model_name=model,
                allowed=False,
                reason=f"熔断开启中，剩余 {remaining:.0f}s",
            )

        if state.state == "open" and now >= state.opened_until:
            state.state = "half_open"
            state.half_open_inflight = False

        if state.state == "half_open":
            if state.half_open_inflight:
                return LLMCircuitPermit(
                    provider_name=key,
                    model_name=model,
                    allowed=False,
                    reason="半开探测进行中",
                )
            state.half_open_inflight = True
            return LLMCircuitPermit(
                provider_name=key,
                model_name=model,
                allowed=True,
                half_open=True,
            )

        # closed
        if state.last_success_at > 0 and (now - state.last_success_at) >= self._stable_reset_sec:
            state.consecutive_failures = 0
            state.cooldown_level = 0

        return LLMCircuitPermit(provider_name=key, model_name=model, allowed=True)

    def record_success(self, permit: LLMCircuitPermit) -> None:
        if not permit.allowed:
            return
        key = permit.provider_name
        state = self._states.setdefault(key, _ProviderCircuitState())
        state.state = "closed"
        state.consecutive_failures = 0
        state.half_open_inflight = False
        state.last_success_at = time.monotonic()
        if permit.half_open:
            state.cooldown_level = 0
            logger.info("LLM 熔断半开探测成功，已关闭", provider=key, model=permit.model_name)

    def record_failure(self, permit: LLMCircuitPermit, reason: str = "") -> None:
        if not permit.allowed:
            return
        key = permit.provider_name
        state = self._states.setdefault(key, _ProviderCircuitState())
        state.half_open_inflight = False
        state.consecutive_failures += 1
        now = time.monotonic()

        if permit.half_open or state.consecutive_failures >= self._failure_threshold:
            state.cooldown_level = min(state.cooldown_level + 1, 8)
            cooldown = min(
                self._max_cooldown_sec,
                self._base_cooldown_sec * (2 ** max(0, state.cooldown_level - 1)),
            )
            state.state = "open"
            state.opened_until = now + cooldown
            logger.warning(
                "LLM 熔断已开启",
                provider=key,
                model=permit.model_name,
                consecutive_failures=state.consecutive_failures,
                cooldown_sec=round(cooldown, 1),
                reason=reason or "",
            )

    def get_statuses(self) -> Dict[str, Dict[str, object]]:
        now = time.monotonic()
        out: Dict[str, Dict[str, object]] = {}
        for key, state in self._states.items():
            remaining = max(0.0, state.opened_until - now) if state.state == "open" else 0.0
            out[key] = {
                "state": state.state,
                "consecutive_failures": state.consecutive_failures,
                "cooldown_level": state.cooldown_level,
                "remaining_cooldown_sec": round(remaining, 1),
            }
        return out

    def _log_skip(
        self,
        provider: str,
        model: str,
        remaining: float,
        state: _ProviderCircuitState,
        now: float,
    ) -> None:
        if now - state.last_skip_log_at < _SKIP_LOG_INTERVAL_SEC:
            return
        state.last_skip_log_at = now
        logger.warning(
            "LLM 熔断跳过调用",
            provider=provider,
            model=model,
            remaining_sec=round(remaining, 1),
        )


_llm_circuit_breaker = LLMCircuitBreaker()


def get_llm_circuit_breaker() -> LLMCircuitBreaker:
    return _llm_circuit_breaker
