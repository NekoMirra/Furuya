from __future__ import annotations

from typing import List, Optional

from .config_base import ConfigBase, Field
from .official_configs_common import *  # noqa: F403
from .official_configs_shared import ChatStreamGroup
from .official_configs_a_memorix_storage import (
    AMemorixEmbeddingConfig,
    AMemorixEmbeddingFallbackConfig,
    AMemorixParagraphVectorBackfillConfig,
    AMemorixRelationIntentVectorPoolConfig,
    AMemorixRelationVectorizationConfig,
    AMemorixStorageConfig,
    AMemorixVectorPoolsConfig,
)
from .official_configs_a_memorix_retrieval import (
    AMemorixFilterConfig,
    AMemorixFusionRetrievalConfig,
    AMemorixRetrievalConfig,
    AMemorixRetrievalFilterConfig,
    AMemorixRetrievalSearchConfig,
    AMemorixRetrievalSubtypeFilterConfig,
    AMemorixSmartFallbackConfig,
    AMemorixSparseRetrievalConfig,
    AMemorixThresholdConfig,
)
from .official_configs_a_memorix_web import (
    AMemorixWebConfig,
    AMemorixWebImportConfig,
    AMemorixWebImportTimeoutConfig,
    AMemorixWebTuningConfig,
)


class AMemorixIntegrationConfig(ConfigBase):
    """记忆在聊天中的使用"""

    __ui_parent__ = "a_memorix"

    enable_memory_query_tool: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用记忆检索",
                "en_US": "Enable memory search",
                "ja_JP": "記憶検索を有効化",
            },
            "x-widget": "switch",
            "x-icon": "database",
        },
    )
    """是否允许麦麦在聊天时查询长期记忆"""

    memory_query_default_limit: int = Field(
        default=5,
        ge=1,
        le=20,
        json_schema_extra={
            "label": {
                "zh_CN": "回忆记忆条数",
                "en_US": "Default memory result count",
                "ja_JP": "記憶検索件数",
            },
            "x-widget": "input",
            "x-icon": "hash",
        },
    )
    """每次默认从长期记忆中取回多少条结果"""

    enable_person_profile_query_tool: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用人物画像查询",
                "en_US": "Enable profile search",
                "ja_JP": "人物プロファイル検索を有効化",
            },
            "x-widget": "switch",
            "x-icon": "user-round-search",
        },
    )
    """是否允许麦麦查询人物画像记忆"""

    enable_person_profile_injection: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "自动注入人物画像",
                "en_US": "Inject person profiles",
                "ja_JP": "人物プロファイルを自動注入",
            },
            "x-widget": "switch",
            "x-icon": "user-round-check",
        },
    )
    """是否在 Maisaka Planner 调用前自动注入当前对象相关的人物画像"""

    person_profile_injection_max_profiles: int = Field(
        default=3,
        ge=1,
        le=5,
        json_schema_extra={
            "label": {
                "zh_CN": "注入画像上限",
                "en_US": "Injected profile limit",
                "ja_JP": "注入プロファイル上限",
            },
            "x-widget": "input",
            "x-icon": "users",
        },
    )
    """每轮自动注入的人物画像数量上限"""

    heuristic_memory_recall_enabled: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "启发式拉起记忆",
                "en_US": "Heuristic memory recall",
                "ja_JP": "ヒューリスティック記憶呼び出し",
            },
            "x-widget": "switch",
            "x-icon": "sparkles",
        },
    )
    """是否根据当前聊天印象自然拉起长期记忆"""

    heuristic_memory_cross_chat_enabled: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "允许跨聊天流拉起",
                "en_US": "Allow cross-chat recall",
                "ja_JP": "チャット横断呼び出しを許可",
            },
            "x-widget": "switch",
            "x-icon": "shuffle",
        },
    )
    """是否允许启发式记忆从其他聊天流召回候选"""

    heuristic_memory_recall_window_size: int = Field(
        default=20,
        ge=1,
        le=200,
        json_schema_extra={
            "label": {
                "zh_CN": "印象窗口消息数",
                "en_US": "Impression window size",
                "ja_JP": "印象ウィンドウ件数",
            },
            "x-widget": "input",
            "x-icon": "rows-3",
            "advanced": True,
        },
    )
    """生成当前聊天印象时使用的最近消息数量"""

    heuristic_memory_recall_limit: int = Field(
        default=3,
        ge=1,
        le=10,
        json_schema_extra={
            "label": {
                "zh_CN": "自然拉起记忆条数",
                "en_US": "Heuristic memory limit",
                "ja_JP": "自然呼び出し記憶数",
            },
            "x-widget": "input",
            "x-icon": "list",
            "advanced": True,
        },
    )
    """每轮自然拉起的长期记忆数量上限"""

    heuristic_memory_recall_max_chars: int = Field(
        default=900,
        ge=100,
        le=4000,
        json_schema_extra={
            "label": {
                "zh_CN": "自然拉起文本上限",
                "en_US": "Heuristic memory text limit",
                "ja_JP": "自然呼び出し文字数上限",
            },
            "x-widget": "input",
            "x-icon": "text-cursor-input",
            "advanced": True,
        },
    )
    """自然拉起记忆注入文本的最大字符数"""

    heuristic_memory_recall_min_interval_seconds: int = Field(
        default=180,
        ge=0,
        json_schema_extra={
            "label": {
                "zh_CN": "自然拉起冷却秒数",
                "en_US": "Heuristic recall cooldown",
                "ja_JP": "自然呼び出しクールダウン",
            },
            "x-widget": "input",
            "x-icon": "timer",
            "advanced": True,
        },
    )
    """同一聊天流两次自然拉起的最小间隔秒数"""

    heuristic_memory_recall_min_new_messages: int = Field(
        default=60,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "自然拉起新增消息阈值",
                "en_US": "Heuristic recall message threshold",
                "ja_JP": "自然呼び出し新規メッセージ閾値",
            },
            "x-widget": "input",
            "x-icon": "messages-square",
            "advanced": True,
        },
    )
    """两次自然拉起之间至少需要新增的当前聊天流消息数"""

    heuristic_memory_recall_cache_ttl_seconds: int = Field(
        default=300,
        ge=0,
        json_schema_extra={
            "label": {
                "zh_CN": "自然拉起缓存秒数",
                "en_US": "Heuristic recall cache TTL",
                "ja_JP": "自然呼び出しキャッシュ秒数",
            },
            "x-widget": "input",
            "x-icon": "clock-4",
            "advanced": True,
        },
    )
    """同一聊天流自然拉起结果的运行时缓存时间"""

    heuristic_memory_group_to_private_enabled: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "私聊拉起群聊记忆",
                "en_US": "Group memories in private chats",
                "ja_JP": "個人チャットでグループ記憶を使う",
            },
            "x-widget": "switch",
            "x-icon": "users-round",
            "advanced": True,
        },
    )
    """私聊中是否允许自然拉起群聊记忆"""

    heuristic_memory_private_to_group_enabled: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "群聊拉起私聊记忆",
                "en_US": "Private memories in group chats",
                "ja_JP": "グループチャットで個人記憶を使う",
            },
            "x-widget": "switch",
            "x-icon": "message-circle",
            "advanced": True,
        },
    )
    """群聊中是否允许自然拉起私聊记忆"""

    person_fact_writeback_enabled: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "写回人物事实",
                "en_US": "Write back person facts",
                "ja_JP": "人物事実を書き戻す",
            },
            "x-widget": "switch",
            "x-icon": "user-round-pen",
        },
    )
    """是否在发送回复后自动提取并写回人物事实到长期记忆"""

    chat_summary_writeback_enabled: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "写回聊天摘要",
                "en_US": "Write back chat summaries",
                "ja_JP": "チャット要約を書き戻す",
            },
            "x-widget": "switch",
            "x-icon": "scroll-text",
        },
    )
    """是否在 Maisaka 聊天过程中按消息窗口自动写回聊天摘要到长期记忆"""

    chat_summary_writeback_message_threshold: int = Field(
        default=36,
        ge=1,
        json_schema_extra={
            "x-widget": "input",
            "x-icon": "messages-square",
            "advanced": True,
        },
    )
    """自动写回聊天摘要的消息窗口阈值"""

    chat_summary_writeback_context_length: int = Field(
        default=36,
        ge=1,
        le=500,
        json_schema_extra={
            "x-widget": "input",
            "x-icon": "rows-3",
            "advanced": True,
        },
    )
    """自动写回聊天摘要时，从聊天流中回看的消息条数"""

    fuzzy_modify_enabled: bool = Field(
        default=True,
        json_schema_extra={
            "x-widget": "switch",
            "x-icon": "wand-sparkles",
            "advanced": True,
        },
    )
    """是否启用自然语言记忆修正的后台接口"""

    fuzzy_modify_auto_execute_enabled: bool = Field(
        default=False,
        json_schema_extra={
            "x-widget": "switch",
            "x-icon": "badge-check",
            "advanced": True,
        },
    )
    """是否允许高置信记忆修正跳过人工确认自动执行"""

    fuzzy_modify_confirm_threshold: float = Field(
        default=0.85,
        ge=0.0,
        le=1.0,
        json_schema_extra={
            "x-widget": "slider",
            "x-icon": "gauge",
            "step": 0.01,
            "advanced": True,
        },
    )
    """记忆修正建议进入自动确认判定时使用的置信度阈值"""

    fuzzy_modify_candidate_limit: int = Field(
        default=20,
        ge=1,
        le=100,
        json_schema_extra={
            "x-widget": "input",
            "x-icon": "list-filter",
            "advanced": True,
        },
    )
    """每次记忆修正交给 LLM 的候选记忆上限"""

    fuzzy_modify_max_targets: int = Field(
        default=5,
        ge=1,
        le=20,
        json_schema_extra={
            "x-widget": "input",
            "x-icon": "crosshair",
            "advanced": True,
        },
    )
    """单个记忆修正计划允许标记失效的旧记忆上限"""

    fuzzy_modify_allow_global_scope: bool = Field(
        default=False,
        json_schema_extra={
            "x-widget": "switch",
            "x-icon": "globe-2",
            "advanced": True,
        },
    )
    """未指定聊天流时，是否允许在全局记忆范围内做记忆修正候选检索"""

    feedback_correction_enabled: bool = Field(
        default=False,
        json_schema_extra={
            "x-widget": "switch",
            "x-icon": "message-circle-warning",
            "advanced": True,
        },
    )
    """是否启用反馈驱动的延迟记忆纠错任务"""

    feedback_correction_window_hours: float = Field(
        default=12.0,
        ge=0.1,
        json_schema_extra={
            "x-widget": "input",
            "x-icon": "clock-4",
            "advanced": True,
        },
    )
    """反馈窗口时长（小时），以 query_memory 执行时间为起点"""

    feedback_correction_check_interval_minutes: int = Field(
        default=30,
        ge=1,
        json_schema_extra={
            "x-widget": "input",
            "x-icon": "timer",
            "advanced": True,
        },
    )
    """反馈纠错定时任务轮询间隔（分钟）"""

    feedback_correction_batch_size: int = Field(
        default=20,
        ge=1,
        le=200,
        json_schema_extra={
            "x-widget": "input",
            "x-icon": "list-ordered",
            "advanced": True,
        },
    )
    """反馈纠错每轮最大处理任务数"""

    feedback_correction_auto_apply_threshold: float = Field(
        default=0.85,
        ge=0.0,
        le=1.0,
        json_schema_extra={
            "x-widget": "slider",
            "x-icon": "gauge",
            "step": 0.01,
            "advanced": True,
        },
    )
    """自动应用纠错动作的最低置信度阈值"""

    feedback_correction_max_feedback_messages: int = Field(
        default=30,
        ge=1,
        le=200,
        json_schema_extra={
            "x-widget": "input",
            "x-icon": "messages-square",
            "advanced": True,
        },
    )
    """每个纠错任务最多使用的窗口内用户反馈消息数"""

    feedback_correction_prefilter_enabled: bool = Field(
        default=True,
        json_schema_extra={
            "x-widget": "switch",
            "x-icon": "filter",
            "advanced": True,
        },
    )
    """是否启用纠错前置预筛（用于减少不必要的模型调用）"""

    feedback_correction_paragraph_mark_enabled: bool = Field(
        default=True,
        json_schema_extra={
            "x-widget": "switch",
            "x-icon": "sticky-note",
            "advanced": True,
        },
    )
    """是否为受影响 paragraph 写入已纠正旧事实标记"""

    feedback_correction_paragraph_hard_filter_enabled: bool = Field(
        default=True,
        json_schema_extra={
            "x-widget": "switch",
            "x-icon": "eye-off",
            "advanced": True,
        },
    )
    """是否在用户侧查询中硬过滤带有 stale 标记的 paragraph"""

    feedback_correction_profile_refresh_enabled: bool = Field(
        default=True,
        json_schema_extra={
            "x-widget": "switch",
            "x-icon": "user-round-search",
            "advanced": True,
        },
    )
    """是否在反馈纠错后将受影响人物画像加入刷新队列"""

    feedback_correction_profile_force_refresh_on_read: bool = Field(
        default=True,
        json_schema_extra={
            "x-widget": "switch",
            "x-icon": "refresh-ccw",
            "advanced": True,
        },
    )
    """人物画像处于脏队列时，读取是否强制刷新而不直接复用旧快照"""

    feedback_correction_episode_rebuild_enabled: bool = Field(
        default=True,
        json_schema_extra={
            "x-widget": "switch",
            "x-icon": "clapperboard",
            "advanced": True,
        },
    )
    """是否在反馈纠错后将受影响 source 加入 episode 重建队列"""

    feedback_correction_episode_query_block_enabled: bool = Field(
        default=True,
        json_schema_extra={
            "x-widget": "switch",
            "x-icon": "ban",
            "advanced": True,
        },
    )
    """episode source 处于重建队列时，是否对用户侧查询做屏蔽"""

    feedback_correction_reconcile_interval_minutes: int = Field(
        default=5,
        ge=1,
        json_schema_extra={
            "x-widget": "input",
            "x-icon": "repeat",
            "advanced": True,
        },
    )
    """反馈纠错二阶段一致性后台协调任务轮询间隔（分钟）"""

    feedback_correction_reconcile_batch_size: int = Field(
        default=20,
        ge=1,
        le=200,
        json_schema_extra={
            "x-widget": "input",
            "x-icon": "list-restart",
            "advanced": True,
        },
    )
    """反馈纠错二阶段一致性每轮处理 profile/episode 队列的批大小"""

    def model_post_init(self, context: Optional[dict] = None) -> None:
        """验证配置值"""
        if not 0 <= self.fuzzy_modify_confirm_threshold <= 1:
            raise ValueError(
                "fuzzy_modify_confirm_threshold 必须在 [0, 1] 之间，"
                f"当前值: {self.fuzzy_modify_confirm_threshold}"
            )
        if self.fuzzy_modify_candidate_limit < 1:
            raise ValueError(
                "fuzzy_modify_candidate_limit 必须至少为1，"
                f"当前值: {self.fuzzy_modify_candidate_limit}"
            )
        if self.fuzzy_modify_max_targets < 1:
            raise ValueError(
                f"fuzzy_modify_max_targets 必须至少为1，当前值: {self.fuzzy_modify_max_targets}"
            )
        if self.feedback_correction_window_hours <= 0:
            raise ValueError(
                f"feedback_correction_window_hours 必须大于0，当前值: {self.feedback_correction_window_hours}"
            )
        if self.feedback_correction_check_interval_minutes < 1:
            raise ValueError(
                "feedback_correction_check_interval_minutes 必须至少为1，"
                f"当前值: {self.feedback_correction_check_interval_minutes}"
            )
        if self.feedback_correction_batch_size < 1:
            raise ValueError(
                f"feedback_correction_batch_size 必须至少为1，当前值: {self.feedback_correction_batch_size}"
            )
        if not 0 <= self.feedback_correction_auto_apply_threshold <= 1:
            raise ValueError(
                "feedback_correction_auto_apply_threshold 必须在 [0, 1] 之间，"
                f"当前值: {self.feedback_correction_auto_apply_threshold}"
            )
        if self.feedback_correction_max_feedback_messages < 1:
            raise ValueError(
                "feedback_correction_max_feedback_messages 必须至少为1，"
                f"当前值: {self.feedback_correction_max_feedback_messages}"
            )
        if self.feedback_correction_reconcile_interval_minutes < 1:
            raise ValueError(
                "feedback_correction_reconcile_interval_minutes 必须至少为1，"
                f"当前值: {self.feedback_correction_reconcile_interval_minutes}"
            )
        if self.feedback_correction_reconcile_batch_size < 1:
            raise ValueError(
                "feedback_correction_reconcile_batch_size 必须至少为1，"
                f"当前值: {self.feedback_correction_reconcile_batch_size}"
            )
        return super().model_post_init(context)


class AMemorixPluginConfig(ConfigBase):
    """记忆系统  A-Memorix"""

    enabled: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "启用记忆",
                "en_US": "Enable memory",
                "ja_JP": "記憶を有効化",
            },
        },
    )
    """是否启用长期记忆系统"""


class AMemorixEpisodeConfig(ConfigBase):
    """A_Memorix Episode 配置"""

    enabled: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用 Episode",
                "en_US": "Enable episodes",
                "ja_JP": "Episode を有効化",
            },
        },
    )
    """是否启用 Episode"""

    generation_enabled: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "自动生成 Episode",
                "en_US": "Generate episodes",
                "ja_JP": "Episode を自動生成",
            },
        },
    )
    """是否启用自动生成"""

    pending_batch_size: int = Field(
        default=50,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "待处理批量",
                "en_US": "Pending batch size",
                "ja_JP": "保留中バッチサイズ",
            },
        },
    )
    """待处理批大小"""

    pending_max_retry: int = Field(
        default=3,
        ge=0,
        json_schema_extra={
            "label": {
                "zh_CN": "待处理重试",
                "en_US": "Pending max retries",
                "ja_JP": "保留中最大リトライ",
            },
        },
    )
    """待处理最大重试次数"""

    max_paragraphs_per_call: int = Field(
        default=20,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "单次段落上限",
                "en_US": "Paragraphs per call",
                "ja_JP": "1回あたりの段落上限",
            },
        },
    )
    """单次最大段落数"""

    max_chars_per_call: int = Field(
        default=6000,
        ge=100,
        json_schema_extra={
            "label": {
                "zh_CN": "单次字符上限",
                "en_US": "Characters per call",
                "ja_JP": "1回あたりの文字上限",
            },
        },
    )
    """单次最大字符数"""

    source_time_window_hours: float = Field(
        default=24.0,
        ge=0.0,
        json_schema_extra={
            "label": {
                "zh_CN": "来源时间窗口",
                "en_US": "Source time window",
                "ja_JP": "ソース時間窓",
            },
        },
    )
    """时间窗口小时数"""

    segmentation_model: str = Field(
        default="auto",
        json_schema_extra={
            "label": {
                "zh_CN": "分段模型",
                "en_US": "Segmentation model",
                "ja_JP": "分割モデル",
            },
        },
    )
    """分段模型选择"""

    disabled_source_types: List[str] = Field(
        default_factory=lambda: ["person_fact"],
        json_schema_extra={
            "label": {
                "zh_CN": "跳过来源类型",
                "en_US": "Disabled source types",
                "ja_JP": "スキップするソース種別",
            },
            "advanced": True,
        },
    )
    """自动生成 Episode 时跳过的来源类型"""


class AMemorixPersonProfileConfig(ConfigBase):
    """人物画像配置"""

    enabled: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用人物画像",
                "en_US": "Enable person profiles",
                "ja_JP": "人物プロファイルを有効化",
            },
        },
    )
    """是否启用画像"""

    refresh_interval_minutes: int = Field(
        default=30,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "刷新间隔",
                "en_US": "Refresh interval",
                "ja_JP": "更新間隔",
            },
        },
    )
    """刷新间隔分钟数"""

    active_window_hours: float = Field(
        default=72.0,
        ge=1.0,
        json_schema_extra={
            "label": {
                "zh_CN": "活跃窗口",
                "en_US": "Active window",
                "ja_JP": "アクティブ期間",
            },
        },
    )
    """活跃窗口小时数"""

    max_refresh_per_cycle: int = Field(
        default=50,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "单轮刷新上限",
                "en_US": "Refreshes per cycle",
                "ja_JP": "1サイクル更新上限",
            },
        },
    )
    """单轮最大刷新数"""

    refresh_debounce_seconds: int = Field(
        default=120,
        ge=0,
        json_schema_extra={
            "label": {
                "zh_CN": "刷新静默期",
                "en_US": "Refresh debounce",
                "ja_JP": "更新デバウンス",
            },
            "advanced": True,
        },
    )
    """写入触发画像刷新前等待的静默秒数"""

    refresh_queue_interval_seconds: int = Field(
        default=60,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "刷新队列间隔",
                "en_US": "Refresh queue interval",
                "ja_JP": "更新キュー間隔",
            },
            "advanced": True,
        },
    )
    """画像刷新队列扫描间隔秒数"""

    refresh_queue_batch_size: int = Field(
        default=10,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "刷新队列批量",
                "en_US": "Refresh queue batch size",
                "ja_JP": "更新キューバッチサイズ",
            },
            "advanced": True,
        },
    )
    """画像刷新队列单轮处理人数"""

    refresh_retry_backoff_seconds: int = Field(
        default=300,
        ge=0,
        json_schema_extra={
            "label": {
                "zh_CN": "刷新重试等待",
                "en_US": "Refresh retry backoff",
                "ja_JP": "更新リトライ待機",
            },
            "advanced": True,
        },
    )
    """画像刷新失败后再次重试前等待的秒数"""

    max_retry: int = Field(
        default=3,
        ge=0,
        json_schema_extra={
            "label": {
                "zh_CN": "刷新最大重试",
                "en_US": "Refresh max retries",
                "ja_JP": "更新最大リトライ",
            },
            "advanced": True,
        },
    )
    """画像刷新队列最大重试次数"""

    top_k_evidence: int = Field(
        default=12,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "证据条数",
                "en_US": "Evidence count",
                "ja_JP": "証拠件数",
            },
        },
    )
    """证据条数"""

    evidence_classification_max_tokens: int = Field(
        default=1200,
        ge=128,
        json_schema_extra={
            "label": {
                "zh_CN": "证据分类输出上限",
                "en_US": "Evidence classification max tokens",
                "ja_JP": "証拠分類の最大トークン数",
            },
        },
    )
    """人物画像证据分类最大输出 token 数"""

    evidence_classification_temperature: float = Field(
        default=0.1,
        ge=0.0,
        le=2.0,
        json_schema_extra={
            "label": {
                "zh_CN": "证据分类温度",
                "en_US": "Evidence classification temperature",
                "ja_JP": "証拠分類の温度",
            },
        },
    )
    """人物画像证据分类模型温度"""


class AMemorixMemoryEvolutionConfig(ConfigBase):
    """A_Memorix 记忆演化配置"""

    enabled: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用记忆演化",
                "en_US": "Enable memory evolution",
                "ja_JP": "記憶進化を有効化",
            },
        },
    )
    """是否启用记忆演化"""

    half_life_hours: float = Field(
        default=24.0,
        ge=0.1,
        json_schema_extra={
            "label": {
                "zh_CN": "半衰期",
                "en_US": "Half-life",
                "ja_JP": "半減期",
            },
        },
    )
    """半衰期小时数"""

    prune_threshold: float = Field(
        default=0.1,
        ge=0.0,
        le=1.0,
        json_schema_extra={
            "label": {
                "zh_CN": "裁剪阈值",
                "en_US": "Prune threshold",
                "ja_JP": "剪定しきい値",
            },
        },
    )
    """裁剪阈值"""

    freeze_duration_hours: float = Field(
        default=24.0,
        ge=0.0,
        json_schema_extra={
            "label": {
                "zh_CN": "冻结时长",
                "en_US": "Freeze duration",
                "ja_JP": "凍結時間",
            },
        },
    )
    """冻结时长小时数"""


class AMemorixAdvancedConfig(ConfigBase):
    """A_Memorix 高级运行时配置"""

    enable_auto_save: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "自动保存",
                "en_US": "Auto save",
                "ja_JP": "自動保存",
            },
        },
    )
    """是否启用自动保存"""

    auto_save_interval_minutes: int = Field(
        default=5,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "自动保存间隔",
                "en_US": "Auto-save interval",
                "ja_JP": "自動保存間隔",
            },
        },
    )
    """自动保存间隔"""

    debug: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "调试模式",
                "en_US": "Debug mode",
                "ja_JP": "デバッグモード",
            },
        },
    )
    """是否启用调试"""


class AMemorixConfig(ConfigBase):
    """长期记忆配置"""

    __ui_label__ = "记忆"
    __ui_order__ = 50

    plugin: AMemorixPluginConfig = Field(
        default_factory=AMemorixPluginConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "记忆系统",
                "en_US": "Memory system",
                "ja_JP": "記憶システム",
            },
        },
    )
    """长期记忆系统的总开关"""

    integration: AMemorixIntegrationConfig = Field(
        default_factory=AMemorixIntegrationConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "聊天中使用记忆",
                "en_US": "Use memory in chat",
                "ja_JP": "MaiSaka 連携",
            },
        },
    )
    """控制麦麦在聊天中如何使用长期记忆"""

    storage: AMemorixStorageConfig = Field(
        default_factory=AMemorixStorageConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "存储",
                "en_US": "Storage",
                "ja_JP": "ストレージ",
            },
        },
    )
    """存储位置"""

    embedding: AMemorixEmbeddingConfig = Field(
        default_factory=AMemorixEmbeddingConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "记忆向量化",
                "en_US": "Memory embedding",
                "ja_JP": "記憶ベクトル化",
            },
            "x-collapsed-by-default": True,
        },
    )
    """把记忆内容转换为向量时使用的基础设置"""

    retrieval: AMemorixRetrievalConfig = Field(
        default_factory=AMemorixRetrievalConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "检索",
                "en_US": "Retrieval",
                "ja_JP": "検索",
            },
        },
    )
    """检索配置"""

    threshold: AMemorixThresholdConfig = Field(
        default_factory=AMemorixThresholdConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "阈值",
                "en_US": "Thresholds",
                "ja_JP": "しきい値",
            },
        },
    )
    """阈值过滤配置"""

    filter: AMemorixFilterConfig = Field(
        default_factory=AMemorixFilterConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "过滤",
                "en_US": "Filter",
                "ja_JP": "フィルター",
            },
        },
    )
    """聊天过滤配置"""

    global_memory_sharing_enabled: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "全局共享记忆",
                "en_US": "Global memory sharing",
                "ja_JP": "記憶のグローバル共有",
            },
            "x-widget": "switch",
            "x-icon": "globe-2",
        },
    )
    """是否让普通记忆查询在所有聊天流范围内检索"""

    shared_memory_groups: list[ChatStreamGroup] = Field(
        default_factory=list,
        json_schema_extra={
            "label": {
                "zh_CN": "共享记忆组",
                "en_US": "Shared memory groups",
                "ja_JP": "共有記憶グループ",
            },
            "x-widget": "custom",
            "x-icon": "users-round",
            "x-display-as-section": True,
        },
    )
    """把需要互相参考长期记忆的群聊或私聊放到同一组"""

    episode: AMemorixEpisodeConfig = Field(
        default_factory=AMemorixEpisodeConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "Episode",
                "en_US": "Episodes",
                "ja_JP": "Episode",
            },
        },
    )
    """Episode 配置"""

    person_profile: AMemorixPersonProfileConfig = Field(
        default_factory=AMemorixPersonProfileConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "人物画像",
                "en_US": "Person profiles",
                "ja_JP": "人物プロファイル",
            },
        },
    )
    """人物画像配置"""

    memory: AMemorixMemoryEvolutionConfig = Field(
        default_factory=AMemorixMemoryEvolutionConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "记忆演化",
                "en_US": "Memory evolution",
                "ja_JP": "記憶進化",
            },
        },
    )
    """记忆演化配置"""

    advanced: AMemorixAdvancedConfig = Field(
        default_factory=AMemorixAdvancedConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "高级",
                "en_US": "Advanced",
                "ja_JP": "詳細設定",
            },
        },
    )
    """高级运行时配置"""

    web: AMemorixWebConfig = Field(
        default_factory=AMemorixWebConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "Web 运维",
                "en_US": "Web operations",
                "ja_JP": "Web 運用",
            },
        },
    )
    """Web 运维配置"""


__all__ = [
    'AMemorixIntegrationConfig',
    'AMemorixPluginConfig',
    'AMemorixStorageConfig',
    'AMemorixEmbeddingFallbackConfig',
    'AMemorixParagraphVectorBackfillConfig',
    'AMemorixEmbeddingConfig',
    'AMemorixSparseRetrievalConfig',
    'AMemorixSmartFallbackConfig',
    'AMemorixRetrievalSearchConfig',
    'AMemorixFusionRetrievalConfig',
    'AMemorixRelationVectorizationConfig',
    'AMemorixRelationIntentVectorPoolConfig',
    'AMemorixVectorPoolsConfig',
    'AMemorixRetrievalConfig',
    'AMemorixThresholdConfig',
    'AMemorixRetrievalSubtypeFilterConfig',
    'AMemorixRetrievalFilterConfig',
    'AMemorixFilterConfig',
    'AMemorixEpisodeConfig',
    'AMemorixPersonProfileConfig',
    'AMemorixMemoryEvolutionConfig',
    'AMemorixAdvancedConfig',
    'AMemorixWebImportTimeoutConfig',
    'AMemorixWebImportConfig',
    'AMemorixWebTuningConfig',
    'AMemorixWebConfig',
    'AMemorixConfig',
]
