from loguru import logger

from config.settings import Settings
from data.market_data import ArbitragePosition
from risk.circuit_breaker import CircuitBreaker
from risk.exposure_monitor import ExposureMonitor
from risk.position_sizer import PositionSizer


class RiskManager:
    """
    中央风控门禁。
    所有开仓意图必须先经过此模块审批。

    检查顺序（任一失败则拒绝）：
    1. 熔断器状态
    2. 现有仓位中是否有单腿暴露（优先处理存量风险）
    3. 仓位规模是否在允许范围内
    4. 资金费率是否仍满足最低阈值
    """

    def __init__(
        self,
        settings: Settings,
        circuit_breaker: CircuitBreaker,
        exposure_monitor: ExposureMonitor,
        position_sizer: PositionSizer,
    ):
        self._settings = settings
        self._cb = circuit_breaker
        self._em = exposure_monitor
        self._ps = position_sizer

    # ------------------------------------------------------------------ #
    # 开仓审批
    # ------------------------------------------------------------------ #

    def approve_entry(
        self,
        symbol: str,
        proposed_size_usdt: float,
        funding_rate: float,
        open_positions: list[ArbitragePosition],
    ) -> tuple[bool, str]:
        """
        审批开仓请求。

        返回：
            (approved: bool, reason: str)
            approved=False 时 reason 说明拒绝原因
        """
        # 1. 熔断器
        if self._cb.is_halted():
            return False, f"熔断器激活: {self._cb.get_halt_reason()}"

        # 2. 检查现有仓位中是否有单腿暴露
        for pos in open_positions:
            exposed, reason = self._em.check_position(pos)
            if exposed:
                return False, f"存在未处理的单腿暴露，禁止开新仓: {reason}"

        # 3. 仓位规模检查
        if proposed_size_usdt <= 0:
            return False, "建议仓位为零，资金费率收益不足以覆盖成本"

        max_size = self._settings.max_position_usdt_per_symbol
        if proposed_size_usdt > max_size:
            proposed_size_usdt = max_size
            logger.warning(f"仓位规模超限，已截断为 {max_size:.2f} USDT")

        # 4. 资金费率阈值
        threshold = self._settings.FUNDING_RATE_ENTRY_THRESHOLD
        if funding_rate < threshold:
            return (
                False,
                f"资金费率 {funding_rate:.4%} 低于入场阈值 {threshold:.4%}",
            )

        # 5. 全局资金约束（防止超过总资本的一定比例）
        max_total = self._settings.TOTAL_CAPITAL_USDT * 0.5  # 最多使用50%资本
        current_exposure = sum(
            p.target_size_usdt for p in open_positions if p.is_active
        )
        if current_exposure + proposed_size_usdt > max_total:
            return (
                False,
                f"总暴露 {current_exposure + proposed_size_usdt:.2f} USDT "
                f"超过上限 {max_total:.2f} USDT",
            )

        logger.info(
            f"✅ 开仓审批通过: {symbol} "
            f"规模={proposed_size_usdt:.2f}USDT "
            f"资金费率={funding_rate:.4%}"
        )
        return True, "approved"

    # ------------------------------------------------------------------ #
    # 平仓审批（通常直接放行）
    # ------------------------------------------------------------------ #

    def approve_exit(self, position: ArbitragePosition) -> tuple[bool, str]:
        """平仓始终放行（不能因为风控而困住仓位）。"""
        logger.info(f"平仓审批放行: {position.symbol}")
        return True, "approved"

    # ------------------------------------------------------------------ #
    # 收益记录（转发给熔断器）
    # ------------------------------------------------------------------ #

    def record_trade_result(self, pnl_usdt: float) -> None:
        self._cb.record_trade(pnl_usdt)

    def maybe_reset_daily(self) -> None:
        self._cb.maybe_reset_daily()

    # ------------------------------------------------------------------ #
    # 状态查询
    # ------------------------------------------------------------------ #

    def get_summary(self) -> dict:
        cb_status = self._cb.get_status()
        return {
            "halted": cb_status["halted"],
            "halt_reason": cb_status["halt_reason"],
            "daily_pnl_usdt": cb_status["daily_pnl_usdt"],
            "consecutive_losses": cb_status["consecutive_losses"],
            "trade_count": cb_status["trade_count"],
        }
