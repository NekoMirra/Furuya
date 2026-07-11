"""插件 Runner 监督器门面。"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple
import asyncio
import contextlib
import json
import os
import sys
import time

from src.common.logger import get_logger
from src.common.shutdown import is_shutdown_requested
from src.config.config import global_config
from src.platform_io import (
    AdapterIdentity,
    DriverKind,
    InboundMessageEnvelope,
    RouteBinding,
    RouteKey,
    get_adapter_policy_manager,
    get_platform_io_manager,
)
from src.platform_io.drivers import PluginPlatformDriver
from src.platform_io.route_key_factory import RouteKeyFactory
from src.plugin_runtime import (
    ENV_BLOCKED_PLUGIN_REASONS,
    ENV_EXTERNAL_PLUGIN_IDS,
    ENV_HOST_VERSION,
    ENV_IPC_ADDRESS,
    ENV_LOCAL_PLUGIN_SDK_PATH,
    ENV_PLUGIN_DIRS,
    ENV_PLUGIN_TYPE_FILTER,
    ENV_RUNNER_GROUP,
    ENV_SESSION_TOKEN,
    ENV_TRUSTED_PLUGIN_DIRS,
    detect_host_application_version,
)
from src.plugin_runtime.local_sdk import build_pythonpath_with_local_sdk
from src.plugin_runtime.protocol.envelope import (
    BootstrapPluginPayload,
    ConfigReloadScope,
    ConfigUpdatedPayload,
    Envelope,
    HealthPayload,
    InspectPluginConfigPayload,
    InspectPluginConfigResultPayload,
    LLMProviderInvokePayload,
    MessageGatewayStateUpdatePayload,
    MessageGatewayStateUpdateResultPayload,
    ReceiveExternalMessageResultPayload,
    RegisterPluginPayload,
    ReloadPluginResultPayload,
    ReloadPluginsPayload,
    ReloadPluginsResultPayload,
    RouteMessagePayload,
    RunnerReadyPayload,
    ShutdownPayload,
    UnregisterPluginPayload,
    ValidatePluginConfigPayload,
    ValidatePluginConfigResultPayload,
)
from src.plugin_runtime.protocol.codec import MsgPackCodec
from src.plugin_runtime.protocol.errors import ErrorCode, RPCError
from src.plugin_runtime.transport.factory import create_transport_server

from .authorization import AuthorizationManager
from .api_registry import APIRegistry
from .capability_service import CapabilityService
from .component_registry import ComponentRegistry
from .event_dispatcher import EventDispatcher
from .hook_dispatcher import HookDispatchResult, HookDispatcher
from .hook_spec_registry import HookSpecRegistry
from .logger_bridge import RunnerLogBridge
from .message_gateway import MessageGateway
from .rpc_server import RPCServer
from .supervisor_gateway import SupervisorGatewayMixin
from .supervisor_lifecycle import SupervisorLifecycleMixin
from .supervisor_plugins import SupervisorPluginsMixin
from .supervisor_state import _MessageGatewayRuntimeState

if TYPE_CHECKING:
    from src.chat.message_receive.message import SessionMessage

logger = get_logger("plugin_runtime.host.runner_manager")

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_RUNNER_DEBUG_FILE_PATH = _PROJECT_ROOT / "logs" / "plugin_runtime_debug" / "runner_rpc_debug.jsonl"
_ADAPTER_PLUGIN_TYPE = "adapter"


class PluginRunnerSupervisor(
    SupervisorGatewayMixin,
    SupervisorPluginsMixin,
    SupervisorLifecycleMixin,
):
    """插件 Runner 监督器。"""

    def __init__(
        self,
        plugin_dirs: Optional[List[Path]] = None,
        group_name: str = "third_party",
        hook_spec_registry: Optional[HookSpecRegistry] = None,
        socket_path: Optional[str] = None,
        plugin_type_filter: str = "",
        trusted_plugin_dirs: Optional[List[Path]] = None,
        health_check_interval_sec: Optional[float] = None,
        max_restart_attempts: Optional[int] = None,
        runner_spawn_timeout_sec: Optional[float] = None,
    ) -> None:
        """初始化 Supervisor。

        Args:
            plugin_dirs: 由当前 Runner 负责加载的插件目录列表。
            group_name: 当前 Supervisor 所属运行时分组名称。
            hook_spec_registry: 可选的共享 Hook 规格注册中心。
            socket_path: 自定义 IPC 地址；留空时由传输层自动生成。
            plugin_type_filter: Runner 侧插件类型过滤模式。
            trusted_plugin_dirs: 在过滤模式下始终由当前 Runner 加载的插件根目录。
            health_check_interval_sec: 健康检查间隔，单位秒。
            max_restart_attempts: 自动重启 Runner 的最大次数。
            runner_spawn_timeout_sec: 等待 Runner 建连并就绪的超时时间，单位秒。
        """
        runtime_config = global_config.plugin_runtime
        self._group_name: str = str(group_name or "third_party").strip() or "third_party"
        self._plugin_dirs: List[Path] = plugin_dirs or []
        self._plugin_type_filter: str = str(plugin_type_filter or "").strip()
        self._trusted_plugin_dirs: List[Path] = trusted_plugin_dirs or []
        self._host_version: str = detect_host_application_version(_PROJECT_ROOT)
        self._health_interval: float = health_check_interval_sec or runtime_config.health_check_interval_sec or 30.0
        self._runner_spawn_timeout: float = runner_spawn_timeout_sec or runtime_config.runner_spawn_timeout_sec or 30.0
        self._max_restart_attempts: int = max_restart_attempts or runtime_config.max_restart_attempts or 3

        self._transport = create_transport_server(socket_path=socket_path)
        self._authorization = AuthorizationManager()
        self._capability_service = CapabilityService(self._authorization)
        self._api_registry = APIRegistry()
        self._component_registry = ComponentRegistry(hook_spec_registry=hook_spec_registry)
        self._event_dispatcher = EventDispatcher(self._component_registry)
        self._hook_dispatcher = HookDispatcher(
            lambda: [self],
            hook_spec_registry=hook_spec_registry,
        )
        self._message_gateway = MessageGateway(self._component_registry)
        self._log_bridge = RunnerLogBridge()

        codec = MsgPackCodec()
        self._rpc_server = RPCServer(transport=self._transport, codec=codec, host_version=self._host_version)

        self._runner_process: Optional[asyncio.subprocess.Process] = None
        self._registered_plugins: Dict[str, RegisterPluginPayload] = {}
        self._message_gateway_states: Dict[str, Dict[str, _MessageGatewayRuntimeState]] = {}
        self._external_available_plugins: Dict[str, str] = {}
        self._blocked_plugin_reasons: Dict[str, str] = {}
        self._runner_ready_events: asyncio.Event = asyncio.Event()
        self._runner_ready_payloads: RunnerReadyPayload = RunnerReadyPayload()
        self._health_task: Optional[asyncio.Task[None]] = None
        self._stderr_drain_task: Optional[asyncio.Task[None]] = None
        self._restart_count: int = 0
        self._running: bool = False

        self._register_internal_methods()

    @property
    def authorization_manager(self) -> AuthorizationManager:
        """返回授权管理器。"""
        return self._authorization

    @property
    def group_name(self) -> str:
        """返回当前 Supervisor 的运行时分组名称。"""

        return self._group_name

    @property
    def capability_service(self) -> CapabilityService:
        """返回能力服务。"""
        return self._capability_service

    @property
    def api_registry(self) -> APIRegistry:
        """返回 API 专用注册表。"""
        return self._api_registry

    @property
    def component_registry(self) -> ComponentRegistry:
        """返回组件注册表。"""
        return self._component_registry

    @property
    def event_dispatcher(self) -> EventDispatcher:
        """返回事件分发器。"""
        return self._event_dispatcher

    @property
    def hook_dispatcher(self) -> HookDispatcher:
        """返回 Hook 分发器。"""
        return self._hook_dispatcher

    @property
    def message_gateway(self) -> MessageGateway:
        """返回消息网关。"""
        return self._message_gateway

    @property
    def rpc_server(self) -> RPCServer:
        """返回底层 RPC 服务端。"""
        return self._rpc_server

    def _ensure_accepting_runner_rpc(self) -> None:
        """确保当前 Supervisor 仍可接受新的 Runner RPC。"""

        if not self._running or is_shutdown_requested():
            raise RPCError(ErrorCode.E_SHUTTING_DOWN, "插件运行时正在关停，已拒绝新的 Runner RPC")



PluginSupervisor = PluginRunnerSupervisor
