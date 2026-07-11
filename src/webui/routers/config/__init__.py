"""
配置管理 API 路由

将原 config.py 按领域拆分为子模块，对外仍导出 router / compat_router 及测试依赖的符号。
"""

from fastapi import HTTPException

from .common import (
    CONFIG_DIR,
    CUSTOM_PROMPTS_DIR,
    MAISAKA_PROMPT_PREVIEW_DIR,
    PROMPTS_DIR,
    _SCHEMA_CACHE,
    _get_cached_schema,
    compat_router,
    config_manager,
    router,
)
from . import adapter_config as _adapter_config  # noqa: F401
from . import bot_config as _bot_config  # noqa: F401
from . import model_config as _model_config  # noqa: F401
from . import prompts as _prompts  # noqa: F401
from . import schema_routes as _schema_routes  # noqa: F401
from .model_config import (
    activate_model_config_version,
    create_model_config_version,
    list_model_config_versions,
)
from .schemas import (
    ModelConfigVersionCreateRequest,
    ModelConfigVersionSwitchRequest,
)

__all__ = [
    "CONFIG_DIR",
    "CUSTOM_PROMPTS_DIR",
    "HTTPException",
    "MAISAKA_PROMPT_PREVIEW_DIR",
    "ModelConfigVersionCreateRequest",
    "ModelConfigVersionSwitchRequest",
    "PROMPTS_DIR",
    "_SCHEMA_CACHE",
    "_get_cached_schema",
    "activate_model_config_version",
    "compat_router",
    "config_manager",
    "create_model_config_version",
    "list_model_config_versions",
    "router",
]
