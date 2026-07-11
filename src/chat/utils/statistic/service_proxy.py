"""统计任务的数据服务代理与路径解析。"""

from __future__ import annotations

from os import getenv

from .constants import DEFAULT_STATISTICS_REPORT_PATH, STATISTICS_REPORT_PATH_ENV


class _LocalStorageProxy:
    """延迟访问本地存储，避免导入统计任务时读取完整本地记事本。"""

    @staticmethod
    def _store():
        from src.manager.local_store_manager import local_storage

        return local_storage

    def __contains__(self, key: str) -> bool:
        return key in self._store()

    def __getitem__(self, key: str):
        return self._store()[key]

    def __setitem__(self, key: str, value) -> None:
        self._store()[key] = value

    def __delitem__(self, key: str) -> None:
        del self._store()[key]


local_storage = _LocalStorageProxy()


def fetch_messages_since(*args, **kwargs):
    from src.services.statistics_service import fetch_messages_since as impl

    return impl(*args, **kwargs)


def fetch_model_usage_since(*args, **kwargs):
    from src.services.statistics_service import fetch_model_usage_since as impl

    return impl(*args, **kwargs)


def fetch_online_time_since(*args, **kwargs):
    from src.services.statistics_service import fetch_online_time_since as impl

    return impl(*args, **kwargs)


def get_earliest_statistics_time(*args, **kwargs):
    from src.services.statistics_service import get_earliest_statistics_time as impl

    return impl(*args, **kwargs)


async def refresh_dashboard_statistics_cache(*args, **kwargs):
    from src.services.statistics_service import refresh_dashboard_statistics_cache as impl

    return await impl(*args, **kwargs)


def count_tool_records_since(*args, **kwargs):
    from src.services.statistics_aggregation_service import count_tool_records_since as impl

    return impl(*args, **kwargs)


def fetch_message_count_by_chat_since(*args, **kwargs):
    from src.services.statistics_aggregation_service import fetch_message_count_by_chat_since as impl

    return impl(*args, **kwargs)


def refresh_statistics_aggregates(*args, **kwargs):
    from src.services.statistics_aggregation_service import refresh_statistics_aggregates as impl

    return impl(*args, **kwargs)


def _resolve_statistics_report_path(record_file_path: str | None = None) -> str:
    if record_file_path:
        return record_file_path

    configured_path = getenv(STATISTICS_REPORT_PATH_ENV, "").strip()
    return configured_path or DEFAULT_STATISTICS_REPORT_PATH
