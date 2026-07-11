from dataclasses import dataclass
from enum import Enum
import re

from src.config.model_configs import ModelInfo
from src.llm_models.model_client.base_client import APIResponse


DATA_URI_LIMIT_PATTERN = re.compile(
    r"Exceeded limit on max bytes per data-uri item\s*:\s*(?P<limit>\d+)",
    re.IGNORECASE,
)
DATA_URI_RETRY_MARGIN_BYTES = 128 * 1024
MIN_COMPRESSED_IMAGE_TARGET_SIZE_BYTES = 512 * 1024
EMPTY_TASK_FALLBACKS = {
    "expression_use": "utils",
    "learner": "utils",
    "mid_memory": "planner",
}


class RequestType(Enum):
    """请求类型枚举"""

    RESPONSE = "response"
    EMBEDDING = "embedding"
    AUDIO = "audio"


@dataclass(slots=True)
class LLMExecutionResult:
    """单次模型执行结果。"""

    api_response: APIResponse
    model_info: ModelInfo
