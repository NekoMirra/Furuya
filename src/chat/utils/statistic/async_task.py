"""异步统计输出任务。"""

from __future__ import annotations

from datetime import datetime
import asyncio
import concurrent.futures

from src.common.logger import get_logger
from src.manager.async_task_manager import AsyncTask

from .output_task import StatisticOutputTask
from .service_proxy import refresh_dashboard_statistics_cache

logger = get_logger("maibot_statistic")

class AsyncStatisticOutputTask(AsyncTask):
    """完全异步的统计输出任务 - 更高性能版本"""

    def __init__(self, record_file_path: str | None = None):
        # 启动后立即运行，之后每15分钟输出一次统计数据
        super().__init__(
            task_name="Async Statistics Data Output Task",
            wait_before_start=0,
            run_interval=StatisticOutputTask.RUN_INTERVAL_SECONDS,
        )

        # 直接复用 StatisticOutputTask 的初始化逻辑
        temp_stat_task = StatisticOutputTask(record_file_path)
        self.name_mapping = temp_stat_task.name_mapping
        self.record_file_path = temp_stat_task.record_file_path
        self.stat_period = temp_stat_task.stat_period
        self._statistic_task = temp_stat_task

    async def run(self):
        """完全异步执行统计任务"""

        async def _async_collect_and_output():
            try:
                now = datetime.now()
                loop = asyncio.get_event_loop()

                with concurrent.futures.ThreadPoolExecutor() as executor:
                    logger.info("正在后台收集统计数据...")

                    # 数据收集任务
                    stats = await loop.run_in_executor(executor, self._statistic_task._collect_all_statistics, now)
                    try:
                        await refresh_dashboard_statistics_cache()
                    except Exception as e:
                        logger.warning("刷新 WebUI 统计缓存失败，将继续生成 HTML 报告: {e}", e=e)
                    logger.info("统计数据收集完成")

                    # 创建并发的输出任务
                    output_tasks = [
                        loop.run_in_executor(executor, self._statistic_task._statistic_console_output, stats, now),
                        loop.run_in_executor(executor, self._statistic_task._generate_html_report, stats, now),
                    ]

                    # 等待所有输出任务完成
                    await asyncio.gather(*output_tasks)

                logger.info("统计数据后台输出完成")
            except Exception as e:
                logger.exception("后台统计数据输出过程中发生异常：{e}", e=e)

        # 创建后台任务，立即返回
        asyncio.create_task(_async_collect_and_output())
