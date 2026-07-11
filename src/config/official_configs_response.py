from typing import Final, List, Literal, Optional

from .config_base import ConfigBase, Field
from .official_configs_common import *  # noqa: F403

class ResponsePostProcessConfig(ConfigBase):
    """回复后处理配置类"""

    __ui_parent__ = "chat"
    __ui_label__ = "后处理"
    __ui_advanced__ = True
    __ui_order__ = 100

    enable_response_post_process: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用回复后处理",
                "en_US": "Enable response post-process",
                "ja_JP": "返信後処理を有効化",
            },
            "x-widget": "switch",
            "x-icon": "settings",
        },
    )
    """开启后会对回复做错别字、分段等后处理。"""

    typing_speed: float = Field(
        default=1.0,
        ge=0,
        le=2,
        json_schema_extra={
            "label": {
                "zh_CN": "打字速度",
                "en_US": "Typing speed",
                "ja_JP": "タイピング速度",
            },
            "x-widget": "slider",
            "x-icon": "keyboard",
            "x-row": "reply-speed",
            "step": 0.1,
            "advanced": True,
        },
    )
    """模拟打字等待时间；0 最快，1 默认，2 更慢。"""


class ChineseTypoConfig(ConfigBase):
    """中文错别字配置类"""

    __ui_parent__ = "response_post_process"

    enable: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用错别字",
                "en_US": "Enable typos",
                "ja_JP": "誤字生成を有効化",
            },
            "x-widget": "switch",
            "x-icon": "type",
        },
    )
    """让麦麦偶尔打错字，更像真人聊天。"""

    error_rate: float = Field(
        default=0.01,
        ge=0,
        le=1,
        json_schema_extra={
            "label": {
                "zh_CN": "单字错字概率",
                "en_US": "Single-character typo chance",
                "ja_JP": "単字誤字確率",
            },
            "x-widget": "slider",
            "x-icon": "percent",
            "step": 0.01,
            "advanced": True,
        },
    )
    """单个字被替换成错字的概率。"""

    min_freq: int = Field(
        default=9,
        json_schema_extra={
            "label": {
                "zh_CN": "最小字频",
                "en_US": "Minimum character frequency",
                "ja_JP": "最小文字頻度",
            },
            "x-widget": "input",
            "x-icon": "hash",
            "advanced": True,
        },
    )
    """只对常见程度达到该值的字尝试制造错字。"""

    tone_error_rate: float = Field(
        default=0.1,
        ge=0,
        le=1,
        json_schema_extra={
            "label": {
                "zh_CN": "声调错字概率",
                "en_US": "Tone typo chance",
                "ja_JP": "声調誤字確率",
            },
            "x-widget": "slider",
            "x-icon": "percent",
            "step": 0.1,
            "advanced": True,
        },
    )
    """按相近声调制造错字的概率。"""

    word_replace_rate: float = Field(
        default=0.006,
        ge=0,
        le=1,
        json_schema_extra={
            "label": {
                "zh_CN": "整词替换概率",
                "en_US": "Word replacement chance",
                "ja_JP": "単語置換確率",
            },
            "x-widget": "slider",
            "x-icon": "percent",
            "step": 0.001,
            "advanced": True,
        },
    )
    """整词被替换成错词的概率。"""


class ResponseSplitterConfig(ConfigBase):
    """回复分割器配置类"""

    __ui_parent__ = "response_post_process"

    enable: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用回复分割",
                "en_US": "Enable response splitting",
                "ja_JP": "返信分割を有効化",
            },
            "x-widget": "switch",
            "x-icon": "scissors",
        },
    )
    """把过长回复拆成多条发送。"""

    max_length: int = Field(
        default=512,
        json_schema_extra={
            "label": {
                "zh_CN": "单条最大长度",
                "en_US": "Max message length",
                "ja_JP": "1通の最大長",
            },
            "x-widget": "input",
            "x-icon": "ruler",
        },
    )
    """单条回复允许的最大长度。"""

    max_sentence_num: int = Field(
        default=8,
        json_schema_extra={
            "label": {
                "zh_CN": "单条最大句数",
                "en_US": "Max sentences per message",
                "ja_JP": "1通の最大文数",
            },
            "x-widget": "input",
            "x-icon": "hash",
        },
    )
    """单条回复最多包含多少个句子。"""

    max_split_num: int = Field(
        default=3,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "最多分割条数",
                "en_US": "Max split messages",
                "ja_JP": "最大分割数",
            },
            "x-widget": "input",
            "x-icon": "list",
        },
    )
    """一次回复最多拆成几条消息。"""

    enable_kaomoji_protection: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "保护颜文字",
                "en_US": "Protect kaomoji",
                "ja_JP": "顔文字を保護",
            },
            "x-widget": "switch",
            "x-icon": "smile",
            "advanced": True,
        },
    )
    """尽量避免把颜文字从中间拆开。"""

    enable_overflow_return_all: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "超限保留全文",
                "en_US": "Keep full text on overflow",
                "ja_JP": "超過時に全文保持",
            },
            "x-widget": "switch",
            "x-icon": "maximize",
            "advanced": True,
        },
    )
    """句子太多时是否直接保留完整回复，不再强行截断。"""


