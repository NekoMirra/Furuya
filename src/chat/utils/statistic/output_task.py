"""统计输出任务核心逻辑。"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from typing import cast
import asyncio
import concurrent.futures
import math

from src.common.logger import get_logger
from src.manager.async_task_manager import AsyncTask

from .constants import (
    AVG_TIME_COST_BY_MODEL,
    AVG_TIME_COST_BY_MODULE,
    AVG_TIME_COST_BY_TYPE,
    AVG_TIME_COST_BY_USER,
    CACHE_HIT_TOK,
    CACHE_HIT_TOK_BY_MODEL,
    CACHE_HIT_TOK_BY_MODULE,
    CACHE_HIT_TOK_BY_TYPE,
    CACHE_HIT_TOK_BY_USER,
    CACHE_MISS_TOK,
    CACHE_MISS_TOK_BY_MODEL,
    CACHE_MISS_TOK_BY_MODULE,
    CACHE_MISS_TOK_BY_TYPE,
    CACHE_MISS_TOK_BY_USER,
    COST_BY_CHAT,
    COST_BY_MODEL,
    COST_BY_MODULE,
    COST_BY_TYPE,
    COST_BY_USER,
    GLOBAL_COST_SESSION_KEY,
    IN_TOK_BY_MODEL,
    IN_TOK_BY_MODULE,
    IN_TOK_BY_TYPE,
    IN_TOK_BY_USER,
    MSG_CNT_BY_CHAT,
    ONLINE_TIME,
    OUT_TOK_BY_MODEL,
    OUT_TOK_BY_MODULE,
    OUT_TOK_BY_TYPE,
    OUT_TOK_BY_USER,
    REQ_CNT_BY_MODEL,
    REQ_CNT_BY_MODULE,
    REQ_CNT_BY_TYPE,
    REQ_CNT_BY_USER,
    STD_TIME_COST_BY_MODEL,
    STD_TIME_COST_BY_MODULE,
    STD_TIME_COST_BY_TYPE,
    STD_TIME_COST_BY_USER,
    TIME_COST_BY_MODEL,
    TIME_COST_BY_MODULE,
    TIME_COST_BY_TYPE,
    TIME_COST_BY_USER,
    TOTAL_COST,
    TOTAL_MSG_CNT,
    TOTAL_REPLY_CNT,
    TOTAL_REQ_CNT,
    TOTAL_TOK_BY_MODEL,
    TOTAL_TOK_BY_MODULE,
    TOTAL_TOK_BY_TYPE,
    TOTAL_TOK_BY_USER,
    StatPeriodData,
    StatPeriodMapping,
)
from .formatters import (
    _format_cache_hit_rate,
    _format_large_number,
    _format_online_time,
    _normalize_prompt_cache_tokens,
)
from .report import StatisticReportMixin
from .service_proxy import (
    _resolve_statistics_report_path,
    count_tool_records_since,
    fetch_message_count_by_chat_since,
    fetch_model_usage_since,
    fetch_online_time_since,
    get_earliest_statistics_time,
    local_storage,
    refresh_dashboard_statistics_cache,
    refresh_statistics_aggregates,
)

logger = get_logger("maibot_statistic")

class StatisticOutputTask(StatisticReportMixin, AsyncTask):
    """统计输出任务"""

    SEP_LINE = "-" * 84
    RUN_INTERVAL_SECONDS = 15 * 60

    def __init__(self, record_file_path: str | None = None):
        # 启动后立即运行，之后每15分钟输出一次统计数据
        super().__init__(
            task_name="Statistics Data Output Task",
            wait_before_start=0,
            run_interval=self.RUN_INTERVAL_SECONDS,
        )

        self.name_mapping: dict[str, tuple[str, float]] = {}
        """
            联系人/群聊名称映射 {聊天ID: (联系人/群聊名称, 记录时间（timestamp）)}
            注：设计记录时间的目的是方便更新名称，使联系人/群聊名称保持最新
        """

        self.record_file_path: str = _resolve_statistics_report_path(record_file_path)
        """
        记录文件路径
        """

        now = datetime.now()
        if "deploy_time" in local_storage:
            # 如果存在部署时间，则使用该时间作为全量统计的起始时间
            deploy_time = datetime.fromtimestamp(self._to_float_timestamp(local_storage["deploy_time"]))
        else:
            # 否则，使用最大时间范围，并记录部署时间为当前时间
            deploy_time = datetime(2000, 1, 1)
            local_storage["deploy_time"] = now.timestamp()

        self._deploy_time = deploy_time
        self._all_time_start_resolved = False
        self.all_time_start_time = deploy_time

        self.stat_period: list[tuple[str, timedelta, str]] = [
            ("all_time", now - self.all_time_start_time, "自部署以来"),  # 必须保留"all_time"
            ("last_30_days", timedelta(days=30), "近30天"),
            ("last_7_days", timedelta(days=7), "近7天"),
            ("last_3_days", timedelta(days=3), "近3天"),
            ("last_24_hours", timedelta(days=1), "近1天"),
            ("last_3_hours", timedelta(hours=3), "近3小时"),
            ("last_hour", timedelta(hours=1), "近1小时"),
            ("last_15_minutes", timedelta(minutes=15), "近15分钟"),
        ]
        """
        统计时间段 [(统计名称, 统计时间段, 统计描述), ...]
        """


    def _ensure_all_time_start_time(self, now: datetime) -> None:
        """首次输出统计前再查询真实最早统计时间。"""

        if self._all_time_start_resolved:
            return

        self.all_time_start_time = get_earliest_statistics_time(self._deploy_time)
        self.stat_period = [item for item in self.stat_period if item[0] != "all_time"]
        self.stat_period.insert(0, ("all_time", now - self.all_time_start_time, "自部署以来"))
        self._all_time_start_resolved = True


    def _statistic_console_output(self, stats: StatPeriodMapping, now: datetime) -> None:
        """
        输出统计数据到控制台
        :param stats: 统计数据
        :param now: 基准当前时间
        """
        # 输出最近一小时的统计数据

        output = [
            self.SEP_LINE,
            f"  最近1小时的统计数据  (自{now.strftime('%Y-%m-%d %H:%M:%S')}开始，详细信息见文件：{self.record_file_path})",
            self.SEP_LINE,
            self._format_total_stat(stats["last_hour"]),
            "",
            self._format_model_classified_stat(stats["last_hour"]),
            "",
            self._format_module_classified_stat(stats["last_hour"]),
            "",
            self._format_chat_stat(stats["last_hour"]),
            self.SEP_LINE,
            "",
        ]

        logger.info("\n" + "\n".join(output))

    async def run(self):
        try:
            now = datetime.now()
            self._ensure_all_time_start_time(now)

            # 使用线程池并行执行耗时操作
            loop = asyncio.get_event_loop()

            # 在线程池中并行执行数据收集和之前的HTML生成（如果存在）
            with concurrent.futures.ThreadPoolExecutor() as executor:
                logger.info("正在收集统计数据...")

                await loop.run_in_executor(executor, refresh_statistics_aggregates)

                # 数据收集任务
                collect_task = loop.run_in_executor(executor, self._collect_all_statistics, now)

                # 等待数据收集完成
                stats = await collect_task
                try:
                    await refresh_dashboard_statistics_cache()
                except Exception as e:
                    logger.warning("刷新 WebUI 统计缓存失败，将继续生成 HTML 报告: {e}", e=e)
                logger.info("统计数据收集完成")

                # 并行执行控制台输出和HTML报告生成
                console_task = loop.run_in_executor(executor, self._statistic_console_output, stats, now)
                html_task = loop.run_in_executor(executor, self._generate_html_report, stats, now)

                # 等待两个输出任务完成
                await asyncio.gather(console_task, html_task)

            logger.info("统计数据输出完成")
        except Exception as e:
            logger.exception("输出统计数据过程中发生异常，错误信息：{e}", e=e)

    async def run_async_background(self):
        """
        备选方案：完全异步后台运行统计输出
        使用此方法可以让统计任务完全非阻塞
        """

        async def _async_collect_and_output():
            try:
                import concurrent.futures

                now = datetime.now()
                self._ensure_all_time_start_time(now)
                loop = asyncio.get_event_loop()

                with concurrent.futures.ThreadPoolExecutor() as executor:
                    logger.info("正在后台收集统计数据...")

                    stats = await loop.run_in_executor(executor, self._collect_all_statistics, now)
                    try:
                        await refresh_dashboard_statistics_cache()
                    except Exception as e:
                        logger.warning("刷新 WebUI 统计缓存失败，将继续生成 HTML 报告: {e}", e=e)
                    logger.info("统计数据收集完成")

                    # 创建并发的输出任务
                    output_tasks = [
                        loop.run_in_executor(executor, self._statistic_console_output, stats, now),
                        loop.run_in_executor(executor, self._generate_html_report, stats, now),
                    ]

                    # 等待所有输出任务完成
                    await asyncio.gather(*output_tasks)

                logger.info("统计数据后台输出完成")
            except Exception as e:
                logger.exception("后台统计数据输出过程中发生异常：{e}", e=e)

        # 创建后台任务，立即返回
        asyncio.create_task(_async_collect_and_output())

    # -- 以下为统计数据收集方法 --

    @staticmethod
    def _build_stat_period_data() -> StatPeriodData:
        time_costs_by_type: defaultdict[str, list[float]] = defaultdict(list)
        time_costs_by_user: defaultdict[str, list[float]] = defaultdict(list)
        time_costs_by_model: defaultdict[str, list[float]] = defaultdict(list)
        time_costs_by_module: defaultdict[str, list[float]] = defaultdict(list)
        avg_time_costs_by_type: defaultdict[str, float] = defaultdict(float)
        avg_time_costs_by_user: defaultdict[str, float] = defaultdict(float)
        avg_time_costs_by_model: defaultdict[str, float] = defaultdict(float)
        avg_time_costs_by_module: defaultdict[str, float] = defaultdict(float)
        std_time_costs_by_type: defaultdict[str, float] = defaultdict(float)
        std_time_costs_by_user: defaultdict[str, float] = defaultdict(float)
        std_time_costs_by_model: defaultdict[str, float] = defaultdict(float)
        std_time_costs_by_module: defaultdict[str, float] = defaultdict(float)

        return {
            TOTAL_REQ_CNT: 0,
            REQ_CNT_BY_TYPE: defaultdict(int),
            REQ_CNT_BY_USER: defaultdict(int),
            REQ_CNT_BY_MODEL: defaultdict(int),
            REQ_CNT_BY_MODULE: defaultdict(int),
            IN_TOK_BY_TYPE: defaultdict(int),
            IN_TOK_BY_USER: defaultdict(int),
            IN_TOK_BY_MODEL: defaultdict(int),
            IN_TOK_BY_MODULE: defaultdict(int),
            OUT_TOK_BY_TYPE: defaultdict(int),
            OUT_TOK_BY_USER: defaultdict(int),
            OUT_TOK_BY_MODEL: defaultdict(int),
            OUT_TOK_BY_MODULE: defaultdict(int),
            TOTAL_TOK_BY_TYPE: defaultdict(int),
            TOTAL_TOK_BY_USER: defaultdict(int),
            TOTAL_TOK_BY_MODEL: defaultdict(int),
            TOTAL_TOK_BY_MODULE: defaultdict(int),
            TOTAL_COST: 0.0,
            COST_BY_TYPE: defaultdict(float),
            COST_BY_USER: defaultdict(float),
            COST_BY_MODEL: defaultdict(float),
            COST_BY_MODULE: defaultdict(float),
            COST_BY_CHAT: defaultdict(float),
            CACHE_HIT_TOK: 0,
            CACHE_MISS_TOK: 0,
            CACHE_HIT_TOK_BY_TYPE: defaultdict(int),
            CACHE_HIT_TOK_BY_USER: defaultdict(int),
            CACHE_HIT_TOK_BY_MODEL: defaultdict(int),
            CACHE_HIT_TOK_BY_MODULE: defaultdict(int),
            CACHE_MISS_TOK_BY_TYPE: defaultdict(int),
            CACHE_MISS_TOK_BY_USER: defaultdict(int),
            CACHE_MISS_TOK_BY_MODEL: defaultdict(int),
            CACHE_MISS_TOK_BY_MODULE: defaultdict(int),
            TIME_COST_BY_TYPE: time_costs_by_type,
            TIME_COST_BY_USER: time_costs_by_user,
            TIME_COST_BY_MODEL: time_costs_by_model,
            TIME_COST_BY_MODULE: time_costs_by_module,
            AVG_TIME_COST_BY_TYPE: avg_time_costs_by_type,
            AVG_TIME_COST_BY_USER: avg_time_costs_by_user,
            AVG_TIME_COST_BY_MODEL: avg_time_costs_by_model,
            AVG_TIME_COST_BY_MODULE: avg_time_costs_by_module,
            STD_TIME_COST_BY_TYPE: std_time_costs_by_type,
            STD_TIME_COST_BY_USER: std_time_costs_by_user,
            STD_TIME_COST_BY_MODEL: std_time_costs_by_model,
            STD_TIME_COST_BY_MODULE: std_time_costs_by_module,
            ONLINE_TIME: 0.0,
            TOTAL_MSG_CNT: 0,
            MSG_CNT_BY_CHAT: defaultdict(int),
            TOTAL_REPLY_CNT: 0,
        }

    @staticmethod
    def _add_int_stat(stats_period: StatPeriodData, key: str, amount: int) -> None:
        stats_period[key] = cast(int, stats_period.get(key, 0)) + amount

    @staticmethod
    def _add_float_stat(stats_period: StatPeriodData, key: str, amount: float) -> None:
        stats_period[key] = cast(float, stats_period.get(key, 0.0)) + amount

    @staticmethod
    def _add_defaultdict_int(stats_period: StatPeriodData, key: str, subkey: str, amount: int) -> None:
        counter = cast(defaultdict[str, int], stats_period[key])
        counter[subkey] += amount

    @staticmethod
    def _add_defaultdict_float(stats_period: StatPeriodData, key: str, subkey: str, amount: float) -> None:
        counter = cast(defaultdict[str, float], stats_period[key])
        counter[subkey] += amount

    @staticmethod
    def _append_defaultdict_list(stats_period: StatPeriodData, key: str, subkey: str, value: float) -> None:
        counter = cast(defaultdict[str, list[float]], stats_period[key])
        counter[subkey].append(value)

    @staticmethod
    def _collect_model_request_for_period(collect_period: list[tuple[str, datetime]]) -> StatPeriodMapping:
        """
        收集指定时间段的LLM请求统计数据

        :param collect_period: 统计时间段
        """
        if not collect_period:
            return {}

        # 排序-按照时间段开始时间降序排列（最晚的时间段在前）
        collect_period.sort(key=lambda x: x[1], reverse=True)

        stats: StatPeriodMapping = {
            period_key: StatisticOutputTask._build_stat_period_data() for period_key, _ in collect_period
        }

        # 以最早的时间戳为起始时间获取记录
        # Assuming LLMUsage.timestamp is a DateTimeField
        query_start_time = collect_period[-1][1]
        records = fetch_model_usage_since(query_start_time)
        for record in records:
            record_timestamp = cast(datetime, record["timestamp"])
            for idx, (_, period_start) in enumerate(collect_period):
                if record_timestamp >= period_start:
                    for period_key, _ in collect_period[idx:]:
                        StatisticOutputTask._add_int_stat(stats[period_key], TOTAL_REQ_CNT, 1)

                        request_type = cast(str | None, record["request_type"]) or "unknown"
                        user_id = cast(str | None, record["model_api_provider_name"]) or "unknown"
                        model_assign_name = cast(str | None, record["model_assign_name"])
                        model_name = model_assign_name or cast(str | None, record["model_name"]) or "unknown"
                        session_id = str(record.get("session_id") or "").strip()
                        chat_cost_key = session_id if session_id else GLOBAL_COST_SESSION_KEY

                        # 提取模块名：如果请求类型包含"."，取第一个"."之前的部分
                        module_name = request_type.split(".")[0] if "." in request_type else request_type

                        StatisticOutputTask._add_defaultdict_int(stats[period_key], REQ_CNT_BY_TYPE, request_type, 1)
                        StatisticOutputTask._add_defaultdict_int(stats[period_key], REQ_CNT_BY_USER, user_id, 1)
                        StatisticOutputTask._add_defaultdict_int(stats[period_key], REQ_CNT_BY_MODEL, model_name, 1)
                        StatisticOutputTask._add_defaultdict_int(stats[period_key], REQ_CNT_BY_MODULE, module_name, 1)

                        prompt_tokens = cast(int | None, record["prompt_tokens"]) or 0
                        completion_tokens = cast(int | None, record["completion_tokens"]) or 0
                        total_tokens = prompt_tokens + completion_tokens
                        prompt_cache_enabled = bool(record.get("prompt_cache_enabled"))
                        prompt_cache_hit_tokens = 0
                        prompt_cache_miss_tokens = 0
                        if prompt_cache_enabled:
                            prompt_cache_hit_tokens, prompt_cache_miss_tokens = _normalize_prompt_cache_tokens(
                                prompt_tokens=prompt_tokens,
                                hit_tokens=cast(int | None, record.get("prompt_cache_hit_tokens")) or 0,
                                miss_tokens=cast(int | None, record.get("prompt_cache_miss_tokens")) or 0,
                            )

                        StatisticOutputTask._add_defaultdict_int(
                            stats[period_key], IN_TOK_BY_TYPE, request_type, prompt_tokens
                        )
                        StatisticOutputTask._add_defaultdict_int(
                            stats[period_key], IN_TOK_BY_USER, user_id, prompt_tokens
                        )
                        StatisticOutputTask._add_defaultdict_int(
                            stats[period_key], IN_TOK_BY_MODEL, model_name, prompt_tokens
                        )
                        StatisticOutputTask._add_defaultdict_int(
                            stats[period_key], IN_TOK_BY_MODULE, module_name, prompt_tokens
                        )

                        StatisticOutputTask._add_defaultdict_int(
                            stats[period_key], OUT_TOK_BY_TYPE, request_type, completion_tokens
                        )
                        StatisticOutputTask._add_defaultdict_int(
                            stats[period_key], OUT_TOK_BY_USER, user_id, completion_tokens
                        )
                        StatisticOutputTask._add_defaultdict_int(
                            stats[period_key], OUT_TOK_BY_MODEL, model_name, completion_tokens
                        )
                        StatisticOutputTask._add_defaultdict_int(
                            stats[period_key], OUT_TOK_BY_MODULE, module_name, completion_tokens
                        )

                        StatisticOutputTask._add_defaultdict_int(
                            stats[period_key], TOTAL_TOK_BY_TYPE, request_type, total_tokens
                        )
                        StatisticOutputTask._add_defaultdict_int(
                            stats[period_key], TOTAL_TOK_BY_USER, user_id, total_tokens
                        )
                        StatisticOutputTask._add_defaultdict_int(
                            stats[period_key], TOTAL_TOK_BY_MODEL, model_name, total_tokens
                        )
                        StatisticOutputTask._add_defaultdict_int(
                            stats[period_key], TOTAL_TOK_BY_MODULE, module_name, total_tokens
                        )

                        StatisticOutputTask._add_int_stat(stats[period_key], CACHE_HIT_TOK, prompt_cache_hit_tokens)
                        StatisticOutputTask._add_int_stat(stats[period_key], CACHE_MISS_TOK, prompt_cache_miss_tokens)
                        StatisticOutputTask._add_defaultdict_int(
                            stats[period_key], CACHE_HIT_TOK_BY_TYPE, request_type, prompt_cache_hit_tokens
                        )
                        StatisticOutputTask._add_defaultdict_int(
                            stats[period_key], CACHE_HIT_TOK_BY_USER, user_id, prompt_cache_hit_tokens
                        )
                        StatisticOutputTask._add_defaultdict_int(
                            stats[period_key], CACHE_HIT_TOK_BY_MODEL, model_name, prompt_cache_hit_tokens
                        )
                        StatisticOutputTask._add_defaultdict_int(
                            stats[period_key], CACHE_HIT_TOK_BY_MODULE, module_name, prompt_cache_hit_tokens
                        )
                        StatisticOutputTask._add_defaultdict_int(
                            stats[period_key], CACHE_MISS_TOK_BY_TYPE, request_type, prompt_cache_miss_tokens
                        )
                        StatisticOutputTask._add_defaultdict_int(
                            stats[period_key], CACHE_MISS_TOK_BY_USER, user_id, prompt_cache_miss_tokens
                        )
                        StatisticOutputTask._add_defaultdict_int(
                            stats[period_key], CACHE_MISS_TOK_BY_MODEL, model_name, prompt_cache_miss_tokens
                        )
                        StatisticOutputTask._add_defaultdict_int(
                            stats[period_key], CACHE_MISS_TOK_BY_MODULE, module_name, prompt_cache_miss_tokens
                        )

                        cost = cast(float | None, record["cost"]) or 0.0
                        StatisticOutputTask._add_float_stat(stats[period_key], TOTAL_COST, cost)
                        StatisticOutputTask._add_defaultdict_float(stats[period_key], COST_BY_TYPE, request_type, cost)
                        StatisticOutputTask._add_defaultdict_float(stats[period_key], COST_BY_USER, user_id, cost)
                        StatisticOutputTask._add_defaultdict_float(stats[period_key], COST_BY_MODEL, model_name, cost)
                        StatisticOutputTask._add_defaultdict_float(stats[period_key], COST_BY_MODULE, module_name, cost)
                        StatisticOutputTask._add_defaultdict_float(stats[period_key], COST_BY_CHAT, chat_cost_key, cost)

                        # 收集time_cost数据
                        time_cost = cast(float | None, record["time_cost"]) or 0.0
                        if time_cost > 0:  # 只记录有效的time_cost
                            StatisticOutputTask._append_defaultdict_list(
                                stats[period_key], TIME_COST_BY_TYPE, request_type, time_cost
                            )
                            StatisticOutputTask._append_defaultdict_list(
                                stats[period_key], TIME_COST_BY_USER, user_id, time_cost
                            )
                            StatisticOutputTask._append_defaultdict_list(
                                stats[period_key], TIME_COST_BY_MODEL, model_name, time_cost
                            )
                            StatisticOutputTask._append_defaultdict_list(
                                stats[period_key], TIME_COST_BY_MODULE, module_name, time_cost
                            )
                    break

        # 计算平均耗时和标准差
        for period_key in stats:
            for category in [REQ_CNT_BY_TYPE, REQ_CNT_BY_USER, REQ_CNT_BY_MODEL, REQ_CNT_BY_MODULE]:
                time_cost_key = f"time_costs_by_{category.split('_')[-1]}"
                avg_key = f"avg_time_costs_by_{category.split('_')[-1]}"
                std_key = f"std_time_costs_by_{category.split('_')[-1]}"

                category_data = cast(dict[str, int], stats[period_key].get(category, {}))
                time_cost_data = cast(dict[str, list[float]], stats[period_key].get(time_cost_key, {}))
                avg_cost_data = cast(dict[str, float], stats[period_key].get(avg_key, {}))
                std_cost_data = cast(dict[str, float], stats[period_key].get(std_key, {}))

                for item_name in category_data:
                    time_costs = time_cost_data.get(item_name, [])
                    if time_costs:
                        # 计算平均耗时
                        avg_time_cost = sum(time_costs) / len(time_costs)
                        avg_cost_data[item_name] = round(avg_time_cost, 3)

                        # 计算标准差
                        if len(time_costs) > 1:
                            variance = sum((x - avg_time_cost) ** 2 for x in time_costs) / len(time_costs)
                            std_time_cost = variance**0.5
                            std_cost_data[item_name] = round(std_time_cost, 3)
                        else:
                            std_cost_data[item_name] = 0.0
                    else:
                        avg_cost_data[item_name] = 0.0
                        std_cost_data[item_name] = 0.0

                stats[period_key][avg_key] = avg_cost_data
                stats[period_key][std_key] = std_cost_data

        return stats

    @staticmethod
    def _collect_online_time_for_period(
        collect_period: list[tuple[str, datetime]],
        now: datetime,
    ) -> dict[str, dict[str, float]]:
        """
        收集指定时间段的在线时间统计数据

        :param collect_period: 统计时间段
        """
        if not collect_period:
            return {}

        collect_period.sort(key=lambda x: x[1], reverse=True)

        stats = {
            period_key: {
                ONLINE_TIME: 0.0,
            }
            for period_key, _ in collect_period
        }

        query_start_time = collect_period[-1][1]
        # Assuming OnlineTime.end_timestamp is a DateTimeField
        records = fetch_online_time_since(query_start_time)
        for record_start_timestamp, record_end_timestamp in records:
            for idx, (_, period_boundary_start) in enumerate(collect_period):
                if record_end_timestamp >= period_boundary_start:
                    # Calculate effective end time for this record in relation to 'now'
                    effective_end_time = min(record_end_timestamp, now)

                    for period_key, current_period_start_time in collect_period[idx:]:
                        # Determine the portion of the record that falls within this specific statistical period
                        overlap_start = max(record_start_timestamp, current_period_start_time)
                        overlap_end = effective_end_time  # Already capped by 'now' and record's own end

                        if overlap_end > overlap_start:
                            stats[period_key][ONLINE_TIME] += (overlap_end - overlap_start).total_seconds()
                    break
        return stats

    def _collect_message_count_for_period(
        self,
        collect_period: list[tuple[str, datetime]],
    ) -> dict[str, dict[str, object]]:
        """
        收集指定时间段的消息统计数据

        :param collect_period: 统计时间段
        """
        if not collect_period:
            return {}

        collect_period.sort(key=lambda x: x[1], reverse=True)

        stats: dict[str, dict[str, object]] = {
            period_key: {
                TOTAL_MSG_CNT: 0,
                MSG_CNT_BY_CHAT: defaultdict(int),
                TOTAL_REPLY_CNT: 0,
            }
            for period_key, _ in collect_period
        }

        for period_key, period_start_dt in collect_period:
            for message_row in fetch_message_count_by_chat_since(period_start_dt):
                chat_id = cast(str, message_row["chat_id"])
                chat_name = cast(str, message_row["chat_name"])
                message_count = cast(int, message_row["message_count"])
                latest_timestamp = cast(datetime, message_row["latest_timestamp"])
                latest_time_ts = latest_timestamp.timestamp()

                try:
                    if chat_id in self.name_mapping:
                        if chat_name != self.name_mapping[chat_id][0] and latest_time_ts > self.name_mapping[chat_id][1]:
                            self.name_mapping[chat_id] = (chat_name, latest_time_ts)
                    else:
                        self.name_mapping[chat_id] = (chat_name, latest_time_ts)
                except (IndexError, TypeError) as e:
                    logger.warning("更新 name_mapping 时发生错误，chat_id: {chat_id}, 错误: {e}", chat_id=chat_id, e=e)
                    self.name_mapping[chat_id] = (chat_name, latest_time_ts)

                StatisticOutputTask._add_int_stat(stats[period_key], TOTAL_MSG_CNT, message_count)
                StatisticOutputTask._add_defaultdict_int(stats[period_key], MSG_CNT_BY_CHAT, chat_id, message_count)

        # 使用 ToolRecord 中的 reply 工具次数作为回复数基准
        try:
            for period_key, period_start_dt in collect_period:
                reply_count = count_tool_records_since(period_start_dt, "reply")
                StatisticOutputTask._add_int_stat(stats[period_key], TOTAL_REPLY_CNT, reply_count)
        except Exception as e:
            logger.warning("统计 reply 工具次数失败，将回复数视为 0，错误信息：{e}", e=e)

        return stats

    def _collect_all_statistics(self, now: datetime) -> StatPeriodMapping:
        """
        收集各时间段的统计数据
        :param now: 基准当前时间
        """

        last_all_time_stat: dict[str, object] | None = None

        try:
            if "last_full_statistics" in local_storage:
                # 如果存在上次完整统计数据，则使用该数据进行增量统计
                last_stat = cast(dict[str, object], local_storage["last_full_statistics"])

                # 修复 name_mapping 数据类型不匹配问题
                # JSON 中存储为列表，但代码期望为元组
                raw_name_mapping = cast(dict[str, object], last_stat["name_mapping"])
                self.name_mapping = {}
                for chat_id, value in raw_name_mapping.items():
                    if isinstance(value, list) and len(value) == 2:
                        # 将列表转换为元组
                        self.name_mapping[chat_id] = (value[0], value[1])
                    elif isinstance(value, tuple) and len(value) == 2:
                        # 已经是元组，直接使用
                        self.name_mapping[chat_id] = value
                    else:
                        # 数据格式不正确，跳过或使用默认值
                        logger.warning("name_mapping 中 chat_id {chat_id} 的数据格式不正确: {value}", chat_id=chat_id, value=value)
                        continue
                last_all_time_stat = cast(dict[str, object], last_stat["stat_data"])  # 上次完整统计的统计数据
                last_stat_timestamp = datetime.fromtimestamp(self._to_float_timestamp(last_stat["timestamp"]))
                self.stat_period = [
                    item for item in self.stat_period if item[0] != "all_time"
                ]  # 删除"所有时间"的统计时段
                self.stat_period.append(("all_time", now - last_stat_timestamp, "自部署以来的"))
        except Exception as e:
            logger.warning("加载上次完整统计数据失败，进行全量统计，错误信息：{e}", e=e)

        stat_start_timestamp = [(period[0], now - period[1]) for period in self.stat_period]

        stat = {item[0]: {} for item in self.stat_period}

        model_req_stat = self._collect_model_request_for_period(stat_start_timestamp)
        online_time_stat = self._collect_online_time_for_period(stat_start_timestamp, now)
        message_count_stat = self._collect_message_count_for_period(stat_start_timestamp)

        # 统计数据合并
        # 合并三类统计数据
        for period_key, _ in stat_start_timestamp:
            stat[period_key].update(model_req_stat[period_key])
            stat[period_key].update(online_time_stat[period_key])
            stat[period_key].update(message_count_stat[period_key])

        if last_all_time_stat:
            # 若存在上次完整统计数据，则将其与当前统计数据合并
            for key, val in last_all_time_stat.items():
                # 确保当前统计数据中存在该key
                if key not in stat["all_time"]:
                    continue

                if isinstance(val, dict):
                    # 是字典类型，则进行合并
                    for sub_key, sub_val in val.items():
                        # 普通的数值或字典合并
                        if sub_key in stat["all_time"][key]:
                            # 检查是否为嵌套的字典类型（如版本统计）
                            if isinstance(sub_val, dict) and isinstance(stat["all_time"][key][sub_key], dict):
                                # 合并嵌套字典
                                for nested_key, nested_val in sub_val.items():
                                    if nested_key in stat["all_time"][key][sub_key]:
                                        stat["all_time"][key][sub_key][nested_key] += nested_val
                                    else:
                                        stat["all_time"][key][sub_key][nested_key] = nested_val
                            else:
                                # 普通数值累加
                                stat["all_time"][key][sub_key] += sub_val
                        else:
                            stat["all_time"][key][sub_key] = sub_val
                else:
                    # 直接合并
                    stat["all_time"][key] += val

        self._refresh_all_time_duration_stats(stat["all_time"])

        # 更新上次完整统计数据的时间戳
        # 将所有defaultdict转换为普通dict以避免类型冲突
        clean_stat_data = self._convert_defaultdict_to_dict(stat["all_time"])
        self._drop_cached_time_cost_lists(clean_stat_data)

        # 将 name_mapping 中的元组转换为列表，因为JSON不支持元组
        json_safe_name_mapping = {}
        for chat_id, (chat_name, timestamp) in self.name_mapping.items():
            json_safe_name_mapping[chat_id] = [chat_name, timestamp]

        local_storage["last_full_statistics"] = {
            "name_mapping": json_safe_name_mapping,
            "stat_data": clean_stat_data,
            "timestamp": now.timestamp(),
        }

        return cast(StatPeriodMapping, stat)

    def _refresh_all_time_duration_stats(self, stat_data: StatPeriodData) -> None:
        """全量耗时均值/标准差从数据库现算，不依赖 local_store 中的原始耗时列表。"""
        duration_stats: dict[str, defaultdict[str, dict[str, float]]] = {
            "type": defaultdict(lambda: {"count": 0.0, "sum": 0.0, "sum_sq": 0.0}),
            "user": defaultdict(lambda: {"count": 0.0, "sum": 0.0, "sum_sq": 0.0}),
            "model": defaultdict(lambda: {"count": 0.0, "sum": 0.0, "sum_sq": 0.0}),
            "module": defaultdict(lambda: {"count": 0.0, "sum": 0.0, "sum_sq": 0.0}),
        }

        records = fetch_model_usage_since(self.all_time_start_time)
        for record in records:
            time_cost = cast(float | None, record["time_cost"]) or 0.0
            if time_cost <= 0:
                continue

            request_type = cast(str | None, record["request_type"]) or "unknown"
            user_id = cast(str | None, record["model_api_provider_name"]) or "unknown"
            model_assign_name = cast(str | None, record["model_assign_name"])
            model_name = model_assign_name or cast(str | None, record["model_name"]) or "unknown"
            module_name = request_type.split(".")[0] if "." in request_type else request_type

            for category, item_name in [
                ("type", request_type),
                ("user", user_id),
                ("model", model_name),
                ("module", module_name),
            ]:
                item_stats = duration_stats[category][item_name]
                item_stats["count"] += 1
                item_stats["sum"] += time_cost
                item_stats["sum_sq"] += time_cost * time_cost

        for category, avg_key, std_key in [
            ("type", AVG_TIME_COST_BY_TYPE, STD_TIME_COST_BY_TYPE),
            ("user", AVG_TIME_COST_BY_USER, STD_TIME_COST_BY_USER),
            ("model", AVG_TIME_COST_BY_MODEL, STD_TIME_COST_BY_MODEL),
            ("module", AVG_TIME_COST_BY_MODULE, STD_TIME_COST_BY_MODULE),
        ]:
            avg_data = cast(defaultdict[str, float], stat_data[avg_key])
            std_data = cast(defaultdict[str, float], stat_data[std_key])
            avg_data.clear()
            std_data.clear()

            for item_name, item_stats in duration_stats[category].items():
                count = item_stats["count"]
                if count <= 0:
                    continue
                avg_time_cost = item_stats["sum"] / count
                variance = max(item_stats["sum_sq"] / count - avg_time_cost * avg_time_cost, 0.0)
                avg_data[item_name] = round(avg_time_cost, 3)
                std_data[item_name] = round(variance**0.5, 3)

    @staticmethod
    def _drop_cached_time_cost_lists(stat_data: object) -> None:
        """不把原始耗时列表写入 local_store；需要时从数据库重新统计。"""
        if not isinstance(stat_data, dict):
            return

        for key in [TIME_COST_BY_TYPE, TIME_COST_BY_USER, TIME_COST_BY_MODEL, TIME_COST_BY_MODULE]:
            stat_data.pop(key, None)

    def _convert_defaultdict_to_dict(self, data: object) -> object:
        # sourcery skip: dict-comprehension, extract-duplicate-method, inline-immediately-returned-variable, merge-duplicate-blocks
        """递归转换defaultdict为普通dict"""
        if isinstance(data, defaultdict):
            # 转换defaultdict为普通dict
            result = {}
            for key, value in data.items():
                result[key] = self._convert_defaultdict_to_dict(value)
            return result
        elif isinstance(data, dict):
            # 递归处理普通dict
            result = {}
            for key, value in data.items():
                result[key] = self._convert_defaultdict_to_dict(value)
            return result
        else:
            # 其他类型直接返回
            return data

    @staticmethod
    def _to_float_timestamp(value: object) -> float:
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            try:
                return float(value)
            except ValueError:
                return 0.0
        return 0.0

