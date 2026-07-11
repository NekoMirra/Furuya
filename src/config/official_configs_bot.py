from typing import Final, List, Literal, Optional

from .config_base import ConfigBase, Field
from .official_configs_common import *  # noqa: F403

class BotConfig(ConfigBase):
    """机器人配置类"""

    __ui_label__ = "基础"
    __ui_order__ = 10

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
            "x-layout": "inline-right",
            "x-input-width": "12rem",
            "x-row": "bot-platform-account",
        },
    )
    """麦麦主账号所在的平台，例如 qq。"""

    qq_account: str = Field(
        default="",
        json_schema_extra={
            "label": {
                "zh_CN": "QQ账号",
                "en_US": "QQ account",
                "ja_JP": "QQアカウント",
            },
            "x-widget": "input",
            "x-icon": "user",
            "x-layout": "inline-right",
            "x-input-width": "12rem",
            "x-row": "bot-platform-account",
        },
    )
    """麦麦主账号 ID，用来识别哪些消息是麦麦自己发的。"""

    platforms: list[str] = Field(
        default_factory=lambda: [],
        json_schema_extra={
            "label": {
                "zh_CN": "其他平台",
                "en_US": "Other platforms",
                "ja_JP": "他のプラットフォーム",
            },
            "x-widget": "custom",
            "x-icon": "layers",
        },
    )
    """其他平台账号，格式为 platform:账号；没有多平台时不用填。"""

    nickname: str = Field(
        default="麦麦",
        json_schema_extra={
            "label": {
                "zh_CN": "机器人昵称",
                "en_US": "Bot nickname",
                "ja_JP": "ボットのニックネーム",
            },
            "x-widget": "input",
            "x-icon": "user-circle",
        },
    )
    """麦麦显示和自称时使用的名字。"""

    alias_names: list[str] = Field(
        default_factory=lambda: [],
        json_schema_extra={
            "label": {
                "zh_CN": "别名",
                "en_US": "Aliases",
                "ja_JP": "別名",
            },
            "x-widget": "custom",
            "x-icon": "tags",
            "advanced": True,
        },
    )
    """别人可能用来称呼麦麦的名字，用于辅助识别提及。"""


class PersonalityConfig(ConfigBase):
    """人格配置类"""

    __ui_parent__ = "bot"
    __ui_label__ = "人格"

    personality: str = Field(
        default="你是一个大二女大学生，现在正在上网和群友聊天。",
        json_schema_extra={
            "label": {
                "zh_CN": "人格设定",
                "en_US": "Personality",
                "ja_JP": "人格設定",
            },
            "x-widget": "textarea",
            "x-icon": "user-circle",
            "x-textarea-min-height": 40,
            "x-textarea-rows": 1,
            "x-description-display": "icon",
        },
    )
    """麦麦的人格和身份设定，建议简短描述她是谁、是什么性格。"""

    reply_style: str = Field(
        default="你的风格平淡简短。可以参考贴吧，知乎和微博的回复风格。不浮夸不长篇大论，不要过分修辞和复杂句。尽量回复的简短一些，平淡一些",
        json_schema_extra={
            "label": {
                "zh_CN": "表达风格",
                "en_US": "Reply style",
                "ja_JP": "返信スタイル",
            },
            "x-widget": "textarea",
            "x-icon": "message-square",
            "x-textarea-min-height": 40,
            "x-textarea-rows": 1,
            "x-description-display": "icon",
        },
    )
    """麦麦平时说话的风格，例如简短、温和、吐槽或正式。"""

    multiple_reply_style: list[str] = Field(
        default_factory=lambda: [
            "你的风格平淡但不失讽刺，很简短,很白话。可以参考贴吧，微博的回复风格。",
            "用1-2个字进行回复",
            "用1-2个符号进行回复",
            "言辭凝練古雅，穿插《論語》經句卻不晦澀，以文言短句為基，輔以淺白語意，持長者溫和風範，全用繁體字表達，具先秦儒者談吐韻致。",
            "带点翻译腔，但不要太长",
        ],
        json_schema_extra={
            "label": {
                "zh_CN": "备用表达风格",
                "en_US": "Alternate reply styles",
                "ja_JP": "代替返信スタイル",
            },
            "advanced": True,
            "x-widget": "custom",
            "x-icon": "list",
        },
    )
    """备用说话风格；触发后只影响本次回复。"""

    multiple_probability: float = Field(
        default=0,
        ge=0,
        le=1,
        json_schema_extra={
            "label": {
                "zh_CN": "临时风格注入概率",
                "en_US": "Temporary style injection chance",
                "ja_JP": "一時スタイル注入確率",
            },
            "advanced": True,
            "x-widget": "slider",
            "x-icon": "percent",
            "step": 0.1,
        },
    )
    """随机启用备用风格的概率；0 表示不随机切换。"""


