import itertools
import time
from typing import Optional
from loguru import logger

from exchange.client import BinanceClient
from config.constants import OrderSide, OrderType, PositionSide


class FuturesClient:
    """
    币安 U 本位永续合约 REST API 封装（USDT-M Futures）。
    """

    def __init__(self, client: BinanceClient):
        self._c = client
        self._dry_run_order_seq = itertools.count(start=int(time.time() * 1000))

    # ------------------------------------------------------------------ #
    # 行情数据（公开接口）
    # ------------------------------------------------------------------ #

    def get_symbol_price(self, symbol: str) -> float:
        """获取合约最新价格。"""
        data = self._c.get(
            self._c.futures_base,
            "/fapi/v1/ticker/price",
            params={"symbol": symbol},
            weight=1,
        )
        return float(data["price"])

    def get_book_ticker(self, symbol: str) -> dict:
        """获取合约最优买一/卖一。"""
        return self._c.get(
            self._c.futures_base,
            "/fapi/v1/ticker/bookTicker",
            params={"symbol": symbol},
            weight=2,
        )

    def get_mark_price(self, symbol: str) -> dict:
        """
        获取标记价格和当前资金费率。
        返回: {symbol, markPrice, indexPrice, estimatedSettlePrice,
               lastFundingRate, nextFundingTime, ...}
        """
        return self._c.get(
            self._c.futures_base,
            "/fapi/v1/premiumIndex",
            params={"symbol": symbol},
            weight=1,
        )

    def get_funding_rate(self, symbol: str) -> float:
        """获取当前资金费率（浮点数，如 0.0005 表示 0.05%）。"""
        data = self.get_mark_price(symbol)
        return float(data["lastFundingRate"])

    def get_funding_rate_history(self, symbol: str, limit: int = 30) -> list:
        """获取历史资金费率列表（最新在前）。"""
        return self._c.get(
            self._c.futures_base,
            "/fapi/v1/fundingRate",
            params={"symbol": symbol, "limit": limit},
            weight=1,
        )

    def get_next_funding_time(self, symbol: str) -> int:
        """获取下次资金费率结算时间（Unix 毫秒时间戳）。"""
        data = self.get_mark_price(symbol)
        return int(data["nextFundingTime"])

    # ------------------------------------------------------------------ #
    # 账户信息（私有接口）
    # ------------------------------------------------------------------ #

    def get_account(self) -> dict:
        """获取合约账户信息（余额、仓位等）。"""
        return self._c.get(
            self._c.futures_base,
            "/fapi/v2/account",
            signed=True,
            weight=5,
        )

    def get_available_balance(self) -> float:
        """获取可用保证金余额（USDT）。"""
        account = self.get_account()
        for asset in account.get("assets", []):
            if asset["asset"] == "USDT":
                return float(asset["availableBalance"])
        return 0.0

    def get_positions(self) -> list:
        """获取所有持仓信息。"""
        return self._c.get(
            self._c.futures_base,
            "/fapi/v2/positionRisk",
            signed=True,
            weight=5,
        )

    def get_position(self, symbol: str) -> Optional[dict]:
        """获取指定币种的持仓信息，无持仓返回 None。"""
        positions = self.get_positions()
        for p in positions:
            if p["symbol"] == symbol and float(p["positionAmt"]) != 0:
                return p
        return None

    def get_income_history(
        self, income_type: str = "FUNDING_FEE", limit: int = 100
    ) -> list:
        """获取收入历史（默认资金费用）。"""
        return self._c.get(
            self._c.futures_base,
            "/fapi/v1/income",
            params={"incomeType": income_type, "limit": limit},
            signed=True,
            weight=30,
        )

    # ------------------------------------------------------------------ #
    # 账户设置（私有接口）
    # ------------------------------------------------------------------ #

    def set_leverage(self, symbol: str, leverage: int) -> dict:
        """设置杠杆倍数。"""
        return self._c.post(
            self._c.futures_base,
            "/fapi/v1/leverage",
            params={"symbol": symbol, "leverage": leverage},
            weight=1,
        )

    def set_margin_type(self, symbol: str, margin_type: str = "ISOLATED") -> dict:
        """设置全仓/逐仓（CROSSED/ISOLATED）。"""
        try:
            return self._c.post(
                self._c.futures_base,
                "/fapi/v1/marginType",
                params={"symbol": symbol, "marginType": margin_type},
                weight=1,
            )
        except Exception as e:
            # 已经是目标类型时 Binance 会返回错误，忽略
            if "No need to change" in str(e):
                return {}
            raise

    # ------------------------------------------------------------------ #
    # 下单接口（私有接口）
    # ------------------------------------------------------------------ #

    def place_market_order(
        self,
        symbol: str,
        side: OrderSide,
        quantity: float,
        position_side: PositionSide = PositionSide.BOTH,
        reduce_only: bool = False,
        dry_run: bool = False,
    ) -> dict:
        """
        下合约市价单。
        reduce_only=True 用于平仓单（不开新仓）。
        dry_run=True 返回本地模拟成交订单，不请求交易所。
        """
        params = {
            "symbol": symbol,
            "side": side.value,
            "type": OrderType.MARKET.value,
            "quantity": f"{quantity:.8f}",
            "positionSide": position_side.value,
        }
        if reduce_only and position_side == PositionSide.BOTH:
            params["reduceOnly"] = "true"

        endpoint = "/fapi/v1/order"
        logger.info(
            f"{'[DRY-RUN] ' if dry_run else ''}合约市价单: "
            f"{side.value} {quantity} {symbol} "
            f"positionSide={position_side.value} reduceOnly={reduce_only}"
        )
        if dry_run:
            order_id = next(self._dry_run_order_seq)
            return {
                "symbol": symbol,
                "orderId": order_id,
                "clientOrderId": f"dry-run-{order_id}",
                "transactTime": int(time.time() * 1000),
                "status": "FILLED",
                "type": OrderType.MARKET.value,
                "side": side.value,
                "positionSide": position_side.value,
                "reduceOnly": reduce_only,
                "origQty": f"{float(quantity):.8f}",
                "executedQty": f"{float(quantity):.8f}",
                "avgPrice": "0.00000000",
                "price": "0.00000000",
                "dryRun": True,
            }
        return self._c.post(self._c.futures_base, endpoint, params=params, weight=1)

    def cancel_order(self, symbol: str, order_id: int) -> dict:
        """撤销合约订单。"""
        return self._c.delete(
            self._c.futures_base,
            "/fapi/v1/order",
            params={"symbol": symbol, "orderId": order_id},
            weight=1,
        )

    def get_order(self, symbol: str, order_id: int) -> dict:
        """查询合约订单状态。"""
        return self._c.get(
            self._c.futures_base,
            "/fapi/v1/order",
            params={"symbol": symbol, "orderId": order_id},
            signed=True,
            weight=1,
        )

    def get_open_orders(self, symbol: Optional[str] = None) -> list:
        """获取合约所有挂单。"""
        params = {}
        if symbol:
            params["symbol"] = symbol
        return self._c.get(
            self._c.futures_base,
            "/fapi/v1/openOrders",
            params=params,
            signed=True,
            weight=1,
        )

    def close_all_positions(self, symbol: str) -> list:
        """平掉指定币种所有仓位（紧急用）。"""
        position = self.get_position(symbol)
        if not position:
            return []

        amt = float(position["positionAmt"])
        if amt == 0:
            return []

        side = OrderSide.SELL if amt > 0 else OrderSide.BUY
        qty = abs(amt)
        result = self.place_market_order(
            symbol, side, qty, reduce_only=True
        )
        logger.warning(f"紧急平仓: {symbol} {side.value} {qty}")
        return [result]
