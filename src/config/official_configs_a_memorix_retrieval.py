from __future__ import annotations

from typing import Literal

from .config_base import ConfigBase, Field
from .official_configs_common import *  # noqa: F403
from .official_configs_a_memorix_storage import (
    AMemorixRelationVectorizationConfig,
    AMemorixVectorPoolsConfig,
)


class AMemorixSparseRetrievalConfig(ConfigBase):
    """A_Memorix 稀疏检索配置"""

    enabled: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用稀疏检索",
                "en_US": "Enable sparse retrieval",
                "ja_JP": "疎検索を有効化",
            },
        },
    )
    """是否启用稀疏检索"""

    backend: Literal["fts5"] = Field(
        default="fts5",
        json_schema_extra={
            "label": {
                "zh_CN": "检索后端",
                "en_US": "Retrieval backend",
                "ja_JP": "検索バックエンド",
            },
        },
    )
    """稀疏检索后端"""

    mode: Literal["auto", "fallback_only", "hybrid"] = Field(
        default="auto",
        json_schema_extra={
            "label": {
                "zh_CN": "检索模式",
                "en_US": "Retrieval mode",
                "ja_JP": "検索モード",
            },
        },
    )
    """稀疏检索模式"""

    tokenizer_mode: Literal["jieba", "mixed", "char_2gram"] = Field(
        default="jieba",
        json_schema_extra={
            "label": {
                "zh_CN": "分词模式",
                "en_US": "Tokenizer mode",
                "ja_JP": "トークナイザーモード",
            },
        },
    )
    """分词模式"""

    candidate_k: int = Field(
        default=80,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "段落候选数",
                "en_US": "Paragraph candidates",
                "ja_JP": "段落候補数",
            },
        },
    )
    """段落候选数"""

    relation_candidate_k: int = Field(
        default=60,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "关系候选数",
                "en_US": "Relation candidates",
                "ja_JP": "関係候補数",
            },
        },
    )
    """关系候选数"""


class AMemorixSmartFallbackConfig(ConfigBase):
    """A_Memorix 智能兜底检索配置"""

    enabled: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用智能兜底",
                "en_US": "Enable smart fallback",
                "ja_JP": "スマートフォールバックを有効化",
            },
        },
    )
    """是否启用智能兜底检索"""


class AMemorixRetrievalSearchConfig(ConfigBase):
    """A_Memorix 搜索后处理配置"""

    smart_fallback: AMemorixSmartFallbackConfig = Field(
        default_factory=AMemorixSmartFallbackConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "智能兜底",
                "en_US": "Smart fallback",
                "ja_JP": "スマートフォールバック",
            },
        },
    )
    """智能兜底检索配置"""


class AMemorixFusionRetrievalConfig(ConfigBase):
    """A_Memorix 检索融合配置"""

    method: Literal["weighted_rrf", "alpha_legacy"] = Field(
        default="weighted_rrf",
        json_schema_extra={
            "label": {
                "zh_CN": "融合方法",
                "en_US": "Fusion method",
                "ja_JP": "融合方式",
            },
        },
    )
    """检索融合方法"""

    rrf_k: int = Field(
        default=60,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "RRF K",
                "en_US": "RRF K",
                "ja_JP": "RRF K",
            },
        },
    )
    """RRF 融合参数"""

    vector_weight: float = Field(
        default=0.7,
        ge=0.0,
        le=1.0,
        json_schema_extra={
            "label": {
                "zh_CN": "向量权重",
                "en_US": "Vector weight",
                "ja_JP": "ベクトル重み",
            },
        },
    )
    """向量检索权重"""

    bm25_weight: float = Field(
        default=0.3,
        ge=0.0,
        le=1.0,
        json_schema_extra={
            "label": {
                "zh_CN": "BM25 权重",
                "en_US": "BM25 weight",
                "ja_JP": "BM25 重み",
            },
        },
    )
    """BM25 稀疏检索权重"""


class AMemorixRetrievalConfig(ConfigBase):
    """A_Memorix 检索配置"""

    top_k_paragraphs: int = Field(
        default=20,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "段落 Top-K",
                "en_US": "Paragraph Top-K",
                "ja_JP": "段落 Top-K",
            },
        },
    )
    """段落候选数"""

    top_k_relations: int = Field(
        default=10,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "关系 Top-K",
                "en_US": "Relation Top-K",
                "ja_JP": "関係 Top-K",
            },
        },
    )
    """关系候选数"""

    top_k_final: int = Field(
        default=10,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "最终 Top-K",
                "en_US": "Final Top-K",
                "ja_JP": "最終 Top-K",
            },
        },
    )
    """最终返回条数"""

    alpha: float = Field(
        default=0.5,
        ge=0.0,
        le=1.0,
        json_schema_extra={
            "label": {
                "zh_CN": "关系融合权重",
                "en_US": "Relation fusion weight",
                "ja_JP": "関係融合重み",
            },
        },
    )
    """关系融合权重"""

    enable_ppr: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用 PPR",
                "en_US": "Enable PPR",
                "ja_JP": "PPR を有効化",
            },
        },
    )
    """是否启用 PPR"""

    ppr_alpha: float = Field(
        default=0.85,
        ge=0.0,
        le=1.0,
        json_schema_extra={
            "label": {
                "zh_CN": "PPR Alpha",
                "en_US": "PPR alpha",
                "ja_JP": "PPR Alpha",
            },
        },
    )
    """PPR alpha"""

    ppr_timeout_seconds: float = Field(
        default=1.5,
        ge=0.1,
        json_schema_extra={
            "label": {
                "zh_CN": "PPR 超时",
                "en_US": "PPR timeout",
                "ja_JP": "PPR タイムアウト",
            },
        },
    )
    """PPR 超时秒数"""

    ppr_concurrency_limit: int = Field(
        default=4,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "PPR 并发限制",
                "en_US": "PPR concurrency limit",
                "ja_JP": "PPR 同時実行制限",
            },
        },
    )
    """PPR 并发限制"""

    enable_parallel: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "并行检索",
                "en_US": "Parallel retrieval",
                "ja_JP": "並列検索",
            },
        },
    )
    """是否启用并行检索"""

    search: AMemorixRetrievalSearchConfig = Field(
        default_factory=AMemorixRetrievalSearchConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "搜索后处理",
                "en_US": "Search post-processing",
                "ja_JP": "検索後処理",
            },
        },
    )
    """搜索后处理配置"""

    fusion: AMemorixFusionRetrievalConfig = Field(
        default_factory=AMemorixFusionRetrievalConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "检索融合",
                "en_US": "Retrieval fusion",
                "ja_JP": "検索融合",
            },
        },
    )
    """检索融合配置"""

    relation_vectorization: AMemorixRelationVectorizationConfig = Field(
        default_factory=AMemorixRelationVectorizationConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "关系向量化",
                "en_US": "Relation vectorization",
                "ja_JP": "関係ベクトル化",
            },
        },
    )
    """关系向量化配置"""

    vector_pools: AMemorixVectorPoolsConfig = Field(
        default_factory=AMemorixVectorPoolsConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "向量池检索",
                "en_US": "Vector pool retrieval",
                "ja_JP": "ベクトルプール検索",
            },
        },
    )
    """双向量池检索配置"""

    sparse: AMemorixSparseRetrievalConfig = Field(
        default_factory=AMemorixSparseRetrievalConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "稀疏检索",
                "en_US": "Sparse retrieval",
                "ja_JP": "疎検索",
            },
        },
    )
    """稀疏检索配置"""


class AMemorixThresholdConfig(ConfigBase):
    """A_Memorix 阈值过滤配置"""

    min_threshold: float = Field(
        default=0.3,
        ge=0.0,
        le=1.0,
        json_schema_extra={
            "label": {
                "zh_CN": "最小阈值",
                "en_US": "Minimum threshold",
                "ja_JP": "最小しきい値",
            },
        },
    )
    """最小阈值"""

    max_threshold: float = Field(
        default=0.95,
        ge=0.0,
        le=1.0,
        json_schema_extra={
            "label": {
                "zh_CN": "最大阈值",
                "en_US": "Maximum threshold",
                "ja_JP": "最大しきい値",
            },
        },
    )
    """最大阈值"""

    percentile: int = Field(
        default=75,
        ge=0,
        le=100,
        json_schema_extra={
            "label": {
                "zh_CN": "动态百分位",
                "en_US": "Dynamic percentile",
                "ja_JP": "動的パーセンタイル",
            },
        },
    )
    """动态阈值百分位"""

    min_results: int = Field(
        default=3,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "最小保留数",
                "en_US": "Minimum results",
                "ja_JP": "最小保持件数",
            },
        },
    )
    """最小保留条数"""

    enable_auto_adjust: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "自动调整阈值",
                "en_US": "Auto-adjust threshold",
                "ja_JP": "しきい値を自動調整",
            },
        },
    )
    """是否启用自动阈值调整"""


class AMemorixRetrievalSubtypeFilterConfig(ConfigBase):
    """A_Memorix 跨聊天流检索结果分类型过滤配置"""

    enabled: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "启用跨聊天流过滤",
                "en_US": "Enable cross-chat filter",
                "ja_JP": "チャット横断フィルターを有効化",
            },
        },
    )
    """是否启用当前检索结果类型的跨聊天流过滤"""

    mode: Literal["blacklist", "whitelist"] = Field(
        default="blacklist",
        json_schema_extra={
            "label": {
                "zh_CN": "过滤模式",
                "en_US": "Filter mode",
                "ja_JP": "フィルターモード",
            },
        },
    )
    """过滤模式"""

    chats: list[str] = Field(
        default_factory=lambda: [],
        json_schema_extra={
            "label": {
                "zh_CN": "聊天流列表",
                "en_US": "Chat stream list",
                "ja_JP": "チャットストリーム一覧",
            },
        },
    )
    """聊天流列表"""


class AMemorixRetrievalFilterConfig(ConfigBase):
    """A_Memorix 跨聊天流检索结果后置过滤配置"""

    chat_stream: AMemorixRetrievalSubtypeFilterConfig = Field(
        default_factory=AMemorixRetrievalSubtypeFilterConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "普通聊天流记忆",
                "en_US": "Chat stream memory",
                "ja_JP": "通常チャット記憶",
            },
            "x-collapsed-by-default": True,
        },
    )
    """普通 paragraph/relation 命中的跨聊天流检索后置过滤"""

    chat_summary: AMemorixRetrievalSubtypeFilterConfig = Field(
        default_factory=AMemorixRetrievalSubtypeFilterConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "聊天总结记忆",
                "en_US": "Chat summary memory",
                "ja_JP": "チャット要約記憶",
            },
            "x-collapsed-by-default": True,
        },
    )
    """聊天总结命中的跨聊天流检索后置过滤"""

    episode: AMemorixRetrievalSubtypeFilterConfig = Field(
        default_factory=AMemorixRetrievalSubtypeFilterConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "Episode 记忆",
                "en_US": "Episode memory",
                "ja_JP": "Episode 記憶",
            },
            "x-collapsed-by-default": True,
        },
    )
    """Episode 命中的跨聊天流检索后置过滤"""


class AMemorixFilterConfig(ConfigBase):
    """聊天过滤配置"""

    enabled: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用聊天过滤",
                "en_US": "Enable chat filter",
                "ja_JP": "チャットフィルターを有効化",
            },
        },
    )
    """是否启用聊天过滤"""

    mode: Literal["blacklist", "whitelist"] = Field(
        default="blacklist",
        json_schema_extra={
            "label": {
                "zh_CN": "过滤模式",
                "en_US": "Filter mode",
                "ja_JP": "フィルターモード",
            },
        },
    )
    """过滤模式"""

    chats: list[str] = Field(
        default_factory=lambda: [],
        json_schema_extra={
            "label": {
                "zh_CN": "聊天流列表",
                "en_US": "Chat stream list",
                "ja_JP": "チャットストリーム一覧",
            },
        },
    )
    """聊天流列表"""

    retrieval: AMemorixRetrievalFilterConfig = Field(
        default_factory=AMemorixRetrievalFilterConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "跨聊天流检索结果过滤",
                "en_US": "Cross-chat retrieval result filter",
                "ja_JP": "チャット横断検索結果フィルター",
            },
            "x-collapsed-by-default": True,
        },
    )
    """仅对跨聊天流检索结果生效的分类型过滤，不影响本聊天流读取自身记忆、写入和后台生成"""

