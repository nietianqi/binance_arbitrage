from collections import deque
from typing import Callable, Optional

from loguru import logger

from data.market_data import ArbitragePosition, MarketSnapshot
from strategies.base import BaseStrategy
from utils.math_utils import annualize_funding_rate


class BasisMonitor(BaseStrategy):
    """
    期现基差监控器（只读策略，不下单）。

    功能：
    - 追踪每个币种的期现价差（basis）历史
    - 当基差异常时触发告警
    - 打印市场概况（有利于运维判断）
    """

    name = "BasisMonitor"

    def __init__(
        self,
        alert_threshold: float = 0.005,
        history_size: int = 100,
        alert_fn: Optional[Callable] = None,
    ):
        self._threshold = alert_threshold
        self._alert_fn = alert_fn
        self._basis_history: dict[str, deque] = {}
        self._funding_history: dict[str, deque] = {}
        self._max_history = history_size

    # ------------------------------------------------------------------ #
    # BaseStrategy 接口
    # ------------------------------------------------------------------ #

    def on_market_update(self, snapshot: MarketSnapshot) -> str:
        symbol = snapshot.symbol
        basis = snapshot.price.basis
        funding_rate = snapshot.funding.funding_rate
        annualized = annualize_funding_rate(funding_rate)

        # 记录历史
        if symbol not in self._basis_history:
            self._basis_history[symbol] = deque(maxlen=self._max_history)
            self._funding_history[symbol] = deque(maxlen=self._max_history)
        self._basis_history[symbol].append(basis)
        self._funding_history[symbol].append(funding_rate)

        # 统计
        avg_basis = sum(self._basis_history[symbol]) / len(self._basis_history[symbol])
        avg_funding = sum(self._funding_history[symbol]) / len(self._funding_history[symbol])

        logger.info(
            f"[BASIS] {symbol}: "
            f"现货={snapshot.price.spot_mid:.2f} "
            f"合约={snapshot.price.futures_mid:.2f} "
            f"基差={basis:.4%}(均值{avg_basis:.4%}) "
            f"资金费率={funding_rate:.4%} 年化={annualized:.1%} "
            f"(均值{annualize_funding_rate(avg_funding):.1%}) "
            f"距结算={snapshot.funding.seconds_to_next_funding/60:.0f}min"
        )

        # 告警：基差异常
        if abs(basis) > self._threshold:
            msg = (
                f"{symbol} 基差异常: {basis:.4%} "
                f"(阈值 ±{self._threshold:.4%})"
            )
            logger.warning(f"⚠️  {msg}")
            if self._alert_fn:
                try:
                    self._alert_fn("WARNING", "基差异常告警", msg)
                except Exception as e:
                    logger.error(f"告警发送失败: {e}")

        return "skip"  # 监控器不触发交易

    def get_open_positions(self) -> list[ArbitragePosition]:
        return []  # 监控器不持仓

    # ------------------------------------------------------------------ #
    # 数据查询
    # ------------------------------------------------------------------ #

    def get_basis_history(self, symbol: str) -> list[float]:
        h = self._basis_history.get(symbol)
        return list(h) if h else []

    def get_funding_history(self, symbol: str) -> list[float]:
        h = self._funding_history.get(symbol)
        return list(h) if h else []

    def get_avg_basis(self, symbol: str) -> float:
        h = self._basis_history.get(symbol)
        if not h:
            return 0.0
        return sum(h) / len(h)

    def get_avg_funding_rate(self, symbol: str) -> float:
        h = self._funding_history.get(symbol)
        if not h:
            return 0.0
        return sum(h) / len(h)
