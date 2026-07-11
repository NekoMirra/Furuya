#!/usr/bin/env python
"""重构 smoke：验证关键 import 面与兼容 re-export。"""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def main() -> int:
    from src.config.config import Config
    from src.config.official_configs import (
        AMemorixConfig,
        BotConfig,
        MCPConfig,
        PluginRuntimeConfig,
        build_personality_emotion_suffix,
    )
    from src.common.message_repository import count_messages_async, find_messages_async
    from src.llm_models.model_client.gemini_client import GeminiClient
    from src.llm_models.model_client.openai_client import OpenaiClient
    from src.llm_models.utils_model import LLMOrchestrator
    from src.platform_io.manager import INBOUND_DISPATCH_MAX_TASKS, PlatformIOManager
    from src.platform_io.registry import DriverRegistry
    from src.services import send_service
    from src.services.llm_response_cache import (
        get_response_cache_stats,
        is_response_cache_enabled,
        should_skip_response_cache,
    )
    from src.services.message_service import (
        count_new_messages_async,
        get_messages_by_time_async,
        get_messages_by_time_in_chat_async,
    )
    from src.webui.routers.config import router as config_router
    from src.webui.routers.memory import router as memory_router
    from src.webui.services import chat_service

    cfg = Config()
    assert len(Config.model_fields) >= 20, Config.model_fields.keys()
    assert isinstance(cfg.bot, BotConfig)
    assert isinstance(cfg.a_memorix, AMemorixConfig)
    assert isinstance(cfg.mcp, MCPConfig)
    assert isinstance(cfg.plugin_runtime, PluginRuntimeConfig)
    assert build_personality_emotion_suffix("neutral") == ""

    assert INBOUND_DISPATCH_MAX_TASKS > 0
    assert hasattr(DriverRegistry, "find_legacy_by_platform")
    assert callable(find_messages_async) and callable(count_messages_async)
    assert callable(get_messages_by_time_async)
    assert callable(get_messages_by_time_in_chat_async)
    assert callable(count_new_messages_async)
    _ = PlatformIOManager()

    assert LLMOrchestrator is not None
    assert OpenaiClient is not None and GeminiClient is not None
    # send_service 公共面：插件/能力层依赖的发送入口
    for name in (
        "text_to_stream",
        "send_session_message",
        "register_send_service_hook_specs",
    ):
        assert hasattr(send_service, name), name

    assert len(config_router.routes) >= 1
    assert len(memory_router.routes) >= 1
    assert chat_service is not None

    # cache module surface (default off)
    assert is_response_cache_enabled() is False
    skip, reason = should_skip_response_cache(temperature=0.1)
    assert skip is True and reason == "disabled"
    stats = get_response_cache_stats()
    assert "hits" in stats and "misses" in stats

    print(
        "smoke PASS",
        "config_sections=",
        len(Config.model_fields),
        "config_routes=",
        len(config_router.routes),
        "memory_routes=",
        len(memory_router.routes),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
