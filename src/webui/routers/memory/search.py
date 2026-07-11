"""记忆来源、聚合查询与 Episode 接口实现。"""

from __future__ import annotations

from typing import Any

from . import common, helpers, schemas


async def _source_list() -> dict:
    return await common.memory_service.source_admin(action="list")


async def _source_delete(payload: schemas.SourceDeleteRequest) -> dict:
    return await common.memory_service.source_admin(action="delete", source=payload.source)


async def _source_batch_delete(payload: schemas.SourceBatchDeleteRequest) -> dict:
    return await common.memory_service.source_admin(action="batch_delete", sources=payload.sources)


async def _query_aggregate(
    query: str,
    *,
    limit: int,
    chat_id: str,
    person_id: str,
    time_start: float | None,
    time_end: float | None,
) -> dict:
    result: common.MemorySearchResult = await common.memory_service.search(
        query,
        limit=limit,
        mode="aggregate",
        chat_id=chat_id,
        person_id=person_id,
        time_start=time_start,
        time_end=time_end,
        respect_filter=False,
    )
    return {"success": True, **result.to_dict()}


async def _episode_list(
    *,
    query: str,
    limit: int,
    source: str,
    person_id: str,
    platform: str,
    user_id: str,
    time_start: float | None,
    time_end: float | None,
) -> dict:
    clean_person_id = str(person_id or "").strip()
    if not clean_person_id and str(platform or "").strip() and str(user_id or "").strip():
        clean_person_id = common.resolve_attr("resolve_person_id_for_memory")(
            platform=str(platform or "").strip(),
            user_id=str(user_id or "").strip(),
            strict_known=False,
        )

    payload = await common.memory_service.episode_admin(
        action="list",
        query=query,
        limit=limit,
        source=source,
        person_id=clean_person_id,
        time_start=time_start,
        time_end=time_end,
    )
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        return payload

    items = []
    for item in payload["items"]:
        if not isinstance(item, dict):
            items.append(item)
            continue
        items.append(helpers._enrich_episode_person_name(item))

    payload = dict(payload)
    payload["items"] = items
    return payload


async def _episode_get(episode_id: str) -> dict:
    payload = await common.memory_service.episode_admin(action="get", episode_id=episode_id)
    if isinstance(payload, dict) and isinstance(payload.get("episode"), dict):
        payload = dict(payload)
        payload["episode"] = helpers._enrich_episode_person_name(payload["episode"])
    return payload


async def _episode_rebuild(payload: schemas.EpisodeRebuildRequest) -> dict:
    return await common.memory_service.episode_admin(
        action="rebuild",
        source=payload.source,
        sources=payload.sources,
        all=payload.all,
    )


async def _episode_status(limit: int) -> dict:
    return await common.memory_service.episode_admin(action="status", limit=limit)


async def _episode_process_pending(payload: schemas.EpisodeProcessPendingRequest) -> dict:
    return await common.memory_service.episode_admin(
        action="process_pending",
        limit=payload.limit,
        max_retry=payload.max_retry,
    )


