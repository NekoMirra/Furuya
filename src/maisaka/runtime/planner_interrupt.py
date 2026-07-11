"""Planner 打断控制器。"""

from typing import Optional

import asyncio

class PlannerInterruptController:
    """维护当前可打断 Planner 请求与连续打断计数。"""

    def __init__(self) -> None:
        self._flag: Optional[asyncio.Event] = None
        self._requested = False
        self._consecutive_count = 0

    @property
    def consecutive_count(self) -> int:
        """返回连续打断次数。"""

        return self._consecutive_count

    def bind(self, interrupt_flag: asyncio.Event) -> None:
        """绑定当前可打断请求使用的中断标记。"""

        self._flag = interrupt_flag
        self._requested = False

    def unbind(self, interrupt_flag: asyncio.Event, *, interrupted: bool) -> None:
        """解绑当前可打断请求的中断标记，并维护连续打断计数。"""

        if self._flag is interrupt_flag:
            self._flag = None
        self._requested = False
        if not interrupted:
            self._consecutive_count = 0

    def request(self, *, max_consecutive_count: int) -> str:
        """尝试发起打断，返回 request/duplicate/limit/idle。"""

        if self._flag is None:
            return "idle"
        if self._requested:
            return "duplicate"
        if self._consecutive_count >= max_consecutive_count:
            return "limit"

        self._requested = True
        self._consecutive_count += 1
        self._flag.set()
        return "request"
