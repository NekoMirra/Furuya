from typing import Any, Dict

from google.genai.types import EmbedContentConfig, GenerateContentConfig, HttpOptions

from src.config.model_configs import APIProvider

from .constants import EMBED_CONFIG_SUPPORTED_EXTRA_PARAMS, GENERATE_CONFIG_RESERVED_EXTRA_PARAMS

def _build_http_options(api_provider: APIProvider) -> HttpOptions:
    """根据 Provider 配置构建 Gemini SDK 的 `HttpOptions`。

    Args:
        api_provider: API 提供商配置。

    Returns:
        HttpOptions: Gemini SDK HTTP 选项对象。
    """
    http_options_payload: Dict[str, Any] = {}
    if api_provider.timeout is not None:
        http_options_payload["timeout"] = int(api_provider.timeout * 1000)

    base_url = api_provider.base_url.strip()
    if base_url:
        normalized_base_url = base_url.rstrip("/")
        version_candidate = normalized_base_url.rsplit("/", 1)
        if len(version_candidate) == 2 and version_candidate[1].startswith("v"):
            http_options_payload["base_url"] = f"{version_candidate[0]}/"
            http_options_payload["api_version"] = version_candidate[1]
        else:
            http_options_payload["base_url"] = f"{normalized_base_url}/"

    return HttpOptions(**http_options_payload)


def _filter_generate_content_extra_params(extra_params: Dict[str, Any]) -> Dict[str, Any]:
    """筛选可透传给 `GenerateContentConfig` 的额外参数。

    Args:
        extra_params: 模型级额外参数。

    Returns:
        Dict[str, Any]: 可直接透传到 `GenerateContentConfig` 的字段字典。
    """
    filtered_params: Dict[str, Any] = {}
    for key, value in extra_params.items():
        if key in GENERATE_CONFIG_RESERVED_EXTRA_PARAMS:
            continue
        if key in GenerateContentConfig.model_fields:
            filtered_params[key] = value
    return filtered_params


def _build_embed_content_config(extra_params: Dict[str, Any]) -> EmbedContentConfig:
    """构建 Gemini 嵌入配置。

    Args:
        extra_params: 模型级额外参数。

    Returns:
        EmbedContentConfig: Gemini 嵌入配置对象。
    """
    config_payload: Dict[str, Any] = {"task_type": extra_params.get("task_type", "SEMANTIC_SIMILARITY")}
    for key in EMBED_CONFIG_SUPPORTED_EXTRA_PARAMS:
        if key == "task_type":
            continue
        if key in extra_params:
            config_payload[key] = extra_params[key]
    return EmbedContentConfig(**config_payload)
