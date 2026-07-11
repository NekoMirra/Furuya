from typing import Final, List, Literal, Optional

from .config_base import ConfigBase, Field
from .official_configs_common import *  # noqa: F403
from .official_configs_shared import *  # noqa: F403

class LogConfig(ConfigBase):
    """日志配置类"""

    __ui_label__ = "调试"
    __ui_advanced__ = True
    __ui_order__ = 130

    date_style: str = Field(
        default="m-d H:i:s",
        json_schema_extra={
            "label": {
                "zh_CN": "日期格式",
                "en_US": "Date format",
                "ja_JP": "日付形式",
            },
            "x-widget": "input",
            "x-icon": "clock",
        },
    )
    """日志时间的显示格式。"""

    log_level_style: Literal["lite", "compact", "full"] = Field(
        default="lite",
        json_schema_extra={
            "label": {
                "zh_CN": "日志等级样式",
                "en_US": "Log level style",
                "ja_JP": "ログレベル表示",
            },
            "x-widget": "select",
            "x-icon": "list",
        },
    )
    """日志等级的显示样式，只影响日志外观。"""

    color_text: Literal["none", "title", "full"] = Field(
        default="full",
        json_schema_extra={
            "label": {
                "zh_CN": "控制台颜色",
                "en_US": "Console color",
                "ja_JP": "コンソール色",
            },
            "x-widget": "select",
            "x-icon": "palette",
        },
    )
    """控制台日志颜色范围。"""

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO",
        json_schema_extra={
            "label": {
                "zh_CN": "全局日志级别",
                "en_US": "Global log level",
                "ja_JP": "全体ログレベル",
            },
            "x-widget": "select",
            "x-icon": "list-filter",
        },
    )
    """全局最低日志等级；DEBUG 最详细，ERROR 最安静。"""

    console_log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO",
        json_schema_extra={
            "label": {
                "zh_CN": "控制台日志级别",
                "en_US": "Console log level",
                "ja_JP": "コンソールログレベル",
            },
            "x-widget": "select",
            "x-icon": "terminal",
        },
    )
    """控制台输出的最低日志等级。"""

    file_log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="DEBUG",
        json_schema_extra={
            "label": {
                "zh_CN": "文件日志级别",
                "en_US": "File log level",
                "ja_JP": "ファイルログレベル",
            },
            "x-widget": "select",
            "x-icon": "file-json",
        },
    )
    """写入日志文件的最低日志等级。"""

    log_file_max_bytes: int = Field(
        default=5 * 1024 * 1024,
        json_schema_extra={
            "label": {
                "zh_CN": "单个日志大小",
                "en_US": "Single log file size",
                "ja_JP": "単一ログサイズ",
            },
            "x-widget": "input",
            "x-icon": "hard-drive",
        },
    )
    """单个日志文件超过这个大小后会轮转。"""

    max_log_files: int = Field(
        default=30,
        json_schema_extra={
            "label": {
                "zh_CN": "日志文件保留数",
                "en_US": "Retained log files",
                "ja_JP": "保持ログ数",
            },
            "x-widget": "input",
            "x-icon": "files",
        },
    )
    """最多保留多少个主日志文件。"""

    log_cleanup_days: int = Field(
        default=30,
        json_schema_extra={
            "label": {
                "zh_CN": "日志保留天数",
                "en_US": "Log retention days",
                "ja_JP": "ログ保持日数",
            },
            "x-widget": "input",
            "x-icon": "calendar-days",
        },
    )
    """主日志文件超过多少天后清理。"""

    llm_request_snapshot_limit: int = Field(
        default=128,
        json_schema_extra={
            "label": {
                "zh_CN": "请求快照保留数",
                "en_US": "Request snapshot limit",
                "ja_JP": "リクエストスナップショット数",
            },
            "x-widget": "input",
            "x-icon": "archive",
        },
    )
    """失败模型请求快照最多保留多少份。"""

    maisaka_prompt_preview_limit: int = Field(
        default=256,
        json_schema_extra={
            "label": {
                "zh_CN": "Prompt 预览保留数",
                "en_US": "Prompt preview limit",
                "ja_JP": "Prompt プレビュー保持数",
            },
            "x-widget": "input",
            "x-icon": "panel-top",
        },
    )
    """每个聊天最多保留多少组 Prompt 预览。"""

    maisaka_reply_effect_limit: int = Field(
        default=256,
        json_schema_extra={
            "label": {
                "zh_CN": "回复效果记录数",
                "en_US": "Reply effect record limit",
                "ja_JP": "返信効果記録数",
            },
            "x-widget": "input",
            "x-icon": "clipboard-check",
        },
    )
    """每个聊天最多保留多少条回复效果记录。"""

    suppress_libraries: list[str] = Field(
        default_factory=lambda: [
            "faiss",
            "httpx",
            "urllib3",
            "asyncio",
            "websockets",
            "httpcore",
            "requests",
            "sqlalchemy",
            "openai",
            "uvicorn",
            "jieba",
        ],
        json_schema_extra={
            "label": {
                "zh_CN": "屏蔽库日志",
                "en_US": "Suppressed library logs",
                "ja_JP": "抑制ライブラリログ",
            },
            "x-widget": "custom",
            "x-icon": "volume-x",
            "advanced": True,
        },
    )
    """完全不显示日志的第三方库名称列表。"""

    library_log_levels: dict[str, str] = Field(
        default_factory=lambda: {"aiohttp": "WARNING", "PIL": "WARNING"},
        json_schema_extra={
            "label": {
                "zh_CN": "库日志级别",
                "en_US": "Library log levels",
                "ja_JP": "ライブラリログレベル",
            },
            "x-widget": "custom",
            "x-icon": "sliders-horizontal",
            "advanced": True,
        },
    )
    """单独设置某些第三方库的日志等级。"""

class TelemetryConfig(ConfigBase):
    """遥测配置类"""

    __ui_parent__ = "debug"

    enable: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用遥测",
                "en_US": "Enable telemetry",
                "ja_JP": "テレメトリを有効化",
            },
            "x-widget": "switch",
            "x-icon": "activity",
        },
    )
    """是否发送匿名运行统计；关闭不影响正常使用。"""

class DebugConfig(ConfigBase):
    """调试配置类"""

    __ui_parent__ = "log"
    __ui_label__ = "其他"

    show_maisaka_thinking: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "显示思考过程",
                "en_US": "Show thinking process",
                "ja_JP": "思考過程を表示",
            },
            "x-widget": "switch",
            "x-icon": "brain",
        },
    )
    """在日志或界面中显示麦麦的思考过程。"""

    enable_reply_effect_tracking: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "记录回复效果",
                "en_US": "Track reply effects",
                "ja_JP": "返信効果を記録",
            },
            "x-widget": "switch",
            "x-icon": "activity",
        },
    )
    """记录回复效果评分，方便观察回复质量。"""

    keep_prompt_preview_json_base64: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "保留预览图片数据",
                "en_US": "Keep preview image data",
                "ja_JP": "プレビュー画像データを保持",
            },
            "x-widget": "switch",
            "x-icon": "image",
        },
    )
    """Prompt 预览里保留图片 base64，便于复现但会占空间。"""

    record_tool_structured_content: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "记录工具结构化内容",
                "en_US": "Record tool structured content",
                "ja_JP": "ツール構造化内容を記録",
            },
            "x-widget": "switch",
            "x-icon": "braces",
        },
    )
    """保存工具返回的结构化内容，便于调试但会增加数据库体积。"""

    enable_llm_cache_stats: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "记录模型缓存统计",
                "en_US": "Record model cache stats",
                "ja_JP": "モデルキャッシュ統計を記録",
            },
            "x-widget": "switch",
            "x-icon": "chart-no-axes-column",
        },
    )
    """记录模型 prompt cache 统计，用于性能调试。"""

    enable_llm_response_cache: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "启用回复内容缓存",
                "en_US": "Enable response content cache",
                "ja_JP": "応答コンテンツキャッシュを有効化",
            },
            "x-widget": "switch",
            "x-icon": "database",
        },
    )
    """对相同提示的低温度无工具请求缓存模型回复，降低重复调用成本。"""

    llm_response_cache_ttl_seconds: int = Field(
        default=900,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "回复缓存有效期(秒)",
                "en_US": "Response cache TTL (seconds)",
                "ja_JP": "応答キャッシュ有効秒数",
            },
            "x-widget": "input",
            "x-icon": "timer",
            "x-layout": "inline-right",
            "x-input-width": "12rem",
            "advanced": True,
        },
    )
    """内容缓存条目的存活时间。"""

    llm_response_cache_max_entries: int = Field(
        default=256,
        ge=1,
        json_schema_extra={
            "label": {
                "zh_CN": "回复缓存最大条数",
                "en_US": "Response cache max entries",
                "ja_JP": "応答キャッシュ最大件数",
            },
            "x-widget": "input",
            "x-icon": "hash",
            "x-layout": "inline-right",
            "x-input-width": "12rem",
            "advanced": True,
        },
    )
    """内容缓存最多保留的条目数；超出后淘汰最早过期项。"""


class MaimMessageConfig(ConfigBase):
    """maim_message配置类"""

    __ui_parent__ = "debug"

    ws_server_host: str = Field(
        default="127.0.0.1",
        json_schema_extra={
            "label": {
                "zh_CN": "旧版 WS 主机",
                "en_US": "Legacy WS host",
                "ja_JP": "旧 WS ホスト",
            },
            "x-widget": "input",
            "x-icon": "server",
        },
    )
    """旧版 WebSocket 服务监听地址；不清楚就保持默认。"""

    ws_server_port: int = Field(
        default=8000,
        json_schema_extra={
            "label": {
                "zh_CN": "旧版 WS 端口",
                "en_US": "Legacy WS port",
                "ja_JP": "旧 WS ポート",
            },
            "x-widget": "input",
            "x-icon": "hash",
        },
    )
    """旧版 WebSocket 服务端口。"""

    auth_token: list[str] = Field(
        default_factory=lambda: [],
        json_schema_extra={
            "label": {
                "zh_CN": "旧版认证令牌",
                "en_US": "Legacy auth tokens",
                "ja_JP": "旧認証トークン",
            },
            "x-widget": "custom",
            "x-icon": "key",
        },
    )
    """旧版 API 的认证令牌；为空表示不验证。"""

    enable_api_server: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "启用新版 API",
                "en_US": "Enable new API",
                "ja_JP": "新 API を有効化",
            },
            "x-widget": "switch",
            "x-icon": "server",
        },
    )
    """是否开启新版 API Server，供外部程序调用麦麦。"""

    api_server_host: str = Field(
        default="0.0.0.0",
        json_schema_extra={
            "label": {
                "zh_CN": "新版 API 主机",
                "en_US": "New API host",
                "ja_JP": "新 API ホスト",
            },
            "x-widget": "input",
            "x-icon": "globe",
        },
    )
    """新版 API Server 监听地址；0.0.0.0 表示允许外部访问。"""

    api_server_port: int = Field(
        default=8090,
        json_schema_extra={
            "label": {
                "zh_CN": "新版 API 端口",
                "en_US": "New API port",
                "ja_JP": "新 API ポート",
            },
            "x-widget": "input",
            "x-icon": "hash",
        },
    )
    """新版 API Server 监听端口。"""

    api_server_use_wss: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "新版 API 使用 WSS",
                "en_US": "Use WSS for new API",
                "ja_JP": "新 API で WSS を使用",
            },
            "x-widget": "switch",
            "x-icon": "lock",
        },
    )
    """新版 API Server 是否使用加密 WebSocket。"""

    api_server_cert_file: str = Field(
        default="",
        json_schema_extra={
            "label": {
                "zh_CN": "WSS 证书文件",
                "en_US": "WSS certificate file",
                "ja_JP": "WSS 証明書ファイル",
            },
            "x-widget": "input",
            "x-icon": "file",
        },
    )
    """WSS 使用的证书文件路径。"""

    api_server_key_file: str = Field(
        default="",
        json_schema_extra={
            "label": {
                "zh_CN": "WSS 私钥文件",
                "en_US": "WSS key file",
                "ja_JP": "WSS 秘密鍵ファイル",
            },
            "x-widget": "input",
            "x-icon": "key",
        },
    )
    """WSS 使用的私钥文件路径。"""

    api_server_allowed_api_keys: list[str] = Field(
        default_factory=lambda: [],
        json_schema_extra={
            "label": {
                "zh_CN": "新版 API Key 白名单",
                "en_US": "New API key allowlist",
                "ja_JP": "新 API Key 許可リスト",
            },
            "x-widget": "custom",
            "x-icon": "shield",
        },
    )
    """允许访问新版 API 的 Key 列表；为空表示不限制。"""

class WebUIConfig(ConfigBase):
    """WebUI配置类"""

    __ui_label__ = "WebUI"
    __ui_advanced__ = True
    __ui_order__ = 110

    enabled: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "启用 WebUI",
                "en_US": "Enable WebUI",
                "ja_JP": "WebUI を有効化",
            },
            "x-widget": "switch",
            "x-icon": "monitor",
        },
    )
    """是否启动 WebUI 管理界面。"""

    host: list[str] = Field(
        default=["127.0.0.1", "::1"],
        json_schema_extra={
            "label": {
                "zh_CN": "WebUI 主机",
                "en_US": "WebUI host",
                "ja_JP": "WebUI ホスト",
            },
            "x-widget": "tags",
            "x-icon": "globe",
            "x-placeholder": "127.0.0.1",
        },
    )
    """WebUI 监听地址列表；可同时绑定 IPv4 和 IPv6，例如 ["0.0.0.0", "::"]。"""

    port: int = Field(
        default=8001,
        json_schema_extra={
            "label": {
                "zh_CN": "WebUI 端口",
                "en_US": "WebUI port",
                "ja_JP": "WebUI ポート",
            },
            "x-widget": "input",
            "x-icon": "hash",
        },
    )
    """WebUI 访问端口。"""

    mode: Literal["development", "production"] = Field(
        default="production",
        json_schema_extra={
            "label": {
                "zh_CN": "运行模式",
                "en_US": "Run mode",
                "ja_JP": "実行モード",
            },
            "x-widget": "select",
            "x-icon": "settings",
        },
    )
    """WebUI 运行模式；普通使用保持 production。"""

    webui_style: int = Field(
        default=1,
        ge=0,
        le=1,
        json_schema_extra={
            "label": {
                "zh_CN": "界面风格",
                "en_US": "Interface style",
                "ja_JP": "画面スタイル",
            },
            "x-widget": "number",
            "x-icon": "palette",
            "x-layout": "inline-right",
            "x-input-width": "8rem",
        },
    )
    """界面风格编号；0 为旧风格，1 为未来复古风格。"""

    anti_crawler_mode: Literal["false", "strict", "loose", "basic"] = Field(
        default="basic",
        json_schema_extra={
            "label": {
                "zh_CN": "防爬虫模式",
                "en_US": "Anti-crawler mode",
                "ja_JP": "クローラー対策モード",
            },
            "x-widget": "select",
            "x-icon": "shield",
        },
    )
    """防爬虫策略；basic 只记录，strict/loose 会拦截更多请求。"""

    allowed_ips: str = Field(
        default="127.0.0.1",
        json_schema_extra={
            "label": {
                "zh_CN": "允许访问 IP",
                "en_US": "Allowed IPs",
                "ja_JP": "許可 IP",
            },
            "x-widget": "comma-list",
            "x-icon": "network",
            "x-placeholder": "127.0.0.1",
        },
    )
    """允许访问 WebUI 的 IP，多个用逗号分隔。"""

    trusted_proxies: str = Field(
        default="",
        json_schema_extra={
            "label": {
                "zh_CN": "可信代理 IP",
                "en_US": "Trusted proxy IPs",
                "ja_JP": "信頼プロキシ IP",
            },
            "x-widget": "comma-list",
            "x-icon": "server",
            "x-placeholder": "127.0.0.1",
        },
    )
    """可信反向代理 IP；只有这些代理传来的真实 IP 会被信任。"""

    trust_xff: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "信任 XFF",
                "en_US": "Trust XFF",
                "ja_JP": "XFF を信頼",
            },
            "x-widget": "switch",
            "x-icon": "shield-check",
        },
    )
    """是否信任 X-Forwarded-For 里的真实访客 IP。"""

    secure_cookie: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "安全 Cookie",
                "en_US": "Secure cookie",
                "ja_JP": "セキュア Cookie",
            },
            "x-widget": "switch",
            "x-icon": "cookie",
        },
    )
    """只在 HTTPS 下发送登录 Cookie；没有 HTTPS 时不要开启。"""

    enforce_public_outbound_url: bool = Field(
        default=True,
        json_schema_extra={
            "label": {
                "zh_CN": "强制公网出站 URL 校验",
                "en_US": "Enforce public outbound URL check",
                "ja_JP": "公開ネットワーク URL チェックを強制",
            },
            "x-widget": "switch",
            "x-icon": "shield-alert",
            "advanced": False,
        },
    )
    """限制 WebUI 访问外部 URL，降低访问内网地址的风险。"""

    enable_paragraph_content: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "加载段落全文",
                "en_US": "Load full paragraph content",
                "ja_JP": "段落全文を読み込む",
            },
            "x-widget": "switch",
            "x-icon": "file-text",
        },
    )
    """知识图谱里是否加载段落全文；更完整但更占内存。"""

class DatabaseConfig(ConfigBase):
    """数据库配置类"""

    __ui_parent__ = "debug"

    save_binary_data: bool = Field(
        default=False,
        json_schema_extra={
            "label": {
                "zh_CN": "保存二进制原文件",
                "en_US": "Save binary source files",
                "ja_JP": "バイナリ原本を保存",
            },
            "x-widget": "switch",
            "x-icon": "save",
            "advanced": True,
        },
    )
    """
    是否保存语音等二进制原文件；更占空间，但方便以后重新识别。
    """

