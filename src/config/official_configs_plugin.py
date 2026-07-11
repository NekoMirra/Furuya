from typing import Final, List, Literal, Optional

from .config_base import ConfigBase, Field
from .official_configs_common import *  # noqa: F403

class PluginConfig(ConfigBase):
    """插件管理配置类"""

    __ui_label__ = "插件"
    __ui_advanced__ = True
    __ui_order__ = 120

    permission: list[str] = Field(
        default_factory=list,
        json_schema_extra={
            "label": {
                "zh_CN": "插件管理权限",
                "en_US": "Plugin management permissions",
                "ja_JP": "プラグイン管理権限",
            },
            "x-widget": "tags",
            "x-icon": "shield-check",
            "x-placeholder": "qq:123456789",
        },
    )
    """允许用聊天命令管理插件的用户，格式如 qq:123456789。"""


class PluginRuntimeRenderConfig(ConfigBase):
    """插件运行时浏览器渲染配置。"""

    enabled: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用浏览器渲染",
                "en_US": "Enable browser rendering",
                "ja_JP": "ブラウザ描画を有効化",
            },
            "x-widget": "switch",
            "x-icon": "image",
        },
    )
    """是否允许插件使用浏览器渲染能力。"""

    browser_ws_endpoint: str = Field(
        default="",
        json_schema_extra={
            "label": {
                "zh_CN": "浏览器调试地址",
                "en_US": "Browser debug endpoint",
                "ja_JP": "ブラウザデバッグアドレス",
            },
            "x-widget": "input",
            "x-icon": "link",
        },
    )
    """已有 Chrome/Chromium 的调试地址；留空则自动启动。"""

    executable_path: str = Field(
        default="",
        json_schema_extra={
            "label": {
                "zh_CN": "浏览器程序路径",
                "en_US": "Browser executable path",
                "ja_JP": "ブラウザ実行ファイルパス",
            },
            "x-widget": "input",
            "x-icon": "folder",
        },
    )
    """浏览器程序路径；留空自动查找。"""

    browser_install_root: str = Field(
        default="data/playwright-browsers",
        json_schema_extra={
            "label": {
                "zh_CN": "浏览器安装目录",
                "en_US": "Browser install directory",
                "ja_JP": "ブラウザインストール先",
            },
            "x-widget": "input",
            "x-icon": "hard-drive",
        },
    )
    """自动下载浏览器时保存的位置。"""

    headless: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "无界面运行",
                "en_US": "Run headless",
                "ja_JP": "画面なしで実行",
            },
            "x-widget": "switch",
            "x-icon": "monitor",
        },
    )
    """是否隐藏浏览器窗口运行。"""

    launch_args: list[str] = Field(
        default_factory=lambda: [
            "--disable-gpu",
            "--disable-dev-shm-usage",
            "--disable-setuid-sandbox",
            "--no-sandbox",
            "--no-zygote",
        ],
        json_schema_extra={
            "label": {
                "zh_CN": "启动参数",
                "en_US": "Launch arguments",
                "ja_JP": "起動引数",
            },
            "x-widget": "custom",
            "x-icon": "terminal",
        },
    )
    """启动浏览器时附加的命令参数。"""

    concurrency_limit: int = Field(
        default=2,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "并发渲染数",
                "en_US": "Concurrent renders",
                "ja_JP": "同時描画数",
            },
            "x-widget": "number",
            "x-icon": "layers",
        },
    )
    """同时最多运行多少个渲染任务。"""

    startup_timeout_sec: float = Field(
        default=20.0,
        gt=0,
        json_schema_extra={
            "label": {
                "zh_CN": "启动超时秒数",
                "en_US": "Startup timeout seconds",
                "ja_JP": "起動タイムアウト秒数",
            },
            "x-widget": "number",
            "x-icon": "clock",
        },
    )
    """浏览器启动或连接的最长等待时间。"""

    render_timeout_sec: float = Field(
        default=15.0,
        gt=0,
        json_schema_extra={
            "label": {
                "zh_CN": "渲染超时秒数",
                "en_US": "Render timeout seconds",
                "ja_JP": "描画タイムアウト秒数",
            },
            "x-widget": "number",
            "x-icon": "timer",
        },
    )
    """单次渲染任务的最长等待时间。"""

    auto_download_chromium: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "自动下载 Chromium",
                "en_US": "Auto download Chromium",
                "ja_JP": "Chromium を自動ダウンロード",
            },
            "x-widget": "switch",
            "x-icon": "download",
        },
    )
    """找不到浏览器时是否自动下载 Chromium。"""

    download_connection_timeout_sec: float = Field(
        default=120.0,
        gt=0,
        json_schema_extra={
            "label": {
                "zh_CN": "下载连接超时秒数",
                "en_US": "Download connection timeout seconds",
                "ja_JP": "ダウンロード接続タイムアウト秒数",
            },
            "x-widget": "number",
            "x-icon": "cloud-lightning",
        },
    )
    """下载 Chromium 时的连接超时时间。"""

    restart_after_render_count: int = Field(
        default=200,
        ge=0,
        json_schema_extra={
            "label": {
                "zh_CN": "渲染后重启次数",
                "en_US": "Restart after render count",
                "ja_JP": "描画後の再起動回数",
            },
            "x-widget": "number",
            "x-icon": "refresh-cw",
        },
    )
    """渲染多少次后重启浏览器；0 表示不自动重启。"""


class PluginRuntimeConfig(ConfigBase):
    """插件运行时配置类"""

    __ui_parent__ = "plugin"
    __ui_label__ = "运行时"

    enabled: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用插件运行时",
                "en_US": "Enable plugin runtime",
                "ja_JP": "プラグインランタイムを有効化",
            },
            "x-widget": "switch",
            "x-icon": "power",
        },
    )
    """是否启用新版插件运行时。"""

    health_check_interval_sec: float = Field(
        default=30.0,
        json_schema_extra={
            "label": {
                "zh_CN": "健康检查间隔秒数",
                "en_US": "Health check interval seconds",
                "ja_JP": "ヘルスチェック間隔秒数",
            },
            "x-widget": "number",
            "x-icon": "activity",
        },
    )
    """每隔多少秒检查一次插件运行状态。"""

    max_restart_attempts: int = Field(
        default=3,
        json_schema_extra={
            "label": {
                "zh_CN": "最大重启次数",
                "en_US": "Maximum restart attempts",
                "ja_JP": "最大再起動回数",
            },
            "x-widget": "number",
            "x-icon": "refresh-cw",
        },
    )
    """插件 Runner 崩溃后最多自动重启几次。"""

    runner_spawn_timeout_sec: float = Field(
        default=30.0,
        json_schema_extra={
            "label": {
                "zh_CN": "Runner 启动超时秒数",
                "en_US": "Runner startup timeout seconds",
                "ja_JP": "Runner 起動タイムアウト秒数",
            },
            "x-widget": "number",
            "x-icon": "clock",
        },
    )
    """等待插件 Runner 启动完成的最长时间。"""

    hook_blocking_timeout_sec: float = Field(
        default=60,
        json_schema_extra={
            "label": {
                "zh_CN": "阻塞 Hook 超时秒数",
                "en_US": "Blocking hook timeout seconds",
                "ja_JP": "ブロッキング Hook タイムアウト秒数",
            },
            "x-widget": "number",
            "x-icon": "timer",
        },
    )
    """单个阻塞 Hook 最多允许运行多久。"""

    ipc_socket_path: str = Field(
        default="",
        json_schema_extra={
            "label": {
                "zh_CN": "通信 Socket 路径",
                "en_US": "IPC socket path",
                "ja_JP": "IPC ソケットパス",
            },
            "x-widget": "input",
            "x-icon": "link",
        },
    )
    """
    自定义插件通信 Socket 路径；留空自动生成。
    """

    render: PluginRuntimeRenderConfig = Field(
        default_factory=PluginRuntimeRenderConfig,
        json_schema_extra={
            "label": {
                "zh_CN": "浏览器渲染",
                "en_US": "Browser rendering",
                "ja_JP": "ブラウザ描画",
            },
        },
    )
    """插件需要网页截图或渲染时使用的浏览器配置。"""
