"""OpenAI 兼容客户端包。

保持 `from src.llm_models.model_client.openai_client import ...` 兼容。
"""

from .client import OpenaiClient

__all__ = ["OpenaiClient"]
