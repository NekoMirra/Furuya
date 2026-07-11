"""统计 HTML 报告与图表生成（StatisticOutputTask mixin）。"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
from typing import cast
import json

from src.common.logger import get_logger

from .constants import (
    AVG_TIME_COST_BY_MODEL,
    AVG_TIME_COST_BY_MODULE,
    AVG_TIME_COST_BY_TYPE,
    CACHE_HIT_TOK,
    CACHE_HIT_TOK_BY_MODEL,
    CACHE_HIT_TOK_BY_MODULE,
    CACHE_HIT_TOK_BY_TYPE,
    CACHE_MISS_TOK,
    CACHE_MISS_TOK_BY_MODEL,
    CACHE_MISS_TOK_BY_MODULE,
    CACHE_MISS_TOK_BY_TYPE,
    COST_BY_CHAT,
    COST_BY_MODEL,
    COST_BY_MODULE,
    COST_BY_TYPE,
    GLOBAL_COST_SESSION_KEY,
    IN_TOK_BY_MODEL,
    IN_TOK_BY_MODULE,
    IN_TOK_BY_TYPE,
    MSG_CNT_BY_CHAT,
    ONLINE_TIME,
    OUT_TOK_BY_MODEL,
    OUT_TOK_BY_MODULE,
    OUT_TOK_BY_TYPE,
    REQ_CNT_BY_MODEL,
    REQ_CNT_BY_MODULE,
    REQ_CNT_BY_TYPE,
    STD_TIME_COST_BY_MODEL,
    STD_TIME_COST_BY_MODULE,
    STD_TIME_COST_BY_TYPE,
    TOTAL_COST,
    TOTAL_MSG_CNT,
    TOTAL_REPLY_CNT,
    TOTAL_REQ_CNT,
    TOTAL_TOK_BY_MODEL,
    TOTAL_TOK_BY_MODULE,
    TOTAL_TOK_BY_TYPE,
    StatPeriodData,
    StatPeriodMapping,
)
from .formatters import (
    _build_llm_owner_costs,
    _format_cache_hit_rate,
    _format_large_number,
    _format_online_time,
    _json_for_html_script,
)
from .service_proxy import fetch_messages_since, fetch_model_usage_since, fetch_online_time_since

logger = get_logger("maibot_statistic")


class StatisticReportMixin:
    """HTML 报告、图表与指标趋势生成逻辑。"""

    def _format_total_stat(stats: StatPeriodData) -> str:
        """
        格式化总统计数据
        """
        # 计算总token数（从所有模型的token数中累加）
        total_tokens = sum(stats[TOTAL_TOK_BY_MODEL].values()) if stats[TOTAL_TOK_BY_MODEL] else 0
        cache_hit_tokens = cast(int, stats.get(CACHE_HIT_TOK, 0))
        cache_miss_tokens = cast(int, stats.get(CACHE_MISS_TOK, 0))

        # 计算花费/消息数量指标（每100条）
        cost_per_100_messages = (stats[TOTAL_COST] / stats[TOTAL_MSG_CNT] * 100) if stats[TOTAL_MSG_CNT] > 0 else 0.0

        # 计算花费/时间指标（花费/小时）
        online_hours = stats[ONLINE_TIME] / 3600.0 if stats[ONLINE_TIME] > 0 else 0.0
        cost_per_hour = stats[TOTAL_COST] / online_hours if online_hours > 0 else 0.0

        # 计算token/时间指标（token/小时）
        tokens_per_hour = (total_tokens / online_hours) if online_hours > 0 else 0.0

        # 计算花费/回复数量指标（每100条）
        total_replies = stats.get(TOTAL_REPLY_CNT, 0)
        cost_per_100_replies = (stats[TOTAL_COST] / total_replies * 100) if total_replies > 0 else 0.0

        # 计算花费/消息数量（排除自己回复）指标（每100条）
        total_messages_excluding_replies = stats[TOTAL_MSG_CNT] - total_replies
        cost_per_100_messages_excluding_replies = (
            (stats[TOTAL_COST] / total_messages_excluding_replies * 100)
            if total_messages_excluding_replies > 0
            else 0.0
        )

        output = [
            f"总在线时间: {_format_online_time(int(stats[ONLINE_TIME]))}",
            f"总消息数: {_format_large_number(stats[TOTAL_MSG_CNT])}",
            f"总回复数: {_format_large_number(total_replies)}",
            f"总请求数: {_format_large_number(stats[TOTAL_REQ_CNT])}",
            f"总Token数: {_format_large_number(total_tokens)}",
            f"Prompt缓存命中率: {_format_cache_hit_rate(cache_hit_tokens, cache_miss_tokens)}",
            f"Prompt缓存命中Token: {_format_large_number(cache_hit_tokens)}",
            f"总花费: {stats[TOTAL_COST]:.2f}¥",
            f"花费/消息数量: {cost_per_100_messages:.4f}¥/100条" if stats[TOTAL_MSG_CNT] > 0 else "花费/消息数量: N/A",
            f"花费/接受消息数量: {cost_per_100_messages_excluding_replies:.4f}¥/100条"
            if total_messages_excluding_replies > 0
            else "花费/消息数量(排除回复): N/A",
            f"花费/回复消息数量: {cost_per_100_replies:.4f}¥/100条" if total_replies > 0 else "花费/回复数量: N/A",
            f"花费/时间: {cost_per_hour:.2f}¥/小时" if online_hours > 0 else "花费/时间: N/A",
            f"Token/时间: {_format_large_number(tokens_per_hour)}/小时" if online_hours > 0 else "Token/时间: N/A",
            "",
        ]

        return "\n".join(output)

    @staticmethod
    def _format_model_classified_stat(stats: StatPeriodData) -> str:
        """
        格式化按模型分类的统计数据
        """
        if stats[TOTAL_REQ_CNT] <= 0:
            return ""
        data_fmt = "{:<32}  {:>10}  {:>12}  {:>12}  {:>12}  {:>9.2f}¥  {:>10.1f}  {:>10.1f}  {:>12}  {:>12}  {:>12}  {:>12}"

        total_replies = stats.get(TOTAL_REPLY_CNT, 0)

        output = [
            "按模型分类统计:",
            " 模型名称                          调用次数    输入Token     输出Token     Token总量     累计花费    平均耗时(秒)  标准差(秒)  每次回复平均调用次数  每次回复平均Token数  每次调用平均Token     缓存命中率",
        ]
        for model_name, count in sorted(stats[REQ_CNT_BY_MODEL].items()):
            name = f"{model_name[:29]}..." if len(model_name) > 32 else model_name
            in_tokens = stats[IN_TOK_BY_MODEL][model_name]
            out_tokens = stats[OUT_TOK_BY_MODEL][model_name]
            tokens = stats[TOTAL_TOK_BY_MODEL][model_name]
            cost = stats[COST_BY_MODEL][model_name]
            avg_time_cost = stats[AVG_TIME_COST_BY_MODEL][model_name]
            std_time_cost = stats[STD_TIME_COST_BY_MODEL][model_name]
            cache_hit_rate = _format_cache_hit_rate(
                stats[CACHE_HIT_TOK_BY_MODEL][model_name],
                stats[CACHE_MISS_TOK_BY_MODEL][model_name],
            )

            # 计算每次回复平均值
            avg_count_per_reply = count / total_replies if total_replies > 0 else 0.0
            avg_tokens_per_reply = tokens / total_replies if total_replies > 0 else 0.0

            # 计算每次调用平均token
            avg_tokens_per_call = tokens / count if count > 0 else 0.0

            # 格式化大数字
            formatted_count = _format_large_number(count)
            formatted_in_tokens = _format_large_number(in_tokens)
            formatted_out_tokens = _format_large_number(out_tokens)
            formatted_tokens = _format_large_number(tokens)
            formatted_avg_count = _format_large_number(avg_count_per_reply) if total_replies > 0 else "N/A"
            formatted_avg_tokens = _format_large_number(avg_tokens_per_reply) if total_replies > 0 else "N/A"
            formatted_avg_tokens_per_call = _format_large_number(avg_tokens_per_call) if count > 0 else "N/A"

            output.append(
                data_fmt.format(
                    name,
                    formatted_count,
                    formatted_in_tokens,
                    formatted_out_tokens,
                    formatted_tokens,
                    cost,
                    avg_time_cost,
                    std_time_cost,
                    formatted_avg_count,
                    formatted_avg_tokens,
                    formatted_avg_tokens_per_call,
                    cache_hit_rate,
                )
            )

        output.append("")
        return "\n".join(output)

    @staticmethod
    def _format_module_classified_stat(stats: StatPeriodData) -> str:
        """
        格式化按模块分类的统计数据
        """
        if stats[TOTAL_REQ_CNT] <= 0:
            return ""
        data_fmt = "{:<32}  {:>10}  {:>12}  {:>12}  {:>12}  {:>9.2f}¥  {:>10.1f}  {:>10.1f}  {:>12}  {:>12}  {:>12}  {:>12}"

        total_replies = stats.get(TOTAL_REPLY_CNT, 0)

        output = [
            "按模块分类统计:",
            " 模块名称                          调用次数    输入Token     输出Token     Token总量     累计花费    平均耗时(秒)  标准差(秒)  每次回复平均调用次数  每次回复平均Token数  每次调用平均Token     缓存命中率",
        ]
        for module_name, count in sorted(stats[REQ_CNT_BY_MODULE].items()):
            name = f"{module_name[:29]}..." if len(module_name) > 32 else module_name
            in_tokens = stats[IN_TOK_BY_MODULE][module_name]
            out_tokens = stats[OUT_TOK_BY_MODULE][module_name]
            tokens = stats[TOTAL_TOK_BY_MODULE][module_name]
            cost = stats[COST_BY_MODULE][module_name]
            avg_time_cost = stats[AVG_TIME_COST_BY_MODULE][module_name]
            std_time_cost = stats[STD_TIME_COST_BY_MODULE][module_name]
            cache_hit_rate = _format_cache_hit_rate(
                stats[CACHE_HIT_TOK_BY_MODULE][module_name],
                stats[CACHE_MISS_TOK_BY_MODULE][module_name],
            )

            # 计算每次回复平均值
            avg_count_per_reply = count / total_replies if total_replies > 0 else 0.0
            avg_tokens_per_reply = tokens / total_replies if total_replies > 0 else 0.0

            # 计算每次调用平均token
            avg_tokens_per_call = tokens / count if count > 0 else 0.0

            # 格式化大数字
            formatted_count = _format_large_number(count)
            formatted_in_tokens = _format_large_number(in_tokens)
            formatted_out_tokens = _format_large_number(out_tokens)
            formatted_tokens = _format_large_number(tokens)
            formatted_avg_count = _format_large_number(avg_count_per_reply) if total_replies > 0 else "N/A"
            formatted_avg_tokens = _format_large_number(avg_tokens_per_reply) if total_replies > 0 else "N/A"
            formatted_avg_tokens_per_call = _format_large_number(avg_tokens_per_call) if count > 0 else "N/A"

            output.append(
                data_fmt.format(
                    name,
                    formatted_count,
                    formatted_in_tokens,
                    formatted_out_tokens,
                    formatted_tokens,
                    cost,
                    avg_time_cost,
                    std_time_cost,
                    formatted_avg_count,
                    formatted_avg_tokens,
                    formatted_avg_tokens_per_call,
                    cache_hit_rate,
                )
            )

        output.append("")
        return "\n".join(output)

    def _format_chat_stat(self, stats: StatPeriodData) -> str:
        """
        格式化聊天统计数据
        """
        if stats[TOTAL_MSG_CNT] <= 0:
            return ""
        output = ["聊天消息统计:", " 联系人/群组名称                  消息数量"]
        for chat_id, count in sorted(stats[MSG_CNT_BY_CHAT].items()):
            try:
                chat_name = self.name_mapping.get(chat_id, ("未知聊天", 0))[0]
                formatted_count = _format_large_number(count)
                output.append(f"{chat_name[:32]:<32}  {formatted_count:>10}")
            except (IndexError, TypeError) as e:
                logger.warning("格式化聊天统计时发生错误，chat_id: {chat_id}, 错误: {e}", chat_id=chat_id, e=e)
                formatted_count = _format_large_number(count)
                output.append(f"{'未知聊天':<32}  {formatted_count:>10}")
        output.append("")
        return "\n".join(output)

    def _get_chat_display_name_from_id(self, chat_id: str) -> str:
        """从chat_id获取显示名称"""
        try:
            # 首先尝试从chat_stream获取真实群组名称
            from src.chat.message_receive.chat_manager import chat_manager as _stat_chat_manager

            if chat_id in _stat_chat_manager.sessions:
                name = _stat_chat_manager.get_session_name(chat_id)
                if name and name.strip():
                    return name.strip()

            # 如果从chat_stream获取失败，尝试解析chat_id格式
            if chat_id.startswith("g"):
                return f"群聊{chat_id[1:]}"
            elif chat_id.startswith("u"):
                return f"用户{chat_id[1:]}"
            else:
                return chat_id
        except Exception as e:
            logger.warning("获取聊天显示名称失败: {e}", e=e)
            return chat_id

    # 移除_generate_versions_tab方法

    def _generate_html_report(self, stat: StatPeriodMapping, now: datetime):
        """
        生成HTML格式的统计报告
        :param stat: 统计数据
        :param now: 基准当前时间
        :return: HTML格式的统计报告
        """

        # 移除版本对比内容相关tab和内容
        tab_list = [
            f'<button class="tab-link" onclick="showTab(event, \'{period[0]}\')">{period[2]}</button>'
            for period in self.stat_period
        ]
        tab_list.append('<button class="tab-link" onclick="showTab(event, \'charts\')">数据图表</button>')
        tab_list.append('<button class="tab-link" onclick="showTab(event, \'metrics\')">指标趋势</button>')

        def _format_stat_data(stat_data: StatPeriodData, div_id: str, start_time: datetime) -> str:
            """
            格式化一个时间段的统计数据到html div块
            :param stat_data: 统计数据
            :param div_id: div的ID
            :param start_time: 统计时间段开始时间
            """
            # format总在线时间

            # 按模型分类统计
            total_replies = stat_data.get(TOTAL_REPLY_CNT, 0)
            total_cache_hit_tokens = cast(int, stat_data.get(CACHE_HIT_TOK, 0))
            total_cache_miss_tokens = cast(int, stat_data.get(CACHE_MISS_TOK, 0))
            model_rows = "\n".join(
                [
                    f"<tr>"
                    f"<td>{model_name}</td>"
                    f"<td>{_format_large_number(count, html=True)}</td>"
                    f"<td>{_format_large_number(stat_data[IN_TOK_BY_MODEL][model_name], html=True)}</td>"
                    f"<td>{_format_large_number(stat_data[OUT_TOK_BY_MODEL][model_name], html=True)}</td>"
                    f"<td>{_format_large_number(stat_data[TOTAL_TOK_BY_MODEL][model_name], html=True)}</td>"
                    f"<td>{_format_large_number(stat_data[CACHE_HIT_TOK_BY_MODEL][model_name], html=True)}</td>"
                    f"<td>{_format_large_number(stat_data[CACHE_MISS_TOK_BY_MODEL][model_name], html=True)}</td>"
                    f"<td>{_format_cache_hit_rate(stat_data[CACHE_HIT_TOK_BY_MODEL][model_name], stat_data[CACHE_MISS_TOK_BY_MODEL][model_name])}</td>"
                    f"<td>{stat_data[COST_BY_MODEL][model_name]:.2f} ¥</td>"
                    f"<td>{stat_data[AVG_TIME_COST_BY_MODEL][model_name]:.1f} 秒</td>"
                    f"<td>{stat_data[STD_TIME_COST_BY_MODEL][model_name]:.1f} 秒</td>"
                    f"<td>{_format_large_number(count / total_replies, html=True) if total_replies > 0 else 'N/A'}</td>"
                    f"<td>{_format_large_number(stat_data[TOTAL_TOK_BY_MODEL][model_name] / total_replies, html=True) if total_replies > 0 else 'N/A'}</td>"
                    f"<td>{_format_large_number(stat_data[TOTAL_TOK_BY_MODEL][model_name] / count, html=True) if count > 0 else 'N/A'}</td>"
                    f"</tr>"
                    for model_name, count in sorted(stat_data[REQ_CNT_BY_MODEL].items())
                ]
                if stat_data[REQ_CNT_BY_MODEL]
                else ["<tr><td colspan='14' style='text-align: center; color: #999;'>暂无数据</td></tr>"]
            )
            # 按请求类型分类统计
            type_rows = "\n".join(
                [
                    f"<tr>"
                    f"<td>{req_type}</td>"
                    f"<td>{_format_large_number(count, html=True)}</td>"
                    f"<td>{_format_large_number(stat_data[IN_TOK_BY_TYPE][req_type], html=True)}</td>"
                    f"<td>{_format_large_number(stat_data[OUT_TOK_BY_TYPE][req_type], html=True)}</td>"
                    f"<td>{_format_large_number(stat_data[TOTAL_TOK_BY_TYPE][req_type], html=True)}</td>"
                    f"<td>{_format_large_number(stat_data[CACHE_HIT_TOK_BY_TYPE][req_type], html=True)}</td>"
                    f"<td>{_format_large_number(stat_data[CACHE_MISS_TOK_BY_TYPE][req_type], html=True)}</td>"
                    f"<td>{_format_cache_hit_rate(stat_data[CACHE_HIT_TOK_BY_TYPE][req_type], stat_data[CACHE_MISS_TOK_BY_TYPE][req_type])}</td>"
                    f"<td>{stat_data[COST_BY_TYPE][req_type]:.2f} ¥</td>"
                    f"<td>{stat_data[AVG_TIME_COST_BY_TYPE][req_type]:.1f} 秒</td>"
                    f"<td>{stat_data[STD_TIME_COST_BY_TYPE][req_type]:.1f} 秒</td>"
                    f"<td>{_format_large_number(count / total_replies, html=True) if total_replies > 0 else 'N/A'}</td>"
                    f"<td>{_format_large_number(stat_data[TOTAL_TOK_BY_TYPE][req_type] / total_replies, html=True) if total_replies > 0 else 'N/A'}</td>"
                    f"<td>{_format_large_number(stat_data[TOTAL_TOK_BY_TYPE][req_type] / count, html=True) if count > 0 else 'N/A'}</td>"
                    f"</tr>"
                    for req_type, count in sorted(stat_data[REQ_CNT_BY_TYPE].items())
                ]
                if stat_data[REQ_CNT_BY_TYPE]
                else ["<tr><td colspan='14' style='text-align: center; color: #999;'>暂无数据</td></tr>"]
            )
            # 按模块分类统计
            module_rows = "\n".join(
                [
                    f"<tr>"
                    f"<td>{module_name}</td>"
                    f"<td>{_format_large_number(count, html=True)}</td>"
                    f"<td>{_format_large_number(stat_data[IN_TOK_BY_MODULE][module_name], html=True)}</td>"
                    f"<td>{_format_large_number(stat_data[OUT_TOK_BY_MODULE][module_name], html=True)}</td>"
                    f"<td>{_format_large_number(stat_data[TOTAL_TOK_BY_MODULE][module_name], html=True)}</td>"
                    f"<td>{_format_large_number(stat_data[CACHE_HIT_TOK_BY_MODULE][module_name], html=True)}</td>"
                    f"<td>{_format_large_number(stat_data[CACHE_MISS_TOK_BY_MODULE][module_name], html=True)}</td>"
                    f"<td>{_format_cache_hit_rate(stat_data[CACHE_HIT_TOK_BY_MODULE][module_name], stat_data[CACHE_MISS_TOK_BY_MODULE][module_name])}</td>"
                    f"<td>{stat_data[COST_BY_MODULE][module_name]:.2f} ¥</td>"
                    f"<td>{stat_data[AVG_TIME_COST_BY_MODULE][module_name]:.1f} 秒</td>"
                    f"<td>{stat_data[STD_TIME_COST_BY_MODULE][module_name]:.1f} 秒</td>"
                    f"<td>{_format_large_number(count / total_replies, html=True) if total_replies > 0 else 'N/A'}</td>"
                    f"<td>{_format_large_number(stat_data[TOTAL_TOK_BY_MODULE][module_name] / total_replies, html=True) if total_replies > 0 else 'N/A'}</td>"
                    f"<td>{_format_large_number(stat_data[TOTAL_TOK_BY_MODULE][module_name] / count, html=True) if count > 0 else 'N/A'}</td>"
                    f"</tr>"
                    for module_name, count in sorted(stat_data[REQ_CNT_BY_MODULE].items())
                ]
                if stat_data[REQ_CNT_BY_MODULE]
                else ["<tr><td colspan='14' style='text-align: center; color: #999;'>暂无数据</td></tr>"]
            )

            # 聊天消息统计
            chat_rows = []
            sorted_chat_ids = sorted(stat_data[MSG_CNT_BY_CHAT].keys())
            for chat_id, count in sorted(stat_data[MSG_CNT_BY_CHAT].items()):
                try:
                    chat_name = self.name_mapping.get(chat_id, ("未知聊天", 0))[0]
                    escaped_chat_name = escape(str(chat_name), quote=True)
                    chat_rows.append(
                        f"<tr><td>{escaped_chat_name}</td><td>{_format_large_number(count, html=True)}</td></tr>"
                    )
                except (IndexError, TypeError) as e:
                    logger.warning("生成HTML聊天统计时发生错误，chat_id: {chat_id}, 错误: {e}", chat_id=chat_id, e=e)
                    chat_rows.append(f"<tr><td>未知聊天</td><td>{_format_large_number(count, html=True)}</td></tr>")

            chat_rows_html = (
                "\n".join(chat_rows)
                if chat_rows
                else "<tr><td colspan='2' style='text-align: center; color: #999;'>暂无数据</td></tr>"
            )
            chat_labels = [str(self.name_mapping.get(chat_id, ("未知聊天", 0))[0]) for chat_id in sorted_chat_ids]
            chat_counts = [stat_data[MSG_CNT_BY_CHAT][chat_id] for chat_id in sorted_chat_ids]
            chat_labels_json = _json_for_html_script(chat_labels)
            chat_counts_json = _json_for_html_script(chat_counts)

            sorted_chat_cost_ids = sorted(stat_data[COST_BY_CHAT].keys())
            chat_cost_labels = [
                "全局"
                if chat_id == GLOBAL_COST_SESSION_KEY
                else str(self.name_mapping.get(chat_id, (self._get_chat_display_name_from_id(chat_id), 0))[0])
                for chat_id in sorted_chat_cost_ids
            ]
            chat_costs = [stat_data[COST_BY_CHAT][chat_id] for chat_id in sorted_chat_cost_ids]
            chat_cost_labels_json = _json_for_html_script(chat_cost_labels)
            chat_costs_json = _json_for_html_script(chat_costs)

            owner_costs_by_label = _build_llm_owner_costs(stat_data[COST_BY_TYPE])
            owner_cost_labels = list(owner_costs_by_label.keys())
            owner_costs = [owner_costs_by_label[label] for label in owner_cost_labels]
            owner_cost_labels_json = _json_for_html_script(owner_cost_labels)
            owner_costs_json = _json_for_html_script(owner_costs)
            # 生成HTML
            return f"""
            <div id=\"{div_id}\" class=\"tab-content\">
                <p class=\"info-item\">
                    <strong>统计时段: </strong>
                    {start_time.strftime("%Y-%m-%d %H:%M:%S")} ~ {now.strftime("%Y-%m-%d %H:%M:%S")}
                </p>
                <div class=\"kpi-cards\">
                    <div class=\"kpi-card\">
                        <div class=\"kpi-title\">总在线时间</div>
                        <div class=\"kpi-value\">{_format_online_time(int(stat_data[ONLINE_TIME]))}</div>
                    </div>
                    <div class=\"kpi-card\">
                        <div class=\"kpi-title\">总消息数</div>
                        <div class=\"kpi-value\">{_format_large_number(stat_data[TOTAL_MSG_CNT], html=True)}</div>
                    </div>
                    <div class=\"kpi-card\">
                        <div class=\"kpi-title\">总回复数</div>
                        <div class=\"kpi-value\">{_format_large_number(stat_data.get(TOTAL_REPLY_CNT, 0), html=True)}</div>
                    </div>
                    <div class=\"kpi-card\">
                        <div class=\"kpi-title\">总请求数</div>
                        <div class=\"kpi-value\">{_format_large_number(stat_data[TOTAL_REQ_CNT], html=True)}</div>
                    </div>
                    <div class=\"kpi-card\">
                        <div class=\"kpi-title\">总Token数</div>
                        <div class=\"kpi-value\">{_format_large_number(sum(stat_data[TOTAL_TOK_BY_MODEL].values()) if stat_data[TOTAL_TOK_BY_MODEL] else 0, html=True)}</div>
                    </div>
                    <div class=\"kpi-card\">
                        <div class=\"kpi-title\">Prompt缓存命中率</div>
                        <div class=\"kpi-value\">{_format_cache_hit_rate(total_cache_hit_tokens, total_cache_miss_tokens)}</div>
                    </div>
                    <div class=\"kpi-card\">
                        <div class=\"kpi-title\">Prompt缓存命中Token</div>
                        <div class=\"kpi-value\">{_format_large_number(total_cache_hit_tokens, html=True)}</div>
                    </div>
                    <div class=\"kpi-card\">
                        <div class=\"kpi-title\">总花费</div>
                        <div class=\"kpi-value\">{stat_data[TOTAL_COST]:.2f} ¥</div>
                    </div>
                    <div class=\"kpi-card\">
                        <div class=\"kpi-title\">花费/消息数量</div>
                        <div class=\"kpi-value\">{(stat_data[TOTAL_COST] / stat_data[TOTAL_MSG_CNT] * 100 if stat_data[TOTAL_MSG_CNT] > 0 else 0.0):.4f} ¥/100条</div>
                    </div>
                    <div class=\"kpi-card\">
                        <div class=\"kpi-title\">花费/消息数量(排除回复)</div>
                        <div class=\"kpi-value\">{(stat_data[TOTAL_COST] / (stat_data[TOTAL_MSG_CNT] - stat_data.get(TOTAL_REPLY_CNT, 0)) * 100 if (stat_data[TOTAL_MSG_CNT] - stat_data.get(TOTAL_REPLY_CNT, 0)) > 0 else 0.0):.4f} ¥/100条</div>
                    </div>
                    <div class=\"kpi-card\">
                        <div class=\"kpi-title\">花费/回复数量</div>
                        <div class=\"kpi-value\">{(stat_data[TOTAL_COST] / stat_data.get(TOTAL_REPLY_CNT, 0) * 100 if stat_data.get(TOTAL_REPLY_CNT, 0) > 0 else 0.0):.4f} ¥/100条</div>
                    </div>
                    <div class=\"kpi-card\">
                        <div class=\"kpi-title\">花费/时间</div>
                        <div class=\"kpi-value\">{(stat_data[TOTAL_COST] / (stat_data[ONLINE_TIME] / 3600.0) if stat_data[ONLINE_TIME] > 0 else 0.0):.2f} ¥/小时</div>
                    </div>
                    <div class=\"kpi-card\">
                        <div class=\"kpi-title\">Token/时间</div>
                        <div class=\"kpi-value\">{_format_large_number(sum(stat_data[TOTAL_TOK_BY_MODEL].values()) / (stat_data[ONLINE_TIME] / 3600.0) if stat_data[ONLINE_TIME] > 0 and stat_data[TOTAL_TOK_BY_MODEL] else 0.0, html=True)}/小时</div>
                    </div>
                </div>
                
                <h2>按模型分类统计</h2>
                <div class=\"table-wrap\">
                    <table>
                        <thead><tr><th>模型名称</th><th>调用次数</th><th>输入Token</th><th>输出Token</th><th>Token总量</th><th>缓存命中Token</th><th>缓存未命中Token</th><th>缓存命中率</th><th>累计花费</th><th>平均耗时(秒)</th><th>标准差(秒)</th><th>每次回复平均调用次数</th><th>每次回复平均Token数</th><th>每次调用平均Token</th></tr></thead>
                        <tbody>
                            {model_rows}
                        </tbody>
                    </table>
                </div>
                
                <h2>按模块分类统计</h2>
                <div class=\"table-wrap\">
                    <table>
                        <thead>
                            <tr><th>模块名称</th><th>调用次数</th><th>输入Token</th><th>输出Token</th><th>Token总量</th><th>缓存命中Token</th><th>缓存未命中Token</th><th>缓存命中率</th><th>累计花费</th><th>平均耗时(秒)</th><th>标准差(秒)</th><th>每次回复平均调用次数</th><th>每次回复平均Token数</th><th>每次调用平均Token</th></tr>
                        </thead>
                        <tbody>
                        {module_rows}
                        </tbody>
                    </table>
                </div>
    
                <h2>按请求类型分类统计</h2>
                <div class=\"table-wrap\">
                    <table>
                        <thead>
                            <tr><th>请求类型</th><th>调用次数</th><th>输入Token</th><th>输出Token</th><th>Token总量</th><th>缓存命中Token</th><th>缓存未命中Token</th><th>缓存命中率</th><th>累计花费</th><th>平均耗时(秒)</th><th>标准差(秒)</th><th>每次回复平均调用次数</th><th>每次回复平均Token数</th><th>每次调用平均Token</th></tr>
                        </thead>
                        <tbody>
                        {type_rows}
                        </tbody>
                    </table>
                </div>
    
                <h2>聊天消息统计</h2>
                <div class=\"table-wrap\">
                    <table>
                        <thead>
                            <tr><th>联系人/群组名称</th><th>消息数量</th></tr>
                        </thead>
                        <tbody>
                        {chat_rows_html}
                        </tbody>
                    </table>
                </div>
                
                <h2>数据分布图表</h2>
                <div class="pie-chart-grid">
                    <div class="pie-chart-card">
                        <h3>调用来源花费分布</h3>
                        <div class="pie-chart-canvas-wrap">
                            <canvas id="ownerPieChart_{div_id}"></canvas>
                        </div>
                        <div id="ownerPieLegend_{div_id}" class="pie-chart-legend"></div>
                    </div>
                    <div class="pie-chart-card">
                        <h3>模型花费分布</h3>
                        <div class="pie-chart-canvas-wrap">
                            <canvas id="modelPieChart_{div_id}"></canvas>
                        </div>
                        <div id="modelPieLegend_{div_id}" class="pie-chart-legend"></div>
                    </div>
                    <div class="pie-chart-card">
                        <h3>模块花费分布</h3>
                        <div class="pie-chart-canvas-wrap">
                            <canvas id="modulePieChart_{div_id}"></canvas>
                        </div>
                        <div id="modulePieLegend_{div_id}" class="pie-chart-legend"></div>
                    </div>
                    <div class="pie-chart-card">
                        <h3>请求类型花费分布</h3>
                        <div class="pie-chart-canvas-wrap">
                            <canvas id="typePieChart_{div_id}"></canvas>
                        </div>
                        <div id="typePieLegend_{div_id}" class="pie-chart-legend"></div>
                    </div>
                    <div class="pie-chart-card">
                        <h3>聊天消息分布</h3>
                        <div class="pie-chart-canvas-wrap">
                            <canvas id="chatPieChart_{div_id}"></canvas>
                        </div>
                        <div id="chatPieLegend_{div_id}" class="pie-chart-legend"></div>
                    </div>
                    <div class="pie-chart-card">
                        <h3>聊天流花费分布</h3>
                        <div class="pie-chart-canvas-wrap">
                            <canvas id="chatCostPieChart_{div_id}"></canvas>
                        </div>
                        <div id="chatCostPieLegend_{div_id}" class="pie-chart-legend"></div>
                    </div>
                </div>
                
                <script>
                    // 为当前统计卡片创建饼图
                    document.addEventListener('DOMContentLoaded', function() {{
                        createPieCharts_{div_id}();
                    }});
                    
                    function createPieCharts_{div_id}() {{
                        const colors = ['#b35b34', '#0d4b50', '#cfa54b', '#6f665b', '#dfc79a', '#8f4b38', '#74825a', '#854f46', '#2f5f62', '#b98556'];

                        function getPieColors(labelCount) {{
                            return Array.from({{ length: labelCount }}, (_, index) => colors[index % colors.length]);
                        }}

                        function renderPieLegend_{div_id}(chart, legendId) {{
                            const legendContainer = document.getElementById(legendId);
                            if (!legendContainer) return;

                            legendContainer.innerHTML = '';
                            const items = chart.options.plugins.legend.labels.generateLabels(chart);
                            items.forEach((item) => {{
                                const legendItem = document.createElement('button');
                                legendItem.type = 'button';
                                legendItem.className = 'pie-chart-legend-item' + (item.hidden ? ' is-hidden' : '');
                                legendItem.onclick = () => {{
                                    chart.toggleDataVisibility(item.index);
                                    chart.update();
                                    renderPieLegend_{div_id}(chart, legendId);
                                }};

                                const colorBox = document.createElement('span');
                                colorBox.className = 'pie-chart-legend-color';
                                colorBox.style.backgroundColor = item.fillStyle;

                                const labelText = document.createElement('span');
                                labelText.className = 'pie-chart-legend-label';
                                labelText.textContent = item.text;

                                legendItem.appendChild(colorBox);
                                legendItem.appendChild(labelText);
                                legendContainer.appendChild(legendItem);
                            }});
                        }}

                        function createPieChart_{div_id}(canvasId, legendId, chartData, labelFormatter) {{
                            const chart = new Chart(document.getElementById(canvasId), {{
                                type: 'pie',
                                data: chartData,
                                options: {{
                                    responsive: true,
                                    maintainAspectRatio: false,
                                    plugins: {{
                                        legend: {{
                                            display: false
                                        }},
                                        tooltip: {{
                                            callbacks: {{
                                                label: labelFormatter
                                            }}
                                        }}
                                    }}
                                }}
                            }});
                            renderPieLegend_{div_id}(chart, legendId);
                            return chart;
                        }}

                        // 调用来源花费分布饼图
                        const ownerLabels = {owner_cost_labels_json};
                        if (ownerLabels.length > 0) {{
                            const ownerData = {{
                                labels: ownerLabels,
                                datasets: [{{
                                    data: {owner_costs_json},
                                    backgroundColor: getPieColors(ownerLabels.length),
                                    borderColor: getPieColors(ownerLabels.length),
                                    borderWidth: 2
                                }}]
                            }};

                            createPieChart_{div_id}('ownerPieChart_{div_id}', 'ownerPieLegend_{div_id}', ownerData, function(context) {{
                                const total = context.dataset.data.reduce((a, b) => a + b, 0);
                                const percentage = ((context.parsed / total) * 100).toFixed(1);
                                return context.label + ': ¥' + context.parsed.toFixed(2) + ' (' + percentage + '%)';
                            }});
                        }} else {{
                            document.getElementById('ownerPieChart_{div_id}').style.display = 'none';
                            document.getElementById('ownerPieLegend_{div_id}').style.display = 'none';
                            document.querySelector('#ownerPieChart_{div_id}').closest('.pie-chart-card').querySelector('h3').textContent = '调用来源花费分布 (无数据)';
                        }}

                        // 模型花费分布饼图
                        const modelLabels = {list(sorted(stat_data[COST_BY_MODEL].keys())) if stat_data[COST_BY_MODEL] else []};
                        if (modelLabels.length > 0) {{
                            const modelData = {{
                                labels: modelLabels,
                                datasets: [{{
                                    data: {[stat_data[COST_BY_MODEL][model_name] for model_name in sorted(stat_data[COST_BY_MODEL].keys())] if stat_data[COST_BY_MODEL] else []},
                                    backgroundColor: getPieColors(modelLabels.length),
                                    borderColor: getPieColors(modelLabels.length),
                                    borderWidth: 2
                                }}]
                            }};

                            createPieChart_{div_id}('modelPieChart_{div_id}', 'modelPieLegend_{div_id}', modelData, function(context) {{
                                const total = context.dataset.data.reduce((a, b) => a + b, 0);
                                const percentage = ((context.parsed / total) * 100).toFixed(1);
                                return context.label + ': ¥' + context.parsed.toFixed(2) + ' (' + percentage + '%)';
                            }});
                        }} else {{
                            document.getElementById('modelPieChart_{div_id}').style.display = 'none';
                            document.getElementById('modelPieLegend_{div_id}').style.display = 'none';
                            document.querySelector('#modelPieChart_{div_id}').closest('.pie-chart-card').querySelector('h3').textContent = '模型花费分布 (无数据)';
                        }}
                        
                        // 模块花费分布饼图
                        const moduleLabels = {list(sorted(stat_data[COST_BY_MODULE].keys())) if stat_data[COST_BY_MODULE] else []};
                        if (moduleLabels.length > 0) {{
                            const moduleData = {{
                                labels: moduleLabels,
                                datasets: [{{
                                    data: {[stat_data[COST_BY_MODULE][module_name] for module_name in sorted(stat_data[COST_BY_MODULE].keys())] if stat_data[COST_BY_MODULE] else []},
                                    backgroundColor: getPieColors(moduleLabels.length),
                                    borderColor: getPieColors(moduleLabels.length),
                                    borderWidth: 2
                                }}]
                            }};
                            
                            createPieChart_{div_id}('modulePieChart_{div_id}', 'modulePieLegend_{div_id}', moduleData, function(context) {{
                                const total = context.dataset.data.reduce((a, b) => a + b, 0);
                                const percentage = ((context.parsed / total) * 100).toFixed(1);
                                return context.label + ': ¥' + context.parsed.toFixed(2) + ' (' + percentage + '%)';
                            }});
                        }} else {{
                            document.getElementById('modulePieChart_{div_id}').style.display = 'none';
                            document.getElementById('modulePieLegend_{div_id}').style.display = 'none';
                            document.querySelector('#modulePieChart_{div_id}').closest('.pie-chart-card').querySelector('h3').textContent = '模块花费分布 (无数据)';
                        }}
                        
                        // 请求类型花费分布饼图
                        const typeLabels = {list(sorted(stat_data[COST_BY_TYPE].keys())) if stat_data[COST_BY_TYPE] else []};
                        if (typeLabels.length > 0) {{
                            const typeData = {{
                                labels: typeLabels,
                                datasets: [{{
                                    data: {[stat_data[COST_BY_TYPE][req_type] for req_type in sorted(stat_data[COST_BY_TYPE].keys())] if stat_data[COST_BY_TYPE] else []},
                                    backgroundColor: getPieColors(typeLabels.length),
                                    borderColor: getPieColors(typeLabels.length),
                                    borderWidth: 2
                                }}]
                            }};
                            
                            createPieChart_{div_id}('typePieChart_{div_id}', 'typePieLegend_{div_id}', typeData, function(context) {{
                                const total = context.dataset.data.reduce((a, b) => a + b, 0);
                                const percentage = ((context.parsed / total) * 100).toFixed(1);
                                return context.label + ': ¥' + context.parsed.toFixed(2) + ' (' + percentage + '%)';
                            }});
                        }} else {{
                            document.getElementById('typePieChart_{div_id}').style.display = 'none';
                            document.getElementById('typePieLegend_{div_id}').style.display = 'none';
                            document.querySelector('#typePieChart_{div_id}').closest('.pie-chart-card').querySelector('h3').textContent = '请求类型花费分布 (无数据)';
                        }}
                        
                        // 聊天消息分布饼图
                        const chatLabels = {chat_labels_json};
                        if (chatLabels.length > 0) {{
                            const chatData = {{
                                labels: chatLabels,
                                datasets: [{{
                                    data: {chat_counts_json},
                                    backgroundColor: getPieColors(chatLabels.length),
                                    borderColor: getPieColors(chatLabels.length),
                                    borderWidth: 2
                                }}]
                            }};
                            
                            createPieChart_{div_id}('chatPieChart_{div_id}', 'chatPieLegend_{div_id}', chatData, function(context) {{
                                const total = context.dataset.data.reduce((a, b) => a + b, 0);
                                const percentage = ((context.parsed / total) * 100).toFixed(1);
                                return context.label + ': ' + context.parsed + ' (' + percentage + '%)';
                            }});
                        }} else {{
                            document.getElementById('chatPieChart_{div_id}').style.display = 'none';
                            document.getElementById('chatPieLegend_{div_id}').style.display = 'none';
                            document.querySelector('#chatPieChart_{div_id}').closest('.pie-chart-card').querySelector('h3').textContent = '聊天消息分布 (无数据)';
                        }}

                        // 聊天流花费分布饼图
                        const chatCostLabels = {chat_cost_labels_json};
                        if (chatCostLabels.length > 0) {{
                            const chatCostData = {{
                                labels: chatCostLabels,
                                datasets: [{{
                                    data: {chat_costs_json},
                                    backgroundColor: getPieColors(chatCostLabels.length),
                                    borderColor: getPieColors(chatCostLabels.length),
                                    borderWidth: 2
                                }}]
                            }};

                            createPieChart_{div_id}('chatCostPieChart_{div_id}', 'chatCostPieLegend_{div_id}', chatCostData, function(context) {{
                                const total = context.dataset.data.reduce((a, b) => a + b, 0);
                                const percentage = ((context.parsed / total) * 100).toFixed(1);
                                return context.label + ': ¥' + context.parsed.toFixed(2) + ' (' + percentage + '%)';
                            }});
                        }} else {{
                            document.getElementById('chatCostPieChart_{div_id}').style.display = 'none';
                            document.getElementById('chatCostPieLegend_{div_id}').style.display = 'none';
                            document.querySelector('#chatCostPieChart_{div_id}').closest('.pie-chart-card').querySelector('h3').textContent = '聊天流花费分布 (无数据)';
                        }}
                    }}
                </script>

            </div>
            """

        tab_content_list = [
            _format_stat_data(stat[period[0]], period[0], now - period[1])
            for period in self.stat_period
            if period[0] != "all_time"
        ]

        tab_content_list.append(
            _format_stat_data(
                stat["all_time"],
                "all_time",
                self.all_time_start_time,
            )
        )

        # 不再添加版本对比内容
        # 添加图表内容
        chart_data = self._generate_chart_data(stat)
        tab_content_list.append(self._generate_chart_tab(chart_data))

        # 添加指标趋势图表
        metrics_data = self._generate_metrics_data(now)
        tab_content_list.append(self._generate_metrics_tab(metrics_data))

        joined_tab_list = "\n".join(tab_list)
        joined_tab_content = "\n".join(tab_content_list)

        html_template = (
            """
<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>MaiBot运行统计报告</title>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        :root {
            --statistics-background: hsl(35.4 61.9% 87.6%);
            --statistics-foreground: hsl(189 72% 18.2%);
            --statistics-card: hsl(36 66% 89.6%);
            --statistics-card-strong: hsl(34.1 54.8% 81.8%);
            --statistics-muted: hsl(34.9 48.3% 82.5%);
            --statistics-muted-foreground: hsl(39.1 11.6% 39%);
            --statistics-primary: hsl(15.6 68.7% 45.1%);
            --statistics-primary-foreground: hsl(39.5 100% 92%);
            --statistics-accent: hsl(34.7 45.6% 75.5%);
            --statistics-border: hsl(188.1 74% 19.6%);
            --statistics-ring: hsl(15.6 68.7% 45.1%);
            --statistics-row-alt: hsl(34.1 54.8% 81.8% / 0.42);
        }

        html {
            box-sizing: border-box;
        }

        *, *::before, *::after {
            box-sizing: inherit;
        }

        body {
            font-family: "Bahnschrift Condensed", "Agency FB", "Arial Narrow", "Microsoft YaHei UI", system-ui, sans-serif;
            margin: 0;
            padding: 20px;
            background:
                linear-gradient(90deg, hsl(188.1 74% 19.6% / 0.05) 1px, transparent 1px),
                linear-gradient(0deg, hsl(188.1 74% 19.6% / 0.04) 1px, transparent 1px),
                var(--statistics-background);
            background-size: 28px 28px;
            color: var(--statistics-foreground);
            line-height: 1.6;
        }
        .container {
            width: 100%;
            max-width: none;
            margin: 20px auto;
            background-color: hsl(36 66% 89.6% / 0.94);
            padding: 25px;
            border-radius: 4px;
            box-shadow: none;
            border: 2px solid var(--statistics-border);
        }
        h1, h2 {
            color: var(--statistics-foreground);
            border-bottom: 2px solid var(--statistics-border);
            padding-bottom: 10px;
            margin-top: 0;
            letter-spacing: 0;
        }
        h1 {
            text-align: center;
            font-size: 2em;
        }
        h2 {
            font-size: 1.5em;
            margin-top: 30px;
        }
        p {
            margin-bottom: 10px;
        }
        .info-item {
            background-color: var(--statistics-muted);
            padding: 8px 12px;
            border: 1px solid var(--statistics-border);
            border-radius: 3px;
            margin-bottom: 8px;
            font-size: 0.95em;
        }
        .info-item strong {
            color: var(--statistics-primary);
        }
        /* 新增：顶部工具条与按钮 */
        .toolbar { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px; margin-bottom: 8px; }
        .toolbar .right { display: flex; gap: 8px; align-items: center; }
        .btn {
            border: 1px solid var(--statistics-border);
            background-color: var(--statistics-card);
            color: var(--statistics-foreground);
            padding: 8px 12px;
            border-radius: 3px;
            cursor: pointer;
            transition: all .2s ease;
        }
        .btn:hover { border-color: var(--statistics-ring); color: var(--statistics-primary); background-color: var(--statistics-accent); }
        /* 新增：KPI 卡片 */
        .kpi-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin: 12px 0 6px; }
        .kpi-card {
            background: var(--statistics-card);
            border: 2px solid var(--statistics-border);
            border-radius: 4px;
            padding: 14px 16px;
            box-shadow: none;
        }
        .kpi-title { font-size: 12px; color: var(--statistics-muted-foreground); letter-spacing: 0; margin-bottom: 6px; }
        .kpi-value { font-size: 20px; font-weight: 800; letter-spacing: 0; color: var(--statistics-primary); }
        table {
            width: 100%;
            border-collapse: collapse;
            margin-top: 15px;
            font-size: 0.9em;
        }
        /* 新增：表格包裹容器，支持横向滚动 */
        .table-wrap { width: 100%; overflow-x: auto; border-radius: 3px; border: 1px solid var(--statistics-border); }
        th, td {
            border: 1px solid hsl(188.1 74% 19.6% / 0.35);
            padding: 10px;
            text-align: left;
        }
        th {
            background-color: var(--statistics-border);
            color: var(--statistics-primary-foreground);
            font-weight: bold;
            position: sticky;
            top: 0;
            z-index: 1;
        }
        tr:nth-child(even) {
            background-color: var(--statistics-row-alt);
        }
        .footer {
            text-align: center;
            margin-top: 30px;
            font-size: 0.8em;
            color: var(--statistics-muted-foreground);
        }
        .tabs {
            overflow: hidden;
            background: var(--statistics-card-strong);
            display: flex;
            flex-wrap: wrap;
            border: 2px solid var(--statistics-border);
            border-radius: 4px;
            box-shadow: none;
        }
        .tabs button {
            background: inherit; border: none; outline: none;
            padding: 12px 14px; cursor: pointer;
            transition: 0.2s; font-size: 15px;
            color: var(--statistics-foreground);
        }
        .tabs button:hover {
            background-color: var(--statistics-accent);
        }
        .tabs button.active {
            background-color: var(--statistics-primary);
            color: var(--statistics-primary-foreground);
        }
        .tab-content {
            display: none;
            padding: 20px;
            background-color: hsl(36 66% 89.6% / 0.76);
            border: 2px solid var(--statistics-border);
            border-top: none;
            border-radius: 0 0 4px 4px;
        }
        .tab-content.active {
            display: block;
        }
        canvas {
            max-width: 100%;
        }
        .pie-chart-grid {
            display: grid;
            grid-template-columns: repeat(2, minmax(0, 1fr));
            gap: 20px;
            margin-top: 20px;
            align-items: stretch;
        }
        .pie-chart-card {
            display: flex;
            min-width: 0;
            flex-direction: column;
            gap: 12px;
            padding: 14px;
            border: 1px solid var(--statistics-border);
            border-radius: 4px;
            background: hsl(36 66% 89.6% / 0.55);
        }
        .pie-chart-card h3 {
            margin: 0;
            min-height: 1.6em;
            color: var(--statistics-foreground);
            font-size: 1.1em;
        }
        .pie-chart-canvas-wrap {
            width: 100%;
            height: 450px;
            min-height: 450px;
        }
        .pie-chart-canvas-wrap canvas {
            width: 100% !important;
            height: 100% !important;
        }
        .pie-chart-legend {
            display: grid;
            grid-template-columns: repeat(2, minmax(0, 1fr));
            gap: 6px 10px;
            max-height: 128px;
            min-height: 44px;
            overflow-y: auto;
            padding: 8px;
            border: 1px solid hsl(188.1 74% 19.6% / 0.35);
            border-radius: 3px;
            background: hsl(34.9 48.3% 82.5% / 0.5);
        }
        .pie-chart-legend-item {
            display: grid;
            grid-template-columns: 12px minmax(0, 1fr);
            align-items: center;
            gap: 6px;
            min-width: 0;
            padding: 3px 4px;
            border: 0;
            background: transparent;
            color: var(--statistics-foreground);
            cursor: pointer;
            font: inherit;
            line-height: 1.25;
            text-align: left;
        }
        .pie-chart-legend-item.is-hidden {
            opacity: 0.45;
            text-decoration: line-through;
        }
        .pie-chart-legend-color {
            width: 10px;
            height: 10px;
            border-radius: 2px;
            border: 1px solid hsl(188.1 74% 19.6% / 0.25);
        }
        .pie-chart-legend-label {
            min-width: 0;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
        }
        @media (max-width: 760px) {
            .pie-chart-grid {
                grid-template-columns: 1fr;
            }
            .pie-chart-legend {
                grid-template-columns: 1fr;
            }
        }
    </style>
</head>
<body>
"""
            + f"""
    <div class="container">
        <div class="toolbar">
            <h1 style="margin: 0;">MaiBot运行统计报告</h1>
            <div class="right">
                <span class="info-item" style="margin: 0;"><strong>统计截止时间:</strong> {now.strftime("%Y-%m-%d %H:%M:%S")}</span>
            </div>
        </div>

        <div class="tabs">
            {joined_tab_list}
        </div>

        {joined_tab_content}
        <div class="footer">Made with ❤️ by MaiBot • 本页会定期自动覆盖生成</div>
    </div>
"""
            + """
<script>
    let i, tab_content, tab_links;
    tab_content = document.getElementsByClassName("tab-content");
    tab_links = document.getElementsByClassName("tab-link");
    
    tab_content[0].classList.add("active");
    tab_links[0].classList.add("active");

    function showTab(evt, tabName) {{
        for (i = 0; i < tab_content.length; i++) tab_content[i].classList.remove("active");
        for (i = 0; i < tab_links.length; i++) tab_links[i].classList.remove("active");
        document.getElementById(tabName).classList.add("active");
        evt.currentTarget.classList.add("active");
    }}
</script>
</body>
</html>
        """
        )

        record_file = Path(self.record_file_path)
        if record_file.parent != Path("."):
            record_file.parent.mkdir(parents=True, exist_ok=True)

        with open(record_file, "w", encoding="utf-8") as f:
            f.write(html_template)

    def _generate_chart_data(self, stat: StatPeriodMapping) -> dict[str, dict[str, object]]:
        """生成图表数据"""
        now = datetime.now()
        chart_data: dict[str, dict[str, object]] = {}

        # 支持多个时间范围
        time_ranges = [
            ("6h", 6, 10),  # 6小时，10分钟间隔
            ("12h", 12, 15),  # 12小时，15分钟间隔
            ("24h", 24, 15),  # 24小时，15分钟间隔
            ("48h", 48, 30),  # 48小时，30分钟间隔
        ]

        for range_key, hours, interval_minutes in time_ranges:
            range_data = self._collect_interval_data(now, hours, interval_minutes)
            chart_data[range_key] = range_data

        return chart_data

    def _collect_interval_data(self, now: datetime, hours: int, interval_minutes: int) -> dict[str, object]:
        """收集指定时间范围内每个间隔的数据"""
        # 生成时间点
        start_time = now - timedelta(hours=hours)
        time_points = []
        current_time = start_time

        while current_time <= now:
            time_points.append(current_time)
            current_time += timedelta(minutes=interval_minutes)

        # 初始化数据结构
        total_cost_data: list[float] = [0.0] * len(time_points)
        cost_by_model: dict[str, list[float]] = {}
        cost_by_module: dict[str, list[float]] = {}
        message_by_chat: dict[str, list[int]] = {}
        time_labels = [t.strftime("%H:%M") for t in time_points]

        interval_seconds = interval_minutes * 60

        # 查询LLM使用记录
        query_start_time = start_time
        records = fetch_model_usage_since(query_start_time)
        for record in records:
            record_time = cast(datetime, record["timestamp"])

            # 找到对应的时间间隔索引
            time_diff = (record_time - start_time).total_seconds()
            interval_index = int(time_diff // interval_seconds)

            if 0 <= interval_index < len(time_points):
                # 累加总花费数据
                cost = cast(float | None, record["cost"]) or 0.0
                total_cost_data[interval_index] += cost

                # 累加按模型分类的花费
                model_assign_name = cast(str | None, record["model_assign_name"])
                model_name = model_assign_name or cast(str | None, record["model_name"]) or "unknown"
                if model_name not in cost_by_model:
                    cost_by_model[model_name] = [0.0] * len(time_points)
                cost_by_model[model_name][interval_index] += cost

                # 累加按模块分类的花费
                request_type = cast(str | None, record["request_type"]) or "unknown"
                module_name = request_type.split(".")[0] if "." in request_type else request_type
                if module_name not in cost_by_module:
                    cost_by_module[module_name] = [0.0] * len(time_points)
                cost_by_module[module_name][interval_index] += cost

        # 查询消息记录
        query_start_timestamp = start_time.timestamp()
        messages = fetch_messages_since(start_time)
        for message in messages:
            message_time_ts = message.timestamp.timestamp()

            # 找到对应的时间间隔索引
            time_diff = message_time_ts - query_start_timestamp
            interval_index = int(time_diff // interval_seconds)

            if 0 <= interval_index < len(time_points):
                # 确定聊天流名称
                chat_name = None
                if message.group_id:
                    chat_name = message.group_name or f"群{message.group_id}"
                elif message.user_id:
                    chat_name = message.user_nickname or f"用户{message.user_id}"
                else:
                    continue

                if not chat_name:
                    continue

                # 累加消息数
                if chat_name not in message_by_chat:
                    message_by_chat[chat_name] = [0] * len(time_points)
                message_by_chat[chat_name][interval_index] += 1

        return {
            "time_labels": time_labels,
            "total_cost_data": total_cost_data,
            "cost_by_model": cost_by_model,
            "cost_by_module": cost_by_module,
            "message_by_chat": message_by_chat,
        }

    def _generate_chart_tab(self, chart_data: dict[str, dict[str, object]]) -> str:
        # sourcery skip: extract-duplicate-method, move-assign-in-block
        """生成图表选项卡HTML内容"""

        # 生成不同颜色的调色板
        colors = [
            "#b35b34",
            "#0d4b50",
            "#cfa54b",
            "#6f665b",
            "#dfc79a",
            "#8f4b38",
            "#74825a",
            "#854f46",
            "#2f5f62",
            "#b98556",
        ]

        # 默认使用24小时数据生成数据集
        default_data = cast(dict[str, object], chart_data["24h"])
        cost_by_model = cast(dict[str, list[float]], default_data.get("cost_by_model", {}))
        cost_by_module = cast(dict[str, list[float]], default_data.get("cost_by_module", {}))
        message_by_chat = cast(dict[str, list[int]], default_data.get("message_by_chat", {}))

        # 为每个模型生成数据集
        model_datasets = []
        for i, (model_name, cost_data) in enumerate(cost_by_model.items()):
            color = colors[i % len(colors)]
            model_datasets.append(f"""{{
                label: {_json_for_html_script(str(model_name))},
                data: {_json_for_html_script(cost_data)},
                borderColor: '{color}',
                backgroundColor: '{color}20',
                tension: 0.4,
                fill: false
            }}""")

        ",\n                    ".join(model_datasets)

        # 为每个模块生成数据集
        module_datasets = []
        for i, (module_name, cost_data) in enumerate(cost_by_module.items()):
            color = colors[i % len(colors)]
            module_datasets.append(f"""{{
                label: {_json_for_html_script(str(module_name))},
                data: {_json_for_html_script(cost_data)},
                borderColor: '{color}',
                backgroundColor: '{color}20',
                tension: 0.4,
                fill: false
            }}""")

        ",\n                    ".join(module_datasets)

        # 为每个聊天流生成消息数据集
        message_datasets = []
        for i, (chat_name, message_data) in enumerate(message_by_chat.items()):
            color = colors[i % len(colors)]
            message_datasets.append(f"""{{
                label: {_json_for_html_script(str(chat_name))},
                data: {_json_for_html_script(message_data)},
                borderColor: '{color}',
                backgroundColor: '{color}20',
                tension: 0.4,
                fill: false
            }}""")

        ",\n                    ".join(message_datasets)

        return f"""
        <div id="charts" class="tab-content">
            <h2>数据图表</h2>
            
            <!-- 时间范围选择按钮 -->
            <div style="margin: 20px 0; text-align: center;">
                <label style="margin-right: 10px; font-weight: bold;">时间范围:</label>
                <button class="time-range-btn" onclick="switchTimeRange('6h')">6小时</button>
                <button class="time-range-btn" onclick="switchTimeRange('12h')">12小时</button>
                <button class="time-range-btn active" onclick="switchTimeRange('24h')">24小时</button>
                <button class="time-range-btn" onclick="switchTimeRange('48h')">48小时</button>
            </div>
            
            <div style="margin-top: 20px;">
                <div style="margin-bottom: 40px;">
                    <canvas id="totalCostChart" width="800" height="400"></canvas>
                </div>
                <div style="margin-bottom: 40px;">
                    <canvas id="costByModuleChart" width="800" height="400"></canvas>
                </div>
                <div style="margin-bottom: 40px;">
                    <canvas id="costByModelChart" width="800" height="400"></canvas>
                </div>
                <div>
                    <canvas id="messageByChatChart" width="800" height="400"></canvas>
                </div>
            </div>
            
            <style>
                .time-range-btn {{
                    background-color: var(--statistics-card);
                    border: 1px solid var(--statistics-border);
                    color: var(--statistics-foreground);
                    padding: 8px 16px;
                    margin: 0 5px;
                    border-radius: 3px;
                    cursor: pointer;
                    font-size: 14px;
                    transition: all 0.3s ease;
                }}
                
                .time-range-btn:hover {{
                    background-color: var(--statistics-accent);
                }}
                
                .time-range-btn.active {{
                    background-color: var(--statistics-primary);
                    color: var(--statistics-primary-foreground);
                    border-color: var(--statistics-ring);
                }}
            </style>
            
            <script>
                const allChartData = {chart_data};
                let currentCharts = {{}};
                
                // 图表配置模板
                const chartConfigs = {{
                    totalCost: {{
                        id: 'totalCostChart',
                        title: '总花费',
                        yAxisLabel: '花费 (¥)',
                        dataKey: 'total_cost_data',
                        fill: true
                    }},
                    costByModule: {{
                        id: 'costByModuleChart', 
                        title: '各模块花费',
                        yAxisLabel: '花费 (¥)',
                        dataKey: 'cost_by_module',
                        fill: false
                    }},
                    costByModel: {{
                        id: 'costByModelChart',
                        title: '各模型花费', 
                        yAxisLabel: '花费 (¥)',
                        dataKey: 'cost_by_model',
                        fill: false
                    }},
                    messageByChat: {{
                        id: 'messageByChatChart',
                        title: '各聊天流消息数',
                        yAxisLabel: '消息数',
                        dataKey: 'message_by_chat',
                        fill: false
                    }},
                    focusCyclesByAction: {{
                        id: 'focusCyclesByActionChart',
                        title: 'Focus循环按Action类型',
                        yAxisLabel: '循环数',
                        dataKey: 'focus_cycles_by_action',
                        fill: false
                    }},
                    focusTimeByStage: {{
                        id: 'focusTimeByStageChart',
                        title: 'Focus各阶段累计时间',
                        yAxisLabel: '时间 (秒)',
                        dataKey: 'focus_time_by_stage',
                        fill: false
                    }}
                }};
                
                function switchTimeRange(timeRange) {{
                    // 更新按钮状态
                    document.querySelectorAll('.time-range-btn').forEach(btn => {{
                        btn.classList.remove('active');
                    }});
                    event.target.classList.add('active');
                    
                    // 更新图表数据
                    const data = allChartData[timeRange];
                    updateAllCharts(data, timeRange);
                }}
                
                function updateAllCharts(data, timeRange) {{
                    // 销毁现有图表
                    Object.values(currentCharts).forEach(chart => {{
                        if (chart) chart.destroy();
                    }});
                    
                    currentCharts = {{}};
                    
                    // 重新创建图表
                    createChart('totalCost', data, timeRange);
                    createChart('costByModule', data, timeRange);
                    createChart('costByModel', data, timeRange);
                    createChart('messageByChat', data, timeRange);
                }}
                
                function createChart(chartType, data, timeRange) {{
                    const config = chartConfigs[chartType];
                    const colors = ['#b35b34', '#0d4b50', '#cfa54b', '#6f665b', '#dfc79a', '#8f4b38', '#74825a', '#854f46', '#2f5f62', '#b98556'];
                    
                    let datasets = [];
                    
                    if (chartType === 'totalCost') {{
                        datasets = [{{
                            label: config.title,
                            data: data[config.dataKey],
                            borderColor: colors[0],
                            backgroundColor: 'rgba(179, 91, 52, 0.12)',
                            tension: 0.4,
                            fill: config.fill
                        }}];
                    }} else {{
                        let i = 0;
                        Object.entries(data[config.dataKey]).forEach(([name, chartData]) => {{
                            datasets.push({{
                                label: name,
                                data: chartData,
                                borderColor: colors[i % colors.length],
                                backgroundColor: colors[i % colors.length] + '20',
                                tension: 0.4,
                                fill: config.fill
                            }});
                            i++;
                        }});
                    }}
                    
                    currentCharts[chartType] = new Chart(document.getElementById(config.id), {{
                        type: 'line',
                        data: {{
                            labels: data.time_labels,
                            datasets: datasets
                        }},
                        options: {{
                            responsive: true,
                            plugins: {{
                                title: {{
                                    display: true,
                                    text: timeRange + '内' + config.title + '趋势',
                                    font: {{ size: 16 }}
                                }},
                                legend: {{
                                    display: chartType !== 'totalCost',
                                    position: 'top'
                                }}
                            }},
                            scales: {{
                                x: {{
                                    title: {{
                                        display: true,
                                        text: '时间'
                                    }},
                                    ticks: {{
                                        maxTicksLimit: 12
                                    }}
                                }},
                                y: {{
                                    title: {{
                                        display: true,
                                        text: config.yAxisLabel
                                    }},
                                    beginAtZero: true
                                }}
                            }},
                            interaction: {{
                                intersect: false,
                                mode: 'index'
                            }}
                        }}
                    }});
                }}
                
                // 初始化图表（默认24小时）
                document.addEventListener('DOMContentLoaded', function() {{
                    updateAllCharts(allChartData['24h'], '24h');
                }});
            </script>
        </div>
        """

    def _generate_metrics_data(self, now: datetime) -> dict[str, object]:
        """生成指标趋势数据"""
        metrics_data = {}

        # 24小时尺度：1小时为单位
        metrics_data["24h"] = self._collect_metrics_interval_data(now, hours=24, interval_hours=1)

        # 7天尺度：1天为单位
        metrics_data["7d"] = self._collect_metrics_interval_data(now, hours=24 * 7, interval_hours=24)

        # 30天尺度：1天为单位
        metrics_data["30d"] = self._collect_metrics_interval_data(now, hours=24 * 30, interval_hours=24)

        return metrics_data

    def _collect_metrics_interval_data(self, now: datetime, hours: int, interval_hours: int) -> dict[str, object]:
        """收集指定时间范围内每个间隔的指标数据"""
        start_time = now - timedelta(hours=hours)
        time_points = []
        current_time = start_time

        # 生成时间点
        while current_time <= now:
            time_points.append(current_time)
            current_time += timedelta(hours=interval_hours)

        # 初始化数据结构
        cost_per_100_messages = [0.0] * len(time_points)  # 花费/消息数量（每100条）
        cost_per_hour = [0.0] * len(time_points)  # 花费/时间（每小时）
        tokens_per_hour = [0.0] * len(time_points)  # Token/时间（每小时）
        cost_per_100_replies = [0.0] * len(time_points)  # 花费/回复数量（每100条）

        # 每个时间点的累计数据
        total_costs = [0.0] * len(time_points)
        total_tokens = [0] * len(time_points)
        total_messages = [0] * len(time_points)
        total_replies = [0] * len(time_points)
        total_online_hours = [0.0] * len(time_points)

        from src.chat.utils.utils import is_bot_self

        interval_seconds = interval_hours * 3600

        # 查询LLM使用记录
        query_start_time = start_time
        records = fetch_model_usage_since(query_start_time)
        for record in records:
            record_time = cast(datetime, record["timestamp"])

            # 找到对应的时间间隔索引
            time_diff = (record_time - start_time).total_seconds()
            interval_index = int(time_diff // interval_seconds)

            if 0 <= interval_index < len(time_points):
                cost = cast(float | None, record["cost"]) or 0.0
                prompt_tokens = cast(int | None, record["prompt_tokens"]) or 0
                completion_tokens = cast(int | None, record["completion_tokens"]) or 0
                total_token = prompt_tokens + completion_tokens

                total_costs[interval_index] += cost
                total_tokens[interval_index] += total_token

        # 查询消息记录
        query_start_timestamp = start_time.timestamp()
        messages = fetch_messages_since(start_time)
        for message in messages:
            message_time_ts = message.timestamp.timestamp()

            time_diff = message_time_ts - query_start_timestamp
            interval_index = int(time_diff // interval_seconds)

            if 0 <= interval_index < len(time_points):
                total_messages[interval_index] += 1
                # 检查是否是bot发送的消息（回复）
                if is_bot_self(message.platform or "", message.user_id or ""):
                    total_replies[interval_index] += 1

        # 查询在线时间记录
        records = fetch_online_time_since(start_time)
        for record_start, record_end in records:
            # 找到记录覆盖的所有时间间隔
            for idx, time_point in enumerate(time_points):
                interval_start = time_point
                interval_end = time_point + timedelta(hours=interval_hours)

                # 计算重叠部分
                overlap_start = max(record_start, interval_start)
                overlap_end = min(record_end, interval_end)

                if overlap_end > overlap_start:
                    overlap_hours = (overlap_end - overlap_start).total_seconds() / 3600.0
                    total_online_hours[idx] += overlap_hours

        # 计算指标
        for idx in range(len(time_points)):
            # 花费/消息数量（每100条）
            if total_messages[idx] > 0:
                cost_per_100_messages[idx] = total_costs[idx] / total_messages[idx] * 100

            # 花费/时间（每小时）
            if total_online_hours[idx] > 0:
                cost_per_hour[idx] = total_costs[idx] / total_online_hours[idx]

            # Token/时间（每小时）
            if total_online_hours[idx] > 0:
                tokens_per_hour[idx] = total_tokens[idx] / total_online_hours[idx]

            # 花费/回复数量（每100条）
            if total_replies[idx] > 0:
                cost_per_100_replies[idx] = total_costs[idx] / total_replies[idx] * 100

        # 生成时间标签
        if interval_hours == 1:
            time_labels = [t.strftime("%H:%M") for t in time_points]
        else:
            time_labels = [t.strftime("%m-%d") for t in time_points]

        return {
            "time_labels": time_labels,
            "cost_per_100_messages": cost_per_100_messages,
            "cost_per_hour": cost_per_hour,
            "tokens_per_hour": tokens_per_hour,
            "cost_per_100_replies": cost_per_100_replies,
        }

    def _generate_metrics_tab(self, metrics_data: dict[str, object]) -> str:
        """生成指标趋势图表选项卡HTML内容"""
        colors = {
            "cost_per_100_messages": "#b35b34",
            "cost_per_hour": "#0d4b50",
            "tokens_per_hour": "#cfa54b",
            "cost_per_100_replies": "#74825a",
        }

        return f"""
        <div id="metrics" class="tab-content">
            <h2>指标趋势图表</h2>
            
            <!-- 时间尺度选择按钮 -->
            <div style="margin: 20px 0; text-align: center;">
                <label style="margin-right: 10px; font-weight: bold;">时间尺度:</label>
                <button class="time-scale-btn" onclick="switchMetricsTimeScale('24h')">24小时</button>
                <button class="time-scale-btn active" onclick="switchMetricsTimeScale('7d')">7天</button>
                <button class="time-scale-btn" onclick="switchMetricsTimeScale('30d')">30天</button>
            </div>
            
            <div style="margin-top: 20px;">
                <div style="margin-bottom: 40px;">
                    <canvas id="costPer100MessagesChart" width="800" height="400"></canvas>
                </div>
                <div style="margin-bottom: 40px;">
                    <canvas id="costPerHourChart" width="800" height="400"></canvas>
                </div>
                <div style="margin-bottom: 40px;">
                    <canvas id="tokensPerHourChart" width="800" height="400"></canvas>
                </div>
                <div>
                    <canvas id="costPer100RepliesChart" width="800" height="400"></canvas>
                </div>
            </div>
            
            <style>
                .time-scale-btn {{
                    background-color: var(--statistics-card);
                    border: 1px solid var(--statistics-border);
                    color: var(--statistics-foreground);
                    padding: 8px 16px;
                    margin: 0 5px;
                    border-radius: 3px;
                    cursor: pointer;
                    font-size: 14px;
                    transition: all 0.3s ease;
                }}
                
                .time-scale-btn:hover {{
                    background-color: var(--statistics-accent);
                }}
                
                .time-scale-btn.active {{
                    background-color: var(--statistics-primary);
                    color: var(--statistics-primary-foreground);
                    border-color: var(--statistics-ring);
                }}
            </style>
            
            <script>
                const allMetricsData = {json.dumps(metrics_data)};
                let currentMetricsCharts = {{}};
                
                const metricsConfigs = {{
                    costPer100Messages: {{
                        id: 'costPer100MessagesChart',
                        title: '花费/消息数量',
                        yAxisLabel: '花费 (¥/100条)',
                        dataKey: 'cost_per_100_messages',
                        color: '{colors["cost_per_100_messages"]}'
                    }},
                    costPerHour: {{
                        id: 'costPerHourChart',
                        title: '花费/时间',
                        yAxisLabel: '花费 (¥/小时)',
                        dataKey: 'cost_per_hour',
                        color: '{colors["cost_per_hour"]}'
                    }},
                    tokensPerHour: {{
                        id: 'tokensPerHourChart',
                        title: 'Token/时间',
                        yAxisLabel: 'Token (/小时)',
                        dataKey: 'tokens_per_hour',
                        color: '{colors["tokens_per_hour"]}'
                    }},
                    costPer100Replies: {{
                        id: 'costPer100RepliesChart',
                        title: '花费/回复数量',
                        yAxisLabel: '花费 (¥/100条)',
                        dataKey: 'cost_per_100_replies',
                        color: '{colors["cost_per_100_replies"]}'
                    }}
                }};
                
                function switchMetricsTimeScale(timeScale) {{
                    // 更新按钮状态
                    document.querySelectorAll('.time-scale-btn').forEach(btn => {{
                        btn.classList.remove('active');
                    }});
                    event.target.classList.add('active');
                    
                    // 更新图表数据
                    const data = allMetricsData[timeScale];
                    updateAllMetricsCharts(data, timeScale);
                }}
                
                function updateAllMetricsCharts(data, timeScale) {{
                    // 销毁现有图表
                    Object.values(currentMetricsCharts).forEach(chart => {{
                        if (chart) chart.destroy();
                    }});
                    
                    currentMetricsCharts = {{}};
                    
                    // 重新创建图表
                    createMetricsChart('costPer100Messages', data, timeScale);
                    createMetricsChart('costPerHour', data, timeScale);
                    createMetricsChart('tokensPerHour', data, timeScale);
                    createMetricsChart('costPer100Replies', data, timeScale);
                }}
                
                function createMetricsChart(chartType, data, timeScale) {{
                    const config = metricsConfigs[chartType];
                    
                    currentMetricsCharts[chartType] = new Chart(document.getElementById(config.id), {{
                        type: 'line',
                        data: {{
                            labels: data.time_labels,
                            datasets: [{{
                                label: config.title,
                                data: data[config.dataKey],
                                borderColor: config.color,
                                backgroundColor: config.color + '20',
                                tension: 0.4,
                                fill: false
                            }}]
                        }},
                        options: {{
                            responsive: true,
                            plugins: {{
                                title: {{
                                    display: true,
                                    text: timeScale + '内' + config.title + '趋势',
                                    font: {{ size: 16 }}
                                }},
                                legend: {{
                                    display: false
                                }}
                            }},
                            scales: {{
                                x: {{
                                    title: {{
                                        display: true,
                                        text: '时间'
                                    }},
                                    ticks: {{
                                        maxTicksLimit: 12
                                    }}
                                }},
                                y: {{
                                    title: {{
                                        display: true,
                                        text: config.yAxisLabel
                                    }},
                                    beginAtZero: true
                                }}
                            }},
                            interaction: {{
                                intersect: false,
                                mode: 'index'
                            }}
                        }}
                    }});
                }}
                
                // 初始化图表（默认7天）
                document.addEventListener('DOMContentLoaded', function() {{
                    updateAllMetricsCharts(allMetricsData['7d'], '7d');
                }});
            </script>
        </div>
        """

