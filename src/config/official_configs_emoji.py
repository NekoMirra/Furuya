from typing import Final, List, Literal, Optional

from .config_base import ConfigBase, Field
from .official_configs_common import *  # noqa: F403
from .official_configs_shared import *  # noqa: F403

class VoiceConfig(ConfigBase):
    """语音识别配置类"""

    __ui_parent__ = "message_receive"
    __ui_label__ = "语音"
    __ui_advanced__ = True

    enable_asr: bool = Field(
        default=False,
        json_schema_extra={
            "x-widget": "switch",
            "x-icon": "mic",
        },
    )
    """开启后麦麦可以把语音消息识别成文字再处理。"""

class EmojiCacheCleanupConfig(ConfigBase):
    """表情包缓存自动清理配置。"""

    enabled: bool = Field(
        default=True,
        json_schema_extra={
            "x-widget": "switch",
            "x-icon": "trash-2",
            "label": {
                "zh_CN": "启用表情包缓存自动清理",
                "en_US": "Enable emoji cache cleanup",
                "ja_JP": "絵文字キャッシュ自動クリーンアップを有効化",
            },
        },
    )
    """开启后会自动删除长期未注册、未使用的表情包缓存。"""

    check_interval_hours: float = Field(
        default=6.0,
        ge=1.0 / 60.0,
        json_schema_extra={
            "x-widget": "input",
            "x-icon": "clock",
            "label": {
                "zh_CN": "表情包清理检查间隔（小时）",
                "en_US": "Emoji cleanup check interval (hours)",
                "ja_JP": "絵文字クリーンアップ確認間隔（時間）",
            },
        },
    )
    """每隔多少小时检查一次旧表情包缓存。"""

    emoji_file_retention_days: int = Field(
        default=30,
        ge=1,
        json_schema_extra={
            "x-widget": "input",
            "x-icon": "calendar-days",
            "label": {
                "zh_CN": "未注册表情包文件保留天数",
                "en_US": "Unregistered emoji file retention days",
                "ja_JP": "未登録絵文字ファイル保持日数",
            },
        },
    )
    """未注册表情包文件多久没被使用后可以删除；已注册表情包永远不会由该任务删除。"""

    no_file_record_retention_days: int = Field(
        default=30,
        ge=1,
        json_schema_extra={
            "x-widget": "input",
            "x-icon": "database",
            "label": {
                "zh_CN": "未注册表情包无文件记录保留天数",
                "en_US": "Unregistered emoji no-file record retention days",
                "ja_JP": "未登録絵文字のファイルなし記録保持日数",
            },
        },
    )
    """未注册表情包文件删掉后，描述缓存记录还能保留多久。"""

class EmojiConfig(ConfigBase):
    """表情包配置类"""

    __ui_label__ = "表情"
    __ui_advanced__ = True
    __ui_order__ = 80

    emoji_send_num: int = Field(
        default=25,
        ge=1,
        le=64,
        json_schema_extra={
            "label": {
                "zh_CN": "单次发送候选数",
                "en_US": "Emoji send candidate count",
                "ja_JP": "送信候補の絵文字数",
            },
            "x-widget": "input",
            "x-icon": "grid",
            "advanced": True,
        },
    )
    """每次从多少个候选表情里挑一个发送；不是一次发送这么多。"""

    max_reg_num: int = Field(
        default=64,
        json_schema_extra={
            "label": {
                "zh_CN": "最大注册数量",
                "en_US": "Max registered emojis",
                "ja_JP": "最大登録数",
            },
            "x-widget": "input",
            "x-icon": "hash",
        },
    )
    """最多保存多少个可用表情。"""

    do_replace: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "满额后替换旧表情",
                "en_US": "Replace old emojis when full",
                "ja_JP": "上限到達時に古い絵文字を置換",
            },
            "x-widget": "switch",
            "x-icon": "refresh-cw",
            "advanced": True,
        },
    )
    """表情满了以后是否用新表情替换旧表情。"""

    check_interval: int = Field(
        default=10,
        json_schema_extra={
            "label": {
                "zh_CN": "检查间隔",
                "en_US": "Check interval",
                "ja_JP": "チェック間隔",
            },
            "x-widget": "input",
            "x-icon": "clock",
        },
    )
    """每隔多少分钟检查一次表情库状态。"""

    steal_emoji: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "收集聊天表情",
                "en_US": "Collect chat emojis",
                "ja_JP": "チャット絵文字を収集",
            },
            "x-widget": "switch",
            "x-icon": "copy",
        },
    )
    """是否从聊天中自动收集别人发的表情。"""

    max_emoji_size_mb: float = Field(
        default=5.0,
        ge=0.0,
        json_schema_extra={
            "label": {
                "zh_CN": "收集表情大小上限（MB）",
                "en_US": "Collected emoji size limit (MB)",
                "ja_JP": "収集する絵文字サイズ上限（MB）",
            },
            "x-widget": "input",
            "x-icon": "file-warning",
            "advanced": True,
        },
    )
    """收集表情时允许的最大文件大小；0 表示不限。"""

    content_filtration: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "启用内容过滤",
                "en_US": "Enable content filtering",
                "ja_JP": "内容フィルタリングを有効化",
            },
            "advanced": True,
            "x-widget": "switch",
            "x-icon": "filter",
        },
    )
    """开启后只保存内容合适的表情。"""

    cache_cleanup: EmojiCacheCleanupConfig = Field(default_factory=EmojiCacheCleanupConfig)
    """定期清理未注册表情包缓存，减少磁盘占用；已注册表情包不会被清理。"""

class KeywordReactionConfig(ConfigBase):
    """关键词配置类"""

    __ui_parent__ = "message_receive"

    keyword_rules: list[KeywordRuleConfig] = Field(
        default_factory=lambda: [],
        json_schema_extra={
            "label": {
                "zh_CN": "关键词规则",
                "en_US": "Keyword rules",
                "ja_JP": "キーワードルール",
            },
            "x-widget": "custom",
            "x-icon": "list",
        },
    )
    """命中关键词后，给麦麦追加一段固定反应提示。"""

    regex_rules: list[KeywordRuleConfig] = Field(
        default_factory=lambda: [],
        json_schema_extra={
            "label": {
                "zh_CN": "正则规则",
                "en_US": "Regex rules",
                "ja_JP": "正規表現ルール",
            },
            "x-widget": "custom",
            "x-icon": "list",
        },
    )
    """命中正则规则后，给麦麦追加一段固定反应提示。"""

    def model_post_init(self, context: Optional[dict] = None) -> None:
        """验证配置"""
        for rule in self.keyword_rules + self.regex_rules:
            if not isinstance(rule, KeywordRuleConfig):
                raise ValueError(f"规则必须是KeywordRuleConfig类型，而不是{type(rule).__name__}")
        return super().model_post_init(context)

