"""LLM 服务层语义/内容响应缓存。

在 `LLMServiceClient` 入口处对可复用的生成结果做进程内 TTL 缓存，
避免对相同输入重复调用底层模型。

设计要点：
- 默认关闭；通过模块常量或环境变量启用（不改动配置升级链路）。
- 缓存键覆盖 task/request、消息内容、工具定义、温度等采样相关选项。
- 存在工具调用、中断标记、高温采样、模型相关消息工厂时跳过缓存。
- asyncio 友好：共享 dict + asyncio.Lock。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Tuple

import asyncio
import copy
import hashlib
import json
import os
import time

from src.common.data_models.llm_service_data_models import LLMResponseResult
from src.common.logger import get_logger

logger = get_logger("llm_response_cache")

# ---------------------------------------------------------------------------
# 启用开关与 TTL
# - 默认关闭，避免影响对话/工具链路的随机性与时效性。
# - 实验环境可通过环境变量覆盖，无需改 bot_config / ConfigUpgradeHook。
#   MAIBOT_LLM_RESPONSE_CACHE=1|true|yes 启用
#   MAIBOT_LLM_RESPONSE_CACHE_TTL_SECONDS=600  覆盖 TTL（秒）
#   MAIBOT_LLM_RESPONSE_CACHE_MAX_ENTRIES=256 覆盖容量
# ---------------------------------------------------------------------------
ENABLE_LLM_RESPONSE_CACHE: bool = False
LLM_RESPONSE_CACHE_TTL_SECONDS: float = 15 * 60  # 默认 15 分钟
LLM_RESPONSE_CACHE_MAX_ENTRIES: int = 256

# 高于该温度的采样视为非确定性请求，跳过缓存。
# None / 未指定温度时，按任务默认配置处理，允许缓存。
MAX_CACHEABLE_TEMPERATURE: float = 0.3


def _env_flag(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return float(raw)


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return int(raw)


def is_response_cache_enabled() -> bool:
    """判断内容缓存是否启用。

    优先级：环境变量 MAIBOT_LLM_RESPONSE_CACHE → bot_config.debug.enable_llm_response_cache
    → 模块常量 ENABLE_LLM_RESPONSE_CACHE。
    """

    raw = os.environ.get("MAIBOT_LLM_RESPONSE_CACHE")
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    try:
        from src.config.config import global_config

        return bool(global_config.debug.enable_llm_response_cache)
    except Exception:
        return ENABLE_LLM_RESPONSE_CACHE


def get_response_cache_ttl_seconds() -> float:
    """返回缓存 TTL（秒）。"""

    raw = os.environ.get("MAIBOT_LLM_RESPONSE_CACHE_TTL_SECONDS")
    if raw is not None and raw.strip() != "":
        return max(float(raw), 1.0)
    try:
        from src.config.config import global_config

        return max(float(global_config.debug.llm_response_cache_ttl_seconds), 1.0)
    except Exception:
        return max(float(LLM_RESPONSE_CACHE_TTL_SECONDS), 1.0)


def get_response_cache_max_entries() -> int:
    """返回缓存最大条目数。"""

    raw = os.environ.get("MAIBOT_LLM_RESPONSE_CACHE_MAX_ENTRIES")
    if raw is not None and raw.strip() != "":
        return max(int(raw), 1)
    try:
        from src.config.config import global_config

        return max(int(global_config.debug.llm_response_cache_max_entries), 1)
    except Exception:
        return max(int(LLM_RESPONSE_CACHE_MAX_ENTRIES), 1)


@dataclass(slots=True)
class _CacheEntry:
    value: LLMResponseResult
    expires_at: float


@dataclass(slots=True)
class ResponseCacheStats:
    """内容缓存命中统计（进程内，非 provider prompt cache）。"""

    hits: int = 0
    misses: int = 0
    stores: int = 0
    skips: int = 0
    evictions: int = 0


class LLMResponseContentCache:
    """进程内 TTL 内容缓存，asyncio 安全。"""

    def __init__(self) -> None:
        self._entries: Dict[str, _CacheEntry] = {}
        self._lock = asyncio.Lock()
        self.stats = ResponseCacheStats()

    async def get(self, key: str) -> LLMResponseResult | None:
        """读取缓存；命中时返回深拷贝，避免调用方修改污染缓存。"""

        now = time.monotonic()
        async with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                self.stats.misses += 1
                return None
            if entry.expires_at <= now:
                del self._entries[key]
                self.stats.misses += 1
                self.stats.evictions += 1
                return None
            self.stats.hits += 1
            return copy.deepcopy(entry.value)

    async def set(self, key: str, value: LLMResponseResult) -> None:
        """写入缓存；超过容量时淘汰最早过期的条目。"""

        # 带工具调用结果的响应不缓存：可能含有一次性 call_id / 副作用语义。
        if value.tool_calls:
            self.stats.skips += 1
            return

        ttl = get_response_cache_ttl_seconds()
        expires_at = time.monotonic() + ttl
        async with self._lock:
            self._evict_expired_unlocked(time.monotonic())
            if key not in self._entries and len(self._entries) >= get_response_cache_max_entries():
                self._evict_one_unlocked()
            self._entries[key] = _CacheEntry(value=copy.deepcopy(value), expires_at=expires_at)
            self.stats.stores += 1

    async def clear(self) -> None:
        """清空全部缓存与统计（测试用）。"""

        async with self._lock:
            self._entries.clear()
            self.stats = ResponseCacheStats()

    def record_skip(self) -> None:
        """记录一次因策略跳过缓存的请求。"""

        self.stats.skips += 1

    def snapshot_stats(self) -> Dict[str, int]:
        """返回当前命中统计快照。"""

        return {
            "hits": self.stats.hits,
            "misses": self.stats.misses,
            "stores": self.stats.stores,
            "skips": self.stats.skips,
            "evictions": self.stats.evictions,
            "size": len(self._entries),
        }

    def _evict_expired_unlocked(self, now: float) -> None:
        expired_keys = [key for key, entry in self._entries.items() if entry.expires_at <= now]
        for key in expired_keys:
            del self._entries[key]
            self.stats.evictions += 1

    def _evict_one_unlocked(self) -> None:
        if not self._entries:
            return
        # 优先淘汰最早过期的条目；同过期时间时按插入顺序近似 FIFO。
        victim_key = min(self._entries.items(), key=lambda item: item[1].expires_at)[0]
        del self._entries[victim_key]
        self.stats.evictions += 1


_response_cache = LLMResponseContentCache()


def get_llm_response_cache() -> LLMResponseContentCache:
    """获取全局内容缓存实例。"""

    return _response_cache


def should_skip_response_cache(
    *,
    tool_options: Any = None,
    temperature: float | None = None,
    interrupt_flag: Any = None,
    model_dependent_messages: bool = False,
) -> Tuple[bool, str]:
    """判断是否应跳过内容缓存。

    Returns:
        (should_skip, reason)
    """

    if not is_response_cache_enabled():
        return True, "disabled"

    if interrupt_flag is not None:
        return True, "interrupt_flag"

    if tool_options:
        return True, "tools"

    if model_dependent_messages:
        return True, "model_dependent_messages"

    if temperature is not None and float(temperature) > MAX_CACHEABLE_TEMPERATURE:
        return True, f"temperature>{MAX_CACHEABLE_TEMPERATURE}"

    return False, ""


def build_response_cache_key(
    *,
    task_name: str,
    request_type: str,
    prompt_payload: str,
    model_name: str | None,
    temperature: float | None,
    max_tokens: int | None,
    response_format: Any = None,
    tool_options: Any = None,
    extra: Dict[str, Any] | None = None,
) -> str:
    """根据请求语义构建稳定缓存键。"""

    payload = {
        "task_name": str(task_name or "").strip(),
        "request_type": str(request_type or "").strip(),
        "model_name": str(model_name or "").strip() or f"task_default:{task_name}",
        "temperature": temperature,
        "max_tokens": max_tokens,
        "response_format": response_format,
        "tool_options": tool_options or [],
        "prompt_payload": prompt_payload,
        "extra": extra or {},
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


async def cache_get(key: str) -> LLMResponseResult | None:
    """便捷读取。"""

    return await _response_cache.get(key)


async def cache_set(key: str, value: LLMResponseResult) -> None:
    """便捷写入。"""

    await _response_cache.set(key, value)


def record_cache_skip() -> None:
    """便捷记录跳过。"""

    _response_cache.record_skip()


async def clear_response_cache() -> None:
    """清空全局缓存。"""

    await _response_cache.clear()


def get_response_cache_stats() -> Dict[str, int]:
    """返回全局缓存统计。"""

    return _response_cache.snapshot_stats()
