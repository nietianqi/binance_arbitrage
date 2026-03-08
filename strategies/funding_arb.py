from loguru import logger

from config.settings import Settings
from config.symbols import get_symbol_config
from data.market_data import ArbitragePosition, MarketSnapshot
from execution.leg_coordinator import LegCoordinator
from risk.risk_manager import RiskManager
from risk.position_sizer import PositionSizer
from strategies.base import BaseStrategy
from utils.time_utils import is_close_to_funding
from utils.math_utils import annualize_funding_rate, estimated_round_trip_cost


class FundingRateArbitrage(BaseStrategy):
    """
    资金费率套利策略。

    状态机：
    IDLE → [满足入场条件] → ENTERING → [双腿成交] → ACTIVE
    ACTIVE → [满足退出条件] → EXITING → [双腿平仓] → IDLE

    每个币种同时最多持有一个套利仓位。
    """

    name = "FundingRateArbitrage"

    def __init__(
        self,
        settings: Settings,
        risk_manager: RiskManager,
        position_sizer: PositionSizer,
        leg_coordinator: LegCoordinator,
        trade_journal=None,
    ):
        self._settings = settings
        self._rm = risk_manager
        self._ps = position_sizer
        self._lc = leg_coordinator
        self._journal = trade_journal
        # 每个币种一个仓位
        self._positions: dict[str, ArbitragePosition] = {}

    # ------------------------------------------------------------------ #
    # BaseStrategy 接口
    # ------------------------------------------------------------------ #

    def on_market_update(self, snapshot: MarketSnapshot) -> str:
        """处理市场更新，返回执行的动作。"""
        symbol = snapshot.symbol
        sym_cfg = get_symbol_config(symbol, self._settings)

        existing = self._positions.get(symbol)

        if existing:
            # 已有活跃仓位：检查是否需要退出
            if existing.is_active:
                if self._should_exit(snapshot, existing, sym_cfg):
                    closed = self._do_exit(symbol, existing, exit_reason="strategy")
                    return "exit" if closed else "hold"
                return "hold"

            # 非活跃但仍有残留仓位：优先尝试收敛风险，不允许开新仓
            if existing.spot_qty > 0 or existing.futures_qty > 0:
                logger.warning(
                    f"[{symbol}] 存在未收敛仓位(state={existing.state})，先执行风险回收平仓"
                )
                closed = self._do_exit(symbol, existing, exit_reason="recovery", record_trade=False)
                return "exit" if closed else "hold"

            # 无暴露残留记录，清理后继续正常流程
            logger.warning(f"[{symbol}] 检测到无暴露的残留仓位记录，已自动清理")
            self._positions.pop(symbol, None)

        # 无仓位：检查是否满足入场条件
        if not self._should_enter(snapshot, sym_cfg):
            return "skip"

        # 计算仓位大小
        size_usdt = self._ps.calculate_size_usdt(
            available_capital_usdt=self._settings.TOTAL_CAPITAL_USDT,
            funding_rate_8h=snapshot.funding.funding_rate,
            symbol_max_usdt=sym_cfg.get("max_position_usdt"),
        )
        if size_usdt <= 0:
            logger.debug(f"[{symbol}] 计算仓位为零，跳过")
            return "skip"

        # 风控审批
        approved, reason = self._rm.approve_entry(
            symbol=symbol,
            proposed_size_usdt=size_usdt,
            funding_rate=snapshot.funding.funding_rate,
            open_positions=list(self._positions.values()),
        )
        if not approved:
            logger.info(f"[{symbol}] 开仓被风控拒绝: {reason}")
            return "skip"

        # 执行开仓
        self._do_enter(snapshot, size_usdt)
        return "enter"

    def get_open_positions(self) -> list[ArbitragePosition]:
        return [
            p
            for p in self._positions.values()
            if p.is_active or p.spot_qty > 0 or p.futures_qty > 0
        ]

    # ------------------------------------------------------------------ #
    # 入场判断
    # ------------------------------------------------------------------ #

    def _should_enter(self, snapshot: MarketSnapshot, sym_cfg: dict) -> bool:
        funding = snapshot.funding
        price = snapshot.price

        # 1. 资金费率足够高
        if funding.funding_rate < sym_cfg["funding_rate_entry_threshold"]:
            logger.debug(
                f"[{snapshot.symbol}] 资金费率 {funding.funding_rate:.4%} "
                f"< 阈值 {sym_cfg['funding_rate_entry_threshold']:.4%}"
            )
            return False

        # 2. 基差不能太大（执行成本可控）
        if abs(price.basis) > sym_cfg["basis_entry_threshold"]:
            logger.debug(
                f"[{snapshot.symbol}] 基差 {price.basis:.4%} 超过阈值"
            )
            return False

        # 3. 不在资金结算时间附近（前后5分钟）
        if is_close_to_funding(funding.next_funding_time, buffer_seconds=300):
            logger.debug(f"[{snapshot.symbol}] 距资金结算过近，暂不开仓")
            return False

        # 4. 净收益 > 0（费率收入 > 往返成本）
        cost = estimated_round_trip_cost()
        annualized = annualize_funding_rate(funding.funding_rate)
        if annualized <= cost:
            logger.debug(
                f"[{snapshot.symbol}] 年化收益 {annualized:.2%} <= 成本 {cost:.2%}"
            )
            return False

        logger.info(
            f"✨ [{snapshot.symbol}] 入场信号: "
            f"资金费率={funding.funding_rate:.4%} "
            f"年化={annualized:.1%} 基差={price.basis:.4%}"
        )
        return True

    # ------------------------------------------------------------------ #
    # 退出判断
    # ------------------------------------------------------------------ #

    def _should_exit(
        self,
        snapshot: MarketSnapshot,
        position: ArbitragePosition,
        sym_cfg: dict,
    ) -> bool:
        funding = snapshot.funding
        price = snapshot.price

        # 1. 资金费率已低于退出阈值
        if funding.funding_rate < sym_cfg["funding_rate_exit_threshold"]:
            logger.info(
                f"[{snapshot.symbol}] 退出信号: 资金费率 {funding.funding_rate:.4%} "
                f"< 退出阈值 {sym_cfg['funding_rate_exit_threshold']:.4%}"
            )
            return True

        # 2. 基差异常扩大
        if abs(price.basis) > sym_cfg["basis_exit_threshold"]:
            logger.info(
                f"[{snapshot.symbol}] 退出信号: 基差 {price.basis:.4%} 异常扩大"
            )
            return True

        # 3. 资金费率为负（反转，对套利不利）
        if funding.funding_rate < 0:
            logger.info(f"[{snapshot.symbol}] 退出信号: 资金费率转负")
            return True

        return False

    # ------------------------------------------------------------------ #
    # 执行开仓 / 平仓
    # ------------------------------------------------------------------ #

    def _do_enter(self, snapshot: MarketSnapshot, size_usdt: float) -> None:
        symbol = snapshot.symbol
        try:
            position = self._lc.open_arb_position(
                symbol=symbol,
                size_usdt=size_usdt,
                spot_price=snapshot.price.spot_ask,  # 买入时用卖一价
                futures_price=snapshot.price.futures_bid,  # 卖出时用买一价
                funding_rate=snapshot.funding.funding_rate,
            )

            if self._journal and position.is_active:
                position.db_id = self._journal.record_position_open(position)

            if position.is_active or position.spot_qty > 0 or position.futures_qty > 0:
                self._positions[symbol] = position
            else:
                self._positions.pop(symbol, None)

            if position.is_active:
                logger.info(f"[{symbol}] 开仓状态=ACTIVE，仓位已纳入策略管理")
            elif position.spot_qty > 0 or position.futures_qty > 0:
                logger.error(
                    f"[{symbol}] 开仓流程异常结束(state={position.state})，"
                    "但存在残留仓位，已保留并在后续循环优先回收"
                )
            else:
                logger.warning(f"[{symbol}] 开仓未完成且无残留仓位，本次不持仓")

        except Exception as e:
            logger.error(f"[{symbol}] 开仓执行失败: {e}")

    def _do_exit(
        self,
        symbol: str,
        position: ArbitragePosition,
        exit_reason: str,
        record_trade: bool = True,
    ) -> bool:
        try:
            was_active = position.is_active
            spot_qty_before = position.spot_qty
            futures_qty_before = position.futures_qty
            exit_prices = self._lc.close_arb_position(position, exit_reason=exit_reason)

            fully_closed = bool(exit_prices.get("fully_closed", False))
            if not fully_closed:
                logger.error(
                    f"[{symbol}] 平仓未完成，仓位仍保留待后续处理 "
                    f"(spot={position.spot_qty}, futures={position.futures_qty})"
                )
                return False

            # 计算基差 PnL
            spot_exit = float(exit_prices.get("spot_exit_price", 0.0))
            futures_exit = float(exit_prices.get("futures_exit_price", 0.0))
            if was_active and spot_exit > 0 and futures_exit > 0:
                spot_pnl = (spot_exit - position.spot_entry_price) * spot_qty_before
                futures_pnl = (
                    position.futures_entry_price - futures_exit
                ) * futures_qty_before
                position.realized_basis_pnl = spot_pnl + futures_pnl

            total_pnl = position.total_pnl
            if was_active and record_trade:
                self._rm.record_trade_result(total_pnl)

            if self._journal and was_active:
                self._journal.record_position_close(
                    position_id=position.db_id,
                    exit_price_spot=spot_exit,
                    exit_price_futures=futures_exit,
                    exit_reason=exit_reason,
                    total_pnl=total_pnl,
                    realized_funding_pnl=position.realized_funding_pnl,
                    realized_basis_pnl=position.realized_basis_pnl,
                )

            if was_active:
                logger.info(
                    f"[{symbol}] 套利平仓完成 | "
                    f"基差PnL={position.realized_basis_pnl:.2f}USDT "
                    f"资金PnL={position.realized_funding_pnl:.2f}USDT "
                    f"合计={total_pnl:.2f}USDT"
                )
            else:
                logger.info(f"[{symbol}] 风险回收平仓完成，残留仓位已清理")

            self._positions.pop(symbol, None)
            return True

        except Exception as e:
            logger.error(f"[{symbol}] 平仓执行失败: {e}")
            return False
