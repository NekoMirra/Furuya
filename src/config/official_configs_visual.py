from typing import Final, List, Literal, Optional

from .config_base import ConfigBase, Field
from .official_configs_common import *  # noqa: F403

class ImageCacheCleanupConfig(ConfigBase):
    """图片缓存自动清理配置。"""

    enabled: bool = Field(
        default=True,
        json_schema_extra={
            "x-widget": "switch",
            "x-icon": "trash-2",
            "label": {
                "zh_CN": "启用图片缓存自动清理",
                "en_US": "Enable image cache cleanup",
                "ja_JP": "画像キャッシュ自動クリーンアップを有効化",
            },
        },
    )
    """开启后会自动删除长期不用的图片缓存。"""

    check_interval_hours: float = Field(
        default=6.0,
        ge=1.0 / 60.0,
        json_schema_extra={
            "x-widget": "input",
            "x-icon": "clock",
            "label": {
                "zh_CN": "清理检查间隔（小时）",
                "en_US": "Cleanup check interval (hours)",
                "ja_JP": "クリーンアップ確認間隔（時間）",
            },
        },
    )
    """每隔多少小时检查一次旧图片。"""

    image_file_retention_days: int = Field(
        default=14,
        ge=1,
        json_schema_extra={
            "x-widget": "input",
            "x-icon": "calendar-days",
            "label": {
                "zh_CN": "图片文件保留天数",
                "en_US": "Image file retention days",
                "ja_JP": "画像ファイル保持日数",
            },
        },
    )
    """图片文件多久没被使用后可以删除。"""

    no_file_result_retention_days: int = Field(
        default=30,
        ge=1,
        json_schema_extra={
            "x-widget": "input",
            "x-icon": "database",
            "label": {
                "zh_CN": "图片理解保留天数",
                "en_US": "image recognition retention days",
                "ja_JP": "認識結果保持日数",
            },
        },
    )
    """图片文件删掉后，识别文字还能保留多久。"""


class VisualConfig(ConfigBase):
    """视觉配置类"""

    __ui_label__ = "视觉"
    __ui_order__ = 60

    planner_mode: Literal["text", "multimodal", "auto"] = Field(
        default="auto",
        json_schema_extra={
            "x-widget": "select",
            "x-icon": "git-branch",
            "x-layout": "inline-right",
            "x-input-width": "12rem",
            "x-option-descriptions": VISUAL_MODE_OPTION_DESCRIPTIONS,
            "x-row": "visual-modes",
            "label": {
                "zh_CN": "规划阶段视觉模式",
                "en_US": "Planner vision mode",
                "ja_JP": "プランナー視覚モード",
            },
        },
    )
    """控制规划阶段是否把图片内容直接发送给 planner 模型。auto 会根据模型是否支持视觉自动选择；text 始终只使用文字和图片识别结果；multimodal 会强制使用多模态输入。"""

    replyer_mode: Literal["text", "multimodal", "auto"] = Field(
        default="auto",
        json_schema_extra={
            "x-widget": "select",
            "x-icon": "git-branch",
            "x-layout": "inline-right",
            "x-input-width": "12rem",
            "x-option-descriptions": VISUAL_MODE_OPTION_DESCRIPTIONS,
            "x-row": "visual-modes",
            "label": {
                "zh_CN": "回复生成视觉模式",
                "en_US": "Replyer vision mode",
                "ja_JP": "返信生成視覚モード",
            },
        },
    )
    """控制回复生成阶段是否把图片内容直接发送给 replyer 模型。auto 会根据模型是否支持视觉自动选择；text 始终只使用文字和图片识别结果；multimodal 会强制使用多模态输入。"""

    max_image_num: int = Field(
        default=128,
        ge=0,
        json_schema_extra={
            "advanced": True,
            "x-widget": "input",
            "x-icon": "images",
            "label": {
                "zh_CN": "多模态最大图片数",
                "en_US": "Max multimodal images",
                "ja_JP": "マルチモーダル最大画像数",
            },
        },
    )
    """一次多模态请求最多带多少张图，太大可能更慢更贵。"""

    wait_image_recognize_max_time: float = Field(
        default=10,
        ge=0,
        json_schema_extra={
            "x-widget": "input",
            "x-icon": "timer",
            "x-layout": "inline-right",
            "x-input-width": "7.5rem",
            "label": {
                "zh_CN": "识图最长等待时间",
                "en_US": "Max image recognition wait time",
                "ja_JP": "画像認識の最長待機時間",
            },
        },
    )
    """等图片识别完成的最长秒数；0 表示不等待。"""

    handle_oversized_images: bool = Field(
        default=True,
        json_schema_extra={
            "x-widget": "switch",
            "x-icon": "image",
            "x-layout": "inline-right",
            "x-row": "visual-image-compression",
            "label": {
                "zh_CN": "是否处理过大图片",
                "en_US": "Handle oversized images",
                "ja_JP": "是否過大画像を処理",
            },
        },
    )
    """收到太大的图片时，是否自动压缩或丢弃。"""

    max_image_size_mb: float = Field(
        default=30.0,
        ge=0,
        json_schema_extra={
            "x-widget": "input",
            "x-icon": "image",
            "x-layout": "inline-right",
            "x-input-width": "min(100%, 5.5rem)",
            "x-row": "visual-image-compression",
            "label": {
                "zh_CN": "最大图片大小(MB)",
                "en_US": "Max image size (MB)",
                "ja_JP": "最大画像サイズ(MB)",
            },
        },
    )
    """超过这个大小的图片会按过大图片处理方法处理；0 表示不限。"""

    oversized_image_handle_method: Literal["compress", "discard"] = Field(
        default="compress",
        json_schema_extra={
            "x-widget": "select",
            "x-icon": "minimize-2",
            "x-layout": "inline-right",
            "x-input-width": "min(100%, 8.5rem)",
            "x-row": "visual-image-compression",
            "x-option-descriptions": OVERSIZED_IMAGE_HANDLE_METHOD_DESCRIPTIONS,
            "label": {
                "zh_CN": "过大图片处理方法",
                "en_US": "Oversized image handling",
                "ja_JP": "過大画像の処理方法",
            },
        },
    )
    """大图的处理方式：压缩后继续用，或直接丢弃。"""

    image_cache_cleanup: ImageCacheCleanupConfig = Field(default_factory=ImageCacheCleanupConfig)
    """定期清理旧图片缓存，减少磁盘占用。"""


