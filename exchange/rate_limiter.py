import time
import threading
from loguru import logger

from config.constants import BINANCE_WEIGHT_LIMIT_PER_MINUTE


class RateLimiter:
    """
    追踪 Binance REST API 的权重消耗（1200权重/分钟）。
    在接近上限时自动等待，避免收到 HTTP 429 / 418 禁令。
    线程安全。
    """

    def __init__(self, limit: int = BINANCE_WEIGHT_LIMIT_PER_MINUTE):
        self._limit = limit
        self._used = 0
        self._window_start = time.monotonic()
        self._lock = threading.Lock()

    def consume(self, weight: int = 1) -> None:
        """记录权重消耗；若即将超限则阻塞等待到下一个窗口。"""
        with self._lock:
            self._refresh_window()
            if self._used + weight > self._limit * 0.9:
                wait_sec = 60 - (time.monotonic() - self._window_start)
                if wait_sec > 0:
                    logger.warning(
                        f"接近频率上限 ({self._used}/{self._limit})，"
                        f"等待 {wait_sec:.1f}s"
                    )
                    time.sleep(wait_sec)
                    self._refresh_window(force=True)
            self._used += weight

    def _refresh_window(self, force: bool = False) -> None:
        elapsed = time.monotonic() - self._window_start
        if force or elapsed >= 60:
            self._used = 0
            self._window_start = time.monotonic()

    @property
    def remaining(self) -> int:
        with self._lock:
            self._refresh_window()
            return self._limit - self._used
