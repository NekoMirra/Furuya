from typing import List, Tuple
import re

from src.llm_models.exceptions import RespNotOkException
from src.llm_models.request_snapshot import format_request_snapshot_log_info
from src.llm_models.utils_model.types import (
    DATA_URI_LIMIT_PATTERN,
    DATA_URI_RETRY_MARGIN_BYTES,
    MIN_COMPRESSED_IMAGE_TARGET_SIZE_BYTES,
)


def extract_data_uri_limit_bytes(error: RespNotOkException) -> int | None:
    """从兼容 OpenAI 的错误文本中提取 data URI 单项大小限制。"""
    candidate_messages = [error.message, str(error)]
    if error.__cause__ is not None:
        candidate_messages.append(str(error.__cause__))

    for candidate_message in candidate_messages:
        if not candidate_message:
            continue

        match = DATA_URI_LIMIT_PATTERN.search(candidate_message)
        if match is None:
            continue

        try:
            return int(match.group("limit"))
        except (TypeError, ValueError):
            return None

    return None


def build_data_uri_retry_target_size(limit_bytes: int) -> int:
    """根据上游返回的 data URI 上限，计算压缩重试的安全目标值。"""
    return max(
        MIN_COMPRESSED_IMAGE_TARGET_SIZE_BYTES,
        limit_bytes - DATA_URI_RETRY_MARGIN_BYTES,
    )


def extract_reasoning(content: str) -> Tuple[str, str]:
    """提取 `<think>` 思维链内容。

    Args:
        content: 原始模型输出文本。

    Returns:
        Tuple[str, str]: `(正文内容, 推理内容)`。
    """
    match = re.search(r"(?:<think>)?(.*?)</think>", content, re.DOTALL)
    content = re.sub(r"(?:<think>)?.*?</think>", "", content, flags=re.DOTALL, count=1).strip()
    reasoning = match[1].strip() if match else ""
    return content, reasoning


def get_original_error_info(e: Exception) -> str:
    """提取底层异常信息。

    Args:
        e: 当前捕获的异常对象。

    Returns:
        str: 可直接拼接到日志中的底层异常描述。
    """
    detail_lines: List[str] = []
    if e.__cause__:
        detail_lines.append(f"底层异常: {type(e.__cause__).__name__} | {e.__cause__}")

    snapshot_info = format_request_snapshot_log_info(e)
    if detail_lines or snapshot_info:
        detail_text = "\n  " + "\n  ".join(detail_lines) if detail_lines else ""
        return f"{detail_text}{snapshot_info}"

    return ""
