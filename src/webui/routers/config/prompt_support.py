"""Prompt 路径、版本与校验辅助函数。"""

from pathlib import Path
from typing import Any, Dict, List
import json
import time

from fastapi import HTTPException

from src.common.prompt_i18n import extract_prompt_placeholders

from . import common
from .schemas import PromptValidationResult, PromptVersionInfo


def _safe_prompt_path(language: str, filename: str) -> Path:
    """校验并解析 prompts 下的文件路径。"""

    normalized_language = language.strip()
    normalized_filename = filename.strip()

    if not normalized_language or any(part in normalized_language for part in ("..", "/", "\\")):
        raise HTTPException(status_code=400, detail="无效的 Prompt 语言目录")
    if not normalized_filename.endswith(".prompt") or any(part in normalized_filename for part in ("..", "/", "\\")):
        raise HTTPException(status_code=400, detail="无效的 Prompt 文件名")

    prompt_path = (common.resolve_attr("PROMPTS_DIR") / normalized_language / normalized_filename).resolve()
    prompts_root = common.resolve_attr("PROMPTS_DIR").resolve()
    try:
        prompt_path.relative_to(prompts_root)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Prompt 路径越界") from exc
    return prompt_path


def _safe_custom_prompt_path(language: str, filename: str) -> Path:
    """校验并解析 data/custom_prompts 下的用户覆盖文件路径。"""

    normalized_language = language.strip()
    normalized_filename = filename.strip()

    if not normalized_language or any(part in normalized_language for part in ("..", "/", "\\")):
        raise HTTPException(status_code=400, detail="无效的 Prompt 语言目录")
    if not normalized_filename.endswith(".prompt") or any(part in normalized_filename for part in ("..", "/", "\\")):
        raise HTTPException(status_code=400, detail="无效的 Prompt 文件名")

    prompt_path = (common.resolve_attr("CUSTOM_PROMPTS_DIR") / normalized_language / normalized_filename).resolve()
    custom_prompts_root = common.resolve_attr("CUSTOM_PROMPTS_DIR").resolve()
    try:
        prompt_path.relative_to(custom_prompts_root)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Prompt 路径越界") from exc
    return prompt_path


def _safe_prompt_version_id(version_id: str) -> str:
    """校验 Prompt 自定义版本 ID。"""

    normalized_version_id = version_id.strip()
    if (
        not normalized_version_id
        or normalized_version_id in {".", ".."}
        or not common.resolve_attr("_PROMPT_VERSION_ID_PATTERN").fullmatch(normalized_version_id)
    ):
        raise HTTPException(status_code=400, detail="无效的 Prompt 版本 ID")
    return normalized_version_id


def _safe_custom_prompt_versions_dir(language: str, filename: str) -> Path:
    """解析指定 Prompt 的自定义版本目录。"""

    custom_prompt_path = _safe_custom_prompt_path(language, filename)
    versions_dir = custom_prompt_path.parent / ".versions" / custom_prompt_path.stem
    custom_prompts_root = common.resolve_attr("CUSTOM_PROMPTS_DIR").resolve()
    resolved_versions_dir = versions_dir.resolve()
    try:
        resolved_versions_dir.relative_to(custom_prompts_root)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Prompt 版本路径越界") from exc
    return resolved_versions_dir


def _prompt_version_manifest_path(language: str, filename: str) -> Path:
    return _safe_custom_prompt_versions_dir(language, filename) / "manifest.json"


def _prompt_version_file_path(language: str, filename: str, version_id: str) -> Path:
    normalized_version_id = _safe_prompt_version_id(version_id)
    version_path = _safe_custom_prompt_versions_dir(language, filename) / f"{normalized_version_id}.prompt"
    versions_dir = _safe_custom_prompt_versions_dir(language, filename).resolve()
    resolved_version_path = version_path.resolve()
    try:
        resolved_version_path.relative_to(versions_dir)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Prompt 版本路径越界") from exc
    return resolved_version_path


def _read_prompt_version_manifest(language: str, filename: str) -> Dict[str, Any]:
    manifest_path = _prompt_version_manifest_path(language, filename)
    if not manifest_path.exists():
        return {"active_version_id": None, "versions": []}

    try:
        raw_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=500, detail=f"Prompt 版本清单损坏: {manifest_path}") from exc

    if not isinstance(raw_manifest, dict):
        raise HTTPException(status_code=500, detail=f"Prompt 版本清单格式错误: {manifest_path}")

    versions = raw_manifest.get("versions", [])
    if not isinstance(versions, list):
        versions = []

    return {
        "active_version_id": raw_manifest.get("active_version_id")
        if isinstance(raw_manifest.get("active_version_id"), str)
        else None,
        "versions": [version for version in versions if isinstance(version, dict)],
    }


def _write_prompt_version_manifest(language: str, filename: str, manifest: Dict[str, Any]) -> None:
    manifest_path = _prompt_version_manifest_path(language, filename)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")



def _create_prompt_version_id(language: str, filename: str) -> str:
    base_version_id = time.strftime("v%Y%m%d%H%M%S")
    version_id = base_version_id
    suffix = 2
    while _prompt_version_file_path(language, filename, version_id).exists():
        version_id = f"{base_version_id}-{suffix}"
        suffix += 1
    return version_id


def _default_prompt_version_label(filename: str) -> str:
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    prompt_name = filename.removesuffix(".prompt")
    return f"{prompt_name} 自定义版本 {timestamp}"


def _normalize_prompt_version_label(filename: str, label: str) -> str:
    normalized_label = label.strip()
    return normalized_label or _default_prompt_version_label(filename)


def _build_prompt_validation(default_content: str, custom_content: str) -> PromptValidationResult:
    try:
        default_placeholders = extract_prompt_placeholders(default_content)
        custom_placeholders = extract_prompt_placeholders(custom_content)
    except ValueError as exc:
        return PromptValidationResult(valid=False, message=f"Prompt 参数格式错误: {exc}")

    missing_placeholders = sorted(default_placeholders - custom_placeholders)
    extra_placeholders = sorted(custom_placeholders - default_placeholders)
    if not missing_placeholders and not extra_placeholders:
        return PromptValidationResult()

    message_parts: List[str] = []
    if missing_placeholders:
        message_parts.append(f"缺少参数: {', '.join(missing_placeholders)}")
    if extra_placeholders:
        message_parts.append(f"多余参数: {', '.join(extra_placeholders)}")
    return PromptValidationResult(
        valid=False,
        missing_placeholders=missing_placeholders,
        extra_placeholders=extra_placeholders,
        message="自定义 Prompt 参数必须与默认 Prompt 完全一致，" + "；".join(message_parts),
    )


def _ensure_prompt_parameters_match(prompt_path: Path, custom_content: str) -> PromptValidationResult:
    default_content = prompt_path.read_text(encoding="utf-8")
    validation = _build_prompt_validation(default_content, custom_content)
    if not validation.valid:
        raise HTTPException(status_code=400, detail=validation.message)
    return validation


def _list_prompt_versions(language: str, filename: str) -> List[PromptVersionInfo]:
    manifest = _read_prompt_version_manifest(language, filename)
    active_version_id = manifest.get("active_version_id")
    versions: List[PromptVersionInfo] = []
    for raw_version in manifest["versions"]:
        version_id = raw_version.get("id")
        if not isinstance(version_id, str):
            continue
        version_path = _prompt_version_file_path(language, filename, version_id)
        if not version_path.exists():
            continue
        stat = version_path.stat()
        versions.append(
            PromptVersionInfo(
                id=version_id,
                label=raw_version.get("label") if isinstance(raw_version.get("label"), str) else version_id,
                created_at=float(raw_version.get("created_at") or stat.st_ctime),
                modified_at=stat.st_mtime,
                size=stat.st_size,
                active=version_id == active_version_id,
            )
        )

    custom_prompt_path = _safe_custom_prompt_path(language, filename)
    if custom_prompt_path.exists() and not active_version_id and not versions:
        stat = custom_prompt_path.stat()
        versions.append(
            PromptVersionInfo(
                id=common.resolve_attr("_LEGACY_CUSTOM_PROMPT_VERSION_ID"),
                label="当前自定义（旧格式）",
                created_at=stat.st_ctime,
                modified_at=stat.st_mtime,
                size=stat.st_size,
                active=True,
            )
        )
    return sorted(versions, key=lambda version: version.modified_at, reverse=True)


def _get_active_prompt_version_id(language: str, filename: str) -> str | None:
    manifest = _read_prompt_version_manifest(language, filename)
    active_version_id = manifest.get("active_version_id")
    if isinstance(active_version_id, str):
        return active_version_id
    if _safe_custom_prompt_path(language, filename).exists():
        return common.resolve_attr("_LEGACY_CUSTOM_PROMPT_VERSION_ID")
    return None


def _save_prompt_version(
    language: str,
    filename: str,
    content: str,
    version_id: str | None,
    label: str,
    create_version: bool,
) -> str:
    manifest = _read_prompt_version_manifest(language, filename)
    versions = manifest["versions"]
    existing_version_ids = {
        raw_version["id"] for raw_version in versions if isinstance(raw_version.get("id"), str)
    }

    normalized_version_id = version_id.strip() if isinstance(version_id, str) else ""
    if normalized_version_id:
        _safe_prompt_version_id(normalized_version_id)
    if (
        normalized_version_id
        and not create_version
        and normalized_version_id != common.resolve_attr("_LEGACY_CUSTOM_PROMPT_VERSION_ID")
        and normalized_version_id not in existing_version_ids
    ):
        raise HTTPException(status_code=404, detail="Prompt 自定义版本不存在")

    should_create_version = (
        create_version
        or not normalized_version_id
        or normalized_version_id == common.resolve_attr("_LEGACY_CUSTOM_PROMPT_VERSION_ID")
    )
    if should_create_version:
        normalized_version_id = _create_prompt_version_id(language, filename)
        now = time.time()
        versions.append(
            {
                "id": normalized_version_id,
                "label": _normalize_prompt_version_label(filename, label),
                "created_at": now,
            }
        )
    version_path = _prompt_version_file_path(language, filename, normalized_version_id)
    version_path.parent.mkdir(parents=True, exist_ok=True)
    version_path.write_text(content, encoding="utf-8", newline="\n")

    for raw_version in versions:
        if raw_version.get("id") != normalized_version_id:
            continue
        raw_version["label"] = _normalize_prompt_version_label(
            filename,
            label if label.strip() else str(raw_version.get("label") or ""),
        )
        raw_version["modified_at"] = time.time()
        break

    manifest["active_version_id"] = normalized_version_id
    manifest["versions"] = versions
    _write_prompt_version_manifest(language, filename, manifest)
    return normalized_version_id


def _set_active_prompt_version(language: str, filename: str, version_id: str | None) -> None:
    manifest = _read_prompt_version_manifest(language, filename)
    manifest["active_version_id"] = version_id
    _write_prompt_version_manifest(language, filename, manifest)


def _safe_maisaka_prompt_preview_path(relative_path: str) -> Path:
    """校验并解析 MaiSaka Prompt 预览路径。"""

    normalized_path = relative_path.strip().replace("\\", "/")
    if not normalized_path or normalized_path.startswith("/") or ".." in Path(normalized_path).parts:
        raise HTTPException(status_code=400, detail="无效的 Prompt 预览路径")

    preview_path = (common.resolve_attr("MAISAKA_PROMPT_PREVIEW_DIR") / normalized_path).resolve()
    try:
        preview_path.relative_to(common.resolve_attr("MAISAKA_PROMPT_PREVIEW_DIR"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Prompt 预览路径越界") from exc

    if preview_path.suffix.lower() not in {".html", ".json", ".txt"}:
        raise HTTPException(status_code=400, detail="只允许打开 Prompt 预览文件")
    return preview_path
