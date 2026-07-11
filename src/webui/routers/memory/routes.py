"""记忆主路由（/memory/*）。"""

from __future__ import annotations

from typing import Any

from fastapi import Body, File, Form, Query, UploadFile
import json
import shutil

from . import admin, common, graph, helpers, ingest, profile, schemas, search


@common.router.get("/graph")
async def get_memory_graph(limit: int = Query(200, ge=1, le=5000)):
    return await graph._graph_get(limit)


@common.router.get("/graph/search")
async def search_memory_graph(
    query: str = Query(..., min_length=1),
    limit: int = Query(50, ge=1, le=200),
):
    return await graph._graph_search(query, limit)


@common.router.get("/graph/node-detail")
async def get_memory_graph_node_detail(
    node_id: str = Query(..., min_length=1),
    relation_limit: int = Query(20, ge=1, le=100),
    paragraph_limit: int = Query(20, ge=1, le=100),
    evidence_node_limit: int = Query(80, ge=12, le=200),
):
    return await graph._graph_get_node_detail(
        node_id,
        relation_limit=relation_limit,
        paragraph_limit=paragraph_limit,
        evidence_node_limit=evidence_node_limit,
    )


@common.router.get("/graph/edge-detail")
async def get_memory_graph_edge_detail(
    source: str = Query(..., min_length=1),
    target: str = Query(..., min_length=1),
    paragraph_limit: int = Query(20, ge=1, le=100),
    evidence_node_limit: int = Query(80, ge=12, le=200),
):
    return await graph._graph_get_edge_detail(
        source,
        target,
        paragraph_limit=paragraph_limit,
        evidence_node_limit=evidence_node_limit,
    )


@common.router.get("/graph/paragraph-detail")
async def get_memory_graph_paragraph_detail(
    paragraph_hash: str = Query(..., min_length=1),
    evidence_node_limit: int = Query(80, ge=12, le=200),
):
    return await graph._graph_get_paragraph_detail(paragraph_hash, evidence_node_limit)


@common.router.post("/graph/node")
async def create_memory_node(payload: schemas.NodeRequest):
    return await graph._graph_create_node(payload)


@common.router.delete("/graph/node")
async def delete_memory_node(payload: schemas.NodeRequest):
    return await graph._graph_delete_node(payload)


@common.router.post("/graph/node/rename")
async def rename_memory_node(payload: schemas.NodeRenameRequest):
    return await graph._graph_rename_node(payload)


@common.router.post("/graph/edge")
async def create_memory_edge(payload: schemas.EdgeCreateRequest):
    return await graph._graph_create_edge(payload)


@common.router.delete("/graph/edge")
async def delete_memory_edge(payload: schemas.EdgeDeleteRequest):
    return await graph._graph_delete_edge(payload)


@common.router.post("/graph/edge/weight")
async def update_memory_edge_weight(payload: schemas.EdgeWeightRequest):
    return await graph._graph_update_edge_weight(payload)


@common.router.get("/sources")
async def list_memory_sources():
    return await search._source_list()


@common.router.post("/sources/delete")
async def delete_memory_source(payload: schemas.SourceDeleteRequest):
    return await search._source_delete(payload)


@common.router.post("/sources/batch-delete")
async def batch_delete_memory_sources(payload: schemas.SourceBatchDeleteRequest):
    return await search._source_batch_delete(payload)


@common.router.get("/query/aggregate")
async def query_memory_aggregate(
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


@common.router.get("/timeline", response_model=schemas.MemoryTimelineResponse)
async def get_memory_timeline(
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


@common.router.get("/episodes")
async def list_memory_episodes(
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


@common.router.get("/episodes/status")
async def get_memory_episode_status(limit: int = Query(20, ge=1, le=200)):
    return await search._episode_status(limit)


@common.router.get("/episodes/{episode_id}")
async def get_memory_episode(episode_id: str):
    return await search._episode_get(episode_id)


@common.router.post("/episodes/rebuild")
async def rebuild_memory_episodes(payload: schemas.EpisodeRebuildRequest):
    return await search._episode_rebuild(payload)


@common.router.post("/episodes/process-pending")
async def process_memory_episode_pending(payload: schemas.EpisodeProcessPendingRequest):
    return await search._episode_process_pending(payload)


@common.router.get("/profiles/query")
async def query_memory_profile(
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


@common.router.get("/profiles")
async def list_memory_profiles(limit: int = Query(50, ge=1, le=200)):
    return await common.resolve_attr("_profile_list")(limit)


@common.router.get("/profiles/search")
async def search_memory_profiles(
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


@common.router.post("/profiles/override")
async def set_memory_profile_override(payload: schemas.ProfileOverrideRequest):
    return await profile._profile_set_override(payload)


@common.router.delete("/profiles/override/{person_id}")
async def delete_memory_profile_override(person_id: str):
    return await profile._profile_delete_override(person_id)


@common.router.get("/profiles/{person_id}/evidence")
async def get_memory_profile_evidence(
    person_id: str,
    limit: int = Query(12, ge=1, le=100),
    force_refresh: bool = Query(False),
):
    return await profile._profile_evidence(person_id, limit, force_refresh)


@common.router.post("/profiles/{person_id}/evidence/correct")
async def correct_memory_profile_evidence(person_id: str, payload: schemas.ProfileEvidenceCorrectRequest):
    return await profile._profile_correct_evidence(person_id, payload)


@common.router.get("/feedback-corrections")
async def list_memory_feedback_corrections(
    limit: int = Query(50, ge=1, le=200),
    status: str = Query(""),
    rollback_status: str = Query(""),
    query: str = Query(""),
):
    return await profile._feedback_list(limit, status, rollback_status, query)


@common.router.get("/feedback-corrections/{task_id}")
async def get_memory_feedback_correction(task_id: int):
    return await profile._feedback_get(task_id)


@common.router.post("/feedback-corrections/{task_id}/rollback")
async def rollback_memory_feedback_correction(task_id: int, payload: schemas.FeedbackRollbackRequest):
    return await profile._feedback_rollback(task_id, payload)


@common.router.post("/runtime/save")
async def save_memory_runtime():
    return await admin._runtime_save()


@common.router.get("/config/schema")
async def get_memory_config_schema():
    return await admin._memory_config_schema()


@common.router.get("/config")
async def get_memory_config():
    return await admin._memory_config_get()


@common.router.put("/config")
async def update_memory_config(payload: schemas.MemoryConfigUpdateRequest):
    return await admin._memory_config_update(payload)


@common.router.get("/config/raw")
async def get_memory_config_raw():
    return await admin._memory_config_get_raw()


@common.router.put("/config/raw")
async def update_memory_config_raw(payload: schemas.MemoryRawConfigUpdateRequest):
    return await admin._memory_config_update_raw(payload)


@common.router.get("/runtime/config")
async def get_memory_runtime_config():
    return await admin._runtime_config()


@common.router.get("/runtime/self-check")
async def get_memory_runtime_self_check():
    return await admin._runtime_self_check(False)


@common.router.post("/runtime/self-check/refresh")
async def refresh_memory_runtime_self_check():
    return await admin._runtime_self_check(True)


@common.router.get("/runtime/auto-save")
async def get_memory_runtime_auto_save():
    return await admin._runtime_auto_save(None)


@common.router.post("/runtime/auto-save")
async def set_memory_runtime_auto_save(payload: schemas.AutoSaveRequest):
    return await admin._runtime_auto_save(payload.enabled)


@common.router.post("/runtime/vectors/rebuild")
async def rebuild_memory_runtime_vectors(payload: schemas.VectorRebuildRequest):
    return await admin._runtime_rebuild_vectors(payload)


@common.router.get("/maintenance/recycle-bin")
async def get_memory_recycle_bin(limit: int = Query(50, ge=1, le=200)):
    return await admin._maintenance_recycle_bin(limit)


@common.router.post("/maintenance/restore")
async def restore_memory_relation(payload: schemas.MaintainRequest):
    return await admin._maintenance_restore(payload)


@common.router.post("/maintenance/reinforce")
async def reinforce_memory_relation(payload: schemas.MaintainRequest):
    return await admin._maintenance_reinforce(payload)


@common.router.post("/maintenance/freeze")
async def freeze_memory_relation(payload: schemas.MaintainRequest):
    return await admin._maintenance_freeze(payload)


@common.router.post("/maintenance/protect")
async def protect_memory_relation(payload: schemas.MaintainRequest):
    return await admin._maintenance_protect(payload)


@common.router.get("/v5/status")
async def get_memory_v5_status(
    target: str = Query(""),
    limit: int = Query(50, ge=1, le=200),
):
    return await admin._v5_status(target, limit)


@common.router.get("/v5/recycle-bin")
async def get_memory_v5_recycle_bin(limit: int = Query(50, ge=1, le=200)):
    return await admin._v5_recycle_bin(limit)


@common.router.post("/v5/reinforce")
async def reinforce_memory_v5(payload: schemas.V5ActionRequest):
    return await admin._v5_action("reinforce", payload)


@common.router.post("/v5/weaken")
async def weaken_memory_v5(payload: schemas.V5ActionRequest):
    return await admin._v5_action("weaken", payload)


@common.router.post("/v5/remember-forever")
async def remember_forever_memory_v5(payload: schemas.V5ActionRequest):
    return await admin._v5_action("remember_forever", payload)


@common.router.post("/v5/forget")
async def forget_memory_v5(payload: schemas.V5ActionRequest):
    return await admin._v5_action("forget", payload)


@common.router.post("/v5/restore")
async def restore_memory_v5(payload: schemas.V5ActionRequest):
    return await admin._v5_action("restore", payload)


@common.router.post("/delete/preview")
async def preview_memory_delete(payload: schemas.DeleteActionRequest):
    return await admin._delete_preview(payload)


@common.router.post("/delete/execute")
async def execute_memory_delete(payload: schemas.DeleteActionRequest):
    return await admin._delete_execute(payload)


@common.router.post("/delete/restore")
async def restore_memory_delete(payload: schemas.DeleteRestoreRequest):
    return await admin._delete_restore(payload)


@common.router.get("/delete/operations")
async def list_memory_delete_operations(
    limit: int = Query(50, ge=1, le=200),
    mode: str = Query(""),
):
    return await admin._delete_list(limit, mode)


@common.router.get("/delete/operations/{operation_id}")
async def get_memory_delete_operation(operation_id: str):
    return await admin._delete_get(operation_id)


@common.router.post("/delete/purge")
async def purge_memory_delete(payload: schemas.DeletePurgeRequest):
    return await admin._delete_purge(payload)


@common.router.post("/fuzzy-modify/preview")
async def preview_memory_fuzzy_modify(payload: schemas.FuzzyModifyPreviewRequest):
    return await admin._fuzzy_modify_preview(payload)


@common.router.post("/corrections/preview")
async def preview_memory_correction(payload: schemas.MemoryCorrectionPreviewRequest):
    return await admin._memory_correction_preview(payload)


@common.router.post("/fuzzy-modify/execute")
async def execute_memory_fuzzy_modify(payload: schemas.FuzzyModifyExecuteRequest):
    return await admin._fuzzy_modify_execute(payload)


@common.router.post("/corrections/execute")
async def execute_memory_correction(payload: schemas.MemoryCorrectionExecuteRequest):
    return await admin._memory_correction_execute(payload)


@common.router.get("/fuzzy-modify/plans")
async def list_memory_fuzzy_modify_plans(
    limit: int = Query(50, ge=1, le=200),
    status: str = Query(""),
    scope: str = Query(""),
):
    return await common.memory_service.memory_correction_admin(
        action="list",
        limit=limit,
        status=status,
        scope=scope,
    )


@common.router.get("/corrections/plans")
async def list_memory_correction_plans(
    limit: int = Query(50, ge=1, le=200),
    status: str = Query(""),
    scope: str = Query(""),
):
    return await common.memory_service.memory_correction_admin(
        action="list",
        limit=limit,
        status=status,
        scope=scope,
    )


@common.router.get("/fuzzy-modify/plans/{plan_id}")
async def get_memory_fuzzy_modify_plan(plan_id: str):
    return await common.memory_service.memory_correction_admin(action="get", plan_id=plan_id)


@common.router.get("/corrections/plans/{plan_id}")
async def get_memory_correction_plan(plan_id: str):
    return await common.memory_service.memory_correction_admin(action="get", plan_id=plan_id)


@common.router.post("/fuzzy-modify/plans/{plan_id}/rollback")
async def rollback_memory_fuzzy_modify_plan(plan_id: str, payload: schemas.FuzzyModifyRollbackRequest):
    return await admin._fuzzy_modify_rollback(plan_id, payload)


@common.router.post("/corrections/plans/{plan_id}/rollback")
async def rollback_memory_correction_plan(plan_id: str, payload: schemas.MemoryCorrectionRollbackRequest):
    return await admin._memory_correction_rollback(plan_id, payload)


@common.router.get("/import/settings")
async def get_memory_import_settings():
    return await ingest._import_settings()


@common.router.get("/import/path-aliases")
async def get_memory_import_path_aliases():
    return await ingest._import_path_aliases()


@common.router.get("/import/chat-targets", response_model=schemas.ImportChatTargetsResponse)
async def get_memory_import_chat_targets():
    return await helpers._import_chat_targets()


@common.router.get("/import/guide")
async def get_memory_import_guide():
    return await ingest._import_guide()


@common.router.post("/import/resolve-path")
async def resolve_memory_import_path(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_resolve_path(payload)


@common.router.post("/import/upload")
async def create_memory_import_upload(
    files: list[UploadFile] = File(...),
    payload_json: str = Form("{}"),
):
    staging_dir, staged_files = await ingest._stage_upload_files(files)
    try:
        try:
            payload = json.loads(payload_json or "{}")
        except Exception:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        payload["staged_files"] = staged_files
        return await ingest._import_create("create_upload", payload)
    finally:
        shutil.rmtree(staging_dir, ignore_errors=True)


@common.router.post("/import/paste")
async def create_memory_import_paste(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_create("create_paste", payload)


@common.router.post("/import/raw-scan")
async def create_memory_import_raw_scan(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_create("create_raw_scan", payload)


@common.router.post("/import/lpmm-openie")
async def create_memory_import_lpmm_openie(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_create("create_lpmm_openie", payload)


@common.router.post("/import/lpmm-convert")
async def create_memory_import_lpmm_convert(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_create("create_lpmm_convert", payload)


@common.router.post("/import/temporal-backfill")
async def create_memory_import_temporal_backfill(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_create("create_temporal_backfill", payload)


@common.router.post("/import/maibot-migration")
async def create_memory_import_maibot_migration(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_create("create_maibot_migration", payload)


@common.router.get("/import/tasks")
async def list_memory_import_tasks(limit: int = Query(50, ge=1, le=200)):
    return await ingest._import_list(limit)


@common.router.get("/import/tasks/{task_id}")
async def get_memory_import_task(task_id: str, include_chunks: bool = Query(False)):
    return await ingest._import_get(task_id, include_chunks)


@common.router.get("/import/tasks/{task_id}/chunks/{file_id}")
async def get_memory_import_chunks(
    task_id: str,
    file_id: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
):
    return await ingest._import_chunks(task_id, file_id, offset, limit)


@common.router.post("/import/tasks/{task_id}/cancel")
async def cancel_memory_import_task(task_id: str):
    return await ingest._import_cancel(task_id)


@common.router.post("/import/tasks/{task_id}/retry")
async def retry_memory_import_task(task_id: str, payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._import_retry(task_id, payload)


@common.router.get("/retrieval_tuning/settings")
async def get_memory_tuning_settings():
    return await ingest._tuning_settings()


@common.router.get("/retrieval_tuning/profile")
async def get_memory_tuning_profile():
    return await ingest._tuning_profile()


@common.router.post("/retrieval_tuning/profile/apply")
async def apply_memory_tuning_profile(payload: schemas.TuningApplyProfileRequest):
    return await ingest._tuning_apply_profile(payload)


@common.router.post("/retrieval_tuning/profile/rollback")
async def rollback_memory_tuning_profile():
    return await ingest._tuning_rollback_profile()


@common.router.get("/retrieval_tuning/profile/export")
async def export_memory_tuning_profile():
    return await ingest._tuning_export_profile()


@common.router.post("/retrieval_tuning/tasks")
async def create_memory_tuning_task(payload: dict[str, Any] = Body(default_factory=dict)):
    return await ingest._tuning_create_task(payload)


@common.router.get("/retrieval_tuning/tasks")
async def list_memory_tuning_tasks(limit: int = Query(50, ge=1, le=200)):
    return await ingest._tuning_list_tasks(limit)


@common.router.get("/retrieval_tuning/tasks/{task_id}")
async def get_memory_tuning_task(task_id: str, include_rounds: bool = Query(False)):
    return await ingest._tuning_get_task(task_id, include_rounds)


@common.router.get("/retrieval_tuning/tasks/{task_id}/rounds")
async def get_memory_tuning_rounds(
    task_id: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
):
    return await ingest._tuning_get_rounds(task_id, offset, limit)


@common.router.post("/retrieval_tuning/tasks/{task_id}/cancel")
async def cancel_memory_tuning_task(task_id: str):
    return await ingest._tuning_cancel(task_id)


@common.router.post("/retrieval_tuning/tasks/{task_id}/apply-best")
async def apply_best_memory_tuning_profile(
    task_id: str,
    payload: schemas.TuningApplyBestRequest = Body(default_factory=schemas.TuningApplyBestRequest),
):
    return await ingest._tuning_apply_best(task_id, payload)


@common.router.get("/retrieval_tuning/tasks/{task_id}/report")
async def get_memory_tuning_report(task_id: str, format: str = Query("md")):
    return await ingest._tuning_report(task_id, format)


