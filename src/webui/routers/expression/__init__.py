"""
表达方式管理 API 路由

将原 expression.py 按领域拆分为子模块，对外仍导出 router 及测试依赖的符号。
"""

from .common import router
from .helpers import parse_modified_by
from . import routes_catalog as _routes_catalog  # noqa: F401
from . import routes_crud as _routes_crud  # noqa: F401
from . import routes_review as _routes_review  # noqa: F401

__all__ = [
    "parse_modified_by",
    "router",
]
