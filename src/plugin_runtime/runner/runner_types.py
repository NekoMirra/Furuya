"""Runner 共享类型与插件配置工具函数。"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Protocol, Set, Tuple, cast

import asyncio
import copy
import logging as stdlib_logging
import signal
import sys
import tomllib

import tomlkit

from src.common.logger import get_console_handler, get_logger
from src.config.config_utils import compare_versions

logger = get_logger("plugin_runtime.runner.main")

_PLUGIN_ALLOWED_RAW_HOST_METHODS = frozenset(
    {
        "cap.call",
        "host.route_message",
        "host.update_message_gateway_state",
    }
)

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_RUNNER_DEBUG_FILE_PATH = _PROJECT_ROOT / "logs" / "plugin_runtime_debug" / "runner_rpc_debug.jsonl"

class _ContextAwarePlugin(Protocol):
    """支持注入运行时上下文的插件协议。

    该协议用于描述 Runner 在激活插件时依赖的最小接口。
    只要插件实例实现了 ``_set_context`` 方法，就可以被 Runner
    注入 ``PluginContext`` 或兼容层上下文对象。
    """

    def _set_context(self, context: Any) -> None:
        """为插件实例注入运行时上下文。

        Args:
            context: 由 Runner 构造的上下文对象。
        """


class _ConfigAwarePlugin(Protocol):
    """支持声明式插件配置能力的插件协议。"""

    def normalize_plugin_config(self, config_data: Optional[Mapping[str, Any]]) -> Tuple[Dict[str, Any], bool]:
        """对插件配置进行归一化与补齐。

        Args:
            config_data: 原始配置数据。

        Returns:
            Tuple[Dict[str, Any], bool]: 归一化后的配置，以及是否发生自动变更。
        """

        ...

    def set_plugin_config(self, config: Dict[str, Any]) -> None:
        """注入插件当前配置。

        Args:
            config: 当前最新插件配置。
        """

        ...

    def get_default_config(self) -> Dict[str, Any]:
        """返回插件默认配置。

        Returns:
            Dict[str, Any]: 默认配置字典。
        """

        ...

    def get_webui_config_schema(
        self,
        *,
        plugin_id: str = "",
        plugin_name: str = "",
        plugin_version: str = "",
        plugin_description: str = "",
        plugin_author: str = "",
    ) -> Dict[str, Any]:
        """返回插件配置 Schema。

        Args:
            plugin_id: 插件 ID。
            plugin_name: 插件名称。
            plugin_version: 插件版本。
            plugin_description: 插件描述。
            plugin_author: 插件作者。

        Returns:
            Dict[str, Any]: WebUI 配置 Schema。
        """

        ...


class PluginActivationStatus(str, Enum):
    """描述插件激活结果。"""

    LOADED = "loaded"
    INACTIVE = "inactive"
    FAILED = "failed"


@dataclass(slots=True)
class InFlightRPC:
    """记录 Runner 内当前正在执行的 RPC 调用。"""

    request_id: int
    method: str
    plugin_id: str
    component_name: str
    timeout_ms: int
    started_at_epoch: float
    started_at_monotonic: float
    payload_summary: Dict[str, Any]


@dataclass(frozen=True)
class PluginConfigNormalizationResult:
    """描述插件配置归一化结果。"""

    normalized_config: Dict[str, Any]
    changed: bool
    should_persist: bool


class PluginConfigVersionError(ValueError):
    """插件配置版本不合法时抛出的异常。"""


def _deep_copy_plugin_config_value(value: Any) -> Any:
    """递归复制插件配置值。

    Args:
        value: 待复制的任意配置值。

    Returns:
        Any: 深复制后的配置值。
    """

    if isinstance(value, Mapping):
        return _deep_copy_plugin_config_mapping(value)
    if isinstance(value, list):
        return [_deep_copy_plugin_config_value(item) for item in value]
    return value


def _deep_copy_plugin_config_mapping(value: Mapping[str, Any]) -> Dict[str, Any]:
    """递归复制插件配置字典。

    Args:
        value: 待复制的插件配置映射。

    Returns:
        Dict[str, Any]: 深复制后的插件配置字典。
    """

    return {str(key): _deep_copy_plugin_config_value(item) for key, item in value.items()}


def _is_plugin_config_value_type_compatible(target_value: Any, source_value: Any) -> bool:
    """判断旧配置值是否可回填到新默认配置字段。"""

    if target_value is None:
        return True
    if isinstance(target_value, bool):
        return isinstance(source_value, bool)
    if isinstance(target_value, str):
        return isinstance(source_value, str)
    if isinstance(target_value, list):
        return isinstance(source_value, list)
    if isinstance(target_value, int):
        return isinstance(source_value, int) and not isinstance(source_value, bool)
    if isinstance(target_value, float):
        return isinstance(source_value, (int, float)) and not isinstance(source_value, bool)
    return isinstance(source_value, type(target_value))


def _overlay_plugin_config_fields(target: Dict[str, Any], source: Mapping[str, Any]) -> None:
    """将旧配置中类型匹配的已有字段覆盖到新配置骨架中。

    Args:
        target: 以最新默认配置构造出的目标配置字典。
        source: 旧版本配置字典。
    """

    for key, source_value in source.items():
        if key not in target:
            continue
        if key == "config_version":
            continue

        target_value = target[key]
        if isinstance(target_value, dict) and isinstance(source_value, Mapping):
            _overlay_plugin_config_fields(target_value, source_value)
            continue

        if not _is_plugin_config_value_type_compatible(target_value, source_value):
            continue

        target[key] = _deep_copy_plugin_config_value(source_value)


def extract_plugin_config_version(config_data: Mapping[str, Any]) -> str:
    """提取插件配置中的版本号。

    Args:
        config_data: 插件配置字典。

    Returns:
        str: ``plugin.config_version`` 的规范化字符串值。

    Raises:
        PluginConfigVersionError: 当缺少 ``[plugin]`` 配置节或 ``config_version``
            字段为空时抛出。
    """

    plugin_section = config_data.get("plugin")
    if not isinstance(plugin_section, Mapping):
        raise PluginConfigVersionError(
            "插件配置文件缺少 [plugin] 配置节，且必须提供 plugin.config_version 版本号"
        )

    version_value = plugin_section.get("config_version")
    normalized_version = str(version_value or "").strip()
    if not normalized_version:
        raise PluginConfigVersionError(
            "插件配置文件缺少 plugin.config_version 版本号，当前版本策略不再兼容无版本配置"
        )
    return normalized_version


def rebuild_plugin_config_data(
    default_config: Mapping[str, Any],
    current_config: Mapping[str, Any],
) -> Dict[str, Any]:
    """基于默认结构重建插件配置。

    该方法用于版本升级场景：以最新默认配置为骨架，仅迁移仍然存在且类型匹配的旧字段值，
    从而达到“补齐新增字段、移除废弃字段、保留用户已有值”的效果。

    Args:
        default_config: 最新默认配置内容。
        current_config: 旧版本配置内容。

    Returns:
        Dict[str, Any]: 按最新结构重建后的配置字典。
    """

    rebuilt_config = _deep_copy_plugin_config_mapping(default_config)
    _overlay_plugin_config_fields(rebuilt_config, current_config)
    return rebuilt_config


def _install_shutdown_signal_handlers(
    mark_runner_shutting_down: Callable[[], None],
    loop: Optional[asyncio.AbstractEventLoop] = None,
) -> None:
    """为 Runner 注册关停信号处理器。

    Windows 默认事件循环不支持 add_signal_handler，且当前 Runner 在 Windows
    下由 Host 直接 terminate/kill，不依赖进程内信号回调进行优雅收尾。
    """
    if sys.platform == "win32":
        return

    target_loop = loop or asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            target_loop.add_signal_handler(sig, mark_runner_shutting_down)
        except Exception as exc:
            if not isinstance(exc, (NotImplementedError, RuntimeError)):
                raise
            logger.debug("当前事件循环不支持注册 Runner 信号处理器: {exc}", exc=exc)
            return


def _disable_runner_console_logging() -> None:
    """关闭 Runner 的控制台日志输出，避免被 Host 从 stderr 二次包装。"""
    root_logger = stdlib_logging.getLogger()
    console_handler = get_console_handler()
    if console_handler in root_logger.handlers:
        root_logger.removeHandler(console_handler)
