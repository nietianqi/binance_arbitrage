import time
from typing import Optional

from loguru import logger

from config.constants import OrderSide, PositionSide, ORDER_FILL_TIMEOUT_SECONDS, MarketType
from exchange.spot import SpotClient
from exchange.futures import FuturesClient


class OrderManager:
    """
    订单管理器：封装下单、查询和等待成交。
    所有下单操作均记录日志。
    """

    def __init__(
        self,
        spot_client: SpotClient,
        futures_client: FuturesClient,
        dry_run: bool = False,
    ):
        self._spot = spot_client
        self._futures = futures_client
        self._dry_run = dry_run

    def place_spot_buy(self, symbol: str, quantity: float) -> dict:
        """现货市价买入。"""
        return self._spot.place_market_order(
            symbol=symbol,
            side=OrderSide.BUY,
            quantity=quantity,
            dry_run=self._dry_run,
        )

    def place_spot_sell(self, symbol: str, quantity: float) -> dict:
        """现货市价卖出。"""
        return self._spot.place_market_order(
            symbol=symbol,
            side=OrderSide.SELL,
            quantity=quantity,
            dry_run=self._dry_run,
        )

    def place_futures_short(self, symbol: str, quantity: float) -> dict:
        """合约市价开空（SELL + SHORT 方向）。"""
        return self._futures.place_market_order(
            symbol=symbol,
            side=OrderSide.SELL,
            quantity=quantity,
            position_side=PositionSide.SHORT,
            dry_run=self._dry_run,
        )

    def place_futures_close_short(self, symbol: str, quantity: float) -> dict:
        """合约市价平空（BUY + SHORT 方向，reduce only）。"""
        return self._futures.place_market_order(
            symbol=symbol,
            side=OrderSide.BUY,
            quantity=quantity,
            position_side=PositionSide.SHORT,
            reduce_only=True,
            dry_run=self._dry_run,
        )

    def cancel_spot_order(self, symbol: str, order_id: int) -> dict:
        """撤销现货订单。"""
        return self._spot.cancel_order(symbol, order_id)

    def cancel_futures_order(self, symbol: str, order_id: int) -> dict:
        """撤销合约订单。"""
        return self._futures.cancel_order(symbol, order_id)

    def wait_for_fill(
        self,
        symbol: str,
        order_id: int,
        market: MarketType,
        timeout_sec: float = ORDER_FILL_TIMEOUT_SECONDS,
        poll_interval: float = 1.0,
    ) -> dict:
        """
        轮询等待订单成交。

        返回最终订单状态。
        超时后抛出 TimeoutError。
        """
        if self._dry_run:
            return {"status": "FILLED", "orderId": order_id, "dryRun": True}

        start = time.monotonic()
        while time.monotonic() - start < timeout_sec:
            try:
                if market == MarketType.SPOT:
                    order = self._spot.get_order(symbol, order_id)
                else:
                    order = self._futures.get_order(symbol, order_id)

                status = order.get("status", "")
                if status == "FILLED":
                    logger.info(f"订单 {order_id} ({market.value}) 已成交")
                    return order
                elif status in ("CANCELED", "EXPIRED", "REJECTED"):
                    raise RuntimeError(
                        f"订单 {order_id} ({market.value}) 状态异常: {status}"
                    )

                logger.debug(f"等待订单 {order_id} ({market.value}) 成交，当前: {status}")
            except Exception as e:
                if "订单" in str(e) and "状态异常" in str(e):
                    raise
                logger.warning(f"查询订单 {order_id} 出错: {e}")

            time.sleep(poll_interval)

        raise TimeoutError(
            f"订单 {order_id} ({market.value} {symbol}) "
            f"在 {timeout_sec}s 内未成交，请手动检查"
        )

    def get_filled_qty(self, order: dict) -> float:
        """从订单响应中提取已成交数量。"""
        if self._dry_run:
            return float(order.get("quantity", 0))
        return float(order.get("executedQty", 0))

    def get_avg_price(self, order: dict) -> float:
        """从订单响应中提取成交均价。"""
        if self._dry_run:
            return 0.0
        return float(order.get("avgPrice", order.get("price", 0)))
