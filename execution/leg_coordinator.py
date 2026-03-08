from datetime import datetime, timezone

from loguru import logger

from config.constants import StrategyState, MarketType
from config.settings import Settings
from data.market_data import ArbitragePosition
from execution.order_manager import OrderManager
from risk.exposure_monitor import ExposureMonitor


class LegCoordinator:
    """
    双腿原子开平仓协调器。

    开仓顺序（降低单腿暴露风险）：
    1. 先开合约空头（执行更快，流动性更好）
    2. 再买入现货
    3. 若现货买入失败，立即平掉合约空头（应急解仓）

    平仓顺序：
    1. 先卖出现货
    2. 再平合约空头
    3. 任一腿失败均记录告警，让 ExposureMonitor 跟进

    dry_run=True 时不执行真实订单，仅打印意图。
    """

    def __init__(
        self,
        order_manager: OrderManager,
        exposure_monitor: ExposureMonitor,
        settings: Settings,
    ):
        self._om = order_manager
        self._em = exposure_monitor
        self._settings = settings

    # ------------------------------------------------------------------ #
    # 开仓
    # ------------------------------------------------------------------ #

    def open_arb_position(
        self,
        symbol: str,
        size_usdt: float,
        spot_price: float,
        futures_price: float,
        funding_rate: float,
        step_size: float = 0.001,
    ) -> ArbitragePosition:
        """
        同步开仓：先开合约空头，再买入现货。

        返回已开仓的 ArbitragePosition（state=ACTIVE 表示双腿均成功）。
        若任一腿失败，state 保持为 ENTERING，并触发应急解仓。
        """
        from utils.math_utils import qty_from_usdt

        qty = qty_from_usdt(size_usdt, spot_price, step_size)
        if qty <= 0:
            raise ValueError(f"计算数量为零: size_usdt={size_usdt} price={spot_price}")

        position = ArbitragePosition(
            symbol=symbol,
            target_size_usdt=size_usdt,
            spot_qty=0.0,
            futures_qty=0.0,
            spot_entry_price=0.0,
            futures_entry_price=0.0,
            entry_funding_rate=funding_rate,
            entry_time=datetime.now(timezone.utc),
            state=StrategyState.ENTERING,
        )

        logger.info(
            f"开始开仓: {symbol} 规模={size_usdt:.2f}USDT "
            f"数量={qty} 现货价={spot_price:.2f} 期货价={futures_price:.2f}"
        )

        # 第一腿：合约空头
        futures_order = None
        try:
            futures_order = self._om.place_futures_short(symbol, qty)
            futures_fill = self._om.wait_for_fill(
                symbol, futures_order["orderId"], MarketType.FUTURES
            )
            position.futures_qty = self._om.get_filled_qty(futures_fill)
            if position.futures_qty <= 0:
                raise RuntimeError("合约腿成交数量为 0")
            position.futures_entry_price = self._om.get_avg_price(futures_fill) or futures_price
            position.futures_order_id = futures_order["orderId"]
            logger.info(
                f"[{symbol}] 合约空头已开: {position.futures_qty} @ {position.futures_entry_price}"
            )
        except Exception as e:
            logger.error(f"[{symbol}] 合约空头开仓失败: {e}")
            position.state = StrategyState.HALTED
            return position

        # 第二腿：现货买入
        try:
            spot_order = self._om.place_spot_buy(symbol, qty)
            spot_fill = self._om.wait_for_fill(
                symbol, spot_order["orderId"], MarketType.SPOT
            )
            position.spot_qty = self._om.get_filled_qty(spot_fill)
            if position.spot_qty <= 0:
                raise RuntimeError("现货腿成交数量为 0")
            position.spot_entry_price = self._om.get_avg_price(spot_fill) or spot_price
            position.spot_order_id = spot_order["orderId"]
            logger.info(
                f"[{symbol}] 现货买入已完成: {position.spot_qty} @ {position.spot_entry_price}"
            )
        except Exception as e:
            logger.error(f"[{symbol}] 现货买入失败: {e}，启动应急解仓合约腿")
            emergency_closed = self._emergency_close_futures(symbol, position.futures_qty)
            if emergency_closed:
                position.futures_qty = 0.0
            else:
                self._em.check_and_alert(position)
            position.state = StrategyState.HALTED
            return position

        # 双腿均成功
        position.state = StrategyState.ACTIVE
        logger.info(
            f"✅ [{symbol}] 套利仓位已建立 | "
            f"现货 {position.spot_qty} @ {position.spot_entry_price:.2f} | "
            f"合约空 {position.futures_qty} @ {position.futures_entry_price:.2f}"
        )
        return position

    # ------------------------------------------------------------------ #
    # 平仓
    # ------------------------------------------------------------------ #

    def close_arb_position(
        self,
        position: ArbitragePosition,
        exit_reason: str = "normal",
    ) -> dict[str, float | bool]:
        """
        同步平仓：先卖出现货，再平合约空头。

        返回 {"spot_exit_price": float, "futures_exit_price": float, "fully_closed": bool}
        """
        symbol = position.symbol
        position.state = StrategyState.EXITING
        logger.info(f"[{symbol}] 开始平仓，原因: {exit_reason}")

        result: dict[str, float | bool] = {
            "spot_exit_price": 0.0,
            "futures_exit_price": 0.0,
            "fully_closed": False,
        }

        # 第一腿：卖出现货
        if position.spot_qty > 0:
            try:
                spot_order = self._om.place_spot_sell(symbol, position.spot_qty)
                spot_fill = self._om.wait_for_fill(
                    symbol, spot_order["orderId"], MarketType.SPOT
                )
                result["spot_exit_price"] = self._om.get_avg_price(spot_fill)
                position.spot_qty = 0.0
                logger.info(f"[{symbol}] 现货卖出完成 @ {result['spot_exit_price']:.2f}")
            except Exception as e:
                logger.error(f"[{symbol}] 现货卖出失败: {e}")
                self._em.check_and_alert(position)

        # 第二腿：平合约空头
        if position.futures_qty > 0:
            try:
                futures_order = self._om.place_futures_close_short(
                    symbol, position.futures_qty
                )
                futures_fill = self._om.wait_for_fill(
                    symbol, futures_order["orderId"], MarketType.FUTURES
                )
                result["futures_exit_price"] = self._om.get_avg_price(futures_fill)
                position.futures_qty = 0.0
                logger.info(
                    f"[{symbol}] 合约空头平仓完成 @ {result['futures_exit_price']:.2f}"
                )
            except Exception as e:
                logger.error(f"[{symbol}] 合约平仓失败: {e}")
                self._em.check_and_alert(position)

        if position.spot_qty == 0 and position.futures_qty == 0:
            position.state = StrategyState.IDLE
            result["fully_closed"] = True
            self._em.reset_alerts(symbol)
            logger.info(f"✅ [{symbol}] 套利仓位已完全平仓")
        else:
            position.state = StrategyState.HALTED
            self._em.check_and_alert(position)
            logger.warning(f"⚠️ [{symbol}] 平仓不完整，请手动检查")

        return result

    # ------------------------------------------------------------------ #
    # 应急处理
    # ------------------------------------------------------------------ #

    def _emergency_close_futures(self, symbol: str, qty: float) -> bool:
        """应急平掉合约空头（当现货腿失败时）。"""
        if qty <= 0:
            return True
        try:
            logger.warning(f"[{symbol}] 应急平合约空头: {qty}")
            order = self._om.place_futures_close_short(symbol, qty)
            self._om.wait_for_fill(symbol, order["orderId"], MarketType.FUTURES)
            logger.info(f"[{symbol}] 应急合约平仓完成")
            return True
        except Exception as e:
            logger.critical(
                f"[{symbol}] 应急合约平仓失败！请立即手动处理: {e}"
            )
            return False
