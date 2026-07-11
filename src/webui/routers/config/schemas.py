"""配置路由请求/响应模型。"""

from typing import Any, Dict, List

from pydantic import BaseModel, Field


class PromptFileInfo(BaseModel):
    """Prompt 文件信息。"""

    name: str = Field(..., description="Prompt 文件名")
    size: int = Field(..., description="文件大小")
    modified_at: float = Field(..., description="最后修改时间戳")
    display_name: str = Field(default="", description="Prompt 展示名称")
    advanced: bool = Field(default=False, description="是否为高级 Prompt")
    description: str = Field(default="", description="Prompt 描述")
    customized: bool = Field(default=False, description="是否存在用户自定义覆盖")
    custom_version_count: int = Field(default=0, description="用户自定义版本数量")


class PromptValidationResult(BaseModel):
    """Prompt 参数校验结果。"""

    valid: bool = True
    missing_placeholders: List[str] = Field(default_factory=list)
    extra_placeholders: List[str] = Field(default_factory=list)
    message: str = ""


class PromptVersionInfo(BaseModel):
    """Prompt 自定义版本信息。"""

    id: str
    label: str
    created_at: float
    modified_at: float
    size: int
    active: bool = False


class PromptCatalogResponse(BaseModel):
    """Prompt 目录响应。"""

    success: bool = True
    languages: List[str]
    files: Dict[str, List[PromptFileInfo]]


class PromptFileResponse(BaseModel):
    """Prompt 文件内容响应。"""

    success: bool = True
    language: str
    filename: str
    content: str
    customized: bool = False
    active_version_id: str | None = None
    versions: List[PromptVersionInfo] = Field(default_factory=list)
    validation: PromptValidationResult = Field(default_factory=PromptValidationResult)


class PromptVersionFileResponse(PromptFileResponse):
    """Prompt 自定义版本内容响应。"""

    version_id: str


class PromptVersionListResponse(BaseModel):
    """Prompt 自定义版本列表响应。"""

    success: bool = True
    language: str
    filename: str
    active_version_id: str | None = None
    versions: List[PromptVersionInfo] = Field(default_factory=list)


class PromptUpdateRequest(BaseModel):
    """Prompt 保存请求。"""

    content: str
    version_id: str | None = None
    label: str = ""
    create_version: bool = False


class ModelConfigVersionInfo(BaseModel):
    """模型配置文件副本信息。"""

    id: str
    label: str
    created_at: float
    modified_at: float
    size: int
    active: bool = False
    inner_config_version: str | None = None
    valid: bool = True
    error: str | None = None


class ModelConfigVersionListResponse(BaseModel):
    """模型配置文件副本列表响应。"""

    success: bool = True
    active_version: ModelConfigVersionInfo
    versions: List[ModelConfigVersionInfo] = Field(default_factory=list)


class ModelConfigVersionCreateRequest(BaseModel):
    """模型配置文件副本创建请求。"""

    label: str = Field(default="", max_length=80, description="副本展示名称")


class ModelConfigVersionUpdateRequest(BaseModel):
    """模型配置文件副本更新请求。"""

    label: str = Field(..., min_length=1, max_length=80, description="副本展示名称")


class ModelConfigVersionSwitchRequest(BaseModel):
    """模型配置文件副本切换请求。"""

    archive_current: bool = Field(default=True, description="切换前是否归档当前启用配置")
    archive_label: str = Field(default="", max_length=80, description="当前配置归档副本名")


class ModelConfigVersionResponse(BaseModel):
    """单个模型配置文件副本操作响应。"""

    success: bool = True
    version: ModelConfigVersionInfo
    message: str = ""


class PromptGeneratorChatPrompt(BaseModel):
    """单个聊天流额外 Prompt。"""

    platform: str = Field(default="", description="平台名")
    item_id: str = Field(default="", description="目标 ID")
    rule_type: str = Field(default="group", description="规则类型：group/private")
    prompt: str = Field(default="", description="额外 Prompt 内容")


class PromptGeneratorParsedResult(BaseModel):
    """LLM 生成的 MaiBot 人设配置结构。"""

    personality: str = Field(default="", description="对应 [personality].personality")
    reply_style: str = Field(default="", description="对应 [personality].reply_style")
    multiple_reply_style: List[str] = Field(default_factory=list, description="对应 multiple_reply_style")
    group_chat_prompt: str = Field(default="", description="对应 [chat.reply_style].group_chat_prompt")
    private_chat_prompts: str = Field(default="", description="对应 [chat.reply_style].private_chat_prompts")
    chat_prompts: List[PromptGeneratorChatPrompt] = Field(
        default_factory=list,
        description="对应 [[chat.reply_style.chat_prompts]]",
    )
    notes: List[str] = Field(default_factory=list, description="生成说明或人工检查建议")


class PromptGeneratorConfigBlock(BaseModel):
    """可直接写入 bot_config.toml 的单个配置块。"""

    id: str = Field(..., description="配置块 ID")
    section: str = Field(..., description="目标配置节")
    field: str = Field(..., description="目标字段")
    title: str = Field(..., description="展示标题")
    description: str = Field(default="", description="展示说明")
    value: Any = Field(..., description="字段值")
    toml: str = Field(..., description="单块 TOML 片段")


class PromptGeneratorRequest(BaseModel):
    """Prompt 生成请求。"""

    model_name: str = Field(..., min_length=1, description="model_config.toml 中定义的模型名称")
    source_text: str = Field(..., min_length=1, max_length=20000, description="任意人设、角色卡或风格描述")
    target_scene: str = Field(default="group", description="目标场景：group/private/both")
    language: str = Field(default="简体中文", max_length=32, description="生成语言")
    extra_requirements: str = Field(default="", max_length=4000, description="额外生成要求")
    temperature: float = Field(default=0.3, ge=0, le=2, description="生成温度")
    max_tokens: int = Field(default=1800, ge=256, le=8192, description="最大输出 token 数")


class PromptGeneratorResponse(BaseModel):
    """Prompt 生成响应。"""

    success: bool = True
    model_name: str
    result: PromptGeneratorParsedResult
    config_blocks: List[PromptGeneratorConfigBlock]
    toml_snippet: str
    raw_response: str
    reasoning: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class PromptGeneratorApplyRequest(BaseModel):
    """人设生成器配置块写入请求。"""

    blocks: List[PromptGeneratorConfigBlock] = Field(default_factory=list, description="要写入的配置块")


class PromptGeneratorApplyResponse(BaseModel):
    """人设生成器配置块写入响应。"""

    success: bool = True
    message: str
    applied_blocks: int
    sections: List[str]
