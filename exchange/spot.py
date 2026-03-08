import itertools
import time
from typing import Optional
from loguru import logger

from exchange.client import BinanceClient
from config.constants import OrderSide, OrderType


class SpotClient:
    """
    币安现货 REST API 封装。
    所有接口均通过 BinanceClient 路由，自动处理签名和频率限制。
    """

    def __init__(self, client: BinanceClient):
        self._c = client
        # 干跑模式下生成本地订单 ID，避免后续流程依赖真实交易所返回。
        self._dry_run_order_seq = itertools.count(start=int(time.time() * 1000))

    # ------------------------------------------------------------------ #
    # 行情数据（公开接口）
    # ------------------------------------------------------------------ #

    def get_symbol_price(self, symbol: str) -> float:
        """获取现货最新价格。"""
        data = self._c.get(
            self._c.spot_base,
            "/api/v3/ticker/price",
            params={"symbol": symbol},
            weight=1,
        )
        return float(data["price"])

    def get_book_ticker(self, symbol: str) -> dict:
        """获取最优买一/卖一。返回 {bidPrice, bidQty, askPrice, askQty}。"""
        return self._c.get(
            self._c.spot_base,
            "/api/v3/ticker/bookTicker",
            params={"symbol": symbol},
            weight=2,
        )

    def get_order_book(self, symbol: str, limit: int = 5) -> dict:
        """获取订单簿（前 limit 档）。"""
        return self._c.get(
            self._c.spot_base,
            "/api/v3/depth",
            params={"symbol": symbol, "limit": limit},
            weight=2,
        )

    def get_exchange_info(self, symbol: str) -> dict:
        """获取交易对规则（最小下单量、精度等）。"""
        return self._c.get(
            self._c.spot_base,
            "/api/v3/exchangeInfo",
            params={"symbol": symbol},
            weight=10,
        )

    # ------------------------------------------------------------------ #
    # 账户信息（私有接口）
    # ------------------------------------------------------------------ #

    def get_account(self) -> dict:
        """获取现货账户信息。"""
        return self._c.get(
            self._c.spot_base,
            "/api/v3/account",
            signed=True,
            weight=10,
        )

    def get_balances(self) -> dict[str, float]:
        """
        获取非零余额字典。
        返回 {"USDT": 1000.0, "BTC": 0.05, ...}
        """
        account = self.get_account()
        return {
            b["asset"]: float(b["free"])
            for b in account.get("balances", [])
            if float(b["free"]) > 0 or float(b["locked"]) > 0
        }

    def get_usdt_balance(self) -> float:
        """获取可用 USDT 余额。"""
        balances = self.get_balances()
        return balances.get("USDT", 0.0)

    # ------------------------------------------------------------------ #
    # 下单接口（私有接口）
    # ------------------------------------------------------------------ #

    def place_market_order(
        self,
        symbol: str,
        side: OrderSide,
        quantity: float,
        dry_run: bool = False,
    ) -> dict:
        """
        下市价单。
        dry_run=True 时返回本地模拟成交订单（不请求交易所）。
        """
        params = {
            "symbol": symbol,
            "side": side.value,
            "type": OrderType.MARKET.value,
            "quantity": f"{quantity:.8f}",
        }
        endpoint = "/api/v3/order/test" if dry_run else "/api/v3/order"
        logger.info(
            f"{'[DRY-RUN] ' if dry_run else ''}现货市价单: "
            f"{side.value} {quantity} {symbol}"
        )
        if dry_run:
            return self._build_dry_run_order(
                symbol=symbol,
                side=side,
                quantity=quantity,
                order_type=OrderType.MARKET.value,
            )
        return self._c.post(self._c.spot_base, endpoint, params=params, weight=1)

    def place_limit_order(
        self,
        symbol: str,
        side: OrderSide,
        quantity: float,
        price: float,
        time_in_force: str = "GTC",
        dry_run: bool = False,
    ) -> dict:
        """下限价单；dry_run=True 时返回本地模拟订单。"""
        params = {
            "symbol": symbol,
            "side": side.value,
            "type": OrderType.LIMIT.value,
            "quantity": f"{quantity:.8f}",
            "price": f"{price:.8f}",
            "timeInForce": time_in_force,
        }
        endpoint = "/api/v3/order/test" if dry_run else "/api/v3/order"
        logger.info(
            f"{'[DRY-RUN] ' if dry_run else ''}现货限价单: "
            f"{side.value} {quantity} {symbol} @ {price}"
        )
        if dry_run:
            return self._build_dry_run_order(
                symbol=symbol,
                side=side,
                quantity=quantity,
                order_type=OrderType.LIMIT.value,
                price=price,
                time_in_force=time_in_force,
            )
        return self._c.post(self._c.spot_base, endpoint, params=params, weight=1)

    def cancel_order(self, symbol: str, order_id: int) -> dict:
        """撤销订单。"""
        return self._c.delete(
            self._c.spot_base,
            "/api/v3/order",
            params={"symbol": symbol, "orderId": order_id},
            weight=1,
        )

    def get_order(self, symbol: str, order_id: int) -> dict:
        """查询订单状态。"""
        return self._c.get(
            self._c.spot_base,
            "/api/v3/order",
            params={"symbol": symbol, "orderId": order_id},
            signed=True,
            weight=4,
        )

    def get_open_orders(self, symbol: Optional[str] = None) -> list:
        """获取所有挂单。"""
        params = {}
        if symbol:
            params["symbol"] = symbol
        return self._c.get(
            self._c.spot_base,
            "/api/v3/openOrders",
            params=params,
            signed=True,
            weight=6,
        )

    def _build_dry_run_order(
        self,
        symbol: str,
        side: OrderSide,
        quantity: float,
        order_type: str,
        price: Optional[float] = None,
        time_in_force: str = "GTC",
    ) -> dict:
        order_id = next(self._dry_run_order_seq)
        order_price = 0.0 if price is None else float(price)
        return {
            "symbol": symbol,
            "orderId": order_id,
            "clientOrderId": f"dry-run-{order_id}",
            "transactTime": int(time.time() * 1000),
            "price": f"{order_price:.8f}",
            "origQty": f"{float(quantity):.8f}",
            "executedQty": f"{float(quantity):.8f}",
            "cummulativeQuoteQty": "0.00000000",
            "status": "FILLED",
            "timeInForce": time_in_force,
            "type": order_type,
            "side": side.value,
            "dryRun": True,
        }
