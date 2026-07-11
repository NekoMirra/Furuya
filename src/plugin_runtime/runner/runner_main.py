"""Runner 主循环

作为独立子进程运行，负责：
1. 从环境变量读取 IPC 地址和会话令牌
2. 连接 Host 并完成握手
3. 加载所有插件
4. 注册组件到 Host
5. 处理 Host 的调用请求
6. 转发插件的能力调用到 Host
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, cast
import asyncio
import json
import contextlib
import logging as stdlib_logging
import os
import signal
import sys
import time

from src.plugin_runtime.local_sdk import activate_local_sdk_import_path

activate_local_sdk_import_path()

from src.common.logger import get_console_handler, get_logger, initialize_logging
from src.plugin_runtime import (
    ENV_BLOCKED_PLUGIN_REASONS,
    ENV_EXTERNAL_PLUGIN_IDS,
    ENV_HOST_VERSION,
    ENV_IPC_ADDRESS,
    ENV_PLUGIN_DIRS,
    ENV_PLUGIN_TYPE_FILTER,
    ENV_RUNNER_GROUP,
    ENV_SESSION_TOKEN,
    ENV_TRUSTED_PLUGIN_DIRS,
)
from src.plugin_runtime.protocol.envelope import (
    Envelope,
    RunnerReadyPayload,
)
from src.plugin_runtime.protocol.errors import ErrorCode
from src.plugin_runtime.runner.log_handler import RunnerIPCLogHandler
from src.plugin_runtime.runner.plugin_loader import PluginCandidate, PluginLoader, PluginMeta
from src.plugin_runtime.runner.plugin_paths import PluginPaths, build_plugin_paths
from src.plugin_runtime.runner.rpc_client import RPCClient
from src.plugin_runtime.runner.runner_config import PluginRunnerConfigMixin
from src.plugin_runtime.runner.runner_handlers import PluginRunnerHandlersMixin
from src.plugin_runtime.runner.runner_lifecycle import PluginRunnerLifecycleMixin
from src.plugin_runtime.runner.runner_runtime import PluginRunnerRuntimeMixin
from src.plugin_runtime.runner.runner_types import (
    InFlightRPC,
    PluginActivationStatus,
    _disable_runner_console_logging,
    _install_shutdown_signal_handlers,
)

logger = get_logger("plugin_runtime.runner.main")


class PluginRunner(
    PluginRunnerHandlersMixin,
    PluginRunnerLifecycleMixin,
    PluginRunnerConfigMixin,
    PluginRunnerRuntimeMixin,
):
    """插件 Runner 主类。"""

    def __init__(
        self,
        host_address: str,
        session_token: str,
        plugin_dirs: List[str],
        external_available_plugins: Optional[Dict[str, str]] = None,
        blocked_plugin_reasons: Optional[Dict[str, str]] = None,
        runner_group: str = "unknown",
        plugin_type_filter: str = "",
        trusted_plugin_dirs: Optional[List[str]] = None,
    ) -> None:
        """初始化 Runner。

        Args:
            host_address: Host 的 IPC 地址。
            session_token: 握手用会话令牌。
            plugin_dirs: 当前 Runner 负责扫描的插件目录列表。
            external_available_plugins: 视为已满足的外部依赖插件版本映射。
            blocked_plugin_reasons: 需要拒绝加载的插件及原因映射。
            runner_group: 当前 Runner 所属运行时分组名称。
            plugin_type_filter: manifest plugin_type 过滤模式。
            trusted_plugin_dirs: 过滤模式下始终信任的插件根目录。
        """
        self._host_address: str = host_address
        self._session_token: str = session_token
        self._plugin_dirs: List[str] = plugin_dirs
        self._runner_group: str = str(runner_group or "unknown").strip() or "unknown"
        self._external_available_plugins: Dict[str, str] = {
            str(plugin_id or "").strip(): str(plugin_version or "").strip()
            for plugin_id, plugin_version in (external_available_plugins or {}).items()
            if str(plugin_id or "").strip() and str(plugin_version or "").strip()
        }
        self._blocked_plugin_reasons: Dict[str, str] = {
            str(plugin_id or "").strip(): str(reason or "").strip()
            for plugin_id, reason in (blocked_plugin_reasons or {}).items()
            if str(plugin_id or "").strip() and str(reason or "").strip()
        }

        self._rpc_client: RPCClient = RPCClient(host_address, session_token)
        self._loader: PluginLoader = PluginLoader(
            host_version=os.getenv(ENV_HOST_VERSION, ""),
            plugin_type_filter=plugin_type_filter,
            trusted_plugin_dirs=trusted_plugin_dirs or [],
        )
        self._loader.set_blocked_plugin_reasons(self._blocked_plugin_reasons)
        self._start_time: float = time.monotonic()
        self._shutting_down: bool = False
        self._reload_lock: asyncio.Lock = asyncio.Lock()
        self._inflight_rpcs: Dict[int, InFlightRPC] = {}

        # IPC 日志 Handler：握手成功后安装，将所有 stdlib logging 转发到 Host
        self._log_handler: Optional[RunnerIPCLogHandler] = None
        self._suspended_console_handlers: List[stdlib_logging.Handler] = []

    async def run(self) -> None:
        """运行 Runner 主循环。"""
        # 1. 连接 Host
        logger.info("Runner 启动，连接 Host: {host_address}", host_address=self._host_address)
        ok = await self._rpc_client.connect_and_handshake()
        if not ok:
            logger.error("握手失败，退出")
            return

        # 2. 握手成功后立即安装 IPC 日志 Handler，接管所有 Runner 端日志
        self._install_log_handler()

        # 3. 注册方法处理器
        self._register_handlers()

        # 3. 加载插件
        plugins = self._loader.discover_and_load(
            self._plugin_dirs,
            extra_available=self._external_available_plugins,
        )
        logger.info(f"已加载 {len(plugins)} 个插件")

        # 4. 注入 PluginContext + 调用 on_load 生命周期钩子
        failed_plugin_reasons: Dict[str, str] = dict(self._loader.failed_plugins)
        failed_plugins: Set[str] = set(failed_plugin_reasons)
        inactive_plugins: Set[str] = set()
        available_plugin_versions: Dict[str, str] = dict(self._external_available_plugins)
        for meta in plugins:
            unsatisfied_dependencies = [
                dependency.id
                for dependency in meta.manifest.plugin_dependencies
                if dependency.id not in available_plugin_versions
                or not self._loader.manifest_validator.is_plugin_dependency_satisfied(
                    dependency,
                    available_plugin_versions[dependency.id],
                )
            ]
            if unsatisfied_dependencies:
                if any(dependency_id in inactive_plugins for dependency_id in unsatisfied_dependencies):
                    logger.info(
                        f"插件 {meta.plugin_id} 依赖的插件当前未激活，跳过本次启动: {', '.join(unsatisfied_dependencies)}"
                    )
                    inactive_plugins.add(meta.plugin_id)
                    continue
                failed_plugins.add(meta.plugin_id)
                failed_plugin_reasons[meta.plugin_id] = f"依赖未满足: {', '.join(unsatisfied_dependencies)}"
                continue

            activation_status = await self._activate_plugin(meta)
            if activation_status == PluginActivationStatus.LOADED:
                available_plugin_versions[meta.plugin_id] = meta.version
                continue
            if activation_status == PluginActivationStatus.INACTIVE:
                inactive_plugins.add(meta.plugin_id)
                continue
            failed_plugins.add(meta.plugin_id)
            failed_plugin_reasons[meta.plugin_id] = "插件初始化失败"

        successful_plugins = [
            meta.plugin_id
            for meta in plugins
            if meta.plugin_id not in failed_plugins and meta.plugin_id not in inactive_plugins
        ]
        await self._notify_ready(
            successful_plugins,
            sorted(failed_plugins),
            sorted(inactive_plugins),
            failed_plugin_reasons,
        )

        # 5. 等待直到收到关停信号
        with contextlib.suppress(asyncio.CancelledError):
            while not self._shutting_down:
                await asyncio.sleep(1.0)

        # 6. 卸载 IPC 日志 Handler 并刷空剩余缓冲，然后断开连接
        logger.info("Runner 开始关停")
        await self._uninstall_log_handler()
        await self._rpc_client.disconnect()
        logger.info("Runner 已退出")



async def _async_main() -> None:
    """异步主入口"""
    blocked_plugin_reasons_raw = os.environ.get(ENV_BLOCKED_PLUGIN_REASONS, "")
    host_address = os.environ.pop(ENV_IPC_ADDRESS, "")
    external_plugin_ids_raw = os.environ.get(ENV_EXTERNAL_PLUGIN_IDS, "")
    session_token = os.environ.pop(ENV_SESSION_TOKEN, "")
    plugin_dirs_str = os.environ.get(ENV_PLUGIN_DIRS, "")
    plugin_type_filter = os.environ.get(ENV_PLUGIN_TYPE_FILTER, "")
    runner_group = os.environ.get(ENV_RUNNER_GROUP, "unknown")
    trusted_plugin_dirs_str = os.environ.get(ENV_TRUSTED_PLUGIN_DIRS, "")

    if not host_address or not session_token:
        logger.error("缺少必要的环境变量: {ENV_IPC_ADDRESS}, {ENV_SESSION_TOKEN}", ENV_IPC_ADDRESS=ENV_IPC_ADDRESS, ENV_SESSION_TOKEN=ENV_SESSION_TOKEN)
        sys.exit(1)

    plugin_dirs = [d for d in plugin_dirs_str.split(os.pathsep) if d]
    trusted_plugin_dirs = [d for d in trusted_plugin_dirs_str.split(os.pathsep) if d]
    try:
        external_plugin_ids = json.loads(external_plugin_ids_raw) if external_plugin_ids_raw else {}
    except json.JSONDecodeError:
        logger.warning("解析外部依赖插件版本映射失败，已回退为空映射")
        external_plugin_ids = {}
    if not isinstance(external_plugin_ids, dict):
        logger.warning("外部依赖插件版本映射格式非法，已回退为空映射")
        external_plugin_ids = {}

    try:
        blocked_plugin_reasons = json.loads(blocked_plugin_reasons_raw) if blocked_plugin_reasons_raw else {}
    except json.JSONDecodeError:
        logger.warning("解析阻止加载插件原因映射失败，已回退为空映射")
        blocked_plugin_reasons = {}
    if not isinstance(blocked_plugin_reasons, dict):
        logger.warning("阻止加载插件原因映射格式非法，已回退为空映射")
        blocked_plugin_reasons = {}

    runner_kwargs: Dict[str, Any] = {
        "external_available_plugins": {
            str(plugin_id): str(plugin_version) for plugin_id, plugin_version in external_plugin_ids.items()
        }
    }
    if blocked_plugin_reasons:
        runner_kwargs["blocked_plugin_reasons"] = {
            str(plugin_id): str(reason) for plugin_id, reason in blocked_plugin_reasons.items()
        }

    runner = PluginRunner(
        host_address,
        session_token,
        plugin_dirs,
        runner_group=runner_group,
        plugin_type_filter=plugin_type_filter,
        trusted_plugin_dirs=trusted_plugin_dirs,
        **runner_kwargs,
    )
    await runner._write_debug_event(
        "runner_started",
        {
            "debug_file": str(runner._debug_file_path()),
        },
    )

    # 注册信号处理
    def _mark_runner_shutting_down() -> None:
        """标记 Runner 即将进入关停流程。"""
        runner._shutting_down = True

    _install_shutdown_signal_handlers(_mark_runner_shutting_down)

    await runner.run()


def main() -> None:
    """进程入口（python -m src.plugin_runtime.runner.runner_main）"""
    initialize_logging(verbose=False)
    _disable_runner_console_logging()
    asyncio.run(_async_main())


if __name__ == "__main__":
    main()

