from __future__ import annotations

from typing import TYPE_CHECKING, Final, List, Literal, Optional

from .config_base import ConfigBase, Field
from .official_configs_common import *  # noqa: F403
from .official_configs_shared import *  # noqa: F403

class ChatReplyTimingConfig(ConfigBase):
    """聊天回复时机与频率配置类"""

    __ui_label__ = "什么时候发言"
    __ui_icon__ = "activity"

    talk_value: float = Field(
        default=1,
        ge=0,
        le=1,
        json_schema_extra={
            "label": {
                "zh_CN": "群聊频率",
                "en_US": "Group talk frequency",
                "ja_JP": "グループ発言頻度",
            },
            "x-widget": "slider",
            "x-icon": "message-circle",
            "x-row": "talk-values",
            "step": 0.001,
        },
    )
    """群聊里麦麦主动说话的频率；越小越安静。"""

    private_talk_value: float = Field(
        default=1,
        ge=0,
        le=1,
        json_schema_extra={
            "label": {
                "zh_CN": "私聊频率",
                "en_US": "Private talk frequency",
                "ja_JP": "個別チャット発言頻度",
            },
            "x-widget": "slider",
            "x-icon": "message-circle",
            "x-row": "talk-values",
            "step": 0.001,
        },
    )
    """私聊里麦麦主动说话的频率；越小越安静。"""

    mentioned_bot_reply: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "提及必回复",
                "en_US": "Always reply when mentioned",
                "ja_JP": "メンション時に必ず返信",
            },
            "x-widget": "switch",
            "x-icon": "at-sign",
            "x-row": "reply-switches",
        },
    )
    """开启后，只要消息提到麦麦名字就更容易回复。"""

    inevitable_at_reply: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "At 必回复",
                "en_US": "Always reply to @",
                "ja_JP": "@ に必ず返信",
            },
            "x-widget": "switch",
            "x-icon": "at-sign",
            "x-row": "reply-switches",
        },
    )
    """开启后，被 @ 时会尽量回复。"""

    reply_trigger_mode: Literal["frequency", "reply_necessity"] = Field(
        default="frequency",
        json_schema_extra={
            "label": {
                "zh_CN": "回复触发模式",
                "en_US": "Reply trigger mode",
                "ja_JP": "返信トリガーモード",
            },
            "x-widget": "select",
            "x-icon": "activity",
            "x-layout": "inline-right",
            "x-input-width": "12rem",
            "x-option-labels": REPLY_TRIGGER_MODE_OPTION_LABELS,
            "x-option-descriptions": REPLY_TRIGGER_MODE_OPTION_DESCRIPTIONS,
        },
    )
    """控制新消息何时进入 Planner。"""

    planner_interrupt_max_consecutive_count: int = Field(
        default=0,
        ge=0,
        json_schema_extra={
            "label": {
                "zh_CN": "规划器连续打断上限",
                "en_US": "Planner consecutive interrupt limit",
                "ja_JP": "プランナー連続中断上限",
            },
            "x-widget": "input",
            "x-icon": "pause-circle",
            "advanced": True,
        },
    )
    """思考时来了新消息，最多重新思考多少次。"""

    max_consecutive_wait_count: int = Field(
        default=3,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "连续 wait 上限",
                "en_US": "Max consecutive wait",
                "ja_JP": "連続 wait 上限",
            },
            "x-widget": "input",
            "x-icon": "timer-reset",
        },
    )
    """Planner 最多连续调用 wait 多少次；达到上限后 wait 工具会拒绝继续进入等待。"""

    no_action_backoff_base_seconds: float = Field(
        default=15,
        ge=0,
        json_schema_extra={
            "label": {
                "zh_CN": "空闲退避基准",
                "en_US": "Idle backoff base",
                "ja_JP": "アイドルバックオフ基準",
            },
            "x-widget": "input",
            "x-icon": "timer",
            "x-layout": "inline-right",
            "x-input-width": "7.5rem",
            "x-description-display": "icon",
            "advanced": False,
        },
    )
    """连续决定不回复后，下一次检查前先等多久。"""

    no_action_backoff_cap_seconds: float = Field(
        default=300,
        ge=0,
        json_schema_extra={
            "label": {
                "zh_CN": "空闲退避上限",
                "en_US": "Idle backoff cap",
                "ja_JP": "アイドルバックオフ上限",
            },
            "x-widget": "input",
            "x-icon": "timer-reset",
            "x-description-display": "icon",
            "advanced": True,
        },
    )
    """不回复退避等待的最长时间。"""

    no_action_backoff_start_count: int = Field(
        default=2,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "空闲退避起点",
                "en_US": "Idle backoff start",
                "ja_JP": "アイドルバックオフ開始",
            },
            "x-widget": "input",
            "x-icon": "list-start",
            "x-description-display": "icon",
            "advanced": True,
        },
    )
    """连续几次不回复后开始放慢检查。"""

    no_action_backoff_bypass_pending_count: int = Field(
        default=6,
        ge=0,
        json_schema_extra={
            "label": {
                "zh_CN": "空闲退避绕过消息数",
                "en_US": "Idle backoff bypass messages",
                "ja_JP": "アイドルバックオフ迂回メッセージ数",
            },
            "x-widget": "input",
            "x-icon": "message-square-more",
            "x-description-display": "icon",
            "advanced": True,
        },
    )
    """等待期间新消息达到多少条就立刻重新处理；0 表示不按条数打断等待。"""

    enable_talk_value_rules: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "启用动态发言频率规则",
                "en_US": "Enable dynamic talk frequency rules",
                "ja_JP": "動的な発言頻度ルールを有効化",
            },
            "x-widget": "switch",
            "x-icon": "settings",
        },
    )
    """开启后，可以按聊天或时间段单独调整发言频率。"""

    talk_value_rules: list[TalkRulesItem] = Field(
        default_factory=lambda: [
            TalkRulesItem(platform="", item_id="", rule_type="group", time="00:00-08:59", value=0.8),
            TalkRulesItem(platform="", item_id="", rule_type="group", time="09:00-18:59", value=1.0),
        ],
        json_schema_extra={
            "label": {
                "zh_CN": "动态发言频率规则",
                "en_US": "Dynamic talk frequency rules",
                "ja_JP": "動的な発言頻度ルール",
            },
            "x-widget": "custom",
            "x-icon": "list",
        },
    )
    """
    _wrap_动态发言频率规则；可让麦麦在某些群、私聊或时段更活跃或更安静。
    """

class ChatReplyStyleConfig(ConfigBase):
    """聊天回复方式配置类"""

    __ui_label__ = "如何发言"
    __ui_icon__ = "message-square"

    enable_reply_quote: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用引用回复",
                "en_US": "Enable quoted replies",
                "ja_JP": "引用返信を有効化",
            },
            "x-widget": "switch",
            "x-icon": "quote",
            "advanced": True,
        },
    )
    """回复时是否可以引用上一条或相关消息。"""

    group_chat_prompt: str = Field(
        default=(
            "你正在qq群里聊天，下面是群里正在聊的内容，聊天中包含文字，图片和表情包等消息。\n"
            "回复尽量简短一些。最好一次对一个话题进行回复，但必须考虑不同群友发言之间的交互，免得啰嗦或者回复内容太乱。请注意把握聊天内容。\n"
            "不要总是提及自己的身份背景，根据聊天内容自由发挥，但是要日常不浮夸，不要刻意找话题。\n"
            "不用刻意回复其他人发送的表情包，只要关注表情包表达的含义。你可以适当发送表情包表达情绪。控制回复的频率，不要每个人的消息都回复，优先回复你感兴趣的或者主动提及你的，适当回复其他话题。\n"
        ),
        json_schema_extra={
            "label": {
                "zh_CN": "群聊提示词",
                "en_US": "Group chat prompt",
                "ja_JP": "グループチャットプロンプト",
            },
            "x-widget": "textarea",
            "x-icon": "users",
        },
    )
    """_wrap_群聊通用提示词，告诉麦麦群聊中该怎么说话。"""

    private_chat_prompts: str = Field(
        default=(
            "你正在聊天，下面是正在聊的内容，其中包含聊天记录和聊天中的图片。\n"
            "回复尽量简短一些。请注意把握聊天内容。\n"
            "请考虑对方的发言频率，想法，思考自己何时回复以及回复内容。\n"
        ),
        json_schema_extra={
            "label": {
                "zh_CN": "私聊提示词",
                "en_US": "Private chat prompt",
                "ja_JP": "個別チャットプロンプト",
            },
            "x-widget": "textarea",
            "x-icon": "user",
        },
    )
    """_wrap_私聊通用提示词，告诉麦麦私聊中该怎么说话。"""

    chat_prompts: list["ExtraPromptItem"] = Field(
        default_factory=lambda: [],
        json_schema_extra={
            "label": {
                "zh_CN": "额外 Prompt",
                "en_US": "Extra prompts",
                "ja_JP": "追加プロンプト",
            },
            "x-widget": "custom",
            "x-icon": "list",
        },
    )
    """给指定群聊或私聊额外补充聊天要求；有特殊群规或语气要求时再加。"""

class ChatConfig(ConfigBase):
    """聊天配置类"""

    __ui_label__ = "聊天"
    __ui_order__ = 20
    __ui_use_subtabs__ = True
    __ui_root_sub_label__ = "基础设置"

    max_context_size: int = Field(
        default=40,
        json_schema_extra={
            "label": {
                "zh_CN": "群聊上下文",
                "en_US": "Group context size",
                "ja_JP": "グループ文脈数",
            },
            "x-widget": "input",
            "x-icon": "layers",
            "x-layout": "inline-right",
            "x-input-width": "6.5rem",
            "x-row": "chat-context-controls",
        },
    )
    """群聊回复时参考的最近消息数量；越大越懂上下文，也更耗模型。"""

    max_private_context_size: int = Field(
        default=60,
        json_schema_extra={
            "label": {
                "zh_CN": "私聊上下文",
                "en_US": "Private context size",
                "ja_JP": "個別チャット文脈数",
            },
            "x-widget": "input",
            "x-icon": "layers",
            "x-layout": "inline-right",
            "x-input-width": "6.5rem",
            "x-row": "chat-context-controls",
        },
    )
    """私聊回复时参考的最近消息数量。"""

    enable_context_optimization: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "优化上下文",
                "en_US": "Optimize context",
                "ja_JP": "コンテキスト最適化",
            },
            "x-widget": "switch",
            "x-icon": "scissors",
            "x-row": "chat-context-controls",
        },
    )
    """压缩部分上下文，减少模型消耗；一般建议开启。"""

    mid_term_memory: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "聊天回想",
                "en_US": "Chat recall",
                "ja_JP": "チャット回想",
            },
            "x-widget": "switch",
            "x-icon": "archive",
            "x-row": "chat-recall-controls",
        },
    )
    """打开后会主动召回最近聊天发生的事情。"""

    mid_term_memory_lenth: int = Field(
        default=10,
        ge=0,
        json_schema_extra={
            "label": {
                "zh_CN": "聊天回想保留数",
                "en_US": "Chat recall limit",
                "ja_JP": "チャット回想保持数",
            },
            "x-widget": "input",
            "x-icon": "archive",
            "x-layout": "inline-right",
            "x-input-width": "6.5rem",
            "x-row": "chat-recall-controls",
        },
    )
    """最多保留多少条聊天回想；设为 0 表示不保留。"""

    self_message_special_mark: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "自身消息特殊标注",
                "en_US": "Special mark for self messages",
                "ja_JP": "自分のメッセージ特別マーク",
            },
            "x-widget": "switch",
            "x-icon": "badge-check",
            "x-row": "self-message-mark",
        },
    )
    """加强标记麦麦自己的消息，减少把自己当成别人的情况。"""

    reply_timing: ChatReplyTimingConfig = Field(default_factory=ChatReplyTimingConfig)
    """什么时候回复、回复频率与等待退避配置。"""

    reply_style: ChatReplyStyleConfig = Field(default_factory=ChatReplyStyleConfig)
    """如何回复、引用回复与聊天 Prompt 配置。"""

class AttentionDriftConfig(ConfigBase):
    """注意力漂移实验功能配置。"""

    __ui_label__ = "注意力漂移"
    __ui_icon__ = "sparkles"

    enabled: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "注意力漂移模式",
                "en_US": "Attention drift mode",
                "ja_JP": "注意ドリフトモード",
            },
            "x-widget": "switch",
            "x-icon": "sparkles",
        },
    )
    """开启后，麦麦会更容易被有趣的新话题、梗或反差点吸引，但仍需保持上下文可理解。"""

    drift_level: Literal["subtle", "active", "scattered", "wild"] = Field(
        default="scattered",
        json_schema_extra={
            "label": {
                "zh_CN": "漂移档位",
                "en_US": "Drift level",
                "ja_JP": "ドリフト段階",
            },
            "x-widget": "select",
            "x-icon": "gauge",
            "x-layout": "inline-right",
            "x-input-width": "12rem",
            "x-option-labels": ATTENTION_DRIFT_LEVEL_OPTION_LABELS,
            "x-option-descriptions": ATTENTION_DRIFT_LEVEL_OPTION_DESCRIPTIONS,
            "x-row": "attention-drift-style",
        },
    )
    """控制注意力漂移的整体表现档位，而不是用数值概率描述。"""

    anchor_policy: Literal["strict", "balanced", "loose"] = Field(
        default="balanced",
        json_schema_extra={
            "label": {
                "zh_CN": "回钩策略",
                "en_US": "Anchor policy",
                "ja_JP": "アンカー方針",
            },
            "x-widget": "select",
            "x-icon": "anchor",
            "x-layout": "inline-right",
            "x-input-width": "12rem",
            "x-option-labels": ATTENTION_DRIFT_ANCHOR_OPTION_LABELS,
            "x-option-descriptions": ATTENTION_DRIFT_ANCHOR_OPTION_DESCRIPTIONS,
            "x-row": "attention-drift-style",
        },
    )
    """控制话题漂移后需要多强地回到当前聊天上下文。"""

    reaction_style: Literal["reserved", "natural", "lively"] = Field(
        default="lively",
        json_schema_extra={
            "label": {
                "zh_CN": "短反应风格",
                "en_US": "Short reaction style",
                "ja_JP": "短い反応スタイル",
            },
            "x-widget": "select",
            "x-icon": "message-circle",
            "x-layout": "inline-right",
            "x-input-width": "12rem",
            "x-option-labels": ATTENTION_DRIFT_REACTION_OPTION_LABELS,
            "x-option-descriptions": ATTENTION_DRIFT_REACTION_OPTION_DESCRIPTIONS,
            "x-row": "attention-drift-reaction",
        },
    )
    """控制短句、吐槽、语气词等短反应在漂移风格中的使用方式。"""

class ExperimentalConfig(ConfigBase):
    """实验性功能配置类"""

    __ui_label__ = "实验性功能"
    __ui_advanced__ = True
    __ui_order__ = 140

    enable_behavior_learning: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "启用行为学习",
                "en_US": "Enable behavior learning",
                "ja_JP": "行動学習を有効化",
            },
            "x-widget": "switch",
            "x-icon": "brain-circuit",
        },
    )
    """让麦麦从聊天中学习什么时候该怎么回应的经验。"""

    enable_rich_reply: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "丰富回复能力",
                "en_US": "Rich reply ability",
                "ja_JP": "豊かな返信能力",
            },
            "x-widget": "switch",
            "x-icon": "sparkles",
        },
    )
    """开启后，reply 动作可通过 attach_pic、attach_emoji、attach_at 参数附加图片、表情包或 at。"""

    emotion_trait: Literal["rational_calm", "neutral", "sentimental"] = Field(
        default="neutral",
        json_schema_extra={
            "label": {
                "zh_CN": "情绪特点",
                "en_US": "Emotion trait",
                "ja_JP": "感情特徴",
            },
            "x-widget": "select",
            "x-icon": "heart-pulse",
            "x-layout": "inline-right",
            "x-input-width": "12rem",
            "x-option-labels": EMOTION_TRAIT_OPTION_LABELS,
            "x-option-descriptions": EMOTION_TRAIT_OPTION_DESCRIPTIONS,
        },
    )
    """实验性人格情绪特点；理性冷静和多愁善感会追加人格后缀，中性不追加内容。"""

    attention_drift: AttentionDriftConfig = Field(default_factory=AttentionDriftConfig)
    """注意力漂移实验模式；让麦麦在群聊/私聊中表现出更活跃的联想和轻微话题漂移。"""

    behavior_learning_list: list["LearningItem"] = Field(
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
                "zh_CN": "行为学习配置",
                "en_US": "Behavior learning settings",
                "ja_JP": "行動学習設定",
            },
            "x-widget": "custom",
            "x-icon": "list",
        },
    )
    """配置哪些聊天会学习和使用行为经验；默认规则不够时再单独添加。"""

    behavior_groups: list["ChatStreamGroup"] = Field(
        default_factory=list,
        json_schema_extra={
            "label": {
                "zh_CN": "行为共享组",
                "en_US": "Behavior sharing groups",
                "ja_JP": "行動共有グループ",
            },
            "x-widget": "custom",
            "x-icon": "users",
        },
    )
    """_wrap_让多个群聊或私聊共享学到的行为经验。"""

    focus_mode: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "Focus 模式",
                "en_US": "Focus mode",
                "ja_JP": "Focus モード",
            },
            "x-widget": "switch",
            "x-icon": "target",
        },
    )
    """让麦麦同一时间只专注一个聊天流，适合直播或高强度聊天场景。"""

    focus_on_private: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "私聊启用 Focus",
                "en_US": "Focus private chats",
                "ja_JP": "私聊で Focus を有効化",
            },
            "x-widget": "switch",
            "x-icon": "message-circle",
        },
    )
    """Focus 模式是否也作用于私聊。"""

    focus_chat_whitelist: list["TargetItem"] = Field(
        default_factory=list,
        json_schema_extra={
            "label": {
                "zh_CN": "Focus 白名单",
                "en_US": "Focus whitelist",
                "ja_JP": "Focus ホワイトリスト",
            },
            "x-widget": "custom",
            "x-icon": "list-checks",
        },
    )
    """_wrap_Focus 白名单。配置后只有命中的群聊或私聊会进入 Focus；留空表示所有符合聊天类型开关的聊天都可进入 Focus。"""

    focus_groups: list["ChatStreamGroup"] = Field(
        default_factory=list,
        json_schema_extra={
            "label": {
                "zh_CN": "Focus 共享组",
                "en_US": "Focus sharing groups",
                "ja_JP": "Focus 共有グループ",
            },
            "x-widget": "custom",
            "x-icon": "users",
        },
    )
    """_wrap_把聊天流分组后，同组共享 Focus，不同组互不抢占。"""

    focus_cool_time: int = Field(
        default=120,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "Focus 冷却时间",
                "en_US": "Focus cool time",
                "ja_JP": "Focus クールタイム",
            },
            "x-widget": "input",
            "x-icon": "timer",
            "x-layout": "inline-right",
            "x-input-width": "12rem",
            "x-row": "focus-cool-time",
        },
    )
    """当前关注的聊天多久没继续处理后，允许被其他聊天唤醒。"""

    enable_find_messages_tool: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用 find_messages 工具",
                "en_US": "Enable find_messages tool",
                "ja_JP": "find_messages ツールを有効化",
            },
            "x-widget": "switch",
            "x-icon": "search",
        },
    )
    """允许模型随时从消息库调取历史（含跨会话）；关闭后模型侧不暴露该工具。"""


class MessageReceiveConfig(ConfigBase):
    """消息接收配置类"""

    __ui_label__ = "消息接收"
    __ui_advanced__ = True
    __ui_order__ = 70

    image_parse_threshold: int = Field(
        default=5,
        json_schema_extra={
            "x-widget": "input",
            "x-icon": "image",
            "advanced": True,
        },
    )
    """
    单条消息图片数不超过这个值时才识图，避免图片太多拖慢处理。
    """

    ban_words: set[str] = Field(
        default_factory=lambda: set(),
        json_schema_extra={
            "x-widget": "custom",
            "x-icon": "ban",
        },
    )
    """包含这些词的消息会被过滤，不进入麦麦处理。"""

    ban_msgs_regex: set[str] = Field(
        default_factory=lambda: set(),
        json_schema_extra={
            "x-widget": "custom",
            "x-icon": "regex",
        },
    )
    """用正则过滤消息；适合更复杂的过滤规则。"""

    def model_post_init(self, context: Optional[dict] = None) -> None:
        for pattern in self.ban_msgs_regex:
            try:
                re.compile(pattern)
            except re.error as e:
                raise ValueError(f"Invalid regex pattern in ban_msgs_regex: '{pattern}'") from e
        return super().model_post_init(context)

