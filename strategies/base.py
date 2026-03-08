from abc import ABC, abstractmethod

from data.market_data import ArbitragePosition, MarketSnapshot


class BaseStrategy(ABC):
    """
    策略基类。
    每个策略实现此接口，接收市场快照并返回动作（开仓/平仓/无操作）。
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """策略名称（用于日志）。"""

    @abstractmethod
    def on_market_update(self, snapshot: MarketSnapshot) -> str:
        """
        处理最新市场快照。

        返回：
            "enter"  - 请求开仓
            "exit"   - 请求平仓
            "hold"   - 继续持有，无操作
            "skip"   - 条件不满足，跳过
        """

    @abstractmethod
    def get_open_positions(self) -> list[ArbitragePosition]:
        """返回当前策略管理的所有开放仓位。"""
