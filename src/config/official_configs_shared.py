from __future__ import annotations

from typing import Final, List, Literal, Optional

from .config_base import ConfigBase, Field
from .official_configs_common import *  # noqa: F403

class TalkRulesItem(ConfigBase):
    platform: str = Field(
        default="",
        json_schema_extra={
            "label": {
                "zh_CN": "平台",
                "en_US": "Platform",
                "ja_JP": "プラットフォーム",
            },
        },
    )
    """规则作用的平台；留空表示不限定平台，* 表示任意平台。"""

    item_id: str = Field(
        default="",
        json_schema_extra={
            "label": {
                "zh_CN": "聊天流 ID",
                "en_US": "Chat stream ID",
                "ja_JP": "チャットストリーム ID",
            },
        },
    )
    """规则作用的群号或用户 ID；留空表示不限定聊天，* 表示任意聊天。"""

    rule_type: Literal["group", "private"] = Field(
        default="group",
        json_schema_extra={
            "label": {
                "zh_CN": "聊天类型",
                "en_US": "Chat type",
                "ja_JP": "チャット種別",
            },
            "x-widget": "select",
            "x-option-descriptions": RULE_TYPE_OPTION_DESCRIPTIONS,
        },
    )
    """规则作用于群聊还是私聊。"""

    time: str = Field(
        default="",
        json_schema_extra={
            "label": {
                "zh_CN": "时间段",
                "en_US": "Time range",
                "ja_JP": "時間帯",
            },
            "x-widget": "talk-time",
        },
    )
    """规则生效时间；留空为兜底，* 为全天，也可填 23:00-02:00。"""

    value: float = Field(
        default=0.5,
        json_schema_extra={
            "label": {
                "zh_CN": "发言频率",
                "en_US": "Talk frequency",
                "ja_JP": "発言頻度",
            },
        },
    )
    """该规则下的发言频率；0 更安静，1 按正常频率。"""


class TargetItem(ConfigBase):
    platform: str = Field(
        default="",
        json_schema_extra={
            "label": {
                "zh_CN": "平台",
                "en_US": "Platform",
                "ja_JP": "プラットフォーム",
            },
            "x-widget": "input",
            "x-icon": "wifi",
        },
    )
    """要单独配置的平台；和聊天流 ID 都留空表示全局默认，仅平台有值且聊天流 ID 留空表示平台兜底。"""

    item_id: str = Field(
        default="",
        json_schema_extra={
            "label": {
                "zh_CN": "聊天流 ID",
                "en_US": "Chat stream ID",
                "ja_JP": "チャットストリーム ID",
            },
            "x-widget": "input",
            "x-icon": "hash",
        },
    )
    """用户/群 ID；留空时和平台字段共同决定全局默认或平台兜底，* 表示任意聊天流。"""

    rule_type: Literal["group", "private"] = Field(
        default="group",
        json_schema_extra={
            "label": {
                "zh_CN": "聊天类型",
                "en_US": "Chat type",
                "ja_JP": "チャット種別",
            },
            "x-widget": "select",
            "x-icon": "users",
            "x-option-descriptions": RULE_TYPE_OPTION_DESCRIPTIONS,
        },
    )
    """聊天流类型，group（群聊）或private（私聊）"""


class ChatStreamGroup(ConfigBase):
    """聊天流共享组配置类"""

    targets: list[TargetItem] = Field(
        default_factory=lambda: [],
        json_schema_extra={
            "label": {
                "zh_CN": "共享聊天流",
                "en_US": "Shared chat streams",
                "ja_JP": "共有チャットストリーム",
            },
            "x-widget": "custom",
            "x-icon": "users",
        },
    )
    """_wrap_这个组里的聊天流会共享对应的学习内容。"""


class LearningItem(ConfigBase):
    platform: str = Field(
        default="",
        json_schema_extra={
            "label": {
                "zh_CN": "平台",
                "en_US": "Platform",
                "ja_JP": "プラットフォーム",
            },
            "x-widget": "input",
            "x-icon": "wifi",
        },
    )
    """平台，与ID一起留空表示全局"""

    item_id: str = Field(
        default="",
        json_schema_extra={
            "label": {
                "zh_CN": "聊天流 ID",
                "en_US": "Chat stream ID",
                "ja_JP": "チャットストリーム ID",
            },
            "x-widget": "input",
            "x-icon": "hash",
        },
    )
    """要单独配置的群号或用户 ID；留空表示默认规则。"""

    type: Literal["group", "private"] = Field(
        default="group",
        json_schema_extra={
            "label": {
                "zh_CN": "聊天类型",
                "en_US": "Chat type",
                "ja_JP": "チャット種別",
            },
            "x-widget": "select",
            "x-icon": "users",
            "x-option-descriptions": RULE_TYPE_OPTION_DESCRIPTIONS,
        },
    )
    """这条规则作用于群聊还是私聊。"""

    use: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "使用",
                "en_US": "Use",
                "ja_JP": "使用",
            },
            "x-widget": "switch",
            "x-icon": "message-square",
        },
    )
    """是否在这个聊天里使用已学到的内容。"""

    learn: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "学习",
                "en_US": "Learn",
                "ja_JP": "学習",
            },
            "x-widget": "switch",
            "x-icon": "graduation-cap",
        },
    )
    """是否从这个聊天里继续学习新内容。"""




class KeywordRuleConfig(ConfigBase):
    """关键词规则配置类"""

    keywords: list[str] = Field(
        default_factory=lambda: [],
        json_schema_extra={
            "label": {
                "zh_CN": "关键词",
                "en_US": "Keywords",
                "ja_JP": "キーワード",
            },
            "x-widget": "custom",
            "x-icon": "tag",
        },
    )
    """要匹配的关键词；命中任意一个即可触发。"""

    regex: list[str] = Field(
        default_factory=lambda: [],
        json_schema_extra={
            "label": {
                "zh_CN": "正则表达式",
                "en_US": "Regular expressions",
                "ja_JP": "正規表現",
            },
            "x-widget": "custom",
            "x-icon": "regex",
        },
    )
    """要匹配的正则表达式；适合复杂文本规则。"""

    reaction: str = Field(
        default="",
        json_schema_extra={
            "label": {
                "zh_CN": "反应提示",
                "en_US": "Reaction prompt",
                "ja_JP": "リアクションプロンプト",
            },
            "x-widget": "textarea",
            "x-icon": "message-circle",
        },
    )
    """命中后给麦麦看的提示内容，不会直接当作消息发送。"""

    def model_post_init(self, context: Optional[dict] = None) -> None:
        """验证配置"""
        if not self.keywords and not self.regex:
            raise ValueError("关键词规则必须至少包含keywords或regex中的一个")

        if not self.reaction:
            raise ValueError("关键词规则必须包含reaction")

        for pattern in self.regex:
            try:
                re.compile(pattern)
            except re.error as e:
                raise ValueError(f"无效的正则表达式 '{pattern}': {str(e)}") from e
        return super().model_post_init(context)


class ExtraPromptItem(ConfigBase):
    platform: str = Field(
        default="",
        json_schema_extra={
            "x-widget": "input",
            "x-icon": "wifi",
        },
    )
    """额外提示作用的平台，和聊天流 ID、提示内容需要一起填写。"""

    item_id: str = Field(
        default="",
        json_schema_extra={
            "x-widget": "input",
            "x-icon": "hash",
        },
    )
    """额外提示作用的群号或用户 ID。"""

    rule_type: Literal["group", "private"] = Field(
        default="group",
        json_schema_extra={
            "x-widget": "select",
            "x-icon": "users",
            "x-option-descriptions": RULE_TYPE_OPTION_DESCRIPTIONS,
        },
    )
    """额外提示作用于群聊还是私聊。"""

    prompt: str = Field(
        default="",
        json_schema_extra={
            "x-widget": "textarea",
            "x-icon": "file-text",
        },
    )
    """给这个聊天额外补充的要求。"""

    def model_post_init(self, context: Optional[dict] = None) -> None:
        if not self.platform and not self.item_id and not self.prompt:
            return super().model_post_init(context)
        if not self.platform or not self.item_id or not self.prompt:
            raise ValueError("ExtraPromptItem 中 platform, id 和 prompt 不能为空")
        return super().model_post_init(context)


