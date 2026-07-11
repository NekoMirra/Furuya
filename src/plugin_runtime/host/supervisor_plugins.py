"""PluginRunnerSupervisor 插件注册与重载 mixin。"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple
import asyncio
import time

from src.common.logger import get_logger
from src.plugin_runtime.host.hook_dispatcher import HookDispatchResult
from src.common.shutdown import is_shutdown_requested
from src.config.config import global_config
from src.plugin_runtime.protocol.envelope import (
    BootstrapPluginPayload,
    LLMProviderInvokePayload,
    ConfigReloadScope,
    ConfigUpdatedPayload,
    Envelope,
    InspectPluginConfigPayload,
    InspectPluginConfigResultPayload,
    RegisterPluginPayload,
    ReloadPluginResultPayload,
    ReloadPluginsPayload,
    ReloadPluginsResultPayload,
    RunnerReadyPayload,
    UnregisterPluginPayload,
    ValidatePluginConfigPayload,
    ValidatePluginConfigResultPayload,
)
from src.plugin_runtime.protocol.errors import ErrorCode, RPCError

logger = get_logger("plugin_runtime.host.runner_manager")


class SupervisorPluginsMixin:
    """插件状态查询、重载与 Host 侧注册处理。"""

    def set_external_available_plugins(self, plugin_versions: Dict[str, str]) -> None:
        """设置当前 Runner 启动/重载时可视为已满足的外部依赖版本映射。

        Args:
            plugin_versions: 外部插件版本映射，键为插件 ID，值为插件版本。
        """
        self._external_available_plugins = {
            str(plugin_id or "").strip(): str(plugin_version or "").strip()
            for plugin_id, plugin_version in plugin_versions.items()
            if str(plugin_id or "").strip() and str(plugin_version or "").strip()
        }

    def get_loaded_plugin_ids(self) -> List[str]:
        """返回当前 Supervisor 已注册的插件 ID 列表。"""

        return sorted(self._registered_plugins.keys())

    def get_loaded_plugin_versions(self) -> Dict[str, str]:
        """返回当前 Supervisor 已注册插件的版本映射。

        Returns:
            Dict[str, str]: 已注册插件版本映射，键为插件 ID，值为插件版本。
        """
        return {plugin_id: registration.plugin_version for plugin_id, registration in self._registered_plugins.items()}

    def get_plugin_load_statuses(self) -> Dict[str, str]:
        """返回 Runner 最近一次上报的插件加载状态。"""

        statuses: Dict[str, str] = {}
        for plugin_id in self._runner_ready_payloads.loaded_plugins:
            statuses[plugin_id] = "success"
        for plugin_id in self._runner_ready_payloads.failed_plugins:
            statuses[plugin_id] = "failed"
        for plugin_id in self._runner_ready_payloads.inactive_plugins:
            statuses.setdefault(plugin_id, "inactive")
        for plugin_id in self._registered_plugins:
            statuses[plugin_id] = "success"
        return statuses

    def get_plugin_load_failure_reasons(self) -> Dict[str, str]:
        """返回 Runner 最近一次上报的插件加载失败原因。"""

        reasons = {
            str(plugin_id or "").strip(): str(reason or "").strip()
            for plugin_id, reason in self._runner_ready_payloads.failed_plugin_reasons.items()
            if str(plugin_id or "").strip() and str(reason or "").strip()
        }
        for plugin_id in self._runner_ready_payloads.failed_plugins:
            reasons.setdefault(plugin_id, "插件初始化失败")
        return reasons

    def _apply_plugin_reload_result(
        self,
        reloaded_plugins: List[str],
        inactive_plugins: List[str],
        failed_plugins: Dict[str, str],
    ) -> None:
        """把插件重载结果合并到最近一次加载状态中。"""

        loaded_set = set(self._runner_ready_payloads.loaded_plugins)
        failed_set = set(self._runner_ready_payloads.failed_plugins)
        inactive_set = set(self._runner_ready_payloads.inactive_plugins)
        failure_reasons = dict(self._runner_ready_payloads.failed_plugin_reasons)

        for plugin_id in reloaded_plugins:
            loaded_set.add(plugin_id)
            failed_set.discard(plugin_id)
            inactive_set.discard(plugin_id)
            failure_reasons.pop(plugin_id, None)

        for plugin_id in inactive_plugins:
            inactive_set.add(plugin_id)
            loaded_set.discard(plugin_id)
            failed_set.discard(plugin_id)
            failure_reasons.pop(plugin_id, None)

        for plugin_id, reason in failed_plugins.items():
            failed_set.add(plugin_id)
            loaded_set.discard(plugin_id)
            inactive_set.discard(plugin_id)
            failure_reasons[plugin_id] = str(reason or "").strip() or "插件重载失败"

        self._runner_ready_payloads = RunnerReadyPayload(
            loaded_plugins=sorted(loaded_set),
            failed_plugins=sorted(failed_set),
            failed_plugin_reasons=failure_reasons,
            inactive_plugins=sorted(inactive_set),
        )

    @property
    def is_loading(self) -> bool:
        """返回当前 Runner 是否仍处于插件加载阶段。"""

        return self._running and not self._runner_ready_events.is_set()

    def set_blocked_plugin_reasons(self, blocked_plugin_reasons: Dict[str, str]) -> None:
        """设置当前 Runner 启动时应拒绝加载的插件列表。

        Args:
            blocked_plugin_reasons: 需要拒绝加载的插件及原因映射。
        """

        self._blocked_plugin_reasons = {
            str(plugin_id or "").strip(): str(reason or "").strip()
            for plugin_id, reason in blocked_plugin_reasons.items()
            if str(plugin_id or "").strip() and str(reason or "").strip()
        }

    @staticmethod
    def _normalize_reload_plugin_ids(plugin_ids: Optional[List[str] | str]) -> List[str]:
        """规范化批量重载入参。

        Args:
            plugin_ids: 原始插件 ID 列表或单个插件 ID。

        Returns:
            List[str]: 去重且去空白后的插件 ID 列表。
        """

        raw_plugin_ids: List[str]
        if plugin_ids is None:
            raw_plugin_ids = []
        elif isinstance(plugin_ids, str):
            raw_plugin_ids = [plugin_ids]
        else:
            raw_plugin_ids = list(plugin_ids)

        normalized_plugin_ids: List[str] = []
        seen_plugin_ids: set[str] = set()
        for plugin_id in raw_plugin_ids:
            normalized_plugin_id = str(plugin_id or "").strip()
            if not normalized_plugin_id or normalized_plugin_id in seen_plugin_ids:
                continue
            seen_plugin_ids.add(normalized_plugin_id)
            normalized_plugin_ids.append(normalized_plugin_id)
        return normalized_plugin_ids

    async def dispatch_event(
        self,
        event_type: str,
        message: Optional["SessionMessage"] = None,
        extra_args: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bool, Optional["SessionMessage"]]:
        """分发事件到已注册的事件处理器。

        Args:
            event_type: 事件类型。
            message: 可选的消息对象。
            extra_args: 附加参数。

        Returns:
            Tuple[bool, Optional[SessionMessage]]: 是否继续处理，以及插件可能修改后的消息。
        """
        return await self._event_dispatcher.dispatch_event(event_type, self, message, extra_args)

    async def invoke_hook(self, hook_name: str, **kwargs: Any) -> HookDispatchResult:
        """在当前 Supervisor 内触发一次命名 Hook 调用。

        Args:
            hook_name: 本次触发的 Hook 名称。
            **kwargs: 传递给 Hook 处理器的关键字参数。

        Returns:
            HookDispatchResult: 聚合后的 Hook 调用结果。
        """

        return await self._hook_dispatcher.invoke_hook(hook_name, **kwargs)

    async def send_message_to_external(
        self,
        internal_message: "SessionMessage",
        *,
        enabled_only: bool = True,
        save_to_db: bool = True,
    ) -> bool:
        """通过插件消息网关发送外部消息。

        Args:
            internal_message: 系统内部消息对象。
            enabled_only: 是否仅使用启用的网关组件。
            save_to_db: 发送成功后是否写入数据库。

        Returns:
            bool: 是否发送成功。
        """
        return await self._message_gateway.send_message_to_external(
            internal_message,
            self,
            enabled_only=enabled_only,
            save_to_db=save_to_db,
        )

    async def invoke_plugin(
        self,
        method: str,
        plugin_id: str,
        component_name: str,
        args: Optional[Dict[str, Any]] = None,
        timeout_ms: int = 30000,
    ) -> Envelope:
        """调用 Runner 内的插件组件。

        Args:
            method: RPC 方法名。
            plugin_id: 目标插件 ID。
            component_name: 组件名。
            args: 调用参数。
            timeout_ms: RPC 超时时间，单位毫秒。

        Returns:
            Envelope: RPC 响应信封。
        """
        self._ensure_accepting_runner_rpc()
        return await self._rpc_server.send_request(
            method,
            plugin_id,
            {"component_name": component_name, "args": args or {}},
            timeout_ms,
        )

    async def invoke_llm_provider(
        self,
        plugin_id: str,
        client_type: str,
        operation: str,
        request: Optional[Dict[str, Any]] = None,
        timeout_ms: int = 30000,
    ) -> Envelope:
        """调用插件声明的 LLM Provider。

        Args:
            plugin_id: 目标插件 ID。
            client_type: 目标客户端类型。
            operation: 请求操作类型。
            request: 已序列化的 LLM 请求。
            timeout_ms: RPC 超时时间，单位毫秒。

        Returns:
            Envelope: Runner 返回的响应信封。
        """
        self._ensure_accepting_runner_rpc()
        payload = LLMProviderInvokePayload(
            client_type=client_type,
            operation=operation,
            request=request or {},
        )
        return await self._rpc_server.send_request(
            "plugin.invoke_llm_provider",
            plugin_id=plugin_id,
            payload=payload.model_dump(),
            timeout_ms=timeout_ms,
        )

    async def invoke_api(
        self,
        plugin_id: str,
        component_name: str,
        args: Optional[Dict[str, Any]] = None,
        timeout_ms: int = 30000,
    ) -> Envelope:
        """调用插件声明的 API 方法。

        Args:
            plugin_id: 目标插件 ID。
            component_name: API 组件名称。
            args: 传递给 API 方法的关键字参数。
            timeout_ms: RPC 超时时间，单位毫秒。

        Returns:
            Envelope: Runner 返回的响应信封。
        """

        return await self.invoke_plugin(
            method="plugin.invoke_api",
            plugin_id=plugin_id,
            component_name=component_name,
            args=args,
            timeout_ms=timeout_ms,
        )

    async def reload_plugin(
        self,
        plugin_id: str,
        reason: str = "manual",
        external_available_plugins: Optional[Dict[str, str]] = None,
    ) -> bool:
        """按插件 ID 触发精确重载。

        Args:
            plugin_id: 目标插件 ID。
            reason: 重载原因。
            external_available_plugins: 视为已满足的外部依赖插件版本映射。

        Returns:
            bool: 是否重载成功。
        """
        if is_shutdown_requested():
            logger.info("插件 {plugin_id} 重载请求已跳过：主程序正在关停", plugin_id=plugin_id)
            return False

        try:
            response = await self._rpc_server.send_request(
                "plugin.reload",
                plugin_id=plugin_id,
                payload={
                    "plugin_id": plugin_id,
                    "reason": reason,
                    "external_available_plugins": external_available_plugins or self._external_available_plugins,
                },
                timeout_ms=max(int(self._runner_spawn_timeout * 1000), 10000),
            )
        except Exception as exc:
            logger.error("插件 {plugin_id} 重载请求失败: {exc}", plugin_id=plugin_id, exc=exc)
            return False

        result = ReloadPluginResultPayload.model_validate(response.payload)
        self._apply_plugin_reload_result(
            reloaded_plugins=result.reloaded_plugins,
            inactive_plugins=result.inactive_plugins,
            failed_plugins=result.failed_plugins,
        )
        if not result.success:
            logger.warning("插件 {plugin_id} 重载失败: {result_failed_plugins}", plugin_id=plugin_id, result_failed_plugins=result.failed_plugins)
        return result.success

    async def reload_plugins(
        self,
        plugin_ids: Optional[List[str] | str] = None,
        reason: str = "manual",
        external_available_plugins: Optional[Dict[str, str]] = None,
    ) -> bool:
        """批量重载插件。

        Args:
            plugin_ids: 目标插件 ID 列表；为空时重载当前已注册的全部插件。
            reason: 重载原因。
            external_available_plugins: 视为已满足的外部依赖插件版本映射。

        Returns:
            bool: 是否全部重载成功。
        """
        if is_shutdown_requested():
            logger.info("插件批量重载请求已跳过：主程序正在关停")
            return False

        ordered_plugin_ids = self._normalize_reload_plugin_ids(plugin_ids)
        if not ordered_plugin_ids:
            ordered_plugin_ids = list(self._registered_plugins.keys())
        if not ordered_plugin_ids:
            return True

        if len(ordered_plugin_ids) == 1:
            return await self.reload_plugin(
                plugin_id=ordered_plugin_ids[0],
                reason=reason,
                external_available_plugins=external_available_plugins,
            )

        try:
            response = await self._rpc_server.send_request(
                "plugin.reload_batch",
                payload=ReloadPluginsPayload(
                    plugin_ids=ordered_plugin_ids,
                    reason=reason,
                    external_available_plugins=external_available_plugins or self._external_available_plugins,
                ).model_dump(),
                timeout_ms=max(int(self._runner_spawn_timeout * 1000), 10000),
            )
        except Exception as exc:
            logger.error("插件批量重载请求失败: {exc}", exc=exc)
            return False

        result = ReloadPluginsResultPayload.model_validate(response.payload)
        self._apply_plugin_reload_result(
            reloaded_plugins=result.reloaded_plugins,
            inactive_plugins=result.inactive_plugins,
            failed_plugins=result.failed_plugins,
        )
        if not result.success:
            logger.warning("插件批量重载失败: {result_failed_plugins}", result_failed_plugins=result.failed_plugins)
        return result.success

    async def notify_plugin_config_updated(
        self,
        plugin_id: str,
        config_data: Optional[Dict[str, Any]] = None,
        config_version: str = "",
        config_scope: str | ConfigReloadScope = "self",
    ) -> bool:
        """向 Runner 推送插件配置更新。

        Args:
            plugin_id: 目标插件 ID。
            config_data: 配置内容。
            config_version: 配置版本号。
            config_scope: 配置变更范围。

        Returns:
            bool: 请求是否成功送达并被 Runner 接受。
        """
        if is_shutdown_requested():
            logger.info("插件 {plugin_id} 配置更新通知已跳过：主程序正在关停", plugin_id=plugin_id)
            return False

        try:
            normalized_scope = ConfigReloadScope(config_scope)
        except ValueError:
            logger.warning("插件 {plugin_id} 配置更新通知失败: 非法的 config_scope={config_scope}", plugin_id=plugin_id, config_scope=config_scope)
            return False

        payload = ConfigUpdatedPayload(
            plugin_id=plugin_id,
            config_scope=normalized_scope,
            config_version=config_version,
            config_data=config_data or {},
        )
        try:
            response = await self._rpc_server.send_request(
                "plugin.config_updated",
                plugin_id=plugin_id,
                payload=payload.model_dump(),
                timeout_ms=10000,
            )
        except Exception as exc:
            logger.warning("插件 {plugin_id} 配置更新通知失败: {exc}", plugin_id=plugin_id, exc=exc)
            return False

        return bool(response.payload.get("acknowledged", False))

    async def validate_plugin_config(self, plugin_id: str, config_data: Dict[str, Any]) -> Dict[str, Any]:
        """请求 Runner 使用插件自身配置模型校验配置。

        Args:
            plugin_id: 目标插件 ID。
            config_data: 待校验的配置内容。

        Returns:
            Dict[str, Any]: 插件模型归一化后的配置字典。

        Raises:
            ValueError: 插件拒绝该配置或校验失败时抛出。
        """
        self._ensure_accepting_runner_rpc()

        payload = ValidatePluginConfigPayload(config_data=config_data)
        try:
            response = await self._rpc_server.send_request(
                "plugin.validate_config",
                plugin_id=plugin_id,
                payload=payload.model_dump(),
                timeout_ms=10000,
            )
        except Exception as exc:
            raise ValueError(f"插件配置校验请求失败: {exc}") from exc

        if response.error:
            raise ValueError(str(response.error.get("message", "插件配置校验失败")))

        result = ValidatePluginConfigResultPayload.model_validate(response.payload)
        if not result.success:
            raise ValueError("插件配置校验失败")
        return dict(result.normalized_config)

    async def inspect_plugin_config(
        self,
        plugin_id: str,
        config_data: Optional[Dict[str, Any]] = None,
        *,
        use_provided_config: bool = False,
    ) -> InspectPluginConfigResultPayload:
        """请求 Runner 解析插件配置元数据。

        Args:
            plugin_id: 目标插件 ID。
            config_data: 可选的配置内容。
            use_provided_config: 是否优先使用传入配置而不是磁盘配置。

        Returns:
            InspectPluginConfigResultPayload: 插件配置解析结果。

        Raises:
            ValueError: Runner 无法解析插件或返回了错误响应时抛出。
        """
        self._ensure_accepting_runner_rpc()

        payload = InspectPluginConfigPayload(
            config_data=config_data or {},
            use_provided_config=use_provided_config,
        )
        try:
            response = await self._rpc_server.send_request(
                "plugin.inspect_config",
                plugin_id=plugin_id,
                payload=payload.model_dump(),
                timeout_ms=10000,
            )
        except Exception as exc:
            raise ValueError(f"插件配置解析请求失败: {exc}") from exc

        if response.error:
            raise ValueError(str(response.error.get("message", "插件配置解析失败")))

        result = InspectPluginConfigResultPayload.model_validate(response.payload)
        if not result.success:
            raise ValueError("插件配置解析失败")
        return result

    async def _handle_bootstrap_plugin(self, envelope: Envelope) -> Envelope:
        """处理插件 bootstrap 请求。

        Args:
            envelope: RPC 请求信封。

        Returns:
            Envelope: RPC 响应信封。
        """
        try:
            payload = BootstrapPluginPayload.model_validate(envelope.payload)
        except Exception as exc:
            return envelope.make_error_response(ErrorCode.E_BAD_PAYLOAD.value, str(exc))

        granted_capabilities = self._build_granted_capabilities(payload)
        if granted_capabilities:
            self._authorization.register_plugin(payload.plugin_id, granted_capabilities)
        else:
            self._authorization.revoke_permission_token(payload.plugin_id)

        return envelope.make_response(payload={"accepted": True, "plugin_id": payload.plugin_id})

    async def _handle_register_plugin(self, envelope: Envelope) -> Envelope:
        """处理插件组件注册请求。

        Args:
            envelope: RPC 请求信封。

        Returns:
            Envelope: RPC 响应信封。
        """
        try:
            payload = RegisterPluginPayload.model_validate(envelope.payload)
        except Exception as exc:
            return envelope.make_error_response(ErrorCode.E_BAD_PAYLOAD.value, str(exc))

        granted_capabilities = self._build_granted_capabilities(payload)
        if granted_capabilities:
            self._authorization.register_plugin(payload.plugin_id, granted_capabilities)

        component_declarations = [component.model_dump() for component in payload.components]
        runtime_components, api_components = self._split_component_declarations(component_declarations)
        should_sync_llm_providers = bool(payload.llm_providers) or payload.plugin_id in self._registered_plugins
        if should_sync_llm_providers:
            from src.llm_models.model_client.base_client import client_registry

            try:
                client_registry.validate_plugin_provider_replacement(
                    payload.plugin_id,
                    [provider.client_type for provider in payload.llm_providers],
                )
            except Exception as exc:
                logger.error("插件 {payload_plugin_id} LLM Provider 注册校验失败: {exc}", payload_plugin_id=payload.plugin_id, exc=exc)
                return envelope.make_error_response(
                    ErrorCode.E_BAD_PAYLOAD.value,
                    str(exc),
                    details={
                        "plugin_id": payload.plugin_id,
                        "llm_provider_count": len(payload.llm_providers),
                    },
                )

        try:
            registered_count = self._component_registry.register_plugin_components(
                payload.plugin_id,
                runtime_components,
            )
        except Exception as exc:
            logger.error("插件 {payload_plugin_id} 组件注册失败: {exc}", payload_plugin_id=payload.plugin_id, exc=exc)
            return envelope.make_error_response(
                ErrorCode.E_BAD_PAYLOAD.value,
                str(exc),
                details={
                    "plugin_id": payload.plugin_id,
                    "component_count": len(runtime_components),
                },
            )

        self._api_registry.remove_apis_by_plugin(payload.plugin_id)
        registered_api_count = self._api_registry.register_plugin_apis(payload.plugin_id, api_components)
        await self._unregister_all_message_gateway_drivers_for_plugin(payload.plugin_id)
        if should_sync_llm_providers:
            from src.llm_models.model_client.base_client import ClientProviderRegistration, client_registry
            from src.llm_models.model_client.plugin_client import PluginLLMClient

            client_registry.replace_plugin_providers(
                payload.plugin_id,
                [
                    ClientProviderRegistration(
                        client_type=provider.client_type,
                        factory=lambda api_provider, provider_client_type=provider.client_type: PluginLLMClient(
                            api_provider=api_provider,
                            supervisor=self,
                            plugin_id=payload.plugin_id,
                            client_type=provider_client_type,
                        ),
                        owner_plugin_id=payload.plugin_id,
                        version=provider.version,
                        description=provider.description or provider.name,
                    )
                    for provider in payload.llm_providers
                ],
            )
        self._registered_plugins[payload.plugin_id] = payload
        self._message_gateway_states[payload.plugin_id] = {}

        return envelope.make_response(
            payload={
                "accepted": True,
                "plugin_id": payload.plugin_id,
                "registered_components": registered_count,
                "registered_apis": registered_api_count,
                "message_gateways": len(
                    self._component_registry.get_message_gateways(plugin_id=payload.plugin_id, enabled_only=False)
                ),
                "llm_providers": len(payload.llm_providers),
            }
        )

    async def _handle_unregister_plugin(self, envelope: Envelope) -> Envelope:
        """处理插件注销请求。

        Args:
            envelope: RPC 请求信封。

        Returns:
            Envelope: RPC 响应信封。
        """
        try:
            payload = UnregisterPluginPayload.model_validate(envelope.payload)
        except Exception as exc:
            return envelope.make_error_response(ErrorCode.E_BAD_PAYLOAD.value, str(exc))

        removed_components = self._component_registry.remove_components_by_plugin(payload.plugin_id)
        removed_apis = self._api_registry.remove_apis_by_plugin(payload.plugin_id)
        registration = self._registered_plugins.get(payload.plugin_id)
        removed_llm_providers = 0
        if registration is not None and registration.llm_providers:
            from src.llm_models.model_client.base_client import client_registry

            removed_llm_providers = client_registry.unregister_plugin_providers(payload.plugin_id)
        self._authorization.revoke_permission_token(payload.plugin_id)
        removed_registration = self._registered_plugins.pop(payload.plugin_id, None) is not None
        await self._unregister_all_message_gateway_drivers_for_plugin(payload.plugin_id)
        self._message_gateway_states.pop(payload.plugin_id, None)

        return envelope.make_response(
            payload={
                "accepted": True,
                "plugin_id": payload.plugin_id,
                "reason": payload.reason,
                "removed_components": removed_components,
                "removed_apis": removed_apis,
                "removed_llm_providers": removed_llm_providers,
                "removed_registration": removed_registration,
            }
        )

    @staticmethod
    def _is_api_component(component: Dict[str, Any]) -> bool:
        """判断组件声明是否属于 API。

        Args:
            component: 原始组件声明字典。

        Returns:
            bool: 是否为 API 组件。
        """

        return str(component.get("component_type", "") or "").strip().upper() == "API"

    def _split_component_declarations(
        self,
        components: List[Dict[str, Any]],
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """拆分通用组件声明和 API 声明。

        Args:
            components: Runner 上报的原始组件声明列表。

        Returns:
            Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
                第一个列表为需要进入通用组件表的声明，
                第二个列表为需要进入 API 专用表的声明。
        """

        runtime_components: List[Dict[str, Any]] = []
        api_components: List[Dict[str, Any]] = []
        for component in components:
            if self._is_api_component(component):
                api_components.append(component)
            else:
                runtime_components.append(component)
        return runtime_components, api_components

    def get_config_reload_subscribers(self, scope: str) -> List[str]:
        """返回订阅指定全局配置广播的插件列表。

        Args:
            scope: 配置变更范围，仅支持 ``bot`` 或 ``model``。

        Returns:
            List[str]: 已声明订阅该范围的插件 ID 列表。
        """

        return [
            plugin_id
            for plugin_id, registration in self._registered_plugins.items()
            if scope in registration.config_reload_subscriptions
        ]

