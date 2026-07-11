"""记忆运行时、配置、维护、删除与纠正接口实现。"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException
import tomlkit

from . import common, helpers, schemas


async def _runtime_save() -> dict:
    return await common.memory_service.runtime_admin(action="save")


async def _runtime_config() -> dict:
    payload = await common.memory_service.runtime_admin(action="get_config")
    config = payload.get("config") if isinstance(payload.get("config"), dict) else {}
    integration = config.get("integration") if isinstance(config.get("integration"), dict) else {}
    candidate_limit = integration.get("fuzzy_modify_candidate_limit")
    if candidate_limit is not None:
        payload["fuzzy_modify_candidate_limit"] = candidate_limit
    return payload


async def _runtime_self_check(refresh: bool) -> dict:
    return await common.memory_service.runtime_admin(action="refresh_self_check" if refresh else "self_check")


async def _runtime_auto_save(enabled: bool | None = None) -> dict:
    if enabled is None:
        config = await common.memory_service.runtime_admin(action="get_config")
        return {"success": bool(config.get("success", False)), "auto_save": bool(config.get("auto_save", False))}
    return await common.memory_service.runtime_admin(action="set_auto_save", enabled=enabled)


async def _runtime_rebuild_vectors(payload: schemas.VectorRebuildRequest) -> dict:
    return await common.memory_service.runtime_admin(
        action="rebuild_all_vectors",
        timeout_ms=600000,
        dry_run=payload.dry_run,
        batch_size=payload.batch_size,
        include_relations=payload.include_relations,
    )


async def _memory_config_schema() -> dict:
    return {
        "success": True,
        "schema": common.a_memorix_host_service.get_config_schema(),
        "path": str(common.a_memorix_host_service.get_config_path()),
    }


async def _memory_config_get() -> dict:
    return {
        "success": True,
        "config": common.a_memorix_host_service.get_config(),
        "path": str(common.a_memorix_host_service.get_config_path()),
    }


async def _memory_config_get_raw() -> dict:
    raw_payload = common.a_memorix_host_service.get_raw_config_with_meta()
    return {
        "success": True,
        "config": str(raw_payload.get("config", "") or ""),
        "exists": bool(raw_payload.get("exists", False)),
        "using_default": bool(raw_payload.get("using_default", False)),
        "path": str(common.a_memorix_host_service.get_config_path()),
    }


async def _memory_config_update(payload: schemas.MemoryConfigUpdateRequest) -> dict:
    return await common.a_memorix_host_service.update_config(payload.config)


async def _memory_config_update_raw(payload: schemas.MemoryRawConfigUpdateRequest) -> dict:
    try:
        tomlkit.loads(payload.config)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"TOML 格式错误: {exc}") from exc
    return await common.a_memorix_host_service.update_raw_config(payload.config)


async def _maintenance_recycle_bin(limit: int) -> dict:
    return await common.memory_service.get_recycle_bin(limit=limit)


async def _maintenance_restore(payload: schemas.MaintainRequest) -> dict:
    return (await common.memory_service.restore_memory(target=payload.target)).to_dict()


async def _maintenance_reinforce(payload: schemas.MaintainRequest) -> dict:
    return (await common.memory_service.reinforce_memory(target=payload.target)).to_dict()


async def _maintenance_freeze(payload: schemas.MaintainRequest) -> dict:
    return (await common.memory_service.freeze_memory(target=payload.target)).to_dict()


async def _maintenance_protect(payload: schemas.MaintainRequest) -> dict:
    return (await common.memory_service.protect_memory(target=payload.target, hours=payload.hours)).to_dict()


async def _v5_status(target: str, limit: int) -> dict:
    return await common.memory_service.v5_admin(action="status", target=target, limit=limit)


async def _v5_recycle_bin(limit: int) -> dict:
    return await common.memory_service.v5_admin(action="recycle_bin", limit=limit)


async def _v5_action(action: str, payload: schemas.V5ActionRequest) -> dict:
    kwargs: dict[str, Any] = {
        "target": payload.target,
        "reason": payload.reason,
        "updated_by": payload.updated_by,
    }
    if payload.strength is not None:
        kwargs["strength"] = payload.strength
    return await common.memory_service.v5_admin(action=action, **kwargs)


async def _delete_preview(payload: schemas.DeleteActionRequest) -> dict:
    return await common.memory_service.delete_admin(action="preview", mode=payload.mode, selector=payload.selector)


async def _delete_execute(payload: schemas.DeleteActionRequest) -> dict:
    return await common.memory_service.delete_admin(
        action="execute",
        mode=payload.mode,
        selector=payload.selector,
        reason=payload.reason,
        requested_by=payload.requested_by,
    )


async def _delete_restore(payload: schemas.DeleteRestoreRequest) -> dict:
    return await common.memory_service.delete_admin(
        action="restore",
        mode=payload.mode,
        selector=payload.selector,
        operation_id=payload.operation_id,
        reason=payload.reason,
        requested_by=payload.requested_by,
    )


async def _delete_list(limit: int, mode: str) -> dict:
    return await common.memory_service.delete_admin(action="list_operations", limit=limit, mode=mode)


async def _delete_get(operation_id: str) -> dict:
    return await common.memory_service.delete_admin(action="get_operation", operation_id=operation_id)


async def _delete_purge(payload: schemas.DeletePurgeRequest) -> dict:
    return await common.memory_service.delete_admin(
        action="purge",
        grace_hours=payload.grace_hours,
        limit=payload.limit,
    )


async def _memory_correction_preview(payload: schemas.MemoryCorrectionPreviewRequest) -> dict:
    resolved_chat_id = helpers._resolve_memory_correction_chat_id(payload.chat_id)
    return await common.memory_service.memory_correction_admin(
        action="preview",
        request_text=payload.request_text,
        scope=payload.scope,
        person_id=payload.person_id,
        person_keyword=payload.person_keyword,
        chat_id=resolved_chat_id,
        limit=payload.limit,
        requested_by=payload.requested_by,
        reason=payload.reason,
    )


async def _memory_correction_execute(payload: schemas.MemoryCorrectionExecuteRequest) -> dict:
    return await common.memory_service.memory_correction_admin(
        action="execute",
        plan_id=payload.plan_id,
        confirmed=payload.confirmed,
        requested_by=payload.requested_by,
        reason=payload.reason,
    )


async def _memory_correction_rollback(plan_id: str, payload: schemas.MemoryCorrectionRollbackRequest) -> dict:
    return await common.memory_service.memory_correction_admin(
        action="rollback",
        plan_id=plan_id,
        requested_by=payload.requested_by,
        reason=payload.reason,
    )


async def _fuzzy_modify_preview(payload: schemas.FuzzyModifyPreviewRequest) -> dict:
    return await _memory_correction_preview(payload)


async def _fuzzy_modify_execute(payload: schemas.FuzzyModifyExecuteRequest) -> dict:
    return await _memory_correction_execute(payload)


async def _fuzzy_modify_rollback(plan_id: str, payload: schemas.FuzzyModifyRollbackRequest) -> dict:
    return await _memory_correction_rollback(plan_id, payload)


