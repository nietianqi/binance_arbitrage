from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from config.constants import StrategyState


@dataclass
class FundingSnapshot:
    """当前资金费率快照。"""
    symbol: str
    funding_rate: float           # 当前8小时费率，如 0.0005 = 0.05%
    next_funding_time: datetime   # 下次结算时间（UTC）
    mark_price: float             # 标记价格
    index_price: float            # 指数价格
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def annualized_rate(self) -> float:
        """年化资金费率（每年结算 3 * 365 次）。"""
        return self.funding_rate * 3 * 365

    @property
    def seconds_to_next_funding(self) -> float:
        now = datetime.now(timezone.utc)
        delta = self.next_funding_time - now
        return max(0.0, delta.total_seconds())

    @property
    def is_positive(self) -> bool:
        return self.funding_rate > 0


@dataclass
class PriceSnapshot:
    """现货 + 合约价格快照（同一时刻）。"""
    symbol: str
    spot_bid: float
    spot_ask: float
    futures_bid: float
    futures_ask: float
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def spot_mid(self) -> float:
        return (self.spot_bid + self.spot_ask) / 2

    @property
    def futures_mid(self) -> float:
        return (self.futures_bid + self.futures_ask) / 2

    @property
    def basis(self) -> float:
        """
        基差 = (期货中间价 - 现货中间价) / 现货中间价
        正值 = 期货溢价，负值 = 期货折价
        """
        if self.spot_mid == 0:
            return 0.0
        return (self.futures_mid - self.spot_mid) / self.spot_mid

    @property
    def spread_pct(self) -> float:
        """现货买卖价差百分比。"""
        if self.spot_mid == 0:
            return 0.0
        return (self.spot_ask - self.spot_bid) / self.spot_mid


@dataclass
class MarketSnapshot:
    """一个交易对在某时刻的完整市场状态。"""
    symbol: str
    price: PriceSnapshot
    funding: FundingSnapshot
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class ArbitragePosition:
    """
    一笔套利仓位的完整状态。
    开仓时创建，平仓时更新。
    """
    symbol: str
    target_size_usdt: float        # 目标名义规模（USDT）
    spot_qty: float                # 已持有现货数量
    futures_qty: float             # 已持有合约空头数量（正数）
    spot_entry_price: float        # 现货开仓均价
    futures_entry_price: float     # 合约开仓均价
    entry_funding_rate: float      # 开仓时资金费率
    entry_time: datetime           # 开仓时间（UTC）
    state: StrategyState = StrategyState.IDLE

    # 订单 ID（用于查询状态）
    spot_order_id: Optional[int] = None
    futures_order_id: Optional[int] = None

    # 数据库记录 ID
    db_id: Optional[int] = None

    # 累计收益
    realized_funding_pnl: float = 0.0
    realized_basis_pnl: float = 0.0

    @property
    def total_pnl(self) -> float:
        return self.realized_funding_pnl + self.realized_basis_pnl

    @property
    def is_active(self) -> bool:
        return self.state == StrategyState.ACTIVE

    @property
    def is_hedged(self) -> bool:
        """判断双腿是否基本平衡（误差 < 1%）。"""
        if self.spot_qty == 0:
            return False
        imbalance = abs(self.spot_qty - self.futures_qty) / self.spot_qty
        return imbalance < 0.01

    def spot_value_usdt(self, current_spot_price: float) -> float:
        return self.spot_qty * current_spot_price

    def unrealized_basis_pnl(
        self, current_spot_price: float, current_futures_price: float
    ) -> float:
        """
        未实现基差 PnL：
        现货多头收益 + 合约空头收益
        """
        spot_pnl = (current_spot_price - self.spot_entry_price) * self.spot_qty
        futures_pnl = (self.futures_entry_price - current_futures_price) * self.futures_qty
        return spot_pnl + futures_pnl
