"""PluginRunner 插件生命周期 mixin。"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Set, Tuple, cast

from src.common.logger import get_logger
from src.plugin_runtime.protocol.envelope import (
    BootstrapPluginPayload,
    ComponentDeclaration,
    LLMProviderDeclaration,
    RegisterPluginPayload,
    ReloadPluginPayload,
    ReloadPluginResultPayload,
    ReloadPluginsPayload,
    ReloadPluginsResultPayload,
    UnregisterPluginPayload,
)
from src.plugin_runtime.protocol.errors import ErrorCode
from src.plugin_runtime.runner.plugin_loader import PluginCandidate, PluginMeta
from src.plugin_runtime.runner.plugin_paths import PluginPaths, build_plugin_paths

from .runner_types import PluginActivationStatus, PluginConfigVersionError

logger = get_logger("plugin_runtime.runner.main")


class PluginRunnerLifecycleMixin:
    """插件注册、激活、卸载与重载。"""

    def _register_handlers(self) -> None:
        """注册 Host -> Runner 的方法处理器。"""
        self._rpc_client.register_method("plugin.invoke_command", self._handle_invoke)
        self._rpc_client.register_method("plugin.invoke_action", self._handle_invoke)
        self._rpc_client.register_method("plugin.invoke_api", self._handle_invoke)
        self._rpc_client.register_method("plugin.invoke_tool", self._handle_invoke)
        self._rpc_client.register_method("plugin.invoke_message_gateway", self._handle_invoke)
        self._rpc_client.register_method("plugin.invoke_llm_provider", self._handle_llm_provider_invoke)
        self._rpc_client.register_method("plugin.emit_event", self._handle_event_invoke)
        self._rpc_client.register_method("plugin.invoke_hook", self._handle_hook_invoke)
        self._rpc_client.register_method("plugin.health", self._handle_health)
        self._rpc_client.register_method("plugin.prepare_shutdown", self._handle_prepare_shutdown)
        self._rpc_client.register_method("plugin.shutdown", self._handle_shutdown)
        self._rpc_client.register_method("plugin.config_updated", self._handle_config_updated)
        self._rpc_client.register_method("plugin.inspect_config", self._handle_inspect_plugin_config)
        self._rpc_client.register_method("plugin.validate_config", self._handle_validate_plugin_config)
        self._rpc_client.register_method("plugin.reload", self._handle_reload_plugin)
        self._rpc_client.register_method("plugin.reload_batch", self._handle_reload_plugins)

    @staticmethod
    def _resolve_component_handler_name(meta: PluginMeta, component_name: str) -> str:
        """解析组件名对应的真实处理函数名。

        Args:
            meta: 已加载插件的元数据。
            component_name: Host 侧请求中的组件声明名。

        Returns:
            str: 实际应在插件实例上查找的方法名。
        """
        return str(meta.component_handlers.get(component_name, component_name) or component_name)

    def _resolve_component_handler(self, meta: PluginMeta, component_name: str) -> Any:
        """根据组件声明名解析插件实例上的可调用处理函数。

        Args:
            meta: 已加载插件的元数据。
            component_name: Host 侧请求中的组件声明名。

        Returns:
            Any: 解析到的可调用对象；未找到时返回 ``None``。
        """
        instance = meta.instance
        handler_name = self._resolve_component_handler_name(meta, component_name)
        handler_method = getattr(instance, handler_name, None)
        if handler_method is not None:
            return handler_method

        if handler_name != component_name:
            legacy_style_handler = getattr(instance, f"handle_{component_name}", None)
            if legacy_style_handler is not None:
                return legacy_style_handler

        prefixed_handler = getattr(instance, f"handle_{component_name}", None)
        if prefixed_handler is not None:
            return prefixed_handler
        return getattr(instance, component_name, None)

    async def _bootstrap_plugin(self, meta: PluginMeta, capabilities_required: Optional[List[str]] = None) -> bool:
        """向 Host 同步插件 bootstrap 能力令牌。"""
        payload = BootstrapPluginPayload(
            plugin_id=meta.plugin_id,
            plugin_version=meta.version,
            plugin_type=meta.plugin_type if capabilities_required is None or capabilities_required else "extension",
            capabilities_required=capabilities_required
            if capabilities_required is not None
            else list(meta.capabilities_required or []),
        )

        try:
            response = await self._rpc_client.send_request(
                "plugin.bootstrap",
                plugin_id=meta.plugin_id,
                payload=payload.model_dump(),
                timeout_ms=10000,
            )
            if response.error:
                raise RuntimeError(response.error.get("message", "插件 bootstrap 失败"))
            return True
        except Exception as e:
            logger.error("插件 {meta_plugin_id} bootstrap 失败: {e}", meta_plugin_id=meta.plugin_id, e=e)
            return False

    async def _deactivate_plugin(self, meta: PluginMeta) -> None:
        """撤销 bootstrap 期间为插件签发的能力令牌。"""
        await self._bootstrap_plugin(meta, capabilities_required=[])

    async def _register_plugin(self, meta: PluginMeta) -> bool:
        """向 Host 注册单个插件。

        Args:
            meta: 待注册的插件元数据。

        Returns:
            bool: 是否注册成功。
        """
        # 收集插件组件声明
        components: List[ComponentDeclaration] = []
        llm_providers: List[LLMProviderDeclaration] = []
        config_reload_subscriptions: List[str] = []
        instance = meta.instance

        # 从插件实例获取组件声明（SDK 插件须实现 get_components 方法）
        if hasattr(instance, "get_components"):
            meta.component_handlers.clear()
            for comp_info in instance.get_components():
                if not isinstance(comp_info, dict):
                    continue

                component_name = str(comp_info.get("name", "") or "").strip()
                raw_metadata = comp_info.get("metadata", {})
                component_metadata = raw_metadata if isinstance(raw_metadata, dict) else {}

                if component_name:
                    handler_name = str(component_metadata.get("handler_name", component_name) or component_name).strip()
                    meta.component_handlers[component_name] = handler_name or component_name

                components.append(
                    ComponentDeclaration(
                        name=component_name,
                        component_type=str(comp_info.get("type", "") or "").strip(),
                        plugin_id=meta.plugin_id,
                        chat_scope=str(comp_info.get("chat_scope", "all") or "all").strip(),
                        allowed_session=[
                            str(item).strip()
                            for item in comp_info.get("allowed_session", [])
                            if str(item).strip()
                        ]
                        if isinstance(comp_info.get("allowed_session"), list)
                        else [],
                        metadata=component_metadata,
                    )
                )
        if hasattr(instance, "get_config_reload_subscriptions"):
            config_reload_subscriptions = list(instance.get_config_reload_subscriptions())
        if hasattr(instance, "get_llm_providers"):
            meta.llm_provider_handlers.clear()
            for provider_info in instance.get_llm_providers():
                if not isinstance(provider_info, dict):
                    continue

                client_type = str(provider_info.get("client_type", "") or "").strip()
                raw_metadata = provider_info.get("metadata", {})
                provider_metadata = raw_metadata if isinstance(raw_metadata, dict) else {}
                if client_type:
                    handler_name = str(provider_metadata.get("handler_name", client_type) or client_type).strip()
                    meta.llm_provider_handlers[client_type] = handler_name or client_type

                llm_providers.append(
                    LLMProviderDeclaration(
                        client_type=client_type,
                        name=str(provider_info.get("name", "") or "").strip(),
                        description=str(provider_info.get("description", "") or "").strip(),
                        version=str(provider_info.get("version", "1.0.0") or "1.0.0").strip() or "1.0.0",
                        metadata=provider_metadata,
                    )
                )

        declared_client_types = sorted(meta.manifest.llm_provider_client_types)
        registered_client_types = sorted(provider.client_type for provider in llm_providers)
        if declared_client_types != registered_client_types:
            logger.error(
                f"插件 {meta.plugin_id} LLM Provider 声明不一致: "
                f"manifest={declared_client_types}, code={registered_client_types}"
            )
            return False

        reg_payload = RegisterPluginPayload(
            plugin_id=meta.plugin_id,
            plugin_version=meta.version,
            plugin_type=meta.plugin_type,
            components=components,
            llm_providers=llm_providers,
            capabilities_required=meta.capabilities_required,
            dependencies=meta.dependencies,
            config_reload_subscriptions=config_reload_subscriptions,
            default_config=self._get_plugin_default_config(instance),
            config_schema=self._get_plugin_config_schema(meta),
        )

        try:
            response = await self._rpc_client.send_request(
                "plugin.register_components",
                plugin_id=meta.plugin_id,
                payload=reg_payload.model_dump(),
                timeout_ms=10000,
            )
            if response.error:
                raise RuntimeError(response.error.get("message", "插件注册失败"))
            response_payload = response.payload if isinstance(response.payload, dict) else {}
            if not bool(response_payload.get("accepted", True)):
                raise RuntimeError(str(response_payload.get("reason", "插件注册失败")))
            logger.info("插件 {meta_plugin_id} 注册完成", meta_plugin_id=meta.plugin_id)
            return True
        except Exception as e:
            logger.error("插件 {meta_plugin_id} 注册失败: {e}", meta_plugin_id=meta.plugin_id, e=e)
            return False

    async def _unregister_plugin(self, plugin_id: str, reason: str) -> None:
        """通知 Host 注销指定插件。

        Args:
            plugin_id: 目标插件 ID。
            reason: 注销原因。
        """
        payload = UnregisterPluginPayload(plugin_id=plugin_id, reason=reason)
        try:
            await self._rpc_client.send_request(
                "plugin.unregister",
                plugin_id=plugin_id,
                payload=payload.model_dump(),
                timeout_ms=10000,
            )
        except Exception as exc:
            logger.warning("插件 {plugin_id} 注销通知失败: {exc}", plugin_id=plugin_id, exc=exc)

    async def _invoke_plugin_on_load(self, meta: PluginMeta) -> bool:
        """执行插件的 ``on_load`` 生命周期。

        Args:
            meta: 待初始化的插件元数据。

        Returns:
            bool: 生命周期是否执行成功。
        """
        instance = meta.instance
        if not hasattr(instance, "on_load"):
            return True

        try:
            await self._invoke_plugin_callable(instance.on_load)
            return True
        except Exception as exc:
            logger.error("插件 {meta_plugin_id} on_load 失败: {exc}", meta_plugin_id=meta.plugin_id, exc=exc, exc_info=True)
            return False

    async def _invoke_plugin_on_unload(self, meta: PluginMeta) -> None:
        """执行插件的 ``on_unload`` 生命周期。

        Args:
            meta: 待卸载的插件元数据。
        """
        instance = meta.instance
        if not hasattr(instance, "on_unload"):
            return

        try:
            await self._invoke_plugin_callable(instance.on_unload)
        except Exception as exc:
            logger.error("插件 {meta_plugin_id} on_unload 失败: {exc}", meta_plugin_id=meta.plugin_id, exc=exc, exc_info=True)

    async def _activate_plugin(self, meta: PluginMeta) -> PluginActivationStatus:
        """完成插件注入、授权、生命周期和组件注册。

        Args:
            meta: 待激活的插件元数据。

        Returns:
            PluginActivationStatus: 插件激活结果。
        """
        self._inject_context(meta.plugin_id, meta.instance, meta.plugin_dir)
        try:
            plugin_config = self._apply_plugin_config(meta)
        except PluginConfigVersionError as exc:
            logger.error("插件 {meta_plugin_id} 配置版本非法: {exc}", meta_plugin_id=meta.plugin_id, exc=exc)
            self._loader.purge_plugin_modules(meta.plugin_id, meta.plugin_dir)
            return PluginActivationStatus.FAILED
        except Exception as exc:
            logger.error("插件 {meta_plugin_id} 配置加载失败: {exc}", meta_plugin_id=meta.plugin_id, exc=exc, exc_info=True)
            self._loader.purge_plugin_modules(meta.plugin_id, meta.plugin_dir)
            return PluginActivationStatus.FAILED
        if not self._is_plugin_enabled(plugin_config):
            logger.info("插件 {meta_plugin_id} 已在配置中禁用，跳过激活", meta_plugin_id=meta.plugin_id)
            self._loader.purge_plugin_modules(meta.plugin_id, meta.plugin_dir)
            return PluginActivationStatus.INACTIVE

        if not await self._bootstrap_plugin(meta):
            self._loader.purge_plugin_modules(meta.plugin_id, meta.plugin_dir)
            return PluginActivationStatus.FAILED

        if not await self._register_plugin(meta):
            await self._invoke_plugin_on_unload(meta)
            await self._deactivate_plugin(meta)
            self._loader.purge_plugin_modules(meta.plugin_id, meta.plugin_dir)
            return PluginActivationStatus.FAILED

        if not await self._invoke_plugin_on_load(meta):
            await self._unregister_plugin(meta.plugin_id, reason="on_load_failed")
            await self._deactivate_plugin(meta)
            self._loader.purge_plugin_modules(meta.plugin_id, meta.plugin_dir)
            return PluginActivationStatus.FAILED

        self._loader.set_loaded_plugin(meta)
        return PluginActivationStatus.LOADED

    async def _unload_plugin(self, meta: PluginMeta, reason: str, *, purge_modules: bool = True) -> None:
        """卸载单个插件并清理 Host/Runner 两侧状态。

        Args:
            meta: 待卸载的插件元数据。
            reason: 卸载原因。
            purge_modules: 是否在卸载完成后清理插件模块缓存。
        """
        await self._invoke_plugin_on_unload(meta)
        await self._unregister_plugin(meta.plugin_id, reason)
        await self._deactivate_plugin(meta)
        self._loader.remove_loaded_plugin(meta.plugin_id)
        if purge_modules:
            self._loader.purge_plugin_modules(meta.plugin_id, meta.plugin_dir)

    def _collect_reverse_dependents(self, plugin_id: str) -> Set[str]:
        """收集依赖指定插件的所有已加载插件。

        Args:
            plugin_id: 根插件 ID。

        Returns:
            Set[str]: 目标插件及其所有反向依赖插件集合。
        """
        impacted_plugins: Set[str] = {plugin_id}
        changed = True

        while changed:
            changed = False
            for loaded_plugin_id in self._loader.list_plugins():
                if loaded_plugin_id in impacted_plugins:
                    continue

                meta = self._loader.get_plugin(loaded_plugin_id)
                if meta is None:
                    continue

                if any(dependency in impacted_plugins for dependency in meta.dependencies):
                    impacted_plugins.add(loaded_plugin_id)
                    changed = True

        return impacted_plugins

    def _collect_reverse_dependents_for_roots(self, plugin_ids: Set[str]) -> Set[str]:
        """收集多个根插件对应的反向依赖并集。

        Args:
            plugin_ids: 根插件 ID 集合。

        Returns:
            Set[str]: 所有根插件及其反向依赖并集。
        """

        impacted_plugins: Set[str] = set()
        for plugin_id in sorted(plugin_ids):
            impacted_plugins.update(self._collect_reverse_dependents(plugin_id))
        return impacted_plugins

    def _build_unload_order(self, plugin_ids: Set[str]) -> List[str]:
        """构建受影响插件的卸载顺序。

        Args:
            plugin_ids: 需要卸载的插件集合。

        Returns:
            List[str]: 依赖方优先的卸载顺序。
        """
        dependency_graph: Dict[str, Set[str]] = {}
        for plugin_id in plugin_ids:
            meta = self._loader.get_plugin(plugin_id)
            if meta is None:
                dependency_graph[plugin_id] = set()
                continue
            dependency_graph[plugin_id] = {dependency for dependency in meta.dependencies if dependency in plugin_ids}

        indegree: Dict[str, int] = {
            plugin_id: len(dependencies) for plugin_id, dependencies in dependency_graph.items()
        }
        reverse_graph: Dict[str, Set[str]] = {plugin_id: set() for plugin_id in dependency_graph}

        for plugin_id, dependencies in dependency_graph.items():
            for dependency in dependencies:
                reverse_graph.setdefault(dependency, set()).add(plugin_id)

        queue: List[str] = sorted(plugin_id for plugin_id, degree in indegree.items() if degree == 0)
        load_order: List[str] = []

        while queue:
            current_plugin_id = queue.pop(0)
            load_order.append(current_plugin_id)
            for dependent_plugin_id in sorted(reverse_graph.get(current_plugin_id, set())):
                indegree[dependent_plugin_id] -= 1
                if indegree[dependent_plugin_id] == 0:
                    queue.append(dependent_plugin_id)
            queue.sort()

        return list(reversed(load_order))

    @staticmethod
    def _normalize_requested_plugin_ids(plugin_ids: List[str]) -> List[str]:
        """规范化批量重载请求中的插件 ID 列表。"""

        normalized_plugin_ids: List[str] = []
        seen_plugin_ids: Set[str] = set()
        for plugin_id in plugin_ids:
            normalized_plugin_id = str(plugin_id or "").strip()
            if not normalized_plugin_id or normalized_plugin_id in seen_plugin_ids:
                continue
            seen_plugin_ids.add(normalized_plugin_id)
            normalized_plugin_ids.append(normalized_plugin_id)
        return normalized_plugin_ids

    @staticmethod
    def _finalize_failed_reload_messages(
        failed_plugins: Dict[str, str],
        rollback_failures: Dict[str, str],
    ) -> Dict[str, str]:
        """在重载失败后补充回滚结果说明。"""

        finalized_failures: Dict[str, str] = {}
        for failed_plugin_id, failure_reason in failed_plugins.items():
            rollback_failure = rollback_failures.get(failed_plugin_id)
            if rollback_failure:
                finalized_failures[failed_plugin_id] = f"{failure_reason}；且旧版本恢复失败: {rollback_failure}"
            else:
                finalized_failures[failed_plugin_id] = f"{failure_reason}（已恢复旧版本）"

        for failed_plugin_id, rollback_failure in rollback_failures.items():
            if failed_plugin_id not in finalized_failures:
                finalized_failures[failed_plugin_id] = f"旧版本恢复失败: {rollback_failure}"

        return finalized_failures

    async def _reload_plugin_by_id(
        self,
        plugin_id: str,
        reason: str,
        external_available_plugins: Optional[Dict[str, str]] = None,
    ) -> ReloadPluginResultPayload:
        """按插件 ID 在 Runner 进程内执行精确重载。

        Args:
            plugin_id: 目标插件 ID。
            reason: 重载原因。
            external_available_plugins: 视为已满足的外部依赖插件版本映射。

        Returns:
            ReloadPluginResultPayload: 结构化重载结果。
        """
        batch_result = await self._reload_plugins_by_ids(
            [plugin_id],
            reason,
            external_available_plugins=external_available_plugins,
        )
        return ReloadPluginResultPayload(
            success=batch_result.success,
            requested_plugin_id=plugin_id,
            reloaded_plugins=batch_result.reloaded_plugins,
            unloaded_plugins=batch_result.unloaded_plugins,
            inactive_plugins=batch_result.inactive_plugins,
            failed_plugins=batch_result.failed_plugins,
        )

    async def _reload_plugins_by_ids(
        self,
        plugin_ids: List[str],
        reason: str,
        external_available_plugins: Optional[Dict[str, str]] = None,
    ) -> ReloadPluginsResultPayload:
        """按插件 ID 列表在 Runner 进程内执行一次批量重载。"""

        normalized_plugin_ids = self._normalize_requested_plugin_ids(plugin_ids)
        if not normalized_plugin_ids:
            return ReloadPluginsResultPayload(success=True, requested_plugin_ids=[])

        candidates, duplicate_candidates = self._loader.discover_candidates(self._plugin_dirs)
        failed_plugins: Dict[str, str] = {}
        normalized_external_available = {
            str(candidate_plugin_id or "").strip(): str(candidate_plugin_version or "").strip()
            for candidate_plugin_id, candidate_plugin_version in (external_available_plugins or {}).items()
            if str(candidate_plugin_id or "").strip() and str(candidate_plugin_version or "").strip()
        }

        loaded_plugin_ids = set(self._loader.list_plugins())
        reload_root_ids: Set[str] = set()
        for plugin_id in normalized_plugin_ids:
            if plugin_id in duplicate_candidates:
                conflict_paths = ", ".join(str(path) for path in duplicate_candidates[plugin_id])
                failed_plugins[plugin_id] = f"检测到重复插件 ID: {conflict_paths}"
                continue

            plugin_is_loaded = plugin_id in loaded_plugin_ids
            plugin_has_candidate = plugin_id in candidates
            if not plugin_is_loaded and not plugin_has_candidate:
                failed_plugins[plugin_id] = "插件不存在或未找到合法的 manifest/plugin.py"
                continue

            reload_root_ids.add(plugin_id)

        if not reload_root_ids:
            return ReloadPluginsResultPayload(
                success=False,
                requested_plugin_ids=normalized_plugin_ids,
                failed_plugins=failed_plugins,
            )

        target_plugin_ids: Set[str] = {plugin_id for plugin_id in reload_root_ids if plugin_id not in loaded_plugin_ids}
        if loaded_root_plugin_ids := reload_root_ids & loaded_plugin_ids:
            target_plugin_ids.update(self._collect_reverse_dependents_for_roots(loaded_root_plugin_ids))

        unload_order = self._build_unload_order(target_plugin_ids & loaded_plugin_ids)
        unloaded_plugins: List[str] = []
        retained_plugin_ids = loaded_plugin_ids - set(unload_order)
        rollback_metas: Dict[str, PluginMeta] = {}

        for unload_plugin_id in unload_order:
            meta = self._loader.get_plugin(unload_plugin_id)
            if meta is None:
                continue
            rollback_metas[unload_plugin_id] = meta
            await self._unload_plugin(meta, reason=reason, purge_modules=False)
            self._loader.purge_plugin_modules(unload_plugin_id, meta.plugin_dir)
            unloaded_plugins.append(unload_plugin_id)

        reload_candidates: Dict[str, PluginCandidate] = {}
        for target_plugin_id in target_plugin_ids:
            candidate = candidates.get(target_plugin_id)
            if candidate is None:
                failed_plugins[target_plugin_id] = "插件目录已不存在"
                continue
            reload_candidates[target_plugin_id] = candidate

        load_order, dependency_failures = self._loader.resolve_dependencies(
            reload_candidates,
            extra_available={
                **normalized_external_available,
                **{
                    retained_plugin_id: retained_meta.version
                    for retained_plugin_id in retained_plugin_ids
                    if (retained_meta := self._loader.get_plugin(retained_plugin_id)) is not None
                },
            },
        )
        failed_plugins.update(dependency_failures)

        available_plugins = {
            **normalized_external_available,
            **{
                retained_plugin_id: retained_meta.version
                for retained_plugin_id in retained_plugin_ids
                if (retained_meta := self._loader.get_plugin(retained_plugin_id)) is not None
            },
        }
        reloaded_plugins: List[str] = []
        inactive_plugins: List[str] = []
        inactive_plugin_ids: Set[str] = set()

        for load_plugin_id in load_order:
            if load_plugin_id in failed_plugins:
                continue

            candidate = reload_candidates.get(load_plugin_id)
            if candidate is None:
                continue

            _, manifest, _ = candidate
            unsatisfied_dependency_ids = [
                dependency.id
                for dependency in manifest.plugin_dependencies
                if dependency.id not in available_plugins
                or not self._loader.manifest_validator.is_plugin_dependency_satisfied(
                    dependency,
                    available_plugins[dependency.id],
                )
            ]
            if unsatisfied_dependencies := self._loader.manifest_validator.get_unsatisfied_plugin_dependencies(
                manifest,
                available_plugin_versions=available_plugins,
            ):
                if load_plugin_id not in reload_root_ids and any(
                    dependency_id in inactive_plugin_ids for dependency_id in unsatisfied_dependency_ids
                ):
                    logger.info(
                        f"插件 {load_plugin_id} 的依赖当前未激活，保留为未激活状态: {', '.join(unsatisfied_dependencies)}"
                    )
                    inactive_plugin_ids.add(load_plugin_id)
                    inactive_plugins.append(load_plugin_id)
                    continue
                failed_plugins[load_plugin_id] = f"依赖未满足: {', '.join(unsatisfied_dependencies)}"
                continue

            meta = self._loader.load_candidate(load_plugin_id, candidate)
            if meta is None:
                failed_plugins[load_plugin_id] = "插件模块加载失败"
                continue

            activated = await self._activate_plugin(meta)
            if activated == PluginActivationStatus.FAILED:
                failed_plugins[load_plugin_id] = "插件初始化失败"
                continue
            if activated == PluginActivationStatus.INACTIVE:
                inactive_plugin_ids.add(load_plugin_id)
                inactive_plugins.append(load_plugin_id)
                continue

            available_plugins[load_plugin_id] = meta.version
            reloaded_plugins.append(load_plugin_id)

        if failed_plugins:
            rollback_failures: Dict[str, str] = {}

            for reloaded_plugin_id in reversed(reloaded_plugins):
                reloaded_meta = self._loader.get_plugin(reloaded_plugin_id)
                if reloaded_meta is None:
                    continue

                try:
                    await self._unload_plugin(
                        reloaded_meta,
                        reason=f"{reason}_rollback_cleanup",
                        purge_modules=False,
                    )
                except Exception as exc:
                    rollback_failures[reloaded_plugin_id] = f"清理失败: {exc}"
                finally:
                    self._loader.purge_plugin_modules(reloaded_plugin_id, reloaded_meta.plugin_dir)

            for rollback_plugin_id in reversed(unload_order):
                rollback_meta = rollback_metas.get(rollback_plugin_id)
                if rollback_meta is None:
                    continue

                try:
                    restored = await self._activate_plugin(rollback_meta)
                except Exception as exc:
                    rollback_failures[rollback_plugin_id] = str(exc)
                    continue

                if restored != PluginActivationStatus.LOADED:
                    rollback_failures[rollback_plugin_id] = "无法重新激活旧版本"

            return ReloadPluginsResultPayload(
                success=False,
                requested_plugin_ids=normalized_plugin_ids,
                reloaded_plugins=[],
                unloaded_plugins=unloaded_plugins,
                inactive_plugins=[],
                failed_plugins=self._finalize_failed_reload_messages(failed_plugins, rollback_failures),
            )

        requested_plugin_success = all(
            plugin_id in reloaded_plugins or plugin_id in inactive_plugins for plugin_id in reload_root_ids
        )

        return ReloadPluginsResultPayload(
            success=requested_plugin_success and not failed_plugins,
            requested_plugin_ids=normalized_plugin_ids,
            reloaded_plugins=reloaded_plugins,
            unloaded_plugins=unloaded_plugins,
            inactive_plugins=inactive_plugins,
            failed_plugins=failed_plugins,
        )

