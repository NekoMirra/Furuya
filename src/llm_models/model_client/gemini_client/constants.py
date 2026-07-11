from typing import Dict, List

from google.genai.types import HarmBlockThreshold, HarmCategory, SafetySetting

THINKING_BUDGET_LIMITS: Dict[str, Dict[str, int | bool]] = {
    "gemini-2.5-flash": {"min": 1, "max": 24576, "can_disable": True},
    "gemini-2.5-flash-lite": {"min": 512, "max": 24576, "can_disable": True},
    "gemini-2.5-pro": {"min": 128, "max": 32768, "can_disable": False},
}
"""不同 Gemini 模型允许的思考预算范围。"""

THINKING_BUDGET_AUTO = -1
"""自动思考预算模式，由模型自行决定。"""

THINKING_BUDGET_DISABLED = 0
"""禁用思考预算模式。仅部分模型支持。"""

GEMINI_SAFE_SETTINGS: List[SafetySetting] = [
    SafetySetting(category=HarmCategory.HARM_CATEGORY_HATE_SPEECH, threshold=HarmBlockThreshold.BLOCK_NONE),
    SafetySetting(category=HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT, threshold=HarmBlockThreshold.BLOCK_NONE),
    SafetySetting(category=HarmCategory.HARM_CATEGORY_HARASSMENT, threshold=HarmBlockThreshold.BLOCK_NONE),
    SafetySetting(category=HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT, threshold=HarmBlockThreshold.BLOCK_NONE),
    SafetySetting(category=HarmCategory.HARM_CATEGORY_CIVIC_INTEGRITY, threshold=HarmBlockThreshold.BLOCK_NONE),
]
"""默认安全策略，避免 Gemini 在部分内容上返回空响应。"""

GENERATE_CONFIG_RESERVED_EXTRA_PARAMS = {
    "thinking_budget",
    "include_thoughts",
    "enable_google_search",
    "transcription_prompt",
    "audio_mime_type",
}
"""由当前客户端自行处理、不再直接透传给 `GenerateContentConfig` 的额外参数。"""

EMBED_CONFIG_SUPPORTED_EXTRA_PARAMS = {
    "task_type",
    "title",
    "output_dimensionality",
    "mime_type",
    "auto_truncate",
}
"""可透传给 `EmbedContentConfig` 的额外参数字段。"""

GEMINI_EXTRA_CONTENT_PROVIDER_KEY = "google"
GEMINI_EXTRA_CONTENT_THOUGHT_SIGNATURE_KEY = "thought_signature"
GEMINI_FALLBACK_THOUGHT_SIGNATURE = b"skip_thought_signature_validator"
"""当历史 function call 没有原始 thought signature 时，使用官方允许的占位签名跳过校验。"""

