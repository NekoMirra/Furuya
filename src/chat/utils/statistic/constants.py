"""统计任务常量与类型定义。"""

from __future__ import annotations

from collections import defaultdict

from typing_extensions import TypedDict

STATISTICS_REPORT_PATH_ENV = "MAIBOT_STATISTICS_REPORT_PATH"
DEFAULT_STATISTICS_REPORT_PATH = "maibot_statistics.html"

class StatPeriodData(TypedDict):
    total_requests: int
    total_cost: float
    requests_by_type: defaultdict[str, int]
    requests_by_user: defaultdict[str, int]
    requests_by_model: defaultdict[str, int]
    requests_by_module: defaultdict[str, int]
    in_tokens_by_type: defaultdict[str, int]
    in_tokens_by_user: defaultdict[str, int]
    in_tokens_by_model: defaultdict[str, int]
    in_tokens_by_module: defaultdict[str, int]
    out_tokens_by_type: defaultdict[str, int]
    out_tokens_by_user: defaultdict[str, int]
    out_tokens_by_model: defaultdict[str, int]
    out_tokens_by_module: defaultdict[str, int]
    tokens_by_type: defaultdict[str, int]
    tokens_by_user: defaultdict[str, int]
    tokens_by_model: defaultdict[str, int]
    tokens_by_module: defaultdict[str, int]
    costs_by_type: defaultdict[str, float]
    costs_by_user: defaultdict[str, float]
    costs_by_model: defaultdict[str, float]
    costs_by_module: defaultdict[str, float]
    costs_by_chat: defaultdict[str, float]
    cache_hit_tokens: int
    cache_miss_tokens: int
    cache_hit_tokens_by_type: defaultdict[str, int]
    cache_hit_tokens_by_user: defaultdict[str, int]
    cache_hit_tokens_by_model: defaultdict[str, int]
    cache_hit_tokens_by_module: defaultdict[str, int]
    cache_miss_tokens_by_type: defaultdict[str, int]
    cache_miss_tokens_by_user: defaultdict[str, int]
    cache_miss_tokens_by_model: defaultdict[str, int]
    cache_miss_tokens_by_module: defaultdict[str, int]
    time_costs_by_type: defaultdict[str, list[float]]
    time_costs_by_user: defaultdict[str, list[float]]
    time_costs_by_model: defaultdict[str, list[float]]
    time_costs_by_module: defaultdict[str, list[float]]
    avg_time_costs_by_type: defaultdict[str, float]
    avg_time_costs_by_user: defaultdict[str, float]
    avg_time_costs_by_model: defaultdict[str, float]
    avg_time_costs_by_module: defaultdict[str, float]
    std_time_costs_by_type: defaultdict[str, float]
    std_time_costs_by_user: defaultdict[str, float]
    std_time_costs_by_model: defaultdict[str, float]
    std_time_costs_by_module: defaultdict[str, float]
    online_time: float
    total_messages: int
    messages_by_chat: defaultdict[str, int]
    total_replies: int


StatPeriodMapping = dict[str, StatPeriodData]

# 统计数据的键
TOTAL_REQ_CNT = "total_requests"
TOTAL_COST = "total_cost"
REQ_CNT_BY_TYPE = "requests_by_type"
REQ_CNT_BY_USER = "requests_by_user"
REQ_CNT_BY_MODEL = "requests_by_model"
REQ_CNT_BY_MODULE = "requests_by_module"
IN_TOK_BY_TYPE = "in_tokens_by_type"
IN_TOK_BY_USER = "in_tokens_by_user"
IN_TOK_BY_MODEL = "in_tokens_by_model"
IN_TOK_BY_MODULE = "in_tokens_by_module"
OUT_TOK_BY_TYPE = "out_tokens_by_type"
OUT_TOK_BY_USER = "out_tokens_by_user"
OUT_TOK_BY_MODEL = "out_tokens_by_model"
OUT_TOK_BY_MODULE = "out_tokens_by_module"
TOTAL_TOK_BY_TYPE = "tokens_by_type"
TOTAL_TOK_BY_USER = "tokens_by_user"
TOTAL_TOK_BY_MODEL = "tokens_by_model"
TOTAL_TOK_BY_MODULE = "tokens_by_module"
COST_BY_TYPE = "costs_by_type"
COST_BY_USER = "costs_by_user"
COST_BY_MODEL = "costs_by_model"
COST_BY_MODULE = "costs_by_module"
COST_BY_CHAT = "costs_by_chat"
GLOBAL_COST_SESSION_KEY = "__global__"
CACHE_HIT_TOK = "cache_hit_tokens"
CACHE_MISS_TOK = "cache_miss_tokens"
CACHE_HIT_TOK_BY_TYPE = "cache_hit_tokens_by_type"
CACHE_HIT_TOK_BY_USER = "cache_hit_tokens_by_user"
CACHE_HIT_TOK_BY_MODEL = "cache_hit_tokens_by_model"
CACHE_HIT_TOK_BY_MODULE = "cache_hit_tokens_by_module"
CACHE_MISS_TOK_BY_TYPE = "cache_miss_tokens_by_type"
CACHE_MISS_TOK_BY_USER = "cache_miss_tokens_by_user"
CACHE_MISS_TOK_BY_MODEL = "cache_miss_tokens_by_model"
CACHE_MISS_TOK_BY_MODULE = "cache_miss_tokens_by_module"
TIME_COST_BY_TYPE = "time_costs_by_type"
TIME_COST_BY_USER = "time_costs_by_user"
TIME_COST_BY_MODEL = "time_costs_by_model"
TIME_COST_BY_MODULE = "time_costs_by_module"
AVG_TIME_COST_BY_TYPE = "avg_time_costs_by_type"
AVG_TIME_COST_BY_USER = "avg_time_costs_by_user"
AVG_TIME_COST_BY_MODEL = "avg_time_costs_by_model"
AVG_TIME_COST_BY_MODULE = "avg_time_costs_by_module"
STD_TIME_COST_BY_TYPE = "std_time_costs_by_type"
STD_TIME_COST_BY_USER = "std_time_costs_by_user"
STD_TIME_COST_BY_MODEL = "std_time_costs_by_model"
STD_TIME_COST_BY_MODULE = "std_time_costs_by_module"
ONLINE_TIME = "online_time"
TOTAL_MSG_CNT = "total_messages"
MSG_CNT_BY_CHAT = "messages_by_chat"
TOTAL_REPLY_CNT = "total_replies"
