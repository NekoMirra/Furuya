"""Maisaka runtime 裁切历史学习混入。"""

from __future__ import annotations

from typing import Sequence

import asyncio
import time

from src.common.logger import get_logger
from src.maisaka.context.messages import LLMContextMessage
from src.services.message_word_frequency_service import update_high_frequency_terms_from_context_messages

logger = get_logger("maisaka_runtime")


class MaisakaRuntimeLearningMixin:
    """表达/行为/黑话/高频词后台学习。"""

    async def _trigger_trimmed_history_learning(self, context_messages: Sequence[LLMContextMessage]) -> None:
        """提交对 Maisaka 裁切历史的后台学习任务。"""

        if not context_messages:
            return
        if self._trimmed_history_learning_task is not None and not self._trimmed_history_learning_task.done():
            logger.info("{self_log_prefix} 裁切历史学习仍在后台运行，跳过新的学习批次", self_log_prefix=self.log_prefix)
            return

        enable_expression_learning = self._enable_expression_learning
        enable_behavior_learning = self._enable_behavior_learning
        enable_jargon_learning = self._enable_jargon_learning
        enable_high_frequency_learning = enable_expression_learning or enable_jargon_learning
        if (
            not enable_expression_learning
            and not enable_behavior_learning
            and not enable_jargon_learning
            and not enable_high_frequency_learning
        ):
            logger.debug("{self_log_prefix} 表达学习、行为学习、黑话学习和高频词学习均未启用，跳过裁切历史学习", self_log_prefix=self.log_prefix)
            return

        pending_context_count = len(context_messages)
        if not self._should_trigger_learning(
            enabled=(
                enable_expression_learning
                or enable_behavior_learning
                or enable_jargon_learning
                or enable_high_frequency_learning
            ),
            feature_name="表达/行为/黑话/高频词学习",
            last_extraction_time=self._last_expression_extraction_time,
            pending_count=pending_context_count,
            min_messages_for_extraction=min(
                self._expression_learner.min_messages_for_extraction,
                self._jargon_learner.min_messages_for_extraction,
                self._behavior_learner.min_messages_for_extraction,
            ),
        ):
            return

        self._last_expression_extraction_time = time.time()
        logger.info(
            f"{self.log_prefix} 提交裁切历史后台学习: "
            f"裁切上下文消息数量={pending_context_count} "
            f"是否启用表达学习={enable_expression_learning} "
            f"是否启用行为学习={enable_behavior_learning} "
            f"是否启用黑话学习={enable_jargon_learning} "
            f"是否启用高频词学习={enable_high_frequency_learning}"
        )

        self._trimmed_history_learning_task = asyncio.create_task(
            self._run_trimmed_history_learning(
                list(context_messages),
                enable_expression_learning=enable_expression_learning,
                enable_behavior_learning=enable_behavior_learning,
                enable_jargon_learning=enable_jargon_learning,
                enable_high_frequency_learning=enable_high_frequency_learning,
            )
        )
        self._trimmed_history_learning_task.add_done_callback(self._handle_trimmed_history_learning_done)

    async def _run_trimmed_history_learning(
        self,
        context_messages: Sequence[LLMContextMessage],
        *,
        enable_expression_learning: bool,
        enable_behavior_learning: bool,
        enable_jargon_learning: bool,
        enable_high_frequency_learning: bool,
    ) -> None:
        """在后台并行执行表达、行为、黑话与高频词学习。"""

        async def run_expression_learning() -> bool:
            try:
                return await self._expression_learner.learn_from_context_messages(context_messages)
            except Exception:
                logger.exception("{log_prefix} 裁切历史表达学习异常", log_prefix=self.log_prefix)
                return False

        async def run_jargon_learning() -> bool:
            try:
                return await self._jargon_learner.learn_from_context_messages(
                    context_messages,
                    self._jargon_miner,
                )
            except Exception:
                logger.exception("{log_prefix} 裁切历史黑话学习异常", log_prefix=self.log_prefix)
                return False

        async def run_behavior_learning() -> bool:
            try:
                return await self._behavior_learner.learn_from_context_messages(context_messages)
            except Exception:
                logger.exception("{log_prefix} 裁切历史行为学习异常", log_prefix=self.log_prefix)
                return False

        async def run_high_frequency_learning() -> bool:
            try:
                updated_count = update_high_frequency_terms_from_context_messages(context_messages)
            except Exception:
                logger.exception("{log_prefix} 裁切历史高频词学习异常", log_prefix=self.log_prefix)
                return False
            if updated_count <= 0:
                logger.debug("{self_log_prefix} 裁切历史高频词学习未产生词条", self_log_prefix=self.log_prefix)
                return False
            logger.info("{self_log_prefix} 裁切历史高频词学习完成: 更新词条数={updated_count}", self_log_prefix=self.log_prefix, updated_count=updated_count)
            return True

        learner_tasks: list[asyncio.Task[bool]] = []
        if enable_expression_learning:
            learner_tasks.append(asyncio.create_task(run_expression_learning()))
        if enable_jargon_learning:
            learner_tasks.append(asyncio.create_task(run_jargon_learning()))
        if enable_behavior_learning:
            learner_tasks.append(asyncio.create_task(run_behavior_learning()))
        if enable_high_frequency_learning:
            learner_tasks.append(asyncio.create_task(run_high_frequency_learning()))
        if not learner_tasks:
            return

        results = await asyncio.gather(*learner_tasks)
        if any(results):
            logger.info("{self_log_prefix} 裁切历史学习成功", self_log_prefix=self.log_prefix)
        else:
            logger.debug("{self_log_prefix} 裁切历史学习未产生结果", self_log_prefix=self.log_prefix)

    def _handle_trimmed_history_learning_done(self, task: asyncio.Task[None]) -> None:
        """清理裁切历史后台学习任务状态。"""

        if self._trimmed_history_learning_task is task:
            self._trimmed_history_learning_task = None
        if task.cancelled():
            logger.debug("{self_log_prefix} 裁切历史后台学习已取消", self_log_prefix=self.log_prefix)
            return
        try:
            task.result()
        except Exception as exc:
            logger.error("{self_log_prefix} 裁切历史后台学习任务异常: {exc}", self_log_prefix=self.log_prefix, exc=exc)

    async def _cancel_trimmed_history_learning_task(self) -> None:
        """取消当前会话正在运行的裁切历史后台学习任务。"""

        task = self._trimmed_history_learning_task
        if task is None:
            return
        if task.done():
            self._trimmed_history_learning_task = None
            return

        task.cancel()
        try:
            await asyncio.wait_for(task, timeout=3.0)
        except asyncio.CancelledError:
            pass
        except asyncio.TimeoutError:
            logger.warning("{self_log_prefix} 等待裁切历史后台学习取消超时，继续停止运行时", self_log_prefix=self.log_prefix)
        except Exception as exc:
            logger.error("{self_log_prefix} 裁切历史后台学习取消时异常: {exc}", self_log_prefix=self.log_prefix, exc=exc)
        finally:
            if self._trimmed_history_learning_task is task:
                self._trimmed_history_learning_task = None

    def _should_trigger_learning(
        self,
        *,
        enabled: bool,
        feature_name: str,
        last_extraction_time: float,
        pending_count: int,
        min_messages_for_extraction: int,
    ) -> bool:
        """判断周期性学习任务是否满足执行条件。"""

        if not enabled:
            logger.debug("{self_log_prefix} {feature_name}未启用，跳过本轮学习", self_log_prefix=self.log_prefix, feature_name=feature_name)
            return False

        elapsed = time.time() - last_extraction_time
        if elapsed < self._min_extraction_interval:
            logger.debug(
                f"{self.log_prefix} {feature_name}触发间隔不足: "
                f"已过={elapsed:.2f} 秒 阈值={self._min_extraction_interval} 秒"
            )
            return False

        if pending_count < min_messages_for_extraction:
            logger.debug(
                f"{self.log_prefix} {feature_name}待处理消息不足: "
                f"待处理={pending_count} 阈值={min_messages_for_extraction} "
                f"缓存总量={len(self.message_cache)}"
            )
            return False

        return True

