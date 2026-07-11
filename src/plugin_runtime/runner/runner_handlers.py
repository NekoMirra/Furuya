"""PluginRunner Host 请求处理方法 mixin。"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Set, Tuple, cast
import asyncio
import contextlib
import inspect
import time

from src.common.logger import get_logger
from src.plugin_runtime.protocol.envelope import (
    ConfigUpdatedPayload,
    Envelope,
    HealthPayload,
    RunnerReadyPayload,
    InspectPluginConfigPayload,
    InspectPluginConfigResultPayload,
    InvokePayload,
    InvokeResultPayload,
    LLMProviderInvokePayload,
    ReloadPluginPayload,
    ReloadPluginResultPayload,
    ReloadPluginsPayload,
    ReloadPluginsResultPayload,
    ValidatePluginConfigPayload,
    ValidatePluginConfigResultPayload,
)
from src.plugin_runtime.protocol.errors import ErrorCode
from src.plugin_runtime.runner.rpc_client import RPCClient

from .runner_types import PluginActivationStatus, _PLUGIN_ALLOWED_RAW_HOST_METHODS

logger = get_logger("plugin_runtime.runner.main")


class PluginRunnerHandlersMixin:
    """处理 Host 下发的 invoke / config / reload 请求。"""

    async def _notify_ready(
        self,
        loaded_plugins: List[str],
        failed_plugins: List[str],
        inactive_plugins: List[str],
        failed_plugin_reasons: Dict[str, str] | None = None,
    ) -> None:
        """通知 Host 当前 Runner 已完成插件初始化。

        Args:
            loaded_plugins: 成功初始化的插件列表。
            failed_plugins: 初始化失败的插件列表。
            inactive_plugins: 因禁用或依赖不可用而未激活的插件列表。
            failed_plugin_reasons: 初始化失败的插件及原因。
        """
        payload = RunnerReadyPayload(
            loaded_plugins=loaded_plugins,
            failed_plugins=failed_plugins,
            failed_plugin_reasons=failed_plugin_reasons or {},
            inactive_plugins=inactive_plugins,
        )
        await self._rpc_client.send_request(
            "runner.ready",
            payload=payload.model_dump(),
            timeout_ms=10000,
        )

    async def _handle_invoke(self, envelope: Envelope) -> Envelope:
        """处理组件调用请求"""
        try:
            invoke = InvokePayload.model_validate(envelope.payload)
        except Exception as e:
            return envelope.make_error_response(ErrorCode.E_BAD_PAYLOAD.value, str(e))

        plugin_id = envelope.plugin_id
        meta = self._loader.get_plugin(plugin_id)
        if meta is None:
            return envelope.make_error_response(
                ErrorCode.E_PLUGIN_NOT_FOUND.value,
                f"插件 {plugin_id} 未加载",
            )

        component_name = invoke.component_name
        handler_method = self._resolve_component_handler(meta, component_name)
        inflight = self._start_inflight_rpc(envelope, component_name)

        try:
            # 回退: 旧版 LegacyPluginAdapter 通过 invoke_component 统一桥接
            if (handler_method is None or not callable(handler_method)) and hasattr(meta.instance, "invoke_component"):
                try:
                    result = await self._invoke_plugin_callable(
                        meta.instance.invoke_component,
                        component_name,
                        **invoke.args,
                    )
                    resp_payload = InvokeResultPayload(success=True, result=result)
                    return envelope.make_response(payload=resp_payload.model_dump())
                except Exception as e:
                    logger.error("插件 {plugin_id} 组件 {component_name} (legacy) 执行异常: {e}", plugin_id=plugin_id, component_name=component_name, e=e, exc_info=True)
                    resp_payload = InvokeResultPayload(success=False, result=str(e))
                    return envelope.make_response(payload=resp_payload.model_dump())

            if handler_method is None or not callable(handler_method):
                return envelope.make_error_response(
                    ErrorCode.E_METHOD_NOT_ALLOWED.value,
                    f"插件 {plugin_id} 无组件: {component_name}",
                )

            try:
                result = await self._invoke_plugin_callable(handler_method, **invoke.args)
                resp_payload = InvokeResultPayload(success=True, result=result)
                return envelope.make_response(payload=resp_payload.model_dump())
            except Exception as e:
                logger.error("插件 {plugin_id} 组件 {component_name} 执行异常: {e}", plugin_id=plugin_id, component_name=component_name, e=e, exc_info=True)
                resp_payload = InvokeResultPayload(success=False, result=str(e))
                return envelope.make_response(payload=resp_payload.model_dump())
        finally:
            self._finish_inflight_rpc(inflight)

    async def _handle_llm_provider_invoke(self, envelope: Envelope) -> Envelope:
        """处理 LLM Provider 调用请求。

        Args:
            envelope: RPC 请求信封。

        Returns:
            Envelope: 标准化后的 Provider 调用结果。
        """
        try:
            invoke = LLMProviderInvokePayload.model_validate(envelope.payload)
        except Exception as exc:
            return envelope.make_error_response(ErrorCode.E_BAD_PAYLOAD.value, str(exc))

        plugin_id = envelope.plugin_id
        meta = self._loader.get_plugin(plugin_id)
        if meta is None:
            return envelope.make_error_response(
                ErrorCode.E_PLUGIN_NOT_FOUND.value,
                f"插件 {plugin_id} 未加载",
            )

        handler_name = meta.llm_provider_handlers.get(invoke.client_type, "")
        handler_method = getattr(meta.instance, handler_name, None) if handler_name else None
        if handler_method is None or not callable(handler_method):
            return envelope.make_error_response(
                ErrorCode.E_METHOD_NOT_ALLOWED.value,
                f"插件 {plugin_id} 未注册 LLM Provider: {invoke.client_type}",
            )

        inflight = self._start_inflight_rpc(envelope, f"llm_provider:{invoke.client_type}")
        try:
            result = await self._invoke_plugin_callable(
                handler_method,
                operation=invoke.operation,
                request=invoke.request,
            )
            resp_payload = InvokeResultPayload(success=True, result=result)
            return envelope.make_response(payload=resp_payload.model_dump())
        except Exception as exc:
            logger.error(
                f"插件 {plugin_id} LLM Provider {invoke.client_type} 执行异常: {exc}",
                exc_info=True,
            )
            resp_payload = InvokeResultPayload(success=False, result=str(exc))
            return envelope.make_response(payload=resp_payload.model_dump())
        finally:
            self._finish_inflight_rpc(inflight)

    async def _handle_event_invoke(self, envelope: Envelope) -> Envelope:
        """处理 EventHandler 调用请求

        与通用 invoke 不同，会将返回值规范化为
        {success, continue_processing, modified_message, custom_result} 格式，
        使 EventDispatcher 可直接从 payload 顶层读取这些字段。
        """
        try:
            invoke = InvokePayload.model_validate(envelope.payload)
        except Exception as e:
            return envelope.make_error_response(ErrorCode.E_BAD_PAYLOAD.value, str(e))

        plugin_id = envelope.plugin_id
        meta = self._loader.get_plugin(plugin_id)
        if meta is None:
            return envelope.make_error_response(
                ErrorCode.E_PLUGIN_NOT_FOUND.value,
                f"插件 {plugin_id} 未加载",
            )

        component_name = invoke.component_name
        handler_method = self._resolve_component_handler(meta, component_name)

        if handler_method is None or not callable(handler_method):
            return envelope.make_error_response(
                ErrorCode.E_METHOD_NOT_ALLOWED.value,
                f"插件 {plugin_id} 无组件: {component_name}",
            )

        inflight = self._start_inflight_rpc(envelope, component_name)
        try:
            raw = await self._invoke_plugin_callable(handler_method, **invoke.args)

            # 规范化返回值：将 EventHandler 返回展平到 payload 顶层
            if raw is None:
                result = {"success": True, "continue_processing": True}
            elif isinstance(raw, dict):
                result = {
                    "success": True,
                    # 兼容 guide.md 中文档的 {"blocked": True} 写法
                    "continue_processing": not raw.get("blocked", False)
                    if "blocked" in raw
                    else raw.get("continue_processing", True),
                    "modified_message": raw.get("modified_message"),
                    "custom_result": raw.get("custom_result"),
                }
            else:
                result = {"success": True, "continue_processing": True, "custom_result": raw}

            return envelope.make_response(payload=result)
        except Exception as e:
            logger.error("插件 {plugin_id} event_handler {component_name} 执行异常: {e}", plugin_id=plugin_id, component_name=component_name, e=e, exc_info=True)
            return envelope.make_response(payload={"success": False, "continue_processing": True})
        finally:
            self._finish_inflight_rpc(inflight)

    async def _handle_hook_invoke(self, envelope: Envelope) -> Envelope:
        """处理 HookHandler 调用请求。

        Args:
            envelope: RPC 请求信封。

        Returns:
            Envelope: 标准化后的 Hook 调用结果。
        """
        try:
            invoke = InvokePayload.model_validate(envelope.payload)
        except Exception as exc:
            return envelope.make_error_response(ErrorCode.E_BAD_PAYLOAD.value, str(exc))

        plugin_id = envelope.plugin_id
        meta = self._loader.get_plugin(plugin_id)
        if meta is None:
            return envelope.make_error_response(
                ErrorCode.E_PLUGIN_NOT_FOUND.value,
                f"插件 {plugin_id} 未加载",
            )

        component_name = invoke.component_name
        handler_method = self._resolve_component_handler(meta, component_name)
        if handler_method is None or not callable(handler_method):
            return envelope.make_error_response(
                ErrorCode.E_METHOD_NOT_ALLOWED.value,
                f"插件 {plugin_id} 无组件: {component_name}",
            )

        inflight = self._start_inflight_rpc(envelope, component_name)
        try:
            try:
                raw = await self._invoke_plugin_callable(handler_method, **invoke.args)
            except Exception as exc:
                logger.error("插件 {plugin_id} hook_handler {component_name} 执行异常: {exc}", plugin_id=plugin_id, component_name=component_name, exc=exc, exc_info=True)
                return envelope.make_response(
                    payload={
                        "success": False,
                        "action": "continue",
                        "error_message": str(exc),
                    }
                )

            if raw is None:
                result = {"success": True, "action": "continue"}
            elif isinstance(raw, dict):
                result = {
                    "success": True,
                    "action": str(raw.get("action", "continue") or "continue").strip().lower() or "continue",
                    "modified_kwargs": raw.get("modified_kwargs"),
                    "custom_result": raw.get("custom_result"),
                }
            else:
                result = {"success": True, "action": "continue", "custom_result": raw}

            return envelope.make_response(payload=result)
        finally:
            self._finish_inflight_rpc(inflight)

    async def _handle_health(self, envelope: Envelope) -> Envelope:
        """处理健康检查"""
        inflight = self._inflight_snapshot()
        await self._write_debug_event(
            "runner_health_received",
            {
                "request_id": envelope.request_id,
                "inflight_count": len(inflight),
                "max_inflight_duration_ms": int(inflight[0].get("duration_ms", 0)) if inflight else 0,
            },
        )
        await self._dump_inflight_debug("health_check", min_duration_ms=5000)
        uptime_ms = int((time.monotonic() - self._start_time) * 1000)
        health = HealthPayload(
            healthy=True,
            loaded_plugins=self._loader.list_plugins(),
            uptime_ms=uptime_ms,
        )
        return envelope.make_response(payload=health.model_dump())

    async def _handle_prepare_shutdown(self, envelope: Envelope) -> Envelope:
        """处理准备关停"""
        logger.info("收到 prepare_shutdown 信号")
        await self._dump_inflight_debug("prepare_shutdown")
        return envelope.make_response(payload={"acknowledged": True})

    async def _handle_shutdown(self, envelope: Envelope) -> Envelope:
        """处理关停 — 调用所有插件的 on_unload 后退出"""
        logger.info("收到 shutdown 信号，开始调用 on_unload")
        await self._dump_inflight_debug("shutdown")
        for plugin_id in list(self._loader.list_plugins()):
            meta = self._loader.get_plugin(plugin_id)
            if meta is not None:
                await self._unload_plugin(meta, reason="runner_shutdown")
        self._shutting_down = True
        return envelope.make_response(payload={"acknowledged": True})

    async def _handle_config_updated(self, envelope: Envelope) -> Envelope:
        """处理配置更新事件。"""
        try:
            payload = ConfigUpdatedPayload.model_validate(envelope.payload)
        except Exception as exc:
            return envelope.make_error_response(ErrorCode.E_BAD_PAYLOAD.value, str(exc))

        plugin_id = envelope.plugin_id
        if meta := self._loader.get_plugin(plugin_id):
            inflight = self._start_inflight_rpc(envelope, "on_config_update")
            try:
                config_scope = payload.config_scope.value
                if config_scope == "self":
                    self._apply_plugin_config(meta, config_data=payload.config_data)
                if not hasattr(meta.instance, "on_config_update"):
                    raise AttributeError("插件缺少 on_config_update() 实现")

                await self._invoke_plugin_callable(
                    meta.instance.on_config_update,
                    config_scope,
                    payload.config_data,
                    payload.config_version,
                )
            except Exception as e:
                logger.error("插件 {plugin_id} 配置更新失败: {e}", plugin_id=plugin_id, e=e)
                return envelope.make_error_response(ErrorCode.E_UNKNOWN.value, str(e))
            finally:
                self._finish_inflight_rpc(inflight)
        return envelope.make_response(payload={"acknowledged": True})

    async def _handle_inspect_plugin_config(self, envelope: Envelope) -> Envelope:
        """处理插件配置元数据解析请求。

        Args:
            envelope: RPC 请求信封。

        Returns:
            Envelope: RPC 响应信封。
        """

        try:
            payload = InspectPluginConfigPayload.model_validate(envelope.payload)
        except Exception as exc:
            return envelope.make_error_response(ErrorCode.E_BAD_PAYLOAD.value, str(exc))

        plugin_id = envelope.plugin_id
        meta, is_temporary_meta, error_message = self._resolve_plugin_meta_for_config_request(plugin_id)
        if meta is None:
            return envelope.make_error_response(
                ErrorCode.E_PLUGIN_NOT_FOUND.value,
                error_message or f"未找到插件: {plugin_id}",
            )

        try:
            result = self._inspect_plugin_config(
                meta,
                config_data=payload.config_data,
                use_provided_config=payload.use_provided_config,
                suppress_errors=payload.use_provided_config,
                enforce_version=not payload.use_provided_config,
            )
        except Exception as exc:
            return envelope.make_error_response(ErrorCode.E_BAD_PAYLOAD.value, str(exc))
        finally:
            if is_temporary_meta:
                self._loader.purge_plugin_modules(plugin_id, meta.plugin_dir)

        return envelope.make_response(payload=result.model_dump())

    async def _handle_validate_plugin_config(self, envelope: Envelope) -> Envelope:
        """处理插件配置校验请求。

        Args:
            envelope: RPC 请求信封。

        Returns:
            Envelope: RPC 响应信封。
        """

        try:
            payload = ValidatePluginConfigPayload.model_validate(envelope.payload)
        except Exception as exc:
            return envelope.make_error_response(ErrorCode.E_BAD_PAYLOAD.value, str(exc))

        plugin_id = envelope.plugin_id
        meta, is_temporary_meta, error_message = self._resolve_plugin_meta_for_config_request(plugin_id)
        if meta is None:
            return envelope.make_error_response(
                ErrorCode.E_PLUGIN_NOT_FOUND.value,
                error_message or f"未找到插件: {plugin_id}",
            )

        try:
            inspection_result = self._inspect_plugin_config(
                meta,
                config_data=payload.config_data,
                use_provided_config=True,
                suppress_errors=False,
                enforce_version=True,
            )
        except Exception as exc:
            return envelope.make_error_response(ErrorCode.E_BAD_PAYLOAD.value, str(exc))
        finally:
            if is_temporary_meta:
                self._loader.purge_plugin_modules(plugin_id, meta.plugin_dir)

        result = ValidatePluginConfigResultPayload(
            success=True,
            normalized_config=inspection_result.normalized_config,
            changed=inspection_result.changed,
        )
        return envelope.make_response(payload=result.model_dump())

    async def _handle_reload_plugin(self, envelope: Envelope) -> Envelope:
        """处理按插件 ID 的精确重载请求。

        Args:
            envelope: RPC 请求信封。

        Returns:
            Envelope: 结构化重载结果。
        """
        try:
            payload = ReloadPluginPayload.model_validate(envelope.payload)
        except Exception as exc:
            return envelope.make_error_response(ErrorCode.E_BAD_PAYLOAD.value, str(exc))

        if self._reload_lock.locked():
            return envelope.make_error_response(
                ErrorCode.E_RELOAD_IN_PROGRESS.value,
                f"插件 {payload.plugin_id} 重载请求被拒绝：已有重载任务正在执行",
            )

        async with self._reload_lock:
            result = await self._reload_plugin_by_id(
                payload.plugin_id,
                payload.reason,
                external_available_plugins=dict(payload.external_available_plugins),
            )
            return envelope.make_response(payload=result.model_dump())

    async def _handle_reload_plugins(self, envelope: Envelope) -> Envelope:
        """处理批量插件重载请求。"""

        try:
            payload = ReloadPluginsPayload.model_validate(envelope.payload)
        except Exception as exc:
            return envelope.make_error_response(ErrorCode.E_BAD_PAYLOAD.value, str(exc))

        if self._reload_lock.locked():
            requested_plugin_ids = ", ".join(self._normalize_requested_plugin_ids(payload.plugin_ids)) or "<empty>"
            return envelope.make_error_response(
                ErrorCode.E_RELOAD_IN_PROGRESS.value,
                f"插件 {requested_plugin_ids} 批量重载请求被拒绝：已有重载任务正在执行",
            )

        async with self._reload_lock:
            result = await self._reload_plugins_by_ids(
                list(payload.plugin_ids),
                payload.reason,
                external_available_plugins=dict(payload.external_available_plugins),
            )
            return envelope.make_response(payload=result.model_dump())

    def request_capability(self) -> RPCClient:
        """获取 RPC 客户端（供 SDK 使用，发起能力调用）"""
        return self._rpc_client

