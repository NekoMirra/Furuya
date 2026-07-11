"""记忆兼容路由（/api/*）。"""

from __future__ import annotations

from typing import Any

from fastapi import Body, File, Form, Query, UploadFile

from . import admin, common, graph, helpers, ingest, profile, routes, schemas, search


@common.compat_router.get("/graph")
async def compat_get_graph(limit: int = Query(200, ge=1, le=5000)):
    return await graph._graph_get(limit)


@common.compat_router.post("/node")
async def compat_create_node(payload: schemas.NodeRequest):
    return await graph._graph_create_node(payload)


@common.compat_router.delete("/node")
async def compat_delete_node(payload: schemas.NodeRequest):
    return await graph._graph_delete_node(payload)


@common.compat_router.post("/node/rename")
async def compat_rename_node(payload: schemas.NodeRenameRequest):
    return await graph._graph_rename_node(payload)


@common.compat_router.post("/edge")
async def compat_create_edge(payload: schemas.EdgeCreateRequest):
    return await graph._graph_create_edge(payload)


@common.compat_router.delete("/edge")
async def compat_delete_edge(payload: schemas.EdgeDeleteRequest):
    return await graph._graph_delete_edge(payload)


@common.compat_router.post("/edge/weight")
async def compat_update_edge_weight(payload: schemas.EdgeWeightRequest):
    return await graph._graph_update_edge_weight(payload)


@common.compat_router.get("/source/list")
async def compat_list_sources():
    return await search._source_list()


@common.compat_router.post("/source/delete")
async def compat_delete_source(payload: schemas.SourceDeleteRequest):
    return await search._source_delete(payload)


@common.compat_router.post("/source/batch_delete")
async def compat_batch_delete_sources(payload: schemas.SourceBatchDeleteRequest):
    return await search._source_batch_delete(payload)


@common.compat_router.get("/query/aggregate")
async def compat_query_aggregate(
    query: str = Query(""),
    limit: int = Query(20, ge=1, le=200),
    chat_id: str = Query(""),
    person_id: str = Query(""),
    time_start: float | None = Query(None),
    time_end: float | None = Query(None),
):
    return await search._query_aggregate(
        query,
        limit=limit,
        chat_id=chat_id,
        person_id=person_id,
        time_start=time_start,
        time_end=time_end,
    )


@common.compat_router.get("/timeline", response_model=schemas.MemoryTimelineResponse)
async def compat_get_memory_timeline(
    chat_id: str = Query(..., min_length=1),
    time_start: float | None = Query(None),
    time_end: float | None = Query(None),
    types: str = Query(""),
    limit: int = Query(100, ge=1, le=500),
):
    return await helpers._memory_timeline(
        chat_id=chat_id,
        time_start=time_start,
        time_end=time_end,
        types=types,
        limit=limit,
    )


@common.compat_router.get("/episodes")
async def compat_list_episodes(
    query: str = Query(""),
    limit: int = Query(20, ge=1, le=200),
    source: str = Query(""),
    person_id: str = Query(""),
    platform: str = Query(""),
    user_id: str = Query(""),
    time_start: float | None = Query(None),
    time_end: float | None = Query(None),
):
    return await search._episode_list(
        query=query,
        limit=limit,
        source=source,
        person_id=person_id,
        platform=platform,
        user_id=user_id,
        time_start=time_start,
        time_end=time_end,
    )


@common.compat_router.get("/episodes/status")
async def compat_episode_status(limit: int = Query(20, ge=1, le=200)):
    return await search._episode_status(limit)


@common.compat_router.get("/episodes/{episode_id}")
async def compat_get_episode(episode_id: str):
    return await search._episode_get(episode_id)


@common.compat_router.post("/episodes/rebuild")
async def compat_rebuild_episodes(payload: schemas.EpisodeRebuildRequest):
    return await search._episode_rebuild(payload)


@common.compat_router.post("/episodes/process_pending")
async def compat_process_episode_pending(payload: schemas.EpisodeProcessPendingRequest):
    return await search._episode_process_pending(payload)


@common.compat_router.get("/person_profile/query")
async def compat_profile_query(
    person_id: str = Query(""),
    person_keyword: str = Query(""),
    platform: str = Query(""),
    user_id: str = Query(""),
    limit: int = Query(12, ge=1, le=100),
    force_refresh: bool = Query(False),
):
    return await profile._profile_query(
        person_id=person_id,
        person_keyword=person_keyword,
        platform=platform,
        user_id=user_id,
        limit=limit,
        force_refresh=force_refresh,
    )


@common.compat_router.get("/person_profile/list")
async def compat_profile_list(limit: int = Query(50, ge=1, le=200)):
    return await common.resolve_attr("_profile_list")(limit)


@common.compat_router.get("/person_profile/search")
async def compat_profile_search(
    person_id: str = Query(""),
    person_keyword: str = Query(""),
    platform: str = Query(""),
    user_id: str = Query(""),
    limit: int = Query(50, ge=1, le=200),
):
    return await profile._profile_search(
        person_id=person_id,
        person_keyword=person_keyword,
        platform=platform,
        user_id=user_id,
        limit=limit,
    )


@common.compat_router.post("/person_profile/override")
async def compat_set_profile_override(payload: schemas.ProfileOverrideRequest):
    return await profile._profile_set_override(payload)


@common.compat_router.delete("/person_profile/override/{person_id}")
async def compat_delete_profile_override(person_id: str):
    return await profile._profile_delete_override(person_id)


@common.compat_router.post("/save")
async def compat_runtime_save():
    return await admin._runtime_save()


@common.compat_router.get("/config")
async def compat_runtime_config():
    return await admin._runtime_config()


@common.compat_router.get("/runtime/self_check")
async def compat_runtime_self_check():
    return await admin._runtime_self_check(False)


@common.compat_router.post("/runtime/self_check/refresh")
async def compat_refresh_runtime_self_check():
    return await admin._runtime_self_check(True)


@common.compat_router.get("/config/auto_save")
async def compat_runtime_auto_save():
    return await admin._runtime_auto_save(None)


@common.compat_router.post("/config/auto_save")
async def compat_set_runtime_auto_save(payload: schemas.AutoSaveRequest):
    return await admin._runtime_auto_save(payload.enabled)


@common.compat_router.post("/runtime/vectors/rebuild")
async def compat_rebuild_runtime_vectors(payload: schemas.VectorRebuildRequest):
    return await admin._runtime_rebuild_vectors(payload)


@common.compat_router.get("/memory/recycle_bin")
async def compat_get_recycle_bin(limit: int = Query(50, ge=1, le=200)):
    return await admin._maintenance_recycle_bin(limit)


@common.compat_router.post("/memory/restore")
async def compat_restore_memory(payload: schemas.MaintainRequest):
    return await admin._maintenance_restore(payload)


@common.compat_router.post("/memory/reinforce")
async def compat_reinforce_memory(payload: schemas.MaintainRequest):
    return await admin._maintenance_reinforce(payload)


@common.compat_router.post("/memory/freeze")
async def compat_freeze_memory(payload: schemas.MaintainRequest):
    return await admin._maintenance_freeze(payload)


@common.compat_router.post("/memory/protect")
async def compat_protect_memory(payload: schemas.MaintainRequest):
    return await admin._maintenance_protect(payload)


@common.compat_router.get("/import/settings")
async def compat_import_settings():
    return await ingest._import_settings()


@common.compat_router.get("/import/path_aliases")
async def compat_import_path_aliases():
    return await ingest._import_path_aliases()


@common.compat_router.get("/import/guide")
async def compat_import_guide():
    return await ingest._import_guide()


@common.compat_router.post("/import/resolve_path")
async def compat_import_resolve_path(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_resolve_path(payload)


@common.compat_router.post("/import/upload")
async def compat_import_upload(
    files: list[UploadFile] = File(...),
    payload_json: str = Form("{}"),
):
    return await routes.create_memory_import_upload(files=files, payload_json=payload_json)


@common.compat_router.post("/import/tasks/upload")
async def compat_import_upload_task(
    files: list[UploadFile] = File(...),
    payload_json: str = Form("{}"),
):
    return await routes.create_memory_import_upload(files=files, payload_json=payload_json)


@common.compat_router.post("/import/paste")
async def compat_import_paste(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_create("create_paste", payload)


@common.compat_router.post("/import/tasks/paste")
async def compat_import_paste_task(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_create("create_paste", payload)


@common.compat_router.post("/import/raw_scan")
async def compat_import_raw_scan(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_create("create_raw_scan", payload)


@common.compat_router.post("/import/tasks/raw_scan")
async def compat_import_raw_scan_task(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_create("create_raw_scan", payload)


@common.compat_router.post("/import/lpmm_openie")
async def compat_import_lpmm_openie(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_create("create_lpmm_openie", payload)


@common.compat_router.post("/import/tasks/lpmm_openie")
async def compat_import_lpmm_openie_task(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_create("create_lpmm_openie", payload)


@common.compat_router.post("/import/lpmm_convert")
async def compat_import_lpmm_convert(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_create("create_lpmm_convert", payload)


@common.compat_router.post("/import/tasks/lpmm_convert")
async def compat_import_lpmm_convert_task(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_create("create_lpmm_convert", payload)


@common.compat_router.post("/import/temporal_backfill")
async def compat_import_temporal_backfill(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_create("create_temporal_backfill", payload)


@common.compat_router.post("/import/tasks/temporal_backfill")
async def compat_import_temporal_backfill_task(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_create("create_temporal_backfill", payload)


@common.compat_router.post("/import/maibot_migration")
async def compat_import_maibot_migration(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_create("create_maibot_migration", payload)


@common.compat_router.post("/import/tasks/maibot_migration")
async def compat_import_maibot_migration_task(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_create("create_maibot_migration", payload)


@common.compat_router.get("/import/tasks")
async def compat_import_list(limit: int = Query(50, ge=1, le=200)):
    return await ingest._import_list(limit)


@common.compat_router.get("/import/tasks/{task_id}")
async def compat_import_get(task_id: str, include_chunks: bool = Query(False)):
    return await ingest._import_get(task_id, include_chunks)


@common.compat_router.get("/import/tasks/{task_id}/chunks/{file_id}")
async def compat_import_chunks(
    task_id: str,
    file_id: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
):
    return await ingest._import_chunks(task_id, file_id, offset, limit)


@common.compat_router.get("/import/tasks/{task_id}/files/{file_id}/chunks")
async def compat_import_file_chunks(
    task_id: str,
    file_id: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
):
    return await ingest._import_chunks(task_id, file_id, offset, limit)


@common.compat_router.post("/import/tasks/{task_id}/cancel")
async def compat_import_cancel(task_id: str):
    return await ingest._import_cancel(task_id)


@common.compat_router.post("/import/tasks/{task_id}/retry")
async def compat_import_retry(task_id: str, payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_retry(task_id, payload)


@common.compat_router.post("/import/tasks/{task_id}/retry_failed")
async def compat_import_retry_failed(task_id: str, payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_retry(task_id, payload)


@common.compat_router.get("/retrieval_tuning/settings")
async def compat_tuning_settings():
    return await ingest._tuning_settings()


@common.compat_router.get("/retrieval_tuning/profile")
async def compat_tuning_profile():
    return await ingest._tuning_profile()


@common.compat_router.post("/retrieval_tuning/profile/apply")
async def compat_apply_tuning_profile(payload: schemas.TuningApplyProfileRequest):
    return await ingest._tuning_apply_profile(payload)


@common.compat_router.post("/retrieval_tuning/profile/rollback")
async def compat_rollback_tuning_profile():
    return await ingest._tuning_rollback_profile()


@common.compat_router.get("/retrieval_tuning/profile/export")
async def compat_export_tuning_profile():
    return await ingest._tuning_export_profile()


@common.compat_router.get("/retrieval_tuning/profile/export_toml")
async def compat_export_tuning_profile_toml():
    return await ingest._tuning_export_profile()


@common.compat_router.post("/retrieval_tuning/tasks")
async def compat_create_tuning_task(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._tuning_create_task(payload)


@common.compat_router.get("/retrieval_tuning/tasks")
async def compat_list_tuning_tasks(limit: int = Query(50, ge=1, le=200)):
    return await ingest._tuning_list_tasks(limit)


@common.compat_router.get("/retrieval_tuning/tasks/{task_id}")
async def compat_get_tuning_task(task_id: str, include_rounds: bool = Query(False)):
    return await ingest._tuning_get_task(task_id, include_rounds)


@common.compat_router.get("/retrieval_tuning/tasks/{task_id}/rounds")
async def compat_get_tuning_rounds(
    task_id: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
):
    return await ingest._tuning_get_rounds(task_id, offset, limit)


@common.compat_router.post("/retrieval_tuning/tasks/{task_id}/cancel")
async def compat_cancel_tuning_task(task_id: str):
    return await ingest._tuning_cancel(task_id)


@common.compat_router.post("/retrieval_tuning/tasks/{task_id}/apply_best")
async def compat_apply_best_tuning_profile(
    task_id: str,
    payload: schemas.TuningApplyBestRequest = Body(default_factory=schemas.TuningApplyBestRequest),
):
    return await ingest._tuning_apply_best(task_id, payload)


@common.compat_router.post("/retrieval_tuning/tasks/{task_id}/apply-best")
async def compat_apply_best_tuning_profile_kebab(
    task_id: str,
    payload: schemas.TuningApplyBestRequest = Body(default_factory=schemas.TuningApplyBestRequest),
):
    return await ingest._tuning_apply_best(task_id, payload)


@common.compat_router.get("/retrieval_tuning/tasks/{task_id}/report")
async def compat_get_tuning_report(task_id: str, format: str = Query("md")):
    return await ingest._tuning_report(task_id, format)

