"""人设 Prompt 生成器辅助逻辑。"""

from typing import Any, Dict, List, Tuple
import copy
import json
import os
import re

from fastapi import HTTPException
import tomlkit

from src.config.config import Config
from src.config.config_base import AttributeData
from src.config.model_configs import TaskConfig
from src.llm_models.utils_model import LLMOrchestrator
from src.webui.utils.toml_utils import _update_toml_doc, save_toml_with_format

from . import coerce_utils, common, schemas


class _SingleModelPromptOrchestrator(LLMOrchestrator):
    """复用现有 LLM 调度器，但把本次请求限制到一个已定义模型。"""

    def __init__(self, model_name: str, temperature: float, max_tokens: int) -> None:
        self._prompt_generator_task_config = TaskConfig(
            model_list=[model_name],
            max_tokens=max_tokens,
            temperature=temperature,
            slow_threshold=30.0,
            selection_strategy="sequential",
            hard_timeout=180.0,
        )
        super().__init__(task_name="webui_prompt_generator", request_type="webui_prompt_generator")

    def _get_task_config_or_raise(self) -> TaskConfig:
        return self._prompt_generator_task_config


def _ensure_prompt_generator_model_exists(model_name: str) -> None:
    """确认请求模型存在于 model_config.toml 的 models 中。"""

    normalized_model_name = model_name.strip()
    if not any(model.name == normalized_model_name for model in common.resolve_attr("config_manager").get_model_config().models):
        raise HTTPException(status_code=404, detail=f"未找到模型: {normalized_model_name}")


_PROMPT_GENERATOR_REFERENCE_CONFIG: Dict[str, Any] = {
    "personality": "是一个大二女大学生，现在正在上网和群友聊天。包容且善良",
    "reply_style": (
        "你的风格平淡简短。可以参考贴吧，知乎的回复风格。不浮夸不过分修辞，不使用复杂句。"
        "只回复简短的内容就好。\n"
        "（禁止生成固定化、模板化的怼人、威胁或玩梗句式，尤其避免“你搁这…呢”“你才…/你全家…”"
        "“…你个头”“…了是吧”“再…就禁言/踢/封”“技术群不是让你…”“v我/转我…”“排队…”“子曰…”"
        "等相似结构；需要反驳、提醒或调侃时，改用自然、具体、低攻击性的当场回应。)"
    ),
    "multiple_reply_style": [
        "如果有人对你有敌意，或者很无聊的玩笑，尝试讽刺并且之后不会理他了，十分无语",
        "用1-2个字进行回复",
        "用1-2个符号进行回复",
        "言辭凝練古雅，穿插《論語》經句卻不晦澀，以文言短句為基，輔以淺白語意，持長者溫和風範，全用繁體字表達，具先秦儒者談吐韻致。",
        "你的风格平淡简短。你很慵懒，打算随便回几句应付一下.不浮夸不长篇大论，不要过分修辞和复杂句。",
    ],
    "group_chat_prompt": (
        "你正在qq群里聊天，下面是群里正在聊的内容，其中包含聊天记录和聊天中的图片和表情包。\n"
        "回复尽量简短一些。最好一次对一个话题进行回复，但必须考虑不同群友发言之间的交互，"
        "免得啰嗦或者回复内容太乱。请注意把握聊天内容。\n"
        "不要总是提及自己的身份背景，根据聊天内容自由发挥，但是要日常不浮夸，不要刻意找话题，。\n"
        "不用刻意回复其他人发送的表情包，只要关注表情包表达的含义。你可以适当发送表情包表达情绪。"
        "控制回复的频率，意思是如果有人不喜欢你或者不理你，就不要强行回复，回复前读空气。"
        "不要每个人的消息都回复，优先回复你感兴趣的或者主动提及你的，适当回复其他话题。不要硬找话题。\n"
    ),
    "private_chat_prompts": (
        "你正在聊天，下面是正在聊的内容，其中包含聊天记录和聊天中的图片。\n"
        "回复尽量简短一些。请注意把握聊天内容。\n"
        "请考虑对方的发言频率，想法，思考自己何时回复以及回复内容。\n"
    ),
}


def _build_prompt_generator_reference_config() -> str:
    """构建固定的人设参考快照，不读取运行时配置。"""

    lines = [
        "[personality]",
        f"personality = {_toml_string(_PROMPT_GENERATOR_REFERENCE_CONFIG['personality'])}",
        f"reply_style = {_toml_string(_PROMPT_GENERATOR_REFERENCE_CONFIG['reply_style'])}",
        "multiple_reply_style = [",
    ]
    lines.extend(f"  {_toml_string(item)}," for item in _PROMPT_GENERATOR_REFERENCE_CONFIG["multiple_reply_style"])
    lines.extend(
        [
            "]",
            "",
            "[chat.reply_style]",
            f"group_chat_prompt = {_toml_string(_PROMPT_GENERATOR_REFERENCE_CONFIG['group_chat_prompt'])}",
            f"private_chat_prompts = {_toml_string(_PROMPT_GENERATOR_REFERENCE_CONFIG['private_chat_prompts'])}",
        ]
    )
    return "\n".join(lines)


def _build_prompt_generator_instruction(request: schemas.PromptGeneratorRequest) -> str:
    """构建给 LLM 的人设解析提示词。"""

    target_scene_label = {
        "group": "群聊",
        "private": "私聊",
        "both": "群聊和私聊",
    }.get(request.target_scene.strip().lower(), "群聊")
    reference_config = _build_prompt_generator_reference_config()

    return f"""你是 MaiBot/MaiM 的配置人设解析助手。请把用户提供的任意文段、角色卡、人设、说话风格或聊天要求，改写成可以直接放入 bot_config.toml 的麦麦人设配置。

目标场景：{target_scene_label}
主要输出语言：{request.language.strip() or "简体中文"}

默认人设参考：
下面是用于本功能的固定默认参考人设，只用于理解麦麦默认语气、字段职责和通用聊天边界；生成时必须以用户原文为主，不要逐字照抄。如果用户原文缺少场景规则，可以沿用这些设定的精神。
{reference_config}

必须只输出一个 JSON 对象，不要 Markdown，不要代码块，不要额外解释。JSON 结构如下：
{{
  "personality": "对应 [personality].personality。使用第二人称描述稳定人格、身份和长期特质，建议 80-220 字，不要写成小说设定。",
  "reply_style": "对应 [personality].reply_style。描述麦麦说话方式、回复长度、语气、互动习惯和禁用表达。",
  "multiple_reply_style": ["可选备用表达风格，每项一段，最多 5 项"],
  "group_chat_prompt": "对应 [chat.reply_style].group_chat_prompt。只写群聊场景规则，不要重复人格设定。",
  "private_chat_prompts": "对应 [chat.reply_style].private_chat_prompts。只写私聊场景规则，不要重复人格设定。",
  "chat_prompts": [
    {{"platform": "", "item_id": "", "rule_type": "group", "prompt": "如果原文明确提到某个平台或群/私聊专属规则，才生成此项；否则返回空数组"}}
  ],
  "notes": ["需要人工检查或迁移到配置时注意的事项"]
}}

生成要求：
1. 输出要适合聊天型 bot，像真实聊天参与者，不要像客服、旁白、小说角色卡或系统公告。
2. personality 放稳定身份与人格；reply_style 放表达风格和边界；chat prompt 放聊天场景规则。不要三处重复同一段话。
3. 除非特别提到，reply_style 和 multiple_reply_style 最好不要是特别具体的句式，而是描述性的风格要求，方便覆盖不同话题和场景的回复。
4. 默认回复应日常、自然、不过度展开；可以保留原文中的鲜明风格，但要改成可维护的配置文字。
5. 如果信息不足，请根据原文谨慎补全通用聊天规则，并在 notes 中说明需要人工确认，不要反问用户。
6. 字段值必须都是字符串、字符串数组或对象数组，不能为 null。

额外要求：
{request.extra_requirements.strip() or "无"}

用户原文：
{request.source_text.strip()}"""


def _extract_json_object(raw_response: str) -> Dict[str, Any]:
    """从模型输出中解析 JSON 对象。"""

    text = raw_response.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        start_index = text.find("{")
        end_index = text.rfind("}")
        if start_index < 0 or end_index <= start_index:
            raise ValueError("模型没有返回可解析的 JSON 对象") from None
        parsed = json.loads(text[start_index : end_index + 1])

    if not isinstance(parsed, dict):
        raise ValueError("模型返回的 JSON 顶层必须是对象")
    return parsed


def _coerce_prompt_generator_string(value: Any) -> str:
    """把模型输出的任意字段安全转为字符串。"""

    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (list, tuple)):
        return "\n".join(_coerce_prompt_generator_string(item) for item in value if item is not None).strip()
    return str(value).strip()


def _coerce_prompt_generator_string_list(value: Any, max_items: int = 8) -> List[str]:
    """把模型输出字段转成字符串列表。"""

    if value is None:
        return []
    if isinstance(value, str):
        candidates = [value]
    elif isinstance(value, list):
        candidates = value
    else:
        candidates = [value]

    items: List[str] = []
    for item in candidates:
        normalized_item = _coerce_prompt_generator_string(item)
        if normalized_item:
            items.append(normalized_item)
    return items[:max_items]


def _normalize_prompt_generator_result(raw_data: Dict[str, Any]) -> schemas.PromptGeneratorParsedResult:
    """规范化模型 JSON 输出，避免前端收到不稳定结构。"""

    chat_prompts: List[schemas.PromptGeneratorChatPrompt] = []
    raw_chat_prompts = raw_data.get("chat_prompts")
    if isinstance(raw_chat_prompts, list):
        for item in raw_chat_prompts:
            if not isinstance(item, dict):
                continue
            prompt = _coerce_prompt_generator_string(item.get("prompt"))
            platform = _coerce_prompt_generator_string(item.get("platform"))
            item_id = _coerce_prompt_generator_string(item.get("item_id"))
            if not prompt or not platform or not item_id:
                continue
            rule_type = _coerce_prompt_generator_string(item.get("rule_type")) or "group"
            chat_prompts.append(
                schemas.PromptGeneratorChatPrompt(
                    platform=platform,
                    item_id=item_id,
                    rule_type=rule_type if rule_type in {"group", "private"} else "group",
                    prompt=prompt,
                )
            )

    return schemas.PromptGeneratorParsedResult(
        personality=_coerce_prompt_generator_string(raw_data.get("personality")),
        reply_style=_coerce_prompt_generator_string(raw_data.get("reply_style")),
        multiple_reply_style=_coerce_prompt_generator_string_list(raw_data.get("multiple_reply_style"), max_items=5),
        group_chat_prompt=_coerce_prompt_generator_string(raw_data.get("group_chat_prompt")),
        private_chat_prompts=_coerce_prompt_generator_string(raw_data.get("private_chat_prompts")),
        chat_prompts=chat_prompts[:8],
        notes=_coerce_prompt_generator_string_list(raw_data.get("notes"), max_items=8),
    )


def _toml_string(value: str) -> str:
    """生成可嵌入 TOML basic string 的值。"""

    return json.dumps(value, ensure_ascii=False)


def _build_prompt_generator_toml(result: schemas.PromptGeneratorParsedResult) -> str:
    """把结构化结果转换为 bot_config.toml 片段。"""

    lines = [
        "[personality]",
        f"personality = {_toml_string(result.personality)}",
        f"reply_style = {_toml_string(result.reply_style)}",
        "multiple_reply_style = [",
    ]
    lines.extend(f"  {_toml_string(item)}," for item in result.multiple_reply_style)
    lines.extend(
        [
            "]",
            "multiple_probability = 0.15",
            "",
            "[chat]",
        ]
    )

    if result.group_chat_prompt:
        lines.append(f"group_chat_prompt = {_toml_string(result.group_chat_prompt)}")
    if result.private_chat_prompts:
        lines.append(f"private_chat_prompts = {_toml_string(result.private_chat_prompts)}")

    for chat_prompt in result.chat_prompts:
        lines.extend(
            [
                "",
                "[[chat.reply_style.chat_prompts]]",
                f"platform = {_toml_string(chat_prompt.platform)}",
                f"item_id = {_toml_string(chat_prompt.item_id)}",
                f"rule_type = {_toml_string(chat_prompt.rule_type)}",
                f"prompt = {_toml_string(chat_prompt.prompt)}",
            ]
        )

    return "\n".join(lines)


def _prompt_generator_chat_prompt_to_dict(chat_prompt: schemas.PromptGeneratorChatPrompt) -> Dict[str, str]:
    """把额外 Prompt 项转换成 bot_config.toml 可保存的普通字典。"""

    return {
        "platform": chat_prompt.platform,
        "item_id": chat_prompt.item_id,
        "rule_type": chat_prompt.rule_type,
        "prompt": chat_prompt.prompt,
    }


def _build_prompt_generator_block_toml(section: str, field: str, value: Any) -> str:
    """生成单个配置块的 TOML 预览。"""

    if field == "chat_prompts" and isinstance(value, list):
        lines: List[str] = []
        for item in value:
            if not isinstance(item, dict):
                continue
            lines.extend(
                [
                    "[[chat.reply_style.chat_prompts]]",
                    f"platform = {_toml_string(_coerce_prompt_generator_string(item.get('platform')))}",
                    f"item_id = {_toml_string(_coerce_prompt_generator_string(item.get('item_id')))}",
                    f"rule_type = {_toml_string(_coerce_prompt_generator_string(item.get('rule_type')) or 'group')}",
                    f"prompt = {_toml_string(_coerce_prompt_generator_string(item.get('prompt')))}",
                    "",
                ]
            )
        return "\n".join(lines).strip()

    lines = [f"[{section}]"]
    if isinstance(value, list):
        lines.append(f"{field} = [")
        lines.extend(f"  {_toml_string(_coerce_prompt_generator_string(item))}," for item in value)
        lines.append("]")
    else:
        lines.append(f"{field} = {_toml_string(_coerce_prompt_generator_string(value))}")
    return "\n".join(lines)


def _build_prompt_generator_config_blocks(result: schemas.PromptGeneratorParsedResult) -> List[schemas.PromptGeneratorConfigBlock]:
    """把生成结果拆成可单独写入的配置块。"""

    blocks: List[schemas.PromptGeneratorConfigBlock] = []

    def add_block(
        block_id: str,
        section: str,
        field: str,
        title: str,
        description: str,
        value: Any,
    ) -> None:
        blocks.append(
            schemas.PromptGeneratorConfigBlock(
                id=block_id,
                section=section,
                field=field,
                title=title,
                description=description,
                value=value,
                toml=_build_prompt_generator_block_toml(section, field, value),
            )
        )

    add_block(
        "personality.personality",
        "personality",
        "personality",
        "人格设定",
        "写入 bot_config.toml 的 [personality].personality，会覆盖当前人格设定字段。",
        result.personality,
    )
    add_block(
        "personality.reply_style",
        "personality",
        "reply_style",
        "表达风格",
        "写入 bot_config.toml 的 [personality].reply_style，会覆盖当前表达风格字段。",
        result.reply_style,
    )
    if result.multiple_reply_style:
        add_block(
            "personality.multiple_reply_style",
            "personality",
            "multiple_reply_style",
            "备用表达风格",
            "写入 bot_config.toml 的 [personality].multiple_reply_style，会替换当前备用表达风格列表。",
            result.multiple_reply_style,
        )
    if result.group_chat_prompt:
        add_block(
            "chat.reply_style.group_chat_prompt",
            "chat.reply_style",
            "group_chat_prompt",
            "群聊提示词",
            "写入 bot_config.toml 的 [chat.reply_style].group_chat_prompt，会覆盖当前群聊提示词。",
            result.group_chat_prompt,
        )
    if result.private_chat_prompts:
        add_block(
            "chat.reply_style.private_chat_prompts",
            "chat.reply_style",
            "private_chat_prompts",
            "私聊提示词",
            "写入 bot_config.toml 的 [chat.reply_style].private_chat_prompts，会覆盖当前私聊提示词。",
            result.private_chat_prompts,
        )
    if result.chat_prompts:
        add_block(
            "chat.reply_style.chat_prompts",
            "chat.reply_style",
            "chat_prompts",
            "额外聊天流 Prompt",
            "写入 bot_config.toml 的 [[chat.reply_style.chat_prompts]]，会替换当前额外 Prompt 列表。",
            [_prompt_generator_chat_prompt_to_dict(item) for item in result.chat_prompts],
        )

    return blocks


_PROMPT_GENERATOR_ALLOWED_BLOCK_FIELDS = {
    ("personality", "personality"),
    ("personality", "reply_style"),
    ("personality", "multiple_reply_style"),
    ("chat.reply_style", "group_chat_prompt"),
    ("chat.reply_style", "private_chat_prompts"),
    ("chat.reply_style", "chat_prompts"),
}


def _normalize_prompt_generator_block_value(block: schemas.PromptGeneratorConfigBlock) -> Tuple[str, str, Any]:
    """校验并规范化单个配置块，避免人设生成器写入非人设字段。"""

    section = block.section.strip()
    field = block.field.strip()
    if (section, field) not in _PROMPT_GENERATOR_ALLOWED_BLOCK_FIELDS:
        raise HTTPException(status_code=400, detail=f"不允许写入配置字段: {section}.{field}")

    if field in {"personality", "reply_style", "group_chat_prompt", "private_chat_prompts"}:
        value = _coerce_prompt_generator_string(block.value)
        if not value:
            raise HTTPException(status_code=400, detail=f"配置块 {section}.{field} 不能为空")
        return section, field, value

    if field == "multiple_reply_style":
        value = _coerce_prompt_generator_string_list(block.value, max_items=5)
        if not value:
            raise HTTPException(status_code=400, detail="备用表达风格配置块不能为空")
        return section, field, value

    if field == "chat_prompts":
        if not isinstance(block.value, list):
            raise HTTPException(status_code=400, detail="额外聊天流 Prompt 必须是数组")

        chat_prompts: List[Dict[str, str]] = []
        for item in block.value:
            if not isinstance(item, dict):
                continue
            platform = _coerce_prompt_generator_string(item.get("platform"))
            item_id = _coerce_prompt_generator_string(item.get("item_id"))
            prompt = _coerce_prompt_generator_string(item.get("prompt"))
            rule_type = _coerce_prompt_generator_string(item.get("rule_type")) or "group"
            if not platform or not item_id or not prompt:
                raise HTTPException(status_code=400, detail="额外聊天流 Prompt 需要包含 platform、item_id 和 prompt")
            chat_prompts.append(
                {
                    "platform": platform,
                    "item_id": item_id,
                    "rule_type": rule_type if rule_type in {"group", "private"} else "group",
                    "prompt": prompt,
                }
            )
        if not chat_prompts:
            raise HTTPException(status_code=400, detail="额外聊天流 Prompt 配置块不能为空")
        return section, field, chat_prompts[:8]

    raise HTTPException(status_code=400, detail=f"无法识别配置字段: {section}.{field}")


def _resolve_prompt_generator_section(config_data: Dict[str, Any], section: str) -> Dict[str, Any]:
    """按点分配置节定位可写入的 TOML 表。"""

    current: Any = config_data
    for section_part in section.split("."):
        if not isinstance(current, dict) or section_part not in current:
            raise HTTPException(status_code=404, detail=f"配置节 '{section}' 不存在")
        current = current[section_part]

    if not isinstance(current, dict):
        raise HTTPException(status_code=400, detail=f"配置节 '{section}' 不是可写对象")
    return current


def _apply_prompt_generator_config_blocks(blocks: List[schemas.PromptGeneratorConfigBlock]) -> schemas.PromptGeneratorApplyResponse:
    """把选中的人设生成器配置块写入 bot_config.toml。"""

    if not blocks:
        raise HTTPException(status_code=400, detail="请选择要注入的配置块")

    config_path = os.path.join(common.resolve_attr("CONFIG_DIR"), "bot_config.toml")
    if not os.path.exists(config_path):
        raise HTTPException(status_code=404, detail="配置文件不存在")

    with open(config_path, "r", encoding="utf-8") as f:
        config_data = tomlkit.load(f)

    section_updates: Dict[str, Dict[str, Any]] = {}
    for block in blocks:
        section, field, value = _normalize_prompt_generator_block_value(block)
        section_updates.setdefault(section, {})[field] = value

    for section, section_data in section_updates.items():
        _update_toml_doc(_resolve_prompt_generator_section(config_data, section), section_data)

    try:
        plain_config_data = coerce_utils._coerce_config_numeric_values(coerce_utils._toml_to_plain_dict(config_data), Config)
        Config.from_dict(AttributeData(), copy.deepcopy(plain_config_data))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"配置数据验证失败: {str(e)}") from e

    save_toml_with_format(plain_config_data, config_path)
    applied_sections = sorted(section_updates)
    common.logger.info(f"人设生成器已注入 {len(blocks)} 个配置块: {', '.join(applied_sections)}")
    return schemas.PromptGeneratorApplyResponse(
        message=f"已注入 {len(blocks)} 个配置块",
        applied_blocks=len(blocks),
        sections=applied_sections,
    )

