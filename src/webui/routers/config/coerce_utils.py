"""配置 TOML 转换与数值类型修正工具。"""

from typing import Any, Dict, List, Union, get_args, get_origin
import copy
import types

from fastapi import HTTPException

from src.config.config_base import AttributeData, ConfigBase
from src.config.model_configs import APIProvider


def _toml_to_plain_dict(obj: Any) -> Any:
    """递归转换 tomlkit 文档/Table 为纯 Python 字典，避免 from_dict 触发 tomlkit __setitem__"""
    if isinstance(obj, dict):
        return {str(k): _toml_to_plain_dict(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_toml_to_plain_dict(v) for v in obj]
    return obj


def _coerce_numeric_value(value: Any, target_type: Any) -> Any:
    """根据配置字段类型，把旧 WebUI 可能写入的数字字符串还原为数字。"""
    if target_type is str:
        if isinstance(value, (int, float)):
            return str(value)
        return value

    if target_type is int:
        if isinstance(value, str):
            try:
                parsed_value = float(value.strip())
            except ValueError:
                return value
            if parsed_value.is_integer():
                return int(parsed_value)
        return value

    if target_type is float:
        if isinstance(value, str):
            try:
                return float(value.strip())
            except ValueError:
                return value
        return value

    return value


def _coerce_value_by_annotation(value: Any, annotation: Any) -> Any:
    """递归按 ConfigBase 字段注解修正数据类型，避免保存时把数字写成字符串。"""
    value = _coerce_numeric_value(value, annotation)
    origin = get_origin(annotation)
    args = get_args(annotation)

    if origin in {Union, types.UnionType}:
        for candidate_type in args:
            if candidate_type is type(None):
                continue
            coerced_value = _coerce_value_by_annotation(value, candidate_type)
            if coerced_value != value or type(coerced_value) is not type(value):
                return coerced_value
        return value

    if origin in {list, List} and isinstance(value, list) and args:
        item_type = args[0]
        return [_coerce_value_by_annotation(item, item_type) for item in value]

    if origin in {dict, Dict} and isinstance(value, dict) and len(args) >= 2:
        value_type = args[1]
        return {key: _coerce_value_by_annotation(item, value_type) for key, item in value.items()}

    if isinstance(value, dict) and isinstance(annotation, type) and issubclass(annotation, ConfigBase):
        return _coerce_config_numeric_values(value, annotation)

    return value


def _coerce_config_numeric_values(data: Dict[str, Any], config_type: type[ConfigBase]) -> Dict[str, Any]:
    """按配置类 schema 统一修正所有数字字段类型。"""
    for field_name, field_info in config_type.model_fields.items():
        if field_name in data:
            data[field_name] = _coerce_value_by_annotation(data[field_name], field_info.annotation)
    return data


def _collect_orphaned_model_api_providers(config_data: Dict[str, Any]) -> Dict[str, str]:
    """收集引用了不存在 API Provider 的模型。"""
    providers = config_data.get("api_providers", [])
    provider_names = {provider.get("name") for provider in providers if isinstance(provider, dict)}
    orphaned_models: Dict[str, str] = {}

    for model in config_data.get("models", []):
        if not isinstance(model, dict):
            continue
        model_name = model.get("name")
        api_provider = model.get("api_provider")
        if model_name is None or not api_provider:
            continue
        if api_provider not in provider_names:
            orphaned_models[str(model_name)] = str(api_provider)

    return orphaned_models


def _validate_api_provider_section(section_data: Any) -> None:
    """只校验 api_providers 小节本身，避免历史坏模型引用阻断 Provider 修复。"""
    if not isinstance(section_data, list) or not section_data:
        raise HTTPException(status_code=400, detail="API 提供商列表不能为空")

    coerced_providers = [
        _coerce_config_numeric_values(copy.deepcopy(provider), APIProvider)
        for provider in section_data
        if isinstance(provider, dict)
    ]
    if len(coerced_providers) != len(section_data):
        raise HTTPException(status_code=400, detail="API 提供商配置格式无效")

    provider_names: List[str] = []
    try:
        for provider_data in coerced_providers:
            provider = APIProvider.from_dict(AttributeData(), provider_data)
            provider_names.append(provider.name)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"API 提供商配置验证失败: {str(exc)}") from exc

    if len(provider_names) != len(set(provider_names)):
        raise HTTPException(status_code=400, detail="API 提供商名称不能重复")
