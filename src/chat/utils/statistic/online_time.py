"""在线时间记录任务。"""

from __future__ import annotations

from datetime import datetime

from src.common.logger import get_logger
from src.manager.async_task_manager import AsyncTask

from .service_proxy import local_storage

logger = get_logger("maibot_statistic")

class OnlineTimeRecordTask(AsyncTask):
    """在线时间记录任务"""

    def __init__(self):
        super().__init__(task_name="Online Time Record Task", run_interval=60)

        self.record_id: int | None = None  # Changed to int for Peewee's default ID
        """记录ID"""

        self._init_database()  # 初始化数据库

    @staticmethod
    def _init_database():
        """初始化数据库"""
        from src.common.database.database import get_db_session

        with get_db_session() as _:
            return

    async def run(self):  # sourcery skip: use-named-expression
        try:
            current_time = datetime.now()
            extended_end_time = current_time + timedelta(minutes=1)

            if self.record_id:
                # 如果有记录，则更新结束时间
                from sqlmodel import col, select
                from src.common.database.database import get_db_session
                from src.common.database.database_model import OnlineTime

                with get_db_session() as session:
                    statement = select(OnlineTime).where(col(OnlineTime.id) == self.record_id).limit(1)
                    existing_record = session.exec(statement).first()
                    if existing_record:
                        existing_record.end_timestamp = extended_end_time
                        session.add(existing_record)
                    else:
                        self.record_id = None

            if not self.record_id:  # Check again if record_id was reset or initially None
                # 如果没有记录，检查一分钟以内是否已有记录
                # Look for a record whose end_timestamp is recent enough to be considered ongoing
                from sqlmodel import col, select
                from src.common.database.database import get_db_session
                from src.common.database.database_model import OnlineTime

                with get_db_session() as session:
                    statement = (
                        select(OnlineTime)
                        .where(col(OnlineTime.end_timestamp) >= (current_time - timedelta(minutes=1)))
                        .order_by(col(OnlineTime.end_timestamp).desc())
                        .limit(1)
                    )
                    recent_record = session.exec(statement).first()

                    if recent_record:
                        self.record_id = recent_record.id
                        recent_record.end_timestamp = extended_end_time
                        session.add(recent_record)
                    else:
                        new_record = OnlineTime(
                            timestamp=current_time,
                            start_timestamp=current_time,
                            end_timestamp=extended_end_time,
                            duration_minutes=5,
                        )
                        session.add(new_record)
                        session.flush()
                        self.record_id = new_record.id
        except Exception as e:
            logger.error("在线时间记录失败，错误信息：{e}", e=e)
