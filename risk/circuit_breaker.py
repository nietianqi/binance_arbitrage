import threading
from datetime import datetime, timezone
from typing import Optional

from loguru import logger

from config.settings import Settings
from utils.time_utils import utcnow, is_new_day


class CircuitBreaker:
    """
    双重熔断机制：
    1. 日亏损熔断：当日 PnL 亏损超过 max_daily_loss_pct * capital 时触发
    2. 连续亏损熔断：连续 max_consecutive_losses 次亏损交易时触发

    HALT 状态只阻止新开仓，已有仓位可正常平仓。
    日亏损熔断在 UTC 零点自动重置；连续亏损熔断需手动重置（reset()）。
    """

    def __init__(self, settings: Settings):
        self._settings = settings
        self._lock = threading.Lock()

        self._daily_pnl: float = 0.0
        self._consecutive_losses: int = 0
        self._halted: bool = False
        self._halt_reason: Optional[str] = None
        self._last_reset_date: datetime = utcnow()
        self._trade_count: int = 0

    # ------------------------------------------------------------------ #
    # 核心接口
    # ------------------------------------------------------------------ #

    def record_trade(self, pnl_usdt: float) -> None:
        """每次交易结束后调用，记录结果并检查熔断条件。"""
        with self._lock:
            self._daily_pnl += pnl_usdt
            self._trade_count += 1

            if pnl_usdt < 0:
                self._consecutive_losses += 1
                logger.warning(
                    f"亏损交易 #{self._consecutive_losses}: "
                    f"本次 {pnl_usdt:.2f} USDT，当日累计 {self._daily_pnl:.2f} USDT"
                )
            else:
                self._consecutive_losses = 0

            self._check_triggers()

    def is_halted(self) -> bool:
        with self._lock:
            return self._halted

    def get_halt_reason(self) -> Optional[str]:
        with self._lock:
            return self._halt_reason

    def get_status(self) -> dict:
        with self._lock:
            return {
                "halted": self._halted,
                "halt_reason": self._halt_reason,
                "daily_pnl_usdt": self._daily_pnl,
                "consecutive_losses": self._consecutive_losses,
                "trade_count": self._trade_count,
                "max_daily_loss_usdt": self._settings.max_daily_loss_usdt,
                "max_consecutive_losses": self._settings.MAX_CONSECUTIVE_LOSSES,
            }

    def get_daily_pnl(self) -> float:
        with self._lock:
            return self._daily_pnl

    def maybe_reset_daily(self) -> bool:
        """检查是否需要重置日统计（UTC 零点后调用）。返回 True 表示发生了重置。"""
        with self._lock:
            if is_new_day(self._last_reset_date):
                logger.info(
                    f"UTC 零点重置日统计 | 昨日 PnL: {self._daily_pnl:.2f} USDT"
                )
                self._daily_pnl = 0.0
                self._last_reset_date = utcnow()
                # 日亏损熔断自动解除；连续亏损熔断保留（需手动 reset）
                if self._halted and "日亏损" in (self._halt_reason or ""):
                    self._halted = False
                    self._halt_reason = None
                    logger.info("日亏损熔断已在零点自动解除")
                return True
            return False

    def manual_reset(self) -> None:
        """运维手动解除熔断（确认原因已处理后调用）。"""
        with self._lock:
            self._halted = False
            self._halt_reason = None
            self._consecutive_losses = 0
            logger.warning("熔断已手动解除，请确认已排查风险原因")

    # ------------------------------------------------------------------ #
    # 内部方法
    # ------------------------------------------------------------------ #

    def _check_triggers(self) -> None:
        """检查并触发熔断（调用时已持有锁）。"""
        # 1. 日亏损熔断
        max_loss = self._settings.max_daily_loss_usdt
        if self._daily_pnl <= -max_loss and not self._halted:
            self._halt(
                f"日亏损熔断：当日亏损 {abs(self._daily_pnl):.2f} USDT"
                f"（上限 {max_loss:.2f} USDT）"
            )
            return

        # 2. 连续亏损熔断
        max_consec = self._settings.MAX_CONSECUTIVE_LOSSES
        if self._consecutive_losses >= max_consec and not self._halted:
            self._halt(
                f"连续亏损熔断：已连续亏损 {self._consecutive_losses} 次"
                f"（上限 {max_consec} 次）"
            )

    def _halt(self, reason: str) -> None:
        """触发熔断（调用时已持有锁）。"""
        self._halted = True
        self._halt_reason = reason
        logger.critical(f"🚨 熔断触发: {reason}")
