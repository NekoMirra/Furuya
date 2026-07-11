"""Prompt 与人设生成器路由。"""

from typing import Dict, List

from fastapi import HTTPException, Query
from fastapi.responses import FileResponse

from src.common.prompt_i18n import clear_prompt_cache, list_prompt_templates

from . import common, prompt_generator_support, prompt_support, schemas


# ===== 架构获取接口 =====


@common.router.get("/prompts", response_model=schemas.PromptCatalogResponse)
async def list_prompt_files():
    """列出 prompts 目录下的语言和 Prompt 文件。"""

    try:
        if not common.resolve_attr("PROMPTS_DIR").exists():
            return schemas.PromptCatalogResponse(languages=[], files={})

        languages: List[str] = []
        files: Dict[str, List[schemas.PromptFileInfo]] = {}
        for language_dir in sorted(common.resolve_attr("PROMPTS_DIR").iterdir(), key=lambda item: item.name):
            if not language_dir.is_dir():
                continue

            language = language_dir.name
            prompt_template_infos = list_prompt_templates(locale=language, prompts_root=common.resolve_attr("PROMPTS_DIR"))
            prompt_files: List[schemas.PromptFileInfo] = []
            for prompt_file in sorted(language_dir.glob("*.prompt"), key=lambda item: item.name):
                custom_prompt_file = prompt_support._safe_custom_prompt_path(language, prompt_file.name)
                effective_prompt_file = custom_prompt_file if custom_prompt_file.exists() else prompt_file
                stat = effective_prompt_file.stat()
                template_info = prompt_template_infos.get(prompt_file.stem)
                metadata = template_info.metadata if template_info and template_info.path == prompt_file else None
                versions = prompt_support._list_prompt_versions(language, prompt_file.name)
                prompt_files.append(
                    schemas.PromptFileInfo(
                        name=prompt_file.name,
                        size=stat.st_size,
                        modified_at=stat.st_mtime,
                        display_name=metadata.display_name if metadata else "",
                        advanced=metadata.advanced if metadata else False,
                        description=metadata.description if metadata else "",
                        customized=custom_prompt_file.exists(),
                        custom_version_count=len(versions),
                    )
                )

            languages.append(language)
            files[language] = prompt_files

        return schemas.PromptCatalogResponse(languages=languages, files=files)
    except HTTPException:
        raise
    except Exception as e:
        common.logger.error("列出 Prompt 文件失败: {e}", e=e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"列出 Prompt 文件失败: {str(e)}") from e


@common.router.get("/prompts/{language}/{filename}", response_model=schemas.PromptFileResponse)
async def get_prompt_file(language: str, filename: str):
    """读取指定语言下的 Prompt 文件内容。"""

    prompt_path = prompt_support._safe_prompt_path(language, filename)
    custom_prompt_path = prompt_support._safe_custom_prompt_path(language, filename)
    if not prompt_path.exists() or not prompt_path.is_file():
        raise HTTPException(status_code=404, detail="Prompt 文件不存在")

    try:
        effective_prompt_path = custom_prompt_path if custom_prompt_path.exists() else prompt_path
        content = effective_prompt_path.read_text(encoding="utf-8")
        default_content = prompt_path.read_text(encoding="utf-8")
        validation = (
            prompt_support._build_prompt_validation(default_content, content) if custom_prompt_path.exists() else schemas.PromptValidationResult()
        )
        return schemas.PromptFileResponse(
            language=language,
            filename=filename,
            content=content,
            customized=custom_prompt_path.exists(),
            active_version_id=prompt_support._get_active_prompt_version_id(language, filename),
            versions=prompt_support._list_prompt_versions(language, filename),
            validation=validation,
        )
    except HTTPException:
        raise
    except Exception as e:
        common.logger.error("读取 Prompt 文件失败: {prompt_path} {e}", prompt_path=prompt_path, e=e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"读取 Prompt 文件失败: {str(e)}") from e


@common.router.get("/prompts/{language}/{filename}/default", response_model=schemas.PromptFileResponse)
async def get_default_prompt_file(language: str, filename: str):
    """只读获取内置 Prompt 模板内容，不读取或修改用户自定义覆盖。"""

    prompt_path = prompt_support._safe_prompt_path(language, filename)
    if not prompt_path.exists() or not prompt_path.is_file():
        raise HTTPException(status_code=404, detail="Prompt 文件不存在")

    try:
        content = prompt_path.read_text(encoding="utf-8")
        return schemas.PromptFileResponse(
            language=language,
            filename=filename,
            content=content,
            customized=False,
            active_version_id=prompt_support._get_active_prompt_version_id(language, filename),
            versions=prompt_support._list_prompt_versions(language, filename),
        )
    except HTTPException:
        raise
    except Exception as e:
        common.logger.error("读取默认 Prompt 文件失败: {prompt_path} {e}", prompt_path=prompt_path, e=e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"读取默认 Prompt 文件失败: {str(e)}") from e


@common.router.get("/prompts/{language}/{filename}/versions", response_model=schemas.PromptVersionListResponse)
async def list_prompt_versions(language: str, filename: str):
    """列出指定 Prompt 的自定义版本。"""

    prompt_path = prompt_support._safe_prompt_path(language, filename)
    if not prompt_path.exists() or not prompt_path.is_file():
        raise HTTPException(status_code=404, detail="Prompt 文件不存在")

    return schemas.PromptVersionListResponse(
        language=language,
        filename=filename,
        active_version_id=prompt_support._get_active_prompt_version_id(language, filename),
        versions=prompt_support._list_prompt_versions(language, filename),
    )


@common.router.get("/prompts/{language}/{filename}/versions/{version_id}", response_model=schemas.PromptVersionFileResponse)
async def get_prompt_version_file(language: str, filename: str, version_id: str):
    """读取指定 Prompt 自定义版本内容。"""

    prompt_path = prompt_support._safe_prompt_path(language, filename)
    custom_prompt_path = prompt_support._safe_custom_prompt_path(language, filename)
    if not prompt_path.exists() or not prompt_path.is_file():
        raise HTTPException(status_code=404, detail="Prompt 文件不存在")

    normalized_version_id = prompt_support._safe_prompt_version_id(version_id)
    if normalized_version_id == common._LEGACY_CUSTOM_PROMPT_VERSION_ID:
        if not custom_prompt_path.exists():
            raise HTTPException(status_code=404, detail="Prompt 自定义版本不存在")
        content = custom_prompt_path.read_text(encoding="utf-8")
    else:
        version_path = prompt_support._prompt_version_file_path(language, filename, normalized_version_id)
        if not version_path.exists() or not version_path.is_file():
            raise HTTPException(status_code=404, detail="Prompt 自定义版本不存在")
        content = version_path.read_text(encoding="utf-8")

    validation = prompt_support._build_prompt_validation(prompt_path.read_text(encoding="utf-8"), content)
    return schemas.PromptVersionFileResponse(
        language=language,
        filename=filename,
        version_id=normalized_version_id,
        content=content,
        customized=True,
        active_version_id=prompt_support._get_active_prompt_version_id(language, filename),
        versions=prompt_support._list_prompt_versions(language, filename),
        validation=validation,
    )


@common.router.post("/prompts/{language}/{filename}/versions/{version_id}/activate", response_model=schemas.PromptFileResponse)
async def activate_prompt_version(language: str, filename: str, version_id: str):
    """启用指定 Prompt 自定义版本。"""

    prompt_path = prompt_support._safe_prompt_path(language, filename)
    if not prompt_path.exists() or not prompt_path.is_file():
        raise HTTPException(status_code=404, detail="Prompt 文件不存在")

    normalized_version_id = prompt_support._safe_prompt_version_id(version_id)
    if normalized_version_id == common._LEGACY_CUSTOM_PROMPT_VERSION_ID:
        custom_prompt_path = prompt_support._safe_custom_prompt_path(language, filename)
        if not custom_prompt_path.exists():
            raise HTTPException(status_code=404, detail="Prompt 自定义版本不存在")
        content = custom_prompt_path.read_text(encoding="utf-8")
    else:
        version_path = prompt_support._prompt_version_file_path(language, filename, normalized_version_id)
        if not version_path.exists() or not version_path.is_file():
            raise HTTPException(status_code=404, detail="Prompt 自定义版本不存在")
        content = version_path.read_text(encoding="utf-8")

    validation = prompt_support._ensure_prompt_parameters_match(prompt_path, content)
    custom_prompt_path = prompt_support._safe_custom_prompt_path(language, filename)
    custom_prompt_path.parent.mkdir(parents=True, exist_ok=True)
    custom_prompt_path.write_text(content, encoding="utf-8", newline="\n")
    if normalized_version_id != common._LEGACY_CUSTOM_PROMPT_VERSION_ID:
        prompt_support._set_active_prompt_version(language, filename, normalized_version_id)
    clear_prompt_cache()
    return schemas.PromptFileResponse(
        language=language,
        filename=filename,
        content=content,
        customized=True,
        active_version_id=prompt_support._get_active_prompt_version_id(language, filename),
        versions=prompt_support._list_prompt_versions(language, filename),
        validation=validation,
    )


@common.router.put("/prompts/{language}/{filename}", response_model=schemas.PromptFileResponse)
async def update_prompt_file(language: str, filename: str, request: schemas.PromptUpdateRequest):
    """更新指定语言下的 Prompt 文件内容。"""

    prompt_path = prompt_support._safe_prompt_path(language, filename)
    custom_prompt_path = prompt_support._safe_custom_prompt_path(language, filename)
    if not prompt_path.parent.exists() or not prompt_path.parent.is_dir():
        raise HTTPException(status_code=404, detail="Prompt 语言目录不存在")
    if not prompt_path.exists() or not prompt_path.is_file():
        raise HTTPException(status_code=404, detail="Prompt 文件不存在")

    try:
        validation = prompt_support._ensure_prompt_parameters_match(prompt_path, request.content)
        custom_prompt_path.parent.mkdir(parents=True, exist_ok=True)
        active_version_id = prompt_support._save_prompt_version(
            language=language,
            filename=filename,
            content=request.content,
            version_id=request.version_id,
            label=request.label,
            create_version=request.create_version,
        )
        custom_prompt_path.write_text(request.content, encoding="utf-8", newline="\n")
        clear_prompt_cache()
        return schemas.PromptFileResponse(
            language=language,
            filename=filename,
            content=request.content,
            customized=True,
            active_version_id=active_version_id,
            versions=prompt_support._list_prompt_versions(language, filename),
            validation=validation,
        )
    except HTTPException:
        raise
    except Exception as e:
        common.logger.error("保存 Prompt 文件失败: {prompt_path} {e}", prompt_path=prompt_path, e=e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"保存 Prompt 文件失败: {str(e)}") from e


@common.router.delete("/prompts/{language}/{filename}", response_model=schemas.PromptFileResponse)
async def reset_prompt_file(language: str, filename: str):
    """删除用户自定义覆盖，恢复使用内置 Prompt 模板。"""

    prompt_path = prompt_support._safe_prompt_path(language, filename)
    custom_prompt_path = prompt_support._safe_custom_prompt_path(language, filename)
    if not prompt_path.exists() or not prompt_path.is_file():
        raise HTTPException(status_code=404, detail="Prompt 文件不存在")

    try:
        if custom_prompt_path.exists():
            custom_prompt_path.unlink()
            prompt_support._set_active_prompt_version(language, filename, None)
            clear_prompt_cache()
        content = prompt_path.read_text(encoding="utf-8")
        return schemas.PromptFileResponse(
            language=language,
            filename=filename,
            content=content,
            customized=False,
            active_version_id=None,
            versions=prompt_support._list_prompt_versions(language, filename),
        )
    except HTTPException:
        raise
    except Exception as e:
        common.logger.error("恢复 Prompt 默认模板失败: {prompt_path} {e}", prompt_path=prompt_path, e=e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"恢复 Prompt 默认模板失败: {str(e)}") from e


@common.router.get("/maisaka-prompt-preview", response_class=FileResponse)
async def get_maisaka_prompt_preview(path: str = Query(..., description="logs/maisaka_prompt 下的相对预览路径")):
    """打开 MaiSaka 监控中生成的 Prompt 预览。"""

    preview_path = prompt_support._safe_maisaka_prompt_preview_path(path)
    if not preview_path.exists() or not preview_path.is_file():
        raise HTTPException(status_code=404, detail="Prompt 预览文件不存在")
    media_type = {
        ".html": "text/html",
        ".json": "application/json",
        ".txt": "text/plain",
    }.get(preview_path.suffix.lower(), "application/octet-stream")
    return FileResponse(preview_path, media_type=media_type)


@common.router.post("/prompt-generator/generate", response_model=schemas.PromptGeneratorResponse)
async def generate_prompt_persona(request: schemas.PromptGeneratorRequest):
    """使用已定义模型把任意文段解析为 MaiBot 人设配置片段。"""

    model_name = request.model_name.strip()
    prompt_generator_support._ensure_prompt_generator_model_exists(model_name)

    prompt = prompt_generator_support._build_prompt_generator_instruction(request)
    try:
        orchestrator = prompt_generator_support._SingleModelPromptOrchestrator(
            model_name=model_name,
            temperature=request.temperature,
            max_tokens=request.max_tokens,
        )
        llm_result = await orchestrator.generate_response_async(
            prompt=prompt,
            temperature=request.temperature,
            max_tokens=request.max_tokens,
        )
        raw_response = llm_result.response.strip()
        parsed_data = prompt_generator_support._extract_json_object(raw_response)
        parsed_result = prompt_generator_support._normalize_prompt_generator_result(parsed_data)
        if not parsed_result.personality or not parsed_result.reply_style:
            raise ValueError("模型返回缺少 personality 或 reply_style 字段")

        return schemas.PromptGeneratorResponse(
            model_name=llm_result.model_name or model_name,
            result=parsed_result,
            config_blocks=prompt_generator_support._build_prompt_generator_config_blocks(parsed_result),
            toml_snippet=prompt_generator_support._build_prompt_generator_toml(parsed_result),
            raw_response=raw_response,
            reasoning=llm_result.reasoning,
            prompt_tokens=llm_result.prompt_tokens,
            completion_tokens=llm_result.completion_tokens,
            total_tokens=llm_result.total_tokens,
        )
    except HTTPException:
        raise
    except Exception as e:
        common.logger.error("Prompt 生成失败: {e}", e=e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Prompt 生成失败: {str(e)}") from e


@common.router.post("/prompt-generator/apply", response_model=schemas.PromptGeneratorApplyResponse)
async def apply_prompt_generator_blocks(request: schemas.PromptGeneratorApplyRequest):
    """把人设生成器产出的配置块写入 bot_config.toml。"""

    try:
        return prompt_generator_support._apply_prompt_generator_config_blocks(request.blocks)
    except HTTPException:
        raise
    except Exception as e:
        common.logger.error("Prompt 配置块注入失败: {e}", e=e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Prompt 配置块注入失败: {str(e)}") from e

