"""PluginRunner 配置相关方法 mixin。"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, cast

import tomllib

import tomlkit

from src.common.logger import get_logger
from src.config.config_utils import compare_versions
from src.plugin_runtime.protocol.envelope import InspectPluginConfigResultPayload
from src.plugin_runtime.runner.plugin_loader import PluginCandidate, PluginMeta

from .runner_types import (
    PluginConfigNormalizationResult,
    PluginConfigVersionError,
    _ConfigAwarePlugin,
    _deep_copy_plugin_config_mapping,
    _deep_copy_plugin_config_value,
    _is_plugin_config_value_type_compatible,
    _overlay_plugin_config_fields,
    extract_plugin_config_version,
    rebuild_plugin_config_data,
)

logger = get_logger("plugin_runtime.runner.main")


class PluginRunnerConfigMixin:
    """插件配置加载、归一化与检查。"""

    def _apply_plugin_config(self, meta: PluginMeta, config_data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """在 Runner 侧为插件实例注入当前插件配置。

        Args:
            meta: 插件元数据。
            config_data: 可选的配置数据；留空时自动从插件目录读取。

        Returns:
            Dict[str, Any]: 归一化后的当前插件配置。
        """
        instance = meta.instance
        default_config = self._get_plugin_default_config(instance)
        raw_config = config_data if config_data is not None else self._load_plugin_config(meta.plugin_dir, meta.plugin_id)
        normalization_result = self._normalize_plugin_config(
            instance,
            raw_config,
            default_config=default_config,
            suppress_errors=False,
            enforce_version=True,
        )
        plugin_config = normalization_result.normalized_config
        config_path = Path(meta.plugin_dir) / "config.toml"
        should_initialize_file = not config_path.exists() and bool(default_config)
        if normalization_result.should_persist or should_initialize_file:
            self._save_plugin_config(meta.plugin_dir, plugin_config)
        if hasattr(instance, "set_plugin_config"):
            try:
                cast(_ConfigAwarePlugin, instance).set_plugin_config(plugin_config)
            except Exception as exc:
                logger.warning("插件 {meta_plugin_id} 配置注入失败: {exc}", meta_plugin_id=meta.plugin_id, exc=exc)
        return plugin_config

    def _normalize_plugin_config(
        self,
        instance: object,
        config_data: Optional[Dict[str, Any]],
        *,
        default_config: Optional[Dict[str, Any]] = None,
        suppress_errors: bool = True,
        enforce_version: bool = True,
    ) -> PluginConfigNormalizationResult:
        """对插件配置做统一归一化处理。

        Args:
            instance: 插件实例。
            config_data: 原始配置数据。
            default_config: 插件声明的默认配置。
            suppress_errors: 是否在归一化失败时吞掉异常并回退原始配置。
            enforce_version: 是否强制执行 ``plugin.config_version`` 版本检查。

        Returns:
            PluginConfigNormalizationResult: 归一化结果、是否发生变更以及是否应写回文件。
        """

        raw_config = dict(config_data or {})
        latest_default_config = default_config if default_config is not None else self._get_plugin_default_config(instance)
        config_for_normalize = rebuild_plugin_config_data(raw_config, {})
        should_persist = False

        try:
            if latest_default_config:
                if enforce_version:
                    config_for_normalize, should_persist = self._prepare_plugin_config_for_version_update(
                        raw_config=raw_config,
                        default_config=latest_default_config,
                    )
                elif not raw_config:
                    config_for_normalize = rebuild_plugin_config_data(latest_default_config, {})
        except Exception as exc:
            if not suppress_errors:
                raise
            logger.warning("插件配置版本检查失败，将回退为原始配置: {exc}", exc=exc)
            return PluginConfigNormalizationResult(
                normalized_config=raw_config,
                changed=False,
                should_persist=False,
            )

        if not hasattr(instance, "normalize_plugin_config"):
            return PluginConfigNormalizationResult(
                normalized_config=config_for_normalize,
                changed=config_for_normalize != raw_config,
                should_persist=should_persist,
            )

        try:
            normalized_config, normalized_changed = cast(_ConfigAwarePlugin, instance).normalize_plugin_config(
                config_for_normalize
            )
        except Exception as exc:
            if not suppress_errors:
                raise
            logger.warning("插件配置归一化失败，将回退为原始配置: {exc}", exc=exc)
            return PluginConfigNormalizationResult(
                normalized_config=raw_config,
                changed=False,
                should_persist=False,
            )

        return PluginConfigNormalizationResult(
            normalized_config=normalized_config,
            changed=normalized_changed or normalized_config != raw_config,
            should_persist=should_persist,
        )

    @staticmethod
    def _prepare_plugin_config_for_version_update(
        raw_config: Mapping[str, Any],
        default_config: Mapping[str, Any],
    ) -> Tuple[Dict[str, Any], bool]:
        """基于配置版本决定是否需要重建插件配置。

        Args:
            raw_config: 当前磁盘上的插件配置。
            default_config: 插件最新默认配置。

        Returns:
            Tuple[Dict[str, Any], bool]: 用于后续归一化的配置副本，以及是否需要写回文件。

        Raises:
            PluginConfigVersionError: 当默认配置或当前配置缺少版本号时抛出。
        """

        if not default_config:
            return rebuild_plugin_config_data(raw_config, {}), False

        latest_version = extract_plugin_config_version(default_config)
        if not raw_config:
            return rebuild_plugin_config_data(default_config, {}), False

        current_version = extract_plugin_config_version(raw_config)
        if compare_versions(current_version, latest_version):
            logger.info("检测到插件配置版本升级: {current_version} -> {latest_version}", current_version=current_version, latest_version=latest_version)
            return rebuild_plugin_config_data(default_config, raw_config), True

        return rebuild_plugin_config_data(raw_config, {}), False

    @staticmethod
    def _merge_plugin_config_document(target: Any, source: Any) -> None:
        """递归更新现有 TOML 文档，尽量保留原注释与格式。

        这里采用“更新已有键、补充缺失键”的策略，而不是直接整体重写，
        这样插件启动时因补齐默认配置触发落盘时，可以尽量保留用户手写的注释。

        Args:
            target: 现有的 TOML 文档或表对象。
            source: 最新的配置字典。
        """

        if isinstance(source, list) or not isinstance(source, dict) or not isinstance(target, dict):
            return

        for key, value in source.items():
            if key in target:
                target_value = target[key]
                if isinstance(value, dict) and isinstance(target_value, dict):
                    PluginRunnerConfigMixin._merge_plugin_config_document(target_value, value)
                else:
                    try:
                        target[key] = tomlkit.item(value)
                    except (TypeError, ValueError):
                        target[key] = value
            else:
                try:
                    target[key] = tomlkit.item(value)
                except (TypeError, ValueError):
                    target[key] = value

    @staticmethod
    def _has_extra_config_keys(existing_config: Any, latest_config: Any) -> bool:
        """判断现有配置中是否包含新配置不存在的键。

        如果插件归一化后的结果删除了某些旧键，就需要回退到完整重写，
        否则仅做增量合并会把旧键残留在文件里。

        Args:
            existing_config: 现有配置字典。
            latest_config: 最新配置字典。

        Returns:
            bool: 是否存在需要通过整文件重写才能删除的旧键。
        """

        if not isinstance(existing_config, dict) or not isinstance(latest_config, dict):
            return False

        for key, existing_value in existing_config.items():
            if key not in latest_config:
                return True
            if PluginRunnerConfigMixin._has_extra_config_keys(existing_value, latest_config[key]):
                return True
        return False

    @staticmethod
    def _is_plugin_enabled(config_data: Optional[Mapping[str, Any]]) -> bool:
        """根据配置内容判断插件是否应被视为启用。

        Args:
            config_data: 当前插件配置。

        Returns:
            bool: 插件是否启用。
        """

        if not isinstance(config_data, Mapping):
            return True

        plugin_section = config_data.get("plugin")
        if not isinstance(plugin_section, Mapping):
            return True

        enabled_value = plugin_section.get("enabled", True)
        if isinstance(enabled_value, str):
            normalized_value = enabled_value.strip().lower()
            if normalized_value in {"0", "false", "no", "off"}:
                return False
            if normalized_value in {"1", "true", "yes", "on"}:
                return True
        return bool(enabled_value)

    @staticmethod
    def _save_plugin_config(plugin_dir: str, config_data: Dict[str, Any]) -> None:
        """将插件配置写回到 ``config.toml``。

        Args:
            plugin_dir: 插件目录。
            config_data: 需要写回的配置字典。
        """

        config_path = Path(plugin_dir) / "config.toml"
        config_path.parent.mkdir(parents=True, exist_ok=True)
        if config_path.exists():
            try:
                with config_path.open("r", encoding="utf-8") as handle:
                    existing_document = tomlkit.load(handle)
                existing_config = existing_document.unwrap()
                if not PluginRunnerConfigMixin._has_extra_config_keys(existing_config, config_data):
                    PluginRunnerConfigMixin._merge_plugin_config_document(existing_document, config_data)
                    with config_path.open("w", encoding="utf-8") as handle:
                        handle.write(tomlkit.dumps(existing_document))
                    return
            except Exception as exc:
                logger.warning("保留插件配置注释失败，将回退为整文件重写: {config_path}: {exc}", config_path=config_path, exc=exc)

        with config_path.open("w", encoding="utf-8") as handle:
            handle.write(tomlkit.dumps(config_data))

    @staticmethod
    def _load_plugin_config(plugin_dir: str, plugin_id: str = "") -> Dict[str, Any]:
        """从插件目录读取 config.toml。"""
        _ = plugin_id
        config_path = Path(plugin_dir) / "config.toml"
        if not config_path.exists():
            return {}

        try:
            with config_path.open("rb") as handle:
                loaded = tomllib.load(handle)
        except Exception as exc:
            logger.warning("读取插件配置失败 {config_path}: {exc}", config_path=config_path, exc=exc)
            return {}

        return loaded if isinstance(loaded, dict) else {}

    def _resolve_plugin_candidate(self, plugin_id: str) -> Tuple[Optional[PluginCandidate], Optional[str]]:
        """解析指定插件的候选目录。

        Args:
            plugin_id: 目标插件 ID。

        Returns:
            Tuple[Optional[PluginCandidate], Optional[str]]: 候选插件与错误信息。
        """

        candidates, duplicate_candidates = self._loader.discover_candidates(self._plugin_dirs)
        if plugin_id in duplicate_candidates:
            conflict_paths = ", ".join(str(path) for path in duplicate_candidates[plugin_id])
            return None, f"检测到重复插件 ID: {conflict_paths}"

        candidate = candidates.get(plugin_id)
        if candidate is None:
            return None, f"未找到插件: {plugin_id}"
        return candidate, None

    def _resolve_plugin_meta_for_config_request(
        self,
        plugin_id: str,
    ) -> Tuple[Optional[PluginMeta], bool, Optional[str]]:
        """为配置相关请求解析插件元数据。

        Args:
            plugin_id: 目标插件 ID。

        Returns:
            Tuple[Optional[PluginMeta], bool, Optional[str]]: 依次为插件元数据、
            是否为临时冷加载实例、以及错误信息。
        """

        loaded_meta = self._loader.get_plugin(plugin_id)
        if loaded_meta is not None:
            return loaded_meta, False, None

        candidate, error_message = self._resolve_plugin_candidate(plugin_id)
        if candidate is None:
            return None, False, error_message

        try:
            meta = self._loader.load_candidate(plugin_id, candidate)
        except Exception as exc:
            return None, False, str(exc)
        if meta is None:
            return None, False, "插件模块加载失败"
        return meta, True, None

    def _inspect_plugin_config(
        self,
        meta: PluginMeta,
        *,
        config_data: Optional[Dict[str, Any]] = None,
        use_provided_config: bool = False,
        suppress_errors: bool = True,
        enforce_version: bool = True,
    ) -> InspectPluginConfigResultPayload:
        """解析插件代码定义的配置元数据。

        Args:
            meta: 插件元数据。
            config_data: 可选的配置内容。
            use_provided_config: 是否优先使用传入的配置内容。
            suppress_errors: 是否在归一化失败时回退原始配置。
            enforce_version: 是否强制校验 ``plugin.config_version``。

        Returns:
            InspectPluginConfigResultPayload: 结构化解析结果。
        """

        raw_config = config_data if use_provided_config else self._load_plugin_config(meta.plugin_dir)
        if use_provided_config and config_data is None:
            raw_config = {}

        default_config = self._get_plugin_default_config(meta.instance)
        normalization_result = self._normalize_plugin_config(
            meta.instance,
            raw_config,
            default_config=default_config,
            suppress_errors=suppress_errors,
            enforce_version=enforce_version,
        )
        normalized_config = normalization_result.normalized_config
        changed = normalization_result.changed
        if not normalized_config and not raw_config and default_config:
            normalized_config = rebuild_plugin_config_data(default_config, {})
            changed = True

        return InspectPluginConfigResultPayload(
            success=True,
            default_config=default_config,
            config_schema=self._get_plugin_config_schema(meta),
            normalized_config=normalized_config,
            changed=changed,
            enabled=self._is_plugin_enabled(normalized_config),
        )

    def _get_plugin_default_config(instance: object) -> Dict[str, Any]:
        """获取插件默认配置。

        Args:
            instance: 插件实例。

        Returns:
            Dict[str, Any]: 默认配置；插件未声明时返回空字典。
        """

        if not hasattr(instance, "get_default_config"):
            return {}
        try:
            default_config = cast(_ConfigAwarePlugin, instance).get_default_config()
        except Exception as exc:
            logger.warning("读取插件默认配置失败: {exc}", exc=exc)
            return {}
        return default_config if isinstance(default_config, dict) else {}

    @staticmethod
    def _get_plugin_config_schema(meta: PluginMeta) -> Dict[str, Any]:
        """获取插件 WebUI 配置 Schema。

        Args:
            meta: 插件元数据。

        Returns:
            Dict[str, Any]: 插件配置 Schema；插件未声明时返回空字典。
        """

        instance = meta.instance
        if not hasattr(instance, "get_webui_config_schema"):
            return {}
        try:
            schema = cast(_ConfigAwarePlugin, instance).get_webui_config_schema(
                plugin_id=meta.plugin_id,
                plugin_name=meta.manifest.name,
                plugin_version=meta.version,
                plugin_description=meta.manifest.description,
                plugin_author=meta.manifest.author.name,
            )
        except Exception as exc:
            logger.warning("构造插件配置 Schema 失败: {exc}", exc=exc)
            return {}
        return schema if isinstance(schema, dict) else {}

