from loguru import logger

from config.settings import Settings
from utils.math_utils import (
    annualize_funding_rate,
    estimated_round_trip_cost,
    half_kelly,
    qty_from_usdt,
)


class PositionSizer:
    """
    Half-Kelly 仓位计算器。

    计算流程：
    1. 年化净收益率 = 年化资金费率 - 预估往返成本
    2. Kelly 系数 = (净收益率 / 赔率) * kelly_fraction
    3. 建议仓位 = 总资本 * Kelly系数
    4. 钳制到单币种仓位上限
    """

    def __init__(self, settings: Settings):
        self._settings = settings

    def calculate_size_usdt(
        self,
        available_capital_usdt: float,
        funding_rate_8h: float,
        symbol_max_usdt: float = None,
    ) -> float:
        """
        计算建议开仓规模（USDT）。

        参数：
            available_capital_usdt: 当前可用资金（USDT）
            funding_rate_8h: 当前资金费率（8小时，如 0.0005）
            symbol_max_usdt: 该币种的仓位上限（默认使用全局配置）

        返回：
            建议仓位（USDT），0 表示不建议开仓
        """
        if funding_rate_8h <= 0:
            return 0.0

        annualized = annualize_funding_rate(funding_rate_8h)
        cost = estimated_round_trip_cost()
        edge = annualized - cost

        if edge <= 0:
            logger.debug(
                f"净收益率为负（年化 {annualized:.1%} - 成本 {cost:.1%}），跳过开仓"
            )
            return 0.0

        fraction = half_kelly(
            edge=edge,
            odds=1.0,
            kelly_fraction=self._settings.KELLY_FRACTION,
            max_fraction=self._settings.MAX_POSITION_PCT_PER_SYMBOL,
        )

        raw_size = self._settings.TOTAL_CAPITAL_USDT * fraction
        cap = symbol_max_usdt or self._settings.max_position_usdt_per_symbol
        size = min(raw_size, cap, available_capital_usdt)

        logger.info(
            f"仓位计算 | 资金费率={funding_rate_8h:.4%} "
            f"年化={annualized:.1%} 净边际={edge:.1%} "
            f"Kelly系数={fraction:.3f} 建议规模={size:.2f}USDT"
        )
        return max(0.0, size)

    def calculate_qty(
        self,
        size_usdt: float,
        price: float,
        step_size: float = 0.001,
    ) -> float:
        """将 USDT 规模转换为资产数量（向下取整到步进精度）。"""
        return qty_from_usdt(size_usdt, price, step_size)
