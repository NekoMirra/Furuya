"""统计输出格式化辅助函数。"""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
import json

def _format_online_time(online_seconds: int) -> str:
    """
    格式化在线时间
    :param online_seconds: 在线时间（秒）
    :return: 格式化后的在线时间字符串
    """
    total_online_time = timedelta(seconds=online_seconds)

    days = total_online_time.days
    hours = total_online_time.seconds // 3600
    minutes = (total_online_time.seconds // 60) % 60
    seconds = total_online_time.seconds % 60
    if days > 0:
        # 如果在线时间超过1天，则格式化为"X天X小时X分钟"
        return f"{total_online_time.days}天{hours}小时{minutes}分钟{seconds}秒"
    elif hours > 0:
        # 如果在线时间超过1小时，则格式化为"X小时X分钟X秒"
        return f"{hours}小时{minutes}分钟{seconds}秒"
    else:
        # 其他情况格式化为"X分钟X秒"
        return f"{minutes}分钟{seconds}秒"


def _format_large_number(num: float | int, html: bool = False) -> str:
    """
    格式化大数字，使用K后缀节省空间（大于9999时）
    :param num: 要格式化的数字
    :param html: 是否用于HTML输出（如果是，K会着色）
    :return: 格式化后的字符串，如 12K, 1.3K, 120K
    """
    if num >= 10000:
        # 大于等于10000，使用K后缀
        value = num / 1000.0
        if value >= 10:
            number_part = str(int(value))
            k_suffix = "K"
        else:
            number_part = f"{value:.1f}"
            k_suffix = "K"

        if html:
            # HTML输出：K着色为主题色并加粗大写
            return f"{number_part}<span style='color: var(--statistics-primary); font-weight: bold;'>K</span>"
        else:
            # 控制台输出：纯文本，K大写
            return f"{number_part}{k_suffix}"
    else:
        # 小于10000，直接显示
        if isinstance(num, float):
            return f"{num:.1f}" if num != int(num) else str(int(num))
        else:
            return str(num)


def _normalize_prompt_cache_tokens(prompt_tokens: int, hit_tokens: int, miss_tokens: int) -> tuple[int, int]:
    """将 provider 返回的 prompt cache token 统计规范化为可聚合值。"""

    normalized_hit_tokens = max(hit_tokens, 0)
    normalized_miss_tokens = max(miss_tokens, 0)
    if normalized_miss_tokens == 0 and normalized_hit_tokens > 0:
        normalized_miss_tokens = max(prompt_tokens - normalized_hit_tokens, 0)
    if normalized_hit_tokens + normalized_miss_tokens == 0 and prompt_tokens > 0:
        normalized_miss_tokens = prompt_tokens
    return normalized_hit_tokens, normalized_miss_tokens


def _format_cache_hit_rate(hit_tokens: int, miss_tokens: int) -> str:
    total_cache_tokens = hit_tokens + miss_tokens
    if total_cache_tokens <= 0:
        return "N/A"
    return f"{hit_tokens / total_cache_tokens * 100:.2f}%"


def _json_for_html_script(value: object) -> str:
    json_text = json.dumps(value, ensure_ascii=False)
    return (
        json_text.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _build_llm_owner_costs(costs_by_type: defaultdict[str, float]) -> dict[str, float]:
    """按 LLM 调用来源聚合花费，区分本体与各插件。"""

    owner_costs: defaultdict[str, float] = defaultdict(float)
    for request_type, cost in costs_by_type.items():
        normalized_request_type = str(request_type or "").strip()
        if normalized_request_type.startswith("plugin."):
            plugin_id = normalized_request_type.removeprefix("plugin.").strip()
            if plugin_id.endswith(".asr"):
                plugin_id = plugin_id.removesuffix(".asr").strip()
            owner_label = f"插件 {plugin_id}" if plugin_id else "插件（未知）"
        else:
            owner_label = "本体"
        owner_costs[owner_label] += float(cost or 0.0)

    return {
        owner_label: owner_costs[owner_label]
        for owner_label in sorted(owner_costs.keys(), key=lambda label: (label != "本体", label))
        if owner_costs[owner_label] > 0
    }
