from __future__ import annotations

from typing import Literal

from .config_base import ConfigBase, Field
from .official_configs_common import *  # noqa: F403


class AMemorixStorageConfig(ConfigBase):
    """A_Memorix 存储位置"""

    data_dir: str = Field(
        default="data/a-memorix",
        json_schema_extra={
            "label": {
                "zh_CN": "数据目录",
                "en_US": "Data directory",
                "ja_JP": "データディレクトリ",
            },
        },
    )
    """数据目录"""


class AMemorixEmbeddingFallbackConfig(ConfigBase):
    """A_Memorix Embedding 回退"""

    enabled: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用回退",
                "en_US": "Enable fallback",
                "ja_JP": "フォールバックを有効化",
            },
        },
    )
    """是否启用回退机制"""

    probe_interval_seconds: int = Field(
        default=180,
        ge=10,
        json_schema_extra={
            "label": {
                "zh_CN": "探测间隔",
                "en_US": "Probe interval",
                "ja_JP": "プローブ間隔",
            },
        },
    )
    """探测间隔秒数"""

    allow_metadata_only_write: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "允许仅写元数据",
                "en_US": "Allow metadata-only writes",
                "ja_JP": "メタデータのみの書き込みを許可",
            },
        },
    )
    """是否允许仅写入元数据"""


class AMemorixParagraphVectorBackfillConfig(ConfigBase):
    """A_Memorix 段落向量回填"""

    enabled: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用回填",
                "en_US": "Enable backfill",
                "ja_JP": "バックフィルを有効化",
            },
        },
    )
    """是否启用回填任务"""

    interval_seconds: int = Field(
        default=60,
        ge=5,
        json_schema_extra={
            "label": {
                "zh_CN": "回填间隔",
                "en_US": "Backfill interval",
                "ja_JP": "バックフィル間隔",
            },
        },
    )
    """回填轮询间隔"""

    batch_size: int = Field(
        default=64,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "批量大小",
                "en_US": "Batch size",
                "ja_JP": "バッチサイズ",
            },
        },
    )
    """单批回填数量"""

    max_retry: int = Field(
        default=5,
        ge=0,
        json_schema_extra={
            "label": {
                "zh_CN": "最大重试",
                "en_US": "Max retries",
                "ja_JP": "最大リトライ回数",
            },
        },
    )
    """最大重试次数"""


class AMemorixEmbeddingConfig(ConfigBase):
    """记忆向量化配置"""

    model_name: str = Field(
        default="auto",
        json_schema_extra={
            "label": {
                "zh_CN": "向量化模型",
                "en_US": "Embedding model",
                "ja_JP": "Embedding モデル",
            },
        },
    )
    """用于把记忆内容转换成向量的模型，auto 表示自动选择"""

    dimension: int = Field(
        default=1024,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "向量维度",
                "en_US": "Vector dimension",
                "ja_JP": "ベクトル次元",
            },
        },
    )
    """记忆向量的维度，需要与向量化模型保持一致"""

    dimension_request_mode: Literal["explicit", "always", "never"] = Field(
        default="explicit",
        json_schema_extra={
            "label": {
                "zh_CN": "维度请求模式",
                "en_US": "Dimension request mode",
                "ja_JP": "次元リクエストモード",
            },
        },
    )
    """是否在 embedding 请求中携带维度参数：explicit 仅显式指定时携带，always 总是携带，never 不携带"""

    batch_size: int = Field(
        default=32,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "单批数量",
                "en_US": "Batch size",
                "ja_JP": "バッチサイズ",
            },
        },
    )
    """每次向量化请求处理的记忆条数"""

    max_concurrent: int = Field(
        default=5,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "最大并发数",
                "en_US": "Max concurrency",
                "ja_JP": "最大同時実行数",
            },
        },
    )
    """同时进行的向量化请求数量"""

    enable_cache: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "启用向量缓存",
                "en_US": "Enable cache",
                "ja_JP": "キャッシュを有効化",
            },
        },
    )
    """是否缓存向量化结果"""

    quantization_type: Literal["int8"] = Field(
        default="int8",
        json_schema_extra={
            "label": {
                "zh_CN": "量化方式",
                "en_US": "Quantization type",
                "ja_JP": "量子化方式",
            },
        },
    )
    """向量压缩方式，当前仅支持 int8(SQ8)"""

    fallback: AMemorixEmbeddingFallbackConfig = Field(
        default_factory=AMemorixEmbeddingFallbackConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "Embedding 回退",
                "en_US": "Embedding fallback",
                "ja_JP": "Embedding フォールバック",
            },
        },
    )
    """Embedding 回退配置"""

    paragraph_vector_backfill: AMemorixParagraphVectorBackfillConfig = Field(
        default_factory=AMemorixParagraphVectorBackfillConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "段落向量回填",
                "en_US": "Paragraph vector backfill",
                "ja_JP": "段落ベクトルバックフィル",
            },
        },
    )
    """段落向量回填配置"""


class AMemorixRelationVectorizationConfig(ConfigBase):
    """A_Memorix 关系向量化配置"""

    enabled: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "启用关系向量",
                "en_US": "Enable relation vectors",
                "ja_JP": "関係ベクトルを有効化",
            },
        },
    )
    """是否启用关系向量化"""

    backfill_enabled: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "启用关系向量回填",
                "en_US": "Enable relation vector backfill",
                "ja_JP": "関係ベクトルバックフィルを有効化",
            },
        },
    )
    """是否启用关系向量回填"""

    write_on_import: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "导入时写入关系向量",
                "en_US": "Write relation vectors on import",
                "ja_JP": "インポート時に関係ベクトルを書き込む",
            },
        },
    )
    """导入时是否写入关系向量"""


class AMemorixRelationIntentVectorPoolConfig(ConfigBase):
    """A_Memorix 关系意图下的双向量池配置"""

    graph_top_k: int = Field(
        default=80,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "关系意图图谱候选数",
                "en_US": "Relation-intent graph candidates",
                "ja_JP": "関係意図グラフ候補数",
            },
        },
    )
    """关系意图命中时的图谱池候选数"""

    semantic_weight: float = Field(
        default=0.45,
        ge=0.0,
        json_schema_extra={
            "label": {
                "zh_CN": "关系意图语义权重",
                "en_US": "Relation-intent semantic weight",
                "ja_JP": "関係意図セマンティック重み",
            },
        },
    )
    """关系意图命中时的段落语义权重"""

    sparse_weight: float = Field(
        default=0.15,
        ge=0.0,
        json_schema_extra={
            "label": {
                "zh_CN": "关系意图稀疏权重",
                "en_US": "Relation-intent sparse weight",
                "ja_JP": "関係意図疎検索重み",
            },
        },
    )
    """关系意图命中时的稀疏检索权重"""

    graph_weight: float = Field(
        default=0.40,
        ge=0.0,
        json_schema_extra={
            "label": {
                "zh_CN": "关系意图图谱权重",
                "en_US": "Relation-intent graph weight",
                "ja_JP": "関係意図グラフ重み",
            },
        },
    )
    """关系意图命中时的图谱证据权重"""

    return_relation_items: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "返回独立关系项",
                "en_US": "Return relation items",
                "ja_JP": "独立した関係項目を返す",
            },
        },
    )
    """关系意图命中时是否返回独立关系结果"""


class AMemorixVectorPoolsConfig(ConfigBase):
    """A_Memorix 双向量池检索配置"""

    mode: Literal["single", "dual"] = Field(
        default="dual",
        json_schema_extra={
            "label": {
                "zh_CN": "向量池模式",
                "en_US": "Vector pool mode",
                "ja_JP": "ベクトルプールモード",
            },
        },
    )
    """向量池模式"""

    paragraph_top_k: int = Field(
        default=20,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "段落池候选数",
                "en_US": "Paragraph pool candidates",
                "ja_JP": "段落プール候補数",
            },
        },
    )
    """段落向量池候选数"""

    graph_top_k: int = Field(
        default=40,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "图谱池候选数",
                "en_US": "Graph pool candidates",
                "ja_JP": "グラフプール候補数",
            },
        },
    )
    """图谱向量池候选数"""

    graph_expand_paragraph_k: int = Field(
        default=80,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "图谱展开段落上限",
                "en_US": "Graph expanded paragraph limit",
                "ja_JP": "グラフ展開段落上限",
            },
        },
    )
    """图谱证据展开段落上限"""

    relation_expand_per_hit: int = Field(
        default=5,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "每个关系展开段落数",
                "en_US": "Paragraphs per relation hit",
                "ja_JP": "関係ヒットごとの段落数",
            },
        },
    )
    """每个关系命中最多展开的段落数"""

    entity_expand_per_hit: int = Field(
        default=8,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "每个实体展开段落数",
                "en_US": "Paragraphs per entity hit",
                "ja_JP": "エンティティヒットごとの段落数",
            },
        },
    )
    """每个实体命中最多展开的段落数"""

    relation_evidence_weight: float = Field(
        default=1.0,
        ge=0.0,
        json_schema_extra={
            "label": {
                "zh_CN": "关系证据权重",
                "en_US": "Relation evidence weight",
                "ja_JP": "関係証拠重み",
            },
        },
    )
    """关系证据分权重"""

    entity_evidence_weight: float = Field(
        default=0.55,
        ge=0.0,
        json_schema_extra={
            "label": {
                "zh_CN": "实体证据权重",
                "en_US": "Entity evidence weight",
                "ja_JP": "エンティティ証拠重み",
            },
        },
    )
    """实体证据分权重"""

    semantic_weight: float = Field(
        default=0.65,
        ge=0.0,
        json_schema_extra={
            "label": {
                "zh_CN": "段落语义权重",
                "en_US": "Paragraph semantic weight",
                "ja_JP": "段落セマンティック重み",
            },
        },
    )
    """段落语义分权重"""

    sparse_weight: float = Field(
        default=0.20,
        ge=0.0,
        json_schema_extra={
            "label": {
                "zh_CN": "稀疏检索权重",
                "en_US": "Sparse retrieval weight",
                "ja_JP": "疎検索重み",
            },
        },
    )
    """稀疏检索分权重"""

    graph_weight: float = Field(
        default=0.15,
        ge=0.0,
        json_schema_extra={
            "label": {
                "zh_CN": "图谱证据权重",
                "en_US": "Graph evidence weight",
                "ja_JP": "グラフ証拠重み",
            },
        },
    )
    """图谱证据分权重"""

    relation_intent: AMemorixRelationIntentVectorPoolConfig = Field(
        default_factory=AMemorixRelationIntentVectorPoolConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "关系意图权重",
                "en_US": "Relation intent weights",
                "ja_JP": "関係意図重み",
            },
        },
    )
    """关系意图命中时的双向量池配置"""

