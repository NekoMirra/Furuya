"""PluginRunner 运行时上下文、调试与调用辅助 mixin。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, cast
import asyncio
import contextlib
import inspect
import json
import logging as stdlib_logging
import os
import time

from src.common.logger import get_console_handler, get_logger
from src.plugin_runtime.protocol.envelope import Envelope
from src.plugin_runtime.runner.log_handler import RunnerIPCLogHandler
from src.plugin_runtime.runner.plugin_paths import PluginPaths, build_plugin_paths

from .runner_types import (
    InFlightRPC,
    _ConfigAwarePlugin,
    _ContextAwarePlugin,
    _PLUGIN_ALLOWED_RAW_HOST_METHODS,
    _PROJECT_ROOT,
    _RUNNER_DEBUG_FILE_PATH,
)

logger = get_logger("plugin_runtime.runner.main")


class PluginRunnerRuntimeMixin:
    """日志、调试、上下文注入与通用调用辅助。"""

    def _install_log_handler(self) -> None:
        """握手完成后将 RunnerIPCLogHandler 安装到 logging.root。

        安装后，Runner 进程内所有 stdlib logging 调用（含 structlog 透传的）
        均会通过 IPC 转发到 Host，由 Host 的 RunnerLogBridge 重放到主进程 Logger。
        """
        loop = asyncio.get_running_loop()
        handler = RunnerIPCLogHandler()
        handler.start(self._rpc_client, loop)
        self._suspend_console_handlers()
        stdlib_logging.root.addHandler(handler)
        self._log_handler = handler
        logger.debug(
            "RunnerIPCLogHandler \u5df2\u5b89\u88c3\uff0c\u63d2\u4ef6\u65e5\u5fd7\u5c06\u901a\u8fc7 IPC \u8f6c\u53d1\u5230\u4e3b\u8fdb\u7a0b"
        )

    async def _uninstall_log_handler(self) -> None:
        """关停前从 logging.root 移除 Handler 并刷空缓冲。

        必须在 disconnect() 之前调用，确保最后一批日志能正常发送。
        """
        if self._log_handler is None:
            return
        stdlib_logging.root.removeHandler(self._log_handler)
        await self._log_handler.stop()
        self._log_handler = None
        self._restore_console_handlers()
        logger.debug("RunnerIPCLogHandler \u5df2\u5378\u8f7d")

    def _suspend_console_handlers(self) -> None:
        """暂停 Runner 的控制台输出，避免与 IPC 转发重复。"""
        if self._suspended_console_handlers:
            return

        for handler in list(stdlib_logging.root.handlers):
            if isinstance(handler, stdlib_logging.StreamHandler):
                stdlib_logging.root.removeHandler(handler)
                self._suspended_console_handlers.append(handler)

    def _restore_console_handlers(self) -> None:
        """恢复此前暂停的控制台输出。"""
        if not self._suspended_console_handlers:
            return

        for handler in self._suspended_console_handlers:
            if handler not in stdlib_logging.root.handlers:
                stdlib_logging.root.addHandler(handler)
        self._suspended_console_handlers.clear()

    @staticmethod
    def _debug_file_path() -> Path:
        """返回独立的 Runner RPC 诊断文件路径。"""

        return _RUNNER_DEBUG_FILE_PATH.resolve()

    @staticmethod
    def _summarize_envelope_payload(payload: Any) -> Dict[str, Any]:
        """提取 RPC payload 的轻量摘要，避免把完整消息内容写入诊断文件。"""

        if not isinstance(payload, dict):
            return {"payload_type": type(payload).__name__}

        summary: Dict[str, Any] = {"payload_keys": sorted(str(key) for key in payload.keys())}
        component_name = str(payload.get("component_name") or "").strip()
        if component_name:
            summary["component_name"] = component_name

        args = payload.get("args")
        if isinstance(args, dict):
            summary["args_keys"] = sorted(str(key) for key in args.keys())
            summary["args_count"] = len(args)
        if client_type := str(payload.get("client_type") or "").strip():
            summary["client_type"] = client_type
        if operation := str(payload.get("operation") or "").strip():
            summary["operation"] = operation
        return summary

    def _write_debug_event_sync(self, event: str, payload: Dict[str, Any]) -> None:
        """把 Runner 诊断事件追加到独立 JSONL 文件。"""

        record = {
            "event": event,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
            "timestamp_epoch": time.time(),
            "pid": os.getpid(),
            "runner_group": self._runner_group,
            "plugin_dirs": list(self._plugin_dirs),
            **payload,
        }
        try:
            debug_file = self._debug_file_path()
            debug_file.parent.mkdir(parents=True, exist_ok=True)
            with open(debug_file, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
        except Exception as exc:
            logger.warning("写入 Runner RPC 诊断文件失败: {exc}", exc=exc)

    async def _write_debug_event(self, event: str, payload: Dict[str, Any]) -> None:
        """异步追加 Runner 诊断事件，避免诊断文件 IO 阻塞事件循环。"""

        await asyncio.to_thread(self._write_debug_event_sync, event, payload)

    def _schedule_debug_event(self, event: str, payload: Dict[str, Any]) -> None:
        """调度一次诊断事件写入。"""

        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self._write_debug_event(event, payload))
        except RuntimeError:
            self._write_debug_event_sync(event, payload)

    def _start_inflight_rpc(self, envelope: Envelope, component_name: str = "") -> InFlightRPC:
        """登记一个正在执行的 Host -> Runner RPC。"""

        record = InFlightRPC(
            request_id=envelope.request_id,
            method=str(envelope.method or ""),
            plugin_id=str(envelope.plugin_id or ""),
            component_name=str(component_name or "").strip(),
            timeout_ms=int(envelope.timeout_ms or 0),
            started_at_epoch=time.time(),
            started_at_monotonic=time.monotonic(),
            payload_summary=self._summarize_envelope_payload(envelope.payload),
        )
        self._inflight_rpcs[record.request_id] = record
        return record

    def _finish_inflight_rpc(self, record: InFlightRPC) -> None:
        """注销已完成 RPC，并在超出 RPC timeout 时写诊断记录。"""

        self._inflight_rpcs.pop(record.request_id, None)
        duration_ms = int((time.monotonic() - record.started_at_monotonic) * 1000)
        timeout_ms = max(record.timeout_ms, 1)
        if duration_ms <= timeout_ms:
            return

        self._schedule_debug_event(
            "rpc_completed_after_timeout",
            {
                "request": self._inflight_record_to_dict(record),
                "duration_ms": duration_ms,
            },
        )

    def _inflight_record_to_dict(self, record: InFlightRPC) -> Dict[str, Any]:
        """序列化单个 in-flight RPC 记录。"""

        return {
            "request_id": record.request_id,
            "method": record.method,
            "plugin_id": record.plugin_id,
            "component_name": record.component_name,
            "timeout_ms": record.timeout_ms,
            "started_at_epoch": record.started_at_epoch,
            "duration_ms": int((time.monotonic() - record.started_at_monotonic) * 1000),
            "payload_summary": dict(record.payload_summary),
        }

    def _inflight_snapshot(self, min_duration_ms: int = 0) -> List[Dict[str, Any]]:
        """返回当前未完成 RPC 调用快照。"""

        records = [
            self._inflight_record_to_dict(record)
            for record in self._inflight_rpcs.values()
            if int((time.monotonic() - record.started_at_monotonic) * 1000) >= min_duration_ms
        ]
        records.sort(key=lambda item: int(item.get("duration_ms", 0)), reverse=True)
        return records

    async def _dump_inflight_debug(self, reason: str, *, min_duration_ms: int = 0) -> None:
        """将当前未完成 RPC 快照写入独立诊断文件。"""

        snapshot = self._inflight_snapshot(min_duration_ms=min_duration_ms)
        if not snapshot:
            return
        await self._write_debug_event(
            "inflight_rpc_snapshot",
            {
                "reason": reason,
                "inflight_count": len(snapshot),
                "inflight": snapshot,
            },
        )

    async def _invoke_plugin_callable(self, handler_method: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """调用插件函数；同步函数放到线程中执行，避免阻塞 Runner 事件循环。"""

        if inspect.iscoroutinefunction(handler_method):
            return await handler_method(*args, **kwargs)

        result = await asyncio.to_thread(handler_method, *args, **kwargs)
        if inspect.isawaitable(result):
            return await result
        return result

    def _inject_context(self, plugin_id: str, instance: object, plugin_dir: Optional[str] = None) -> None:
        """为插件实例创建并注入 PluginContext。

        对新版 MaiBotPlugin（具有 _set_context 方法）：创建 PluginContext 并注入。
        对旧版 LegacyPluginAdapter（具有 _set_context 方法，由兼容代理封装）：同上。
        """
        if not hasattr(instance, "_set_context"):
            return

        try:
            from maibot_sdk.context import PluginContext
        except ImportError:
            logger.warning("maibot_sdk 不可用，无法为插件 {plugin_id} 创建 PluginContext", plugin_id=plugin_id)
            return

        rpc_client = self._rpc_client
        bound_plugin_id = plugin_id

        async def _rpc_call(
            method: str,
            plugin_id: str = "",
            payload: Optional[Dict[str, Any]] = None,
            timeout_ms: Optional[int] = None,
        ) -> Any:
            """桥接 PluginContext 的原始 RPC 调用到 Host。

            无论调用方传入何种 plugin_id，实际发往 Host 的 plugin_id
            始终绑定为当前插件实例，避免伪造其他插件身份申请能力。
            """
            if plugin_id and plugin_id != bound_plugin_id:
                logger.warning("插件 {bound_plugin_id} 尝试以 {plugin_id} 身份发起 RPC，已强制绑定回自身身份", bound_plugin_id=bound_plugin_id, plugin_id=plugin_id)
            normalized_method = str(method or "").strip()
            if normalized_method not in _PLUGIN_ALLOWED_RAW_HOST_METHODS:
                raise PermissionError(
                    f"插件 {bound_plugin_id} 不允许直接调用 Host 原始 RPC 方法: {normalized_method or '<empty>'}"
                )
            request_payload = dict(payload or {})
            if timeout_ms is None and normalized_method == "cap.call":
                capability_name = str(request_payload.get("capability") or "").strip()
                cap_args = request_payload.get("args")
                if isinstance(cap_args, dict):
                    if "rpc_timeout_ms" in cap_args:
                        timeout_ms = cap_args.pop("rpc_timeout_ms")
                    elif "_timeout_ms" in cap_args:
                        timeout_ms = cap_args.pop("_timeout_ms")
                    # 旧版 render.html2png 使用 timeout_ms 表示渲染业务超时，不能按 RPC 超时移除。
                    elif capability_name != "render.html2png" and "timeout_ms" in cap_args:
                        timeout_ms = cap_args.pop("timeout_ms")

            request_timeout_ms = 30000
            if timeout_ms is not None:
                try:
                    request_timeout_ms = int(timeout_ms)
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"RPC timeout_ms 无效: {timeout_ms}") from exc
                if request_timeout_ms <= 0:
                    raise ValueError(f"RPC timeout_ms 必须大于 0: {timeout_ms}")

            resp = await rpc_client.send_request(
                method=normalized_method,
                plugin_id=bound_plugin_id,
                payload=request_payload,
                timeout_ms=request_timeout_ms,
            )
            if resp.error:
                raise RuntimeError(resp.error.get("message", "能力调用失败"))
            if normalized_method == "cap.call" and isinstance(resp.payload, dict) and "result" in resp.payload:
                return resp.payload.get("result")
            return resp.payload

        plugin_paths = build_plugin_paths(plugin_id, _PROJECT_ROOT)
        ctx = self._create_plugin_context(
            PluginContext,
            plugin_id=plugin_id,
            rpc_call=_rpc_call,
            plugin_paths=plugin_paths,
        )
        self._warn_legacy_plugin_data_dir(plugin_id, plugin_dir, plugin_paths.data_dir)
        self._ensure_context_llm_helpers(ctx)
        cast(_ContextAwarePlugin, instance)._set_context(ctx)
        logger.debug("已为插件 {plugin_id} 注入 PluginContext", plugin_id=plugin_id)

    @staticmethod
    def _create_plugin_context(
        context_class: Any,
        *,
        plugin_id: str,
        rpc_call: Callable[..., Any],
        plugin_paths: PluginPaths,
    ) -> Any:
        """创建 PluginContext，并兼容尚未正式支持 paths 参数的 SDK。"""

        context_signature = inspect.signature(context_class)
        if "paths" in context_signature.parameters:
            return context_class(plugin_id=plugin_id, rpc_call=rpc_call, paths=plugin_paths)

        ctx = context_class(plugin_id=plugin_id, rpc_call=rpc_call)
        ctx.paths = plugin_paths
        return ctx

    @staticmethod
    def _warn_legacy_plugin_data_dir(plugin_id: str, plugin_dir: Optional[str], data_dir: Path) -> None:
        """提示插件作者迁移旧式源码目录 data。"""

        if not plugin_dir:
            return

        legacy_data_dir = Path(plugin_dir) / "data"
        if not legacy_data_dir.exists():
            return

        logger.warning(
            f"插件 {plugin_id} 检测到旧式数据目录 {legacy_data_dir}，"
            f"建议迁移到统一持久化目录 {data_dir}"
        )

    @staticmethod
    def _ensure_context_llm_helpers(ctx: Any) -> None:
        """为旧版 SDK 的 LLM 代理补齐新增便捷方法。"""

        llm_proxy = getattr(ctx, "llm", None)
        if llm_proxy is None:
            return

        if not hasattr(llm_proxy, "embed"):
            async def _embed(
                text: str | None = None,
                texts: List[str] | None = None,
                task_name: str = "",
                model: str = "",
                model_name: str = "",
                max_concurrent: int | None = None,
                **kwargs: Any,
            ) -> Any:
                payload: Dict[str, Any] = dict(kwargs)
                if text is not None:
                    payload["text"] = text
                if texts is not None:
                    payload["texts"] = texts
                if task_name:
                    payload["task_name"] = task_name
                if model:
                    payload["model"] = model
                if model_name:
                    payload["model_name"] = model_name
                if max_concurrent is not None:
                    payload["max_concurrent"] = max_concurrent
                return await ctx.call_capability("llm.embed", **payload)

            llm_proxy.embed = _embed

        if hasattr(llm_proxy, "transcribe_audio"):
            return

        async def _transcribe_audio(
            audio_base64: str = "",
            voice_base64: str = "",
            task_name: str = "voice",
            model: str = "",
            model_name: str = "",
            **kwargs: Any,
        ) -> Any:
            payload: Dict[str, Any] = dict(kwargs)
            if audio_base64:
                payload["audio_base64"] = audio_base64
            if voice_base64:
                payload["voice_base64"] = voice_base64
            if task_name:
                payload["task_name"] = task_name
            if model:
                payload["model"] = model
            if model_name:
                payload["model_name"] = model_name
            return await ctx.call_capability("llm.transcribe_audio", **payload)

        llm_proxy.transcribe_audio = _transcribe_audio

