"""模型配置读写与副本路由。"""

import copy
import os
import shutil

from fastapi import HTTPException
import tomlkit

from src.config.config_base import AttributeData
from src.webui.utils.toml_utils import _update_toml_doc, save_toml_with_format

from . import coerce_utils, common, model_version_support, schemas


@common.router.get("/model")
async def get_model_config():
    """获取模型配置（包含提供商和模型任务配置）"""
    try:
        config_path = os.path.join(common.resolve_attr("CONFIG_DIR"), "model_config.toml")
        if not os.path.exists(config_path):
            raise HTTPException(status_code=404, detail="配置文件不存在")

        with open(config_path, "r", encoding="utf-8") as f:
            config_data = tomlkit.load(f)

        return {"success": True, "config": config_data}
    except HTTPException:
        raise
    except Exception as e:
        common.logger.error("读取配置文件失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"读取配置文件失败: {str(e)}") from e


@common.router.get("/model/versions", response_model=schemas.ModelConfigVersionListResponse)
async def list_model_config_versions():
    """列出模型配置文件副本。"""

    active_path = model_version_support._active_model_config_path()
    if not active_path.exists():
        raise HTTPException(status_code=404, detail="当前模型配置文件不存在")

    active_version = model_version_support._build_model_config_version_info(
        version_id="active",
        label=model_version_support._get_active_model_config_label(),
        config_path=active_path,
        active=True,
    )
    return schemas.ModelConfigVersionListResponse(
        active_version=active_version,
        versions=model_version_support._list_model_config_versions(),
    )


@common.router.post("/model/versions", response_model=schemas.ModelConfigVersionResponse)
async def create_model_config_version(request: schemas.ModelConfigVersionCreateRequest):
    """将当前启用的模型配置保存为一个未启用副本。"""

    active_path = model_version_support._active_model_config_path()
    version = model_version_support._copy_model_config_to_version(active_path, request.label)
    common.logger.info("已创建模型配置副本: {version_id} ({version_label})", version_id=version.id, version_label=version.label)
    return schemas.ModelConfigVersionResponse(version=version, message="模型配置副本已创建")


@common.router.patch("/model/versions/{version_id}", response_model=schemas.ModelConfigVersionResponse)
async def update_model_config_version(version_id: str, request: schemas.ModelConfigVersionUpdateRequest):
    """更新模型配置文件副本展示名称。"""

    normalized_version_id = model_version_support._safe_model_config_version_id(version_id)
    version_path = model_version_support._model_config_version_path(normalized_version_id)
    if not version_path.exists():
        raise HTTPException(status_code=404, detail="模型配置副本不存在")

    model_version_support._upsert_model_version_metadata(normalized_version_id, request.label)
    version = model_version_support._build_model_config_version_info(
        version_id=normalized_version_id,
        label=request.label.strip(),
        config_path=version_path,
    )
    return schemas.ModelConfigVersionResponse(version=version, message="模型配置副本已更新")


@common.router.delete("/model/versions/{version_id}")
async def delete_model_config_version(version_id: str):
    """删除未启用的模型配置文件副本。"""

    normalized_version_id = model_version_support._safe_model_config_version_id(version_id)
    version_path = model_version_support._model_config_version_path(normalized_version_id)
    if not version_path.exists():
        raise HTTPException(status_code=404, detail="模型配置副本不存在")

    version_path.unlink()
    model_version_support._remove_model_version_metadata(normalized_version_id)
    common.logger.info("已删除模型配置副本: {normalized_version_id}", normalized_version_id=normalized_version_id)
    return {"success": True, "message": "模型配置副本已删除"}


@common.router.post("/model/versions/{version_id}/activate", response_model=schemas.ModelConfigVersionResponse)
async def activate_model_config_version(version_id: str, request: schemas.ModelConfigVersionSwitchRequest):
    """切换当前启用的模型配置文件副本。"""

    normalized_version_id = model_version_support._safe_model_config_version_id(version_id)
    active_path = model_version_support._active_model_config_path()
    version_path = model_version_support._model_config_version_path(normalized_version_id)
    if not version_path.exists():
        raise HTTPException(status_code=404, detail="模型配置副本不存在")
    if not active_path.exists():
        raise HTTPException(status_code=404, detail="当前模型配置文件不存在")

    selected_metadata = model_version_support._model_version_metadata_by_id().get(normalized_version_id, {})
    selected_label = str(selected_metadata.get("label") or normalized_version_id)

    model_version_support._validate_model_config_file(version_path)
    if request.archive_current:
        archive_label = request.archive_label.strip() or model_version_support._default_model_config_archive_label()
        model_version_support._copy_model_config_to_version(active_path, archive_label)

    temp_path = active_path.with_name(f".{active_path.name}.{normalized_version_id}.tmp")
    try:
        shutil.copy2(version_path, temp_path)
        os.replace(temp_path, active_path)
    finally:
        if temp_path.exists():
            temp_path.unlink()

    try:
        version_path.unlink()
        model_version_support._remove_model_version_metadata(normalized_version_id)
    except OSError as exc:
        common.logger.warning("模型配置副本已切换，但删除已启用副本文件失败: {version_path}，原因: {exc}", version_path=version_path, exc=exc)

    model_version_support._set_active_model_config_label(selected_label)

    if active_path == common.resolve_attr("config_manager").model_config_path.resolve():
        await common.resolve_attr("config_manager").reload_config(changed_scopes=["model"])

    active_version = model_version_support._build_model_config_version_info(
        version_id="active",
        label=model_version_support._get_active_model_config_label(),
        config_path=active_path,
        active=True,
    )
    common.logger.info("已切换模型配置副本: {normalized_version_id}", normalized_version_id=normalized_version_id)
    return schemas.ModelConfigVersionResponse(version=active_version, message="模型配置副本已切换")

@common.router.post("/model")
async def update_model_config(config_data: common.ConfigBody):
    """更新模型配置"""
    try:
        config_data = coerce_utils._coerce_config_numeric_values(config_data, common.ModelConfig)

        # 验证配置数据
        try:
            common.ModelConfig.from_dict(AttributeData(), copy.deepcopy(config_data))
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"配置数据验证失败: {str(e)}") from e

        # 保存配置文件（自动保留注释和格式）
        config_path = os.path.join(common.resolve_attr("CONFIG_DIR"), "model_config.toml")
        save_toml_with_format(config_data, config_path)

        common.logger.info("模型配置已更新")
        return {"success": True, "message": "配置已保存"}
    except HTTPException:
        raise
    except Exception as e:
        common.logger.error("保存配置文件失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"保存配置文件失败: {str(e)}") from e

@common.router.post("/model/section/{section_name}")
async def update_model_config_section(section_name: str, section_data: common.SectionBody):
    """更新模型配置的指定节（保留注释和格式）"""
    try:
        # 读取现有配置
        config_path = os.path.join(common.resolve_attr("CONFIG_DIR"), "model_config.toml")
        if not os.path.exists(config_path):
            raise HTTPException(status_code=404, detail="配置文件不存在")

        with open(config_path, "r", encoding="utf-8") as f:
            config_data = tomlkit.load(f)
        original_plain_config_data = coerce_utils._coerce_config_numeric_values(coerce_utils._toml_to_plain_dict(config_data), common.ModelConfig)

        # 更新指定节
        if section_name not in config_data:
            raise HTTPException(status_code=404, detail=f"配置节 '{section_name}' 不存在")

        # 使用递归合并保留注释（对于字典类型）
        # 对于数组表（如 [[models]], [[api_providers]]），直接替换
        if isinstance(section_data, list):
            # 列表直接替换
            config_data[section_name] = section_data
        elif isinstance(section_data, dict) and isinstance(config_data[section_name], dict):
            # 字典递归合并
            _update_toml_doc(config_data[section_name], section_data)
        else:
            # 其他类型直接替换
            config_data[section_name] = section_data

        # 验证完整配置
        try:
            plain_config_data = coerce_utils._coerce_config_numeric_values(coerce_utils._toml_to_plain_dict(config_data), common.ModelConfig)
            common.ModelConfig.from_dict(AttributeData(), copy.deepcopy(plain_config_data))
        except Exception as e:
            common.logger.error(f"配置数据验证失败，详细错误: {str(e)}")
            allow_orphaned_provider_save = False
            # 特殊处理：如果是更新 api_providers，检查是否有模型引用了已删除的provider
            if section_name == "api_providers" and "api_provider" in str(e):
                coerce_utils._validate_api_provider_section(section_data)
                original_orphaned = coerce_utils._collect_orphaned_model_api_providers(original_plain_config_data)
                orphaned_models = coerce_utils._collect_orphaned_model_api_providers(plain_config_data)
                introduced_orphaned_models = [
                    model_name
                    for model_name, api_provider in orphaned_models.items()
                    if original_orphaned.get(model_name) != api_provider
                ]

                if orphaned_models and not introduced_orphaned_models:
                    common.logger.warning(
                        "api_providers 已保存，但模型配置中仍存在历史无效引用: "
                        + ", ".join(
                            f"{model_name} -> {api_provider}"
                            for model_name, api_provider in orphaned_models.items()
                        )
                    )
                    allow_orphaned_provider_save = True
                elif introduced_orphaned_models:
                    error_msg = (
                        "以下模型引用了已删除的提供商: "
                        f"{', '.join(introduced_orphaned_models)}。"
                        "请先在模型管理页面删除这些模型，或重新分配它们的提供商。"
                    )
                    raise HTTPException(status_code=400, detail=error_msg) from e
                else:
                    raise HTTPException(status_code=400, detail=f"配置数据验证失败: {str(e)}") from e
            if not allow_orphaned_provider_save:
                raise HTTPException(status_code=400, detail=f"配置数据验证失败: {str(e)}") from e

        config_data = plain_config_data

        # 保存配置（格式化数组为多行，保留注释）
        save_toml_with_format(config_data, config_path)

        common.logger.info("配置节 '{section_name}' 已更新（保留注释）", section_name=section_name)
        return {"success": True, "message": f"配置节 '{section_name}' 已保存"}
    except HTTPException:
        raise
    except Exception as e:
        common.logger.error("更新配置节失败: {e}", e=e)
        raise HTTPException(status_code=500, detail=f"更新配置节失败: {str(e)}") from e

