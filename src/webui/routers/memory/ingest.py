"""记忆导入与检索调优接口实现。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import uuid

from fastapi import UploadFile

from . import common, helpers, schemas


async def _import_settings() -> dict:
    return await common.memory_service.import_admin(action="get_settings")


async def _import_path_aliases() -> dict:
    return await common.memory_service.import_admin(action="get_path_aliases")


async def _import_guide() -> dict:
    payload = await common.memory_service.import_admin(action="get_guide")
    if not isinstance(payload, dict):
        payload = {"success": False, "error": "invalid_payload"}
    if isinstance(payload.get("content"), str):
        return payload

    settings = payload.get("settings") if isinstance(payload.get("settings"), dict) else None
    if settings is None:
        settings_payload = await common.memory_service.import_admin(action="get_settings")
        settings = settings_payload.get("settings") if isinstance(settings_payload.get("settings"), dict) else {}

    return {
        "success": True,
        "source": "local",
        "path": "generated://memory_import_guide",
        "content": helpers._build_import_guide_markdown(settings or {}),
        "settings": settings or {},
    }


async def _import_resolve_path(payload: dict[str, Any]) -> dict:
    return await common.memory_service.import_admin(action="resolve_path", **helpers._unwrap_payload(payload))


async def _import_create(action: str, payload: dict[str, Any]) -> dict:
    return await common.memory_service.import_admin(action=action, **helpers._validate_import_chat_id(helpers._unwrap_payload(payload)))


async def _import_list(limit: int) -> dict:
    listing = await common.memory_service.import_admin(action="list", limit=limit)
    if not isinstance(listing, dict):
        listing = {"success": False, "items": []}
    settings_payload = await common.memory_service.import_admin(action="get_settings")
    settings = settings_payload.get("settings") if isinstance(settings_payload.get("settings"), dict) else {}
    listing.setdefault("success", True)
    listing.setdefault("items", [])
    listing["settings"] = settings
    return listing


async def _import_get(task_id: str, include_chunks: bool) -> dict:
    return await common.memory_service.import_admin(action="get", task_id=task_id, include_chunks=include_chunks)


async def _import_chunks(task_id: str, file_id: str, offset: int, limit: int) -> dict:
    return await common.memory_service.import_admin(
        action="get_chunks",
        task_id=task_id,
        file_id=file_id,
        offset=offset,
        limit=limit,
    )


async def _import_cancel(task_id: str) -> dict:
    return await common.memory_service.import_admin(action="cancel", task_id=task_id)


async def _import_retry(task_id: str, payload: dict[str, Any]) -> dict:
    raw = helpers._unwrap_payload(payload)
    overrides = raw.get("overrides") if isinstance(raw.get("overrides"), dict) else raw
    return await common.memory_service.import_admin(action="retry_failed", task_id=task_id, overrides=overrides)


async def _tuning_settings() -> dict:
    return await common.memory_service.tuning_admin(action="get_settings")


async def _tuning_profile() -> dict:
    profile = await common.memory_service.tuning_admin(action="get_profile")
    if not isinstance(profile, dict):
        profile = {"success": False, "profile": {}}
    if not isinstance(profile.get("settings"), dict):
        settings = await common.memory_service.tuning_admin(action="get_settings")
        profile["settings"] = settings.get("settings") if isinstance(settings.get("settings"), dict) else {}
    return profile


async def _tuning_apply_profile(payload: schemas.TuningApplyProfileRequest) -> dict:
    return await common.memory_service.tuning_admin(
        action="apply_profile",
        profile=payload.profile,
        reason=payload.reason,
        validate=payload.validate_result,
    )


async def _tuning_rollback_profile() -> dict:
    return await common.memory_service.tuning_admin(action="rollback_profile")


async def _tuning_export_profile() -> dict:
    return await common.memory_service.tuning_admin(action="export_profile")


async def _tuning_create_task(payload: dict[str, Any]) -> dict:
    return await common.memory_service.tuning_admin(action="create_task", payload=helpers._unwrap_payload(payload))


async def _tuning_list_tasks(limit: int) -> dict:
    return await common.memory_service.tuning_admin(action="list_tasks", limit=limit)


async def _tuning_get_task(task_id: str, include_rounds: bool) -> dict:
    return await common.memory_service.tuning_admin(action="get_task", task_id=task_id, include_rounds=include_rounds)


async def _tuning_get_rounds(task_id: str, offset: int, limit: int) -> dict:
    return await common.memory_service.tuning_admin(action="get_rounds", task_id=task_id, offset=offset, limit=limit)


async def _tuning_cancel(task_id: str) -> dict:
    return await common.memory_service.tuning_admin(action="cancel", task_id=task_id)


async def _tuning_apply_best(task_id: str, payload: schemas.TuningApplyBestRequest | None = None) -> dict:
    body = payload or schemas.TuningApplyBestRequest()
    result = await common.memory_service.tuning_admin(
        action="apply_best",
        task_id=task_id,
        validate=body.validate_result,
    )
    if not isinstance(result, dict):
        return {"success": False, "error": "invalid_payload", "persisted": False}
    result.setdefault("persisted", False)
    if not bool(result.get("success", False)) or not body.persist:
        return result

    runtime_payload = await common.memory_service.runtime_admin(action="get_config")
    runtime_config = runtime_payload.get("config") if isinstance(runtime_payload, dict) else None
    if not isinstance(runtime_config, dict):
        result["persisted"] = False
        result["persist_error"] = "runtime_config_unavailable"
        return result

    try:
        persist_payload = await common.a_memorix_host_service.update_config(runtime_config)
    except Exception as exc:
        result["persisted"] = False
        result["persist_error"] = f"persist_failed: {exc}"
        return result
    result["persisted"] = bool(isinstance(persist_payload, dict) and persist_payload.get("success", False))
    result["persist_result"] = persist_payload
    return result


async def _tuning_report(task_id: str, fmt: str) -> dict:
    payload_raw = await common.memory_service.tuning_admin(action="get_report", task_id=task_id, format=fmt)
    payload = payload_raw if isinstance(payload_raw, dict) else {}
    report_raw = payload.get("report")
    report = report_raw if isinstance(report_raw, dict) else {}
    return {
        "success": bool(payload.get("success", False)),
        "format": report.get("format", fmt),
        "content": report.get("content", ""),
        "path": report.get("path", ""),
        "error": payload.get("error", ""),
    }


async def _stage_upload_files(files: list[UploadFile]) -> tuple[Path, list[dict[str, Any]]]:
    common.resolve_attr("STAGING_ROOT").mkdir(parents=True, exist_ok=True)
    staging_dir = common.resolve_attr("STAGING_ROOT") / uuid.uuid4().hex
    staging_dir.mkdir(parents=True, exist_ok=True)
    staged_files: list[dict[str, Any]] = []
    for index, upload in enumerate(files):
        filename = Path(upload.filename or f"upload_{index}.txt").name
        target = staging_dir / f"{index:03d}_{filename}"
        content = await upload.read()
        target.write_bytes(content)
        staged_files.append(
            {
                "filename": filename,
                "staged_path": str(target.resolve()),
                "size": len(content),
            }
        )
    return staging_dir, staged_files


