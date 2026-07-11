"""PluginRunnerSupervisor 进程生命周期 mixin。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional
import asyncio
import contextlib
import json
import os
import sys
import time

from src.common.logger import get_logger
from src.common.shutdown import is_shutdown_requested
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
from src.plugin_runtime.protocol.codec import MsgPackCodec
from src.plugin_runtime.protocol.envelope import (
    BootstrapPluginPayload,
    Envelope,
    HealthPayload,
    RegisterPluginPayload,
    RunnerReadyPayload,
    ShutdownPayload,
)
from src.plugin_runtime.protocol.errors import ErrorCode, RPCError
from src.plugin_runtime.transport.factory import create_transport_server

from .logger_bridge import RunnerLogBridge

logger = get_logger("plugin_runtime.host.runner_manager")

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_RUNNER_DEBUG_FILE_PATH = _PROJECT_ROOT / "logs" / "plugin_runtime_debug" / "runner_rpc_debug.jsonl"


class SupervisorLifecycleMixin:
    """Runner 子进程启动、健康检查与关闭。"""

    def _debug_file_path() -> Path:
        """返回插件运行时独立诊断文件路径。"""

        return _RUNNER_DEBUG_FILE_PATH.resolve()

    def _write_debug_event_sync(self, event: str, payload: Dict[str, Any]) -> None:
        """将 Host 侧插件运行时诊断事件写入独立 JSONL 文件。"""

        record = {
            "event": event,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
            "timestamp_epoch": time.time(),
            "pid": os.getpid(),
            "supervisor_group": self._group_name,
            **payload,
        }
        try:
            debug_file = self._debug_file_path()
            debug_file.parent.mkdir(parents=True, exist_ok=True)
            with open(debug_file, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
        except Exception as exc:
            logger.warning("写入插件运行时 Host 诊断文件失败: {exc}", exc=exc)

    async def _write_debug_event(self, event: str, payload: Dict[str, Any]) -> None:
        """异步写入 Host 侧插件运行时诊断事件。"""

        await asyncio.to_thread(self._write_debug_event_sync, event, payload)

    async def start(self) -> None:
        """启动 Supervisor。"""
        if self._running:
            logger.warning("PluginRunnerSupervisor 已在运行，跳过重复启动")
            return

        self._running = True
        self._restart_count = 0
        self._clear_runner_state()

        try:
            await self._rpc_server.start()
            await self._spawn_runner()

            try:
                await self._wait_for_runner_connection(timeout_sec=self._runner_spawn_timeout)
                await self._wait_for_runner_ready(timeout_sec=self._runner_spawn_timeout)
            except TimeoutError:
                if not self._rpc_server.is_connected:
                    logger.warning("Runner 未在限定时间内完成连接，后续操作可能失败")
                else:
                    logger.warning("Runner 未在限定时间内完成初始化，后续操作可能失败")
        except Exception:
            await self._shutdown_runner(reason="startup_failed")
            await self._rpc_server.stop()
            self._clear_runner_state()
            self._running = False
            raise

        self._health_task = asyncio.create_task(self._health_check_loop(), name="PluginRunnerSupervisor.health")
        logger.info("PluginRunnerSupervisor 已启动")

    async def stop(self) -> None:
        """停止 Supervisor。"""
        if not self._running:
            return

        self._running = False
        self._rpc_server.abort_pending_requests("PluginRunnerSupervisor 正在停止")

        if self._health_task is not None:
            self._health_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._health_task
            self._health_task = None

        await self._event_dispatcher.stop()
        await self._hook_dispatcher.stop()
        await self._shutdown_runner(reason="host_stop")
        await self._rpc_server.stop()
        self._clear_runner_state()

        logger.info("PluginRunnerSupervisor 已停止")

    async def _wait_for_runner_connection(self, timeout_sec: float) -> None:
        """等待 Runner 建立 RPC 连接。

        Args:
            timeout_sec: 超时时间，单位秒。

        Raises:
            TimeoutError: 在超时时间内 Runner 未完成连接。
        """

        async def wait_for_connection() -> None:
            """轮询等待 RPC 连接建立。"""
            while True:
                if self._rpc_server.is_connected:
                    return

                if not self._running:
                    raise RuntimeError("Supervisor 已停止，等待 Runner 连接已取消")

                if failure_reason := self._get_runner_startup_failure_reason():
                    raise RuntimeError(f"等待 Runner 连接失败: {failure_reason}")

                await asyncio.sleep(0.1)

        try:
            await asyncio.wait_for(wait_for_connection(), timeout=timeout_sec)
            logger.info("Runner 已连接到 RPC Server")
        except asyncio.TimeoutError as exc:
            raise TimeoutError(f"等待 Runner 连接超时（{timeout_sec}s）") from exc

    async def _wait_for_runner_ready(self, timeout_sec: float = 30.0) -> RunnerReadyPayload:
        """等待 Runner 完成启动初始化。

        Args:
            timeout_sec: 超时时间，单位秒。

        Returns:
            RunnerReadyPayload: Runner 上报的就绪信息。

        Raises:
            TimeoutError: 在超时时间内 Runner 未完成初始化。
        """

        async def wait_for_ready() -> RunnerReadyPayload:
            """轮询等待 Runner 上报就绪。"""
            while True:
                if self._runner_ready_events.is_set():
                    return self._runner_ready_payloads

                if not self._running:
                    raise RuntimeError("Supervisor 已停止，等待 Runner 就绪已取消")

                if failure_reason := self._get_runner_startup_failure_reason():
                    raise RuntimeError(f"等待 Runner 就绪失败: {failure_reason}")

                if not self._rpc_server.is_connected:
                    raise RuntimeError("等待 Runner 就绪失败: Runner RPC 连接已断开")

                await asyncio.sleep(0.1)

        try:
            payload = await asyncio.wait_for(wait_for_ready(), timeout=timeout_sec)
            logger.info("Runner 已完成初始化并上报就绪")
            return payload
        except asyncio.TimeoutError as exc:
            raise TimeoutError(f"等待 Runner 就绪超时（{timeout_sec}s）") from exc

    def _register_internal_methods(self) -> None:
        """注册 Host 侧内部 RPC 方法。"""
        self._rpc_server.register_method("cap.call", self._capability_service.handle_capability_request)
        self._rpc_server.register_method("host.route_message", self._handle_route_message)
        self._rpc_server.register_method("host.update_message_gateway_state", self._handle_update_message_gateway_state)
        self._rpc_server.register_method("plugin.bootstrap", self._handle_bootstrap_plugin)
        self._rpc_server.register_method("plugin.register_components", self._handle_register_plugin)
        self._rpc_server.register_method("plugin.register_plugin", self._handle_register_plugin)
        self._rpc_server.register_method("plugin.unregister", self._handle_unregister_plugin)
        self._rpc_server.register_method("runner.log_batch", self._log_bridge.handle_log_batch)
        self._rpc_server.register_method("runner.ready", self._handle_runner_ready)

    @staticmethod
    def _build_granted_capabilities(payload: BootstrapPluginPayload | RegisterPluginPayload) -> List[str]:
        """规范化插件声明的能力列表。"""

        return [
            str(capability or "").strip()
            for capability in payload.capabilities_required
            if str(capability or "").strip()
        ]

    async def _handle_runner_ready(self, envelope: Envelope) -> Envelope:
        """处理 Runner 就绪通知。

        Args:
            envelope: RPC 请求信封。

        Returns:
            Envelope: RPC 响应信封。
        """
        try:
            payload = RunnerReadyPayload.model_validate(envelope.payload)
        except Exception as exc:
            return envelope.make_error_response(ErrorCode.E_BAD_PAYLOAD.value, str(exc))

        self._runner_ready_payloads = payload
        if payload.failed_plugins:
            failed_details = [
                f"{plugin_id}: {payload.failed_plugin_reasons.get(plugin_id, '未知原因')}"
                for plugin_id in payload.failed_plugins
            ]
            logger.error(f"插件注册失败: {'; '.join(failed_details)}")
        if payload.inactive_plugins:
            logger.warning(f"插件未激活: {', '.join(payload.inactive_plugins)}")
        logger.info(
            "Runner 插件初始化完成: "
            f"loaded={len(payload.loaded_plugins)} failed={len(payload.failed_plugins)} inactive={len(payload.inactive_plugins)}"
        )
        self._runner_ready_events.set()
        return envelope.make_response(payload={"accepted": True})

    def _build_runner_environment(self) -> Dict[str, str]:
        """构建拉起 Runner 所需的环境变量。

        Returns:
            Dict[str, str]: 传递给 Runner 进程的环境变量映射。
        """
        return {
            ENV_BLOCKED_PLUGIN_REASONS: json.dumps(self._blocked_plugin_reasons, ensure_ascii=False),
            ENV_EXTERNAL_PLUGIN_IDS: json.dumps(self._external_available_plugins, ensure_ascii=False),
            ENV_HOST_VERSION: self._host_version,
            ENV_IPC_ADDRESS: self._transport.get_address(),
            ENV_PLUGIN_DIRS: os.pathsep.join(str(path) for path in self._plugin_dirs),
            ENV_PLUGIN_TYPE_FILTER: self._plugin_type_filter,
            ENV_RUNNER_GROUP: self._group_name,
            ENV_SESSION_TOKEN: self._rpc_server.session_token,
            ENV_TRUSTED_PLUGIN_DIRS: os.pathsep.join(str(path) for path in self._trusted_plugin_dirs),
        }

    async def _spawn_runner(self) -> None:
        """拉起 Runner 子进程。"""
        if self._runner_process is not None and self._runner_process.returncode is None:
            logger.warning("Runner 已在运行，跳过重复拉起")
            return

        self._clear_runner_state()

        env = os.environ.copy()
        env.update(self._build_runner_environment())
        local_sdk_pythonpath = build_pythonpath_with_local_sdk(env)
        if local_sdk_pythonpath is not None:
            env["PYTHONPATH"] = local_sdk_pythonpath
            logger.info(f"Runner 将优先使用本地插件 SDK: {env.get(ENV_LOCAL_PLUGIN_SDK_PATH)}")

        self._runner_process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "src.plugin_runtime.runner.runner_main",
            env=env,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )

        if self._runner_process.stderr is not None:
            self._stderr_drain_task = asyncio.create_task(
                self._drain_runner_stderr(self._runner_process.stderr),
                name="PluginRunnerSupervisor.stderr",
            )

        logger.info("Runner 已拉起，pid={runner_process_pid}", runner_process_pid=self._runner_process.pid)

    async def _drain_runner_stderr(self, stream: asyncio.StreamReader) -> None:
        """持续排空 Runner 的 stderr。

        Args:
            stream: Runner 的 stderr 流。
        """
        try:
            while True:
                line = await stream.readline()
                if not line:
                    return
                if message := line.decode("utf-8", errors="replace").rstrip():
                    logger.warning("[runner-stderr] {message}", message=message)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("排空 Runner stderr 失败: {exc}", exc=exc)

    async def _shutdown_runner(self, reason: str = "normal") -> None:
        """优雅关闭 Runner 子进程。

        Args:
            reason: 关停原因。
        """
        process = self._runner_process
        if process is None:
            return

        shutdown_requested = is_shutdown_requested()
        drain_timeout_ms = 1500 if shutdown_requested else ShutdownPayload().drain_timeout_ms
        terminate_timeout_sec = 2.0 if shutdown_requested else 5.0
        kill_timeout_sec = 1.0 if shutdown_requested else 5.0
        payload = ShutdownPayload(reason=reason, drain_timeout_ms=drain_timeout_ms)
        logger.info("准备关闭 Runner: reason={reason}", reason=reason)

        if process.returncode is None and self._rpc_server.is_connected:
            try:
                await self._rpc_server.send_request(
                    "plugin.prepare_shutdown",
                    payload=payload.model_dump(),
                    timeout_ms=payload.drain_timeout_ms,
                )
            except Exception as exc:
                logger.warning("Runner prepare_shutdown 请求失败: reason={reason} error={exc}", reason=reason, exc=exc)
                await self._write_debug_event(
                    "host_prepare_shutdown_failed",
                    {
                        "reason": reason,
                        "error": str(exc),
                        "pending_requests": self._rpc_server.get_pending_request_snapshot(),
                    },
                )
            try:
                await self._rpc_server.send_request(
                    "plugin.shutdown",
                    payload=payload.model_dump(),
                    timeout_ms=payload.drain_timeout_ms,
                )
            except Exception as exc:
                logger.warning("Runner shutdown 请求失败: reason={reason} error={exc}", reason=reason, exc=exc)
                await self._write_debug_event(
                    "host_shutdown_failed",
                    {
                        "reason": reason,
                        "error": str(exc),
                        "pending_requests": self._rpc_server.get_pending_request_snapshot(),
                    },
                )

        if process.returncode is None:
            try:
                await asyncio.wait_for(process.wait(), timeout=max(payload.drain_timeout_ms / 1000.0, 1.0))
            except asyncio.TimeoutError:
                logger.warning("Runner 优雅退出超时，尝试 terminate")
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), timeout=terminate_timeout_sec)
                except asyncio.TimeoutError:
                    logger.warning("Runner terminate 超时，尝试 kill")
                    process.kill()
                    with contextlib.suppress(Exception):
                        await asyncio.wait_for(process.wait(), timeout=kill_timeout_sec)

        self._runner_process = None

        if self._stderr_drain_task is not None:
            self._stderr_drain_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._stderr_drain_task
            self._stderr_drain_task = None

        for plugin_id in list(self._message_gateway_states.keys()):
            await self._unregister_all_message_gateway_drivers_for_plugin(plugin_id)
        self._clear_runner_state()

    async def _health_check_loop(self) -> None:
        """周期性检查 Runner 健康状态，并在必要时重启。"""
        timeout_ms = max(int(self._health_interval * 1000), 1000)

        while self._running:
            try:
                await asyncio.sleep(self._health_interval)
            except asyncio.CancelledError:
                return

            if not self._running:
                return
            if is_shutdown_requested():
                return

            process = self._runner_process
            if process is None or process.returncode is not None:
                reason = "runner_process_exited" if process is not None else "runner_process_missing"
                restarted = await self._restart_runner(reason=reason)
                if not restarted:
                    if self._should_keep_health_loop_after_restart_failure():
                        continue
                    return
                continue

            try:
                response = await self._rpc_server.send_request("plugin.health", timeout_ms=timeout_ms)
                health = HealthPayload.model_validate(response.payload)
                if not health.healthy:
                    restarted = await self._restart_runner(reason="health_check_unhealthy")
                    if not restarted:
                        if self._should_keep_health_loop_after_restart_failure():
                            continue
                        return
            except asyncio.CancelledError:
                return
            except (RPCError, Exception) as exc:
                logger.warning("Runner 健康检查失败: {exc}", exc=exc)
                await self._write_debug_event(
                    "host_health_check_failed",
                    {
                        "reason": "health_check_failed",
                        "error": str(exc),
                        "pending_requests": self._rpc_server.get_pending_request_snapshot(),
                    },
                )
                restarted = await self._restart_runner(reason="health_check_failed")
                if not restarted:
                    if self._should_keep_health_loop_after_restart_failure():
                        continue
                    return

    def _should_keep_health_loop_after_restart_failure(self) -> bool:
        """判断重启失败后健康检查循环是否应继续等待下一次尝试。"""
        if not self._running or is_shutdown_requested():
            return False
        if self._restart_count >= self._max_restart_attempts:
            return False
        logger.warning(
            "Runner 本次重启未成功，将等待下一轮健康检查继续尝试: attempts=%s/%s",
            self._restart_count,
            self._max_restart_attempts,
        )
        return True

    async def _restart_runner(self, reason: str) -> bool:
        """在 Runner 异常时执行整进程级重启。

        Args:
            reason: 触发重启的原因。

        Returns:
            bool: 是否重启成功。
        """
        if not self._running:
            return False
        if is_shutdown_requested():
            logger.info("已进入关停流程，跳过 Runner 自动重启: reason={reason}", reason=reason)
            return False

        if self._restart_count >= self._max_restart_attempts:
            logger.error("Runner 自动重启次数已达上限，停止重启。reason={reason}", reason=reason)
            return False

        self._restart_count += 1
        logger.warning("准备重启 Runner，第 {restart_count} 次，reason={reason}", restart_count=self._restart_count, reason=reason)

        await self._shutdown_runner(reason=reason)
        if is_shutdown_requested():
            logger.info("关停流程已开始，取消 Runner 重启: reason={reason}", reason=reason)
            return False

        try:
            await self._spawn_runner()
            await self._wait_for_runner_connection(timeout_sec=self._runner_spawn_timeout)
            await self._wait_for_runner_ready(timeout_sec=self._runner_spawn_timeout)
        except Exception as exc:
            await self._shutdown_runner(reason="restart_failed")
            logger.error("Runner 重启失败: {exc}", exc=exc, exc_info=True)
            return False

        self._restart_count = 0
        logger.info("Runner 已成功重启")
        return True

    def _clear_runner_state(self) -> None:
        """清理当前 Runner 对应的 Host 侧注册状态。"""
        if any(registration.llm_providers for registration in self._registered_plugins.values()):
            from src.llm_models.model_client.base_client import client_registry

            for plugin_id, registration in list(self._registered_plugins.items()):
                if registration.llm_providers:
                    client_registry.unregister_plugin_providers(plugin_id)
        self._authorization.clear()
        self._api_registry.clear()
        self._component_registry.clear()
        self._registered_plugins.clear()
        self._message_gateway_states.clear()
        self._runner_ready_events = asyncio.Event()
        self._runner_ready_payloads = RunnerReadyPayload()
        self._rpc_server.clear_handshake_state()

    def _get_runner_startup_failure_reason(self) -> Optional[str]:
        """获取 Runner 在启动阶段已经暴露出的失败原因。

        Returns:
            Optional[str]: 若已检测到失败则返回失败原因，否则返回 ``None``。
        """
        if handshake_reason := self._rpc_server.last_handshake_rejection_reason:
            return f"握手被拒绝: {handshake_reason}"

        process = self._runner_process
        if process is None:
            return "Runner 进程不存在"

        if process.returncode is not None:
            return f"Runner 进程已退出，退出码 {process.returncode}"

        return None

