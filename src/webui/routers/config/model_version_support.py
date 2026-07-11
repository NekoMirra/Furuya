"""模型配置副本管理辅助函数。"""

from pathlib import Path
from typing import Any, Dict, List
import copy
import json
import shutil
import time

from fastapi import HTTPException
import tomlkit

from src.config.config_base import AttributeData

from . import coerce_utils, common, schemas


def _active_model_config_path() -> Path:
    """返回当前启用的模型配置文件路径。"""

    return (Path(common.resolve_attr("CONFIG_DIR")) / "model_config.toml").resolve()


def _model_config_versions_dir() -> Path:
    """返回模型配置文件副本目录。"""

    return (Path(common.resolve_attr("CONFIG_DIR")) / "versions" / "model").resolve()


def _model_config_version_manifest_path() -> Path:
    return _model_config_versions_dir() / "manifest.json"


def _safe_model_config_version_id(version_id: str) -> str:
    """校验模型配置文件副本 ID，避免目录穿越。"""

    normalized_version_id = version_id.strip()
    if (
        not normalized_version_id
        or normalized_version_id in {".", "..", "active"}
        or not common.resolve_attr("_MODEL_CONFIG_VERSION_ID_PATTERN").fullmatch(normalized_version_id)
    ):
        raise HTTPException(status_code=400, detail="无效的模型配置副本 ID")
    return normalized_version_id


def _model_config_version_path(version_id: str) -> Path:
    normalized_version_id = _safe_model_config_version_id(version_id)
    versions_dir = _model_config_versions_dir()
    version_path = (versions_dir / f"{normalized_version_id}.toml").resolve()
    try:
        version_path.relative_to(versions_dir)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="模型配置副本路径越界") from exc
    return version_path


def _read_model_version_manifest() -> Dict[str, Any]:
    manifest_path = _model_config_version_manifest_path()
    if not manifest_path.exists():
        return {"active_label": "默认配置", "versions": []}

    try:
        raw_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=500, detail=f"模型配置副本清单损坏: {manifest_path}") from exc

    if not isinstance(raw_manifest, dict):
        raise HTTPException(status_code=500, detail=f"模型配置副本清单格式错误: {manifest_path}")

    versions = raw_manifest.get("versions", [])
    if not isinstance(versions, list):
        versions = []

    active_label = raw_manifest.get("active_label")
    return {
        "active_label": active_label.strip() if isinstance(active_label, str) and active_label.strip() else "默认配置",
        "versions": [version for version in versions if isinstance(version, dict)],
    }


def _write_model_version_manifest(manifest: Dict[str, Any]) -> None:
    manifest_path = _model_config_version_manifest_path()
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    if not isinstance(manifest.get("active_label"), str) or not manifest["active_label"].strip():
        manifest["active_label"] = "默认配置"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")


def _get_active_model_config_label() -> str:
    manifest = _read_model_version_manifest()
    active_label = manifest.get("active_label")
    return active_label.strip() if isinstance(active_label, str) and active_label.strip() else "默认配置"


def _set_active_model_config_label(label: str) -> None:
    manifest = _read_model_version_manifest()
    manifest["active_label"] = label.strip() or "默认配置"
    _write_model_version_manifest(manifest)


def _model_version_metadata_by_id() -> Dict[str, Dict[str, Any]]:
    return {
        str(version.get("id")): version
        for version in _read_model_version_manifest().get("versions", [])
        if isinstance(version.get("id"), str)
    }


def _upsert_model_version_metadata(version_id: str, label: str, created_at: float | None = None) -> None:
    manifest = _read_model_version_manifest()
    versions = manifest.get("versions", [])
    now = time.time()
    normalized_label = label.strip() or _default_model_config_version_label()
    found = False

    for version in versions:
        if version.get("id") != version_id:
            continue
        version["label"] = normalized_label
        version["created_at"] = float(version.get("created_at") or created_at or now)
        found = True
        break

    if not found:
        versions.append(
            {
                "id": version_id,
                "label": normalized_label,
                "created_at": float(created_at or now),
            }
        )

    manifest["versions"] = versions
    _write_model_version_manifest(manifest)


def _remove_model_version_metadata(version_id: str) -> None:
    manifest = _read_model_version_manifest()
    manifest["versions"] = [
        version for version in manifest.get("versions", []) if version.get("id") != version_id
    ]
    _write_model_version_manifest(manifest)


def _create_model_config_version_id() -> str:
    base_version_id = time.strftime("v%Y%m%d%H%M%S")
    version_id = base_version_id
    suffix = 2
    while _model_config_version_path(version_id).exists():
        version_id = f"{base_version_id}-{suffix}"
        suffix += 1
    return version_id


def _default_model_config_version_label() -> str:
    return f"模型配置副本 {time.strftime('%Y-%m-%d %H:%M:%S')}"


def _default_model_config_archive_label() -> str:
    return _get_active_model_config_label()


def _read_model_config_version_inner_version(config_path: Path) -> str | None:
    try:
        with config_path.open("r", encoding="utf-8") as handle:
            config_data = tomlkit.load(handle)
    except Exception:
        return None

    inner_table = config_data.get("inner")
    if not isinstance(inner_table, dict):
        return None
    inner_version = inner_table.get("version")
    return inner_version if isinstance(inner_version, str) else None


def _validate_model_config_file(config_path: Path) -> None:
    """校验指定 TOML 文件可作为模型配置加载。"""

    try:
        with config_path.open("r", encoding="utf-8") as handle:
            config_data = tomlkit.load(handle)
        plain_config_data = coerce_utils._coerce_config_numeric_values(coerce_utils._toml_to_plain_dict(config_data), common.ModelConfig)
        common.ModelConfig.from_dict(AttributeData(), copy.deepcopy(plain_config_data))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"模型配置副本无效: {str(exc)}") from exc


def _build_model_config_version_info(
    *,
    version_id: str,
    label: str,
    config_path: Path,
    created_at: float | None = None,
    active: bool = False,
) -> schemas.ModelConfigVersionInfo:
    if not config_path.exists():
        raise HTTPException(status_code=404, detail="模型配置副本文件不存在")

    stat = config_path.stat()
    valid = True
    error: str | None = None
    try:
        _validate_model_config_file(config_path)
    except HTTPException as exc:
        valid = False
        error = str(exc.detail)

    return schemas.ModelConfigVersionInfo(
        id=version_id,
        label=label,
        created_at=float(created_at or stat.st_mtime),
        modified_at=stat.st_mtime,
        size=stat.st_size,
        active=active,
        inner_config_version=_read_model_config_version_inner_version(config_path),
        valid=valid,
        error=error,
    )


def _list_model_config_versions() -> List[schemas.ModelConfigVersionInfo]:
    versions_dir = _model_config_versions_dir()
    metadata_by_id = _model_version_metadata_by_id()
    if not versions_dir.exists():
        return []

    versions: List[schemas.ModelConfigVersionInfo] = []
    for version_path in sorted(versions_dir.glob("*.toml"), key=lambda path: path.stat().st_mtime, reverse=True):
        version_id = version_path.stem
        metadata = metadata_by_id.get(version_id, {})
        versions.append(
            _build_model_config_version_info(
                version_id=version_id,
                label=str(metadata.get("label") or version_id),
                config_path=version_path,
                created_at=metadata.get("created_at") if isinstance(metadata.get("created_at"), (int, float)) else None,
            )
        )

    return versions


def _copy_model_config_to_version(source_path: Path, label: str) -> schemas.ModelConfigVersionInfo:
    if not source_path.exists():
        raise HTTPException(status_code=404, detail="当前模型配置文件不存在")

    _validate_model_config_file(source_path)
    versions_dir = _model_config_versions_dir()
    versions_dir.mkdir(parents=True, exist_ok=True)
    version_id = _create_model_config_version_id()
    version_path = _model_config_version_path(version_id)
    shutil.copy2(source_path, version_path)
    created_at = time.time()
    _upsert_model_version_metadata(version_id, label, created_at)
    return _build_model_config_version_info(
        version_id=version_id,
        label=label.strip() or _default_model_config_version_label(),
        config_path=version_path,
        created_at=created_at,
    )

