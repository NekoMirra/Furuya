"""人物画像与反馈纠正接口实现。"""

from __future__ import annotations

from typing import Any

from . import common, helpers, schemas


async def _profile_query(
    *,
    person_id: str,
    person_keyword: str,
    platform: str,
    user_id: str,
    limit: int,
    force_refresh: bool,
) -> dict:
    clean_person_id = str(person_id or "").strip()
    if not clean_person_id and str(platform or "").strip() and str(user_id or "").strip():
        clean_person_id = common.resolve_attr("resolve_person_id_for_memory")(
            platform=str(platform or "").strip(),
            user_id=str(user_id or "").strip(),
            strict_known=False,
        )
    return await common.memory_service.profile_admin(
        action="query",
        person_id=clean_person_id,
        person_keyword=person_keyword,
        limit=limit,
        force_refresh=force_refresh,
    )



async def _profile_list(limit: int) -> dict:
    payload = await common.memory_service.profile_admin(action="list", limit=limit)
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        return payload

    items = []
    for item in payload["items"]:
        if not isinstance(item, dict):
            items.append(item)
            continue
        enriched = dict(item)
        person_id = str(enriched.get("person_id", "") or "").strip()
        enriched["person_name"] = common.resolve_attr("_get_person_name_for_person_id")(person_id)
        items.append(enriched)

    payload = dict(payload)
    payload["items"] = items
    return payload


async def _profile_search(
    *,
    person_id: str,
    person_keyword: str,
    platform: str,
    user_id: str,
    limit: int,
) -> dict:
    clean_person_id = str(person_id or "").strip()
    if not clean_person_id and str(platform or "").strip() and str(user_id or "").strip():
        clean_person_id = common.resolve_attr("resolve_person_id_for_memory")(
            platform=str(platform or "").strip(),
            user_id=str(user_id or "").strip(),
            strict_known=False,
        )

    payload = await common.resolve_attr("_profile_list")(max(limit, 200))
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        return payload

    keyword = str(person_keyword or "").strip().lower()

    def _matches(item: dict) -> bool:
        if clean_person_id and str(item.get("person_id", "") or "").strip() != clean_person_id:
            return False
        if not keyword:
            return True

        override = item.get("manual_override")
        override_text = ""
        if isinstance(override, dict):
            override_text = str(override.get("override_text", "") or override.get("text", "") or "")
        elif isinstance(override, str):
            override_text = override

        haystack = "\n".join(
            [
                str(item.get("person_id", "") or ""),
                str(item.get("person_name", "") or ""),
                str(item.get("profile_text", "") or ""),
                str(item.get("source_note", "") or ""),
                override_text,
            ]
        ).lower()
        return keyword in haystack

    items = [item for item in payload["items"] if isinstance(item, dict) and _matches(item)]
    items = items[:limit]
    return {
        "success": True,
        "items": items,
        "count": len(items),
        "query": {
            "person_id": clean_person_id,
            "person_keyword": person_keyword,
            "platform": platform,
            "user_id": user_id,
        },
    }


async def _profile_set_override(payload: schemas.ProfileOverrideRequest) -> dict:
    return await common.memory_service.profile_admin(
        action="set_override",
        person_id=payload.person_id,
        override_text=payload.override_text,
        updated_by=payload.updated_by,
        source=payload.source,
    )


async def _profile_delete_override(person_id: str) -> dict:
    return await common.memory_service.profile_admin(action="delete_override", person_id=person_id)


async def _profile_evidence(person_id: str, limit: int, force_refresh: bool) -> dict:
    return await common.memory_service.profile_admin(
        action="evidence",
        person_id=person_id,
        limit=limit,
        force_refresh=force_refresh,
    )


async def _profile_correct_evidence(person_id: str, payload: schemas.ProfileEvidenceCorrectRequest) -> dict:
    return await common.memory_service.profile_admin(
        action="correct_evidence",
        person_id=person_id,
        evidence_type=payload.evidence_type,
        hash=payload.hash,
        requested_by=payload.requested_by,
        reason=payload.reason,
        refresh=payload.refresh,
        limit=payload.limit,
    )


async def _feedback_list(limit: int, status: str, rollback_status: str, query: str) -> dict:
    statuses = [item.strip() for item in str(status or "").split(",") if item.strip()]
    rollback_statuses = [item.strip() for item in str(rollback_status or "").split(",") if item.strip()]
    return await common.memory_service.feedback_admin(
        action="list",
        limit=limit,
        statuses=statuses,
        rollback_statuses=rollback_statuses,
        query=query,
    )


async def _feedback_get(task_id: int) -> dict:
    return await common.memory_service.feedback_admin(action="get", task_id=task_id)


async def _feedback_rollback(task_id: int, payload: schemas.FeedbackRollbackRequest) -> dict:
    return await common.memory_service.feedback_admin(
        action="rollback",
        task_id=task_id,
        requested_by=payload.requested_by,
        reason=payload.reason,
    )


