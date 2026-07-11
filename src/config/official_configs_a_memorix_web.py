from __future__ import annotations

from typing import Literal

from .config_base import ConfigBase, Field
from .official_configs_common import *  # noqa: F403


class AMemorixWebImportTimeoutConfig(ConfigBase):
    """A_Memorix 导入中心超时配置"""

    llm_call_seconds: float = Field(
        default=240.0,
        ge=0.0,
        json_schema_extra={
            "label": {
                "zh_CN": "LLM 单次调用超时",
                "en_US": "LLM call timeout",
                "ja_JP": "LLM 呼び出しタイムアウト",
            },
        },
    )
    """Web 导入中单次 LLM 抽取调用的超时时间，0 表示不额外限制"""

    process_poll_seconds: float = Field(
        default=1.0,
        ge=0.1,
        json_schema_extra={
            "label": {
                "zh_CN": "子进程轮询等待",
                "en_US": "Process poll wait",
                "ja_JP": "子プロセス待機ポーリング",
            },
        },
    )
    """迁移或转换子进程状态轮询等待时间"""

    process_terminate_seconds: float = Field(
        default=5.0,
        ge=0.1,
        json_schema_extra={
            "label": {
                "zh_CN": "子进程终止等待",
                "en_US": "Process terminate wait",
                "ja_JP": "子プロセス終了待機",
            },
        },
    )
    """取消任务时等待子进程正常终止的时间"""

    process_kill_seconds: float = Field(
        default=3.0,
        ge=0.1,
        json_schema_extra={
            "label": {
                "zh_CN": "子进程强杀等待",
                "en_US": "Process kill wait",
                "ja_JP": "子プロセス強制終了待機",
            },
        },
    )
    """取消任务时强制结束子进程后的等待时间"""

    convert_preflight_seconds: float = Field(
        default=20.0,
        ge=0.1,
        json_schema_extra={
            "label": {
                "zh_CN": "转换预检超时",
                "en_US": "Convert preflight timeout",
                "ja_JP": "変換事前チェックタイムアウト",
            },
        },
    )
    """LPMM 转换依赖预检的超时时间"""


class AMemorixWebImportConfig(ConfigBase):
    """A_Memorix 导入中心配置"""

    enabled: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用导入中心",
                "en_US": "Enable import center",
                "ja_JP": "インポートセンターを有効化",
            },
        },
    )
    """是否启用导入中心"""

    max_queue_size: int = Field(
        default=20,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "最大队列",
                "en_US": "Max queue size",
                "ja_JP": "最大キューサイズ",
            },
        },
    )
    """最大队列长度"""

    max_files_per_task: int = Field(
        default=200,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "单任务文件上限",
                "en_US": "Files per task",
                "ja_JP": "タスクあたりのファイル上限",
            },
        },
    )
    """单任务最大文件数"""

    max_file_size_mb: int = Field(
        default=20,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "单文件大小上限",
                "en_US": "File size limit",
                "ja_JP": "ファイルサイズ上限",
            },
        },
    )
    """单文件大小上限 MB"""

    max_paste_chars: int = Field(
        default=200000,
        ge=100,
        json_schema_extra={
            "label": {
                "zh_CN": "粘贴字符上限",
                "en_US": "Paste character limit",
                "ja_JP": "貼り付け文字数上限",
            },
        },
    )
    """粘贴字符数上限"""

    default_file_concurrency: int = Field(
        default=2,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "默认文件并发",
                "en_US": "Default file concurrency",
                "ja_JP": "既定ファイル並列数",
            },
        },
    )
    """默认文件并发"""

    default_chunk_concurrency: int = Field(
        default=4,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "默认分块并发",
                "en_US": "Default chunk concurrency",
                "ja_JP": "既定チャンク並列数",
            },
        },
    )
    """默认分块并发"""

    default_narrative_window_size: int = Field(
        default=1600,
        ge=200,
        json_schema_extra={
            "label": {
                "zh_CN": "默认叙事抽取窗口",
                "en_US": "Default narrative extraction window",
                "ja_JP": "既定ナラティブ抽出ウィンドウ",
            },
            "advanced": True,
        },
    )
    """默认叙事抽取窗口字符数"""

    default_narrative_overlap: int = Field(
        default=400,
        ge=0,
        json_schema_extra={
            "label": {
                "zh_CN": "默认叙事重叠字符",
                "en_US": "Default narrative overlap",
                "ja_JP": "既定ナラティブ重複文字数",
            },
            "advanced": True,
        },
    )
    """默认叙事窗口重叠字符数"""

    default_factual_target_size: int = Field(
        default=1200,
        ge=200,
        json_schema_extra={
            "label": {
                "zh_CN": "默认事实分块目标",
                "en_US": "Default factual chunk target",
                "ja_JP": "既定ファクトチャンク目標",
            },
            "advanced": True,
        },
    )
    """默认事实分块目标字符数"""

    max_chunk_chars: int = Field(
        default=3200,
        ge=200,
        json_schema_extra={
            "label": {
                "zh_CN": "分块字符上限",
                "en_US": "Chunk character limit",
                "ja_JP": "チャンク文字数上限",
            },
            "advanced": True,
        },
    )
    """单个抽取分块的字符上限"""

    timeout: AMemorixWebImportTimeoutConfig = Field(
        default_factory=AMemorixWebImportTimeoutConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "导入超时",
                "en_US": "Import timeouts",
                "ja_JP": "インポートタイムアウト",
            },
        },
    )
    """导入中心超时配置"""


class AMemorixWebTuningConfig(ConfigBase):
    """A_Memorix 调优中心配置"""

    enabled: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用调优中心",
                "en_US": "Enable tuning center",
                "ja_JP": "チューニングセンターを有効化",
            },
        },
    )
    """是否启用调优中心"""

    max_queue_size: int = Field(
        default=8,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "最大队列",
                "en_US": "Max queue size",
                "ja_JP": "最大キューサイズ",
            },
        },
    )
    """最大队列长度"""

    poll_interval_ms: int = Field(
        default=1200,
        ge=200,
        json_schema_extra={
            "label": {
                "zh_CN": "轮询间隔",
                "en_US": "Poll interval",
                "ja_JP": "ポーリング間隔",
            },
        },
    )
    """轮询间隔毫秒数"""

    default_intensity: Literal["quick", "standard", "deep"] = Field(
        default="standard",
        json_schema_extra={
            "label": {
                "zh_CN": "默认强度",
                "en_US": "Default intensity",
                "ja_JP": "既定の強度",
            },
        },
    )
    """默认调优强度"""

    default_objective: Literal["precision_priority", "balanced", "recall_priority"] = Field(
        default="precision_priority",
        json_schema_extra={
            "label": {
                "zh_CN": "默认目标",
                "en_US": "Default objective",
                "ja_JP": "既定の目標",
            },
        },
    )
    """默认调优目标"""

    default_top_k_eval: int = Field(
        default=20,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "默认评估 Top-K",
                "en_US": "Default eval Top-K",
                "ja_JP": "既定評価 Top-K",
            },
        },
    )
    """默认评估 Top-K"""

    default_sample_size: int = Field(
        default=24,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "默认样本数",
                "en_US": "Default sample size",
                "ja_JP": "既定サンプル数",
            },
        },
    )
    """默认样本数"""


class AMemorixWebConfig(ConfigBase):
    """A_Memorix Web 运维配置"""

    import_config: AMemorixWebImportConfig = Field(
        default_factory=AMemorixWebImportConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "导入中心",
                "en_US": "Import center",
                "ja_JP": "インポートセンター",
            },
        },
    )
    """导入中心配置"""

    tuning: AMemorixWebTuningConfig = Field(
        default_factory=AMemorixWebTuningConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "调优中心",
                "en_US": "Tuning center",
                "ja_JP": "チューニングセンター",
            },
        },
    )
    """调优中心配置"""

