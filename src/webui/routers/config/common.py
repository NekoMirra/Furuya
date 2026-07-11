"""配置路由共享依赖与常量。"""

from pathlib import Path
from typing import Annotated, Any, Dict
import copy
import re
import sys

from fastapi import APIRouter, Body, Depends, HTTPException

from src.common.logger import get_logger
from src.config.config import CONFIG_DIR, Config, ModelConfig, PROJECT_ROOT, config_manager
from src.config.config_base import ConfigBase
from src.webui.config_schema import ConfigSchemaGenerator
from src.webui.dependencies import require_auth

logger = get_logger("webui")

# 模块级别的类型别名（解决 B008 ruff 错误）
ConfigBody = Annotated[Dict[str, Any], Body()]
SectionBody = Annotated[Any, Body()]
RawContentBody = Annotated[str, Body(embed=True)]
PathBody = Annotated[Dict[str, str], Body()]

router = APIRouter(prefix="/config", tags=["config"], dependencies=[Depends(require_auth)])
compat_router = APIRouter(prefix="/api/config", tags=["config-compat"], dependencies=[Depends(require_auth)])

PROMPTS_DIR = PROJECT_ROOT / "prompts"
CUSTOM_PROMPTS_DIR = PROJECT_ROOT / "data" / "custom_prompts"
MAISAKA_PROMPT_PREVIEW_DIR = (PROJECT_ROOT / "logs" / "maisaka_prompt").resolve()
_SCHEMA_CACHE: Dict[str, Dict[str, Any]] = {}
_PROMPT_VERSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+$")
_LEGACY_CUSTOM_PROMPT_VERSION_ID = "legacy-current"
_MODEL_CONFIG_VERSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+$")

_PKG_NAME = "src.webui.routers.config"
_PATCHABLE_ATTRS = frozenset(
    {
        "CONFIG_DIR",
        "CUSTOM_PROMPTS_DIR",
        "MAISAKA_PROMPT_PREVIEW_DIR",
        "PROMPTS_DIR",
        "config_manager",
        "_SCHEMA_CACHE",
    }
)


def resolve_attr(name: str) -> Any:
    """读取包级可被测试 monkeypatch 的属性，否则回落到 common 默认值。"""

    if name in _PATCHABLE_ATTRS:
        pkg = sys.modules.get(_PKG_NAME)
        if pkg is not None and name in pkg.__dict__:
            return pkg.__dict__[name]
    return globals()[name]


def _get_cached_schema(cache_key: str, config_class: type[ConfigBase], include_nested: bool = True) -> Dict[str, Any]:
    schema_cache = resolve_attr("_SCHEMA_CACHE")
    schema = schema_cache.get(cache_key)
    if schema is None:
        schema = ConfigSchemaGenerator.generate_config_schema(config_class, include_nested=include_nested)
        schema_cache[cache_key] = schema
    return copy.deepcopy(schema)
