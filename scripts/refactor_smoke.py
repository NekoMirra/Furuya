#!/usr/bin/env python
"""最小 smoke：验证配置拆分与核心 import 面。"""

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
    from src.platform_io.manager import INBOUND_DISPATCH_MAX_TASKS, PlatformIOManager
    from src.platform_io.registry import DriverRegistry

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
    _ = PlatformIOManager()
    print("smoke PASS", "config_sections=", len(Config.model_fields))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
