from __future__ import annotations

from typing import TYPE_CHECKING, Final, List, Literal, Optional

from .config_base import ConfigBase, Field
from .official_configs_common import *  # noqa: F403
from .official_configs_shared import *  # noqa: F403

class ExpressionConfig(ConfigBase):
    """表达配置类"""

    __ui_label__ = "学习"
    __ui_order__ = 40
    __ui_use_subtabs__ = True
    __ui_sub_label__ = "表达"

    expression_checked_only: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "仅用人工检查表达",
                "en_US": "Use human-reviewed expressions only",
                "ja_JP": "人間が確認した表現のみ使用",
            },
            "x-widget": "switch",
            "x-icon": "check",
            "x-row": "expression-learning-switches",
        },
    )
    """只使用人工确认过的表达方式，更稳但学习效果会慢一些。"""

    expression_self_reflect: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "优化表达方式学习",
                "en_US": "Optimize expression learning",
                "ja_JP": "表現学習を最適化",
            },
            "x-widget": "switch",
            "x-icon": "sparkles",
            "x-row": "expression-learning-switches",
        },
    )
    """写入表达方式前先让 AI 检查，减少学到奇怪内容。"""

    expression_selection_mode: Literal["legacy", "vector", "vector_intent"] = Field(
        default="legacy",
        json_schema_extra={
            "label": {
                "zh_CN": "表达使用方式",
                "en_US": "Expression usage mode",
                "ja_JP": "表現の使用方法",
            },
            "x-widget": "select",
            "x-icon": "route",
            "advanced": False,
            "options": ["legacy", "vector", "vector_intent"],
            "x-option-labels": {
                "legacy": "随手",
                "vector": "精细",
                "vector_intent": "超级精细",
            },
            "x-option-descriptions": {
                "legacy": "使用 LLM 进行选择，效果一般",
                "vector": "使用嵌入模型进行选择，效果较好（需要配置嵌入模型）",
                "vector_intent": "使用特殊构建的回复方式加上嵌入模型进行选择，效果非常好（需要配置嵌入模型）",
            },
        },
    )
    """表达方式的使用策略：legacy 使用 LLM 选择，vector 使用嵌入召回，vector_intent 会额外使用表达选择意图。"""

    expression_vector_index_path: str = Field(
        default="data/expression_selection/expression_vector_index.json",
        json_schema_extra={
            "label": {
                "zh_CN": "表达向量索引路径",
                "en_US": "Expression vector index path",
                "ja_JP": "表現ベクトル索引パス",
            },
            "x-widget": "input",
            "x-icon": "file-search",
            "advanced": True,
        },
    )
    """向量召回使用的表达索引 JSON；相对路径按项目根目录解析。"""

    expression_vector_candidate_pool_size: int = Field(
        default=50,
        ge=1,
        le=50,
        json_schema_extra={
            "label": {
                "zh_CN": "向量候选上限",
                "en_US": "Vector candidate limit",
                "ja_JP": "ベクトル候補上限",
            },
            "x-widget": "input",
            "x-icon": "list-filter",
            "advanced": True,
        },
    )
    """向量召回后最多交给表达方式 LLM 选择的候选数；硬上限为 50。"""

    max_expression_learner: int = Field(
        default=3,
        json_schema_extra={
            "label": {
                "zh_CN": "表达学习最大并发",
                "en_US": "Max expression learners",
                "ja_JP": "表現学習の最大同時実行数",
            },
            "x-widget": "input",
            "x-icon": "layers",
            "advanced": True,
        },
    )
    """同时运行的表达学习任务数量；太高可能占用更多资源。"""

    learning_list: list[LearningItem] = Field(
        default_factory=lambda: [
            LearningItem(
                platform="",
                item_id="",
                type="group",
                use=True,
                learn=True,
            )
        ],
        json_schema_extra={
            "label": {
                "zh_CN": "学习配置",
                "en_US": "Learning settings",
                "ja_JP": "学習設定",
            },
            "x-widget": "custom",
            "x-icon": "list",
        },
    )
    """配置哪些聊天会学习和使用表达方式；默认规则不够时再单独添加。"""

    expression_groups: list[ChatStreamGroup] = Field(
        default_factory=list,
        json_schema_extra={
            "label": {
                "zh_CN": "共享共享组",
                "en_US": "Expression sharing groups",
                "ja_JP": "表現共有グループ",
            },
            "x-widget": "custom",
            "x-icon": "users",
        },
    )
    """_wrap_让多个群聊或私聊共享学到的表达方式。"""

class JargonConfig(ConfigBase):
    """黑话配置类"""

    __ui_parent__ = "expression"
    __ui_label__ = "黑话"
    __ui_sub_label__ = "黑话"

    learning_list: list[LearningItem] = Field(
        default_factory=lambda: [
            LearningItem(
                platform="",
                item_id="",
                type="group",
                use=True,
                learn=True,
            )
        ],
        json_schema_extra={
            "label": {
                "zh_CN": "学习配置",
                "en_US": "Learning settings",
                "ja_JP": "学習設定",
            },
            "x-widget": "custom",
            "x-icon": "list",
        },
    )
    """_wrap_配置哪些聊天会学习和使用黑话；默认规则不够时再单独添加。"""

    jargon_groups: list[ChatStreamGroup] = Field(
        default_factory=list,
        json_schema_extra={
            "label": {
                "zh_CN": "黑话共享组",
                "en_US": "Jargon sharing groups",
                "ja_JP": "隠語共有グループ",
            },
            "x-widget": "custom",
            "x-icon": "users",
        },
    )
    """_wrap_让多个群聊或私聊共享学到的黑话。"""

