import threading
from datetime import datetime, timezone
from typing import Optional

from loguru import logger

from data.market_data import PriceSnapshot, FundingSnapshot, MarketSnapshot
from exchange.spot import SpotClient
from exchange.futures import FuturesClient
from utils.time_utils import ms_to_datetime


class PriceFeed:
    """
    内存价格缓存。
    通过 REST 轮询更新（每次主循环调用 refresh()）。
    提供过期检测，数据超过 stale_threshold_seconds 秒则标记为不可信。
    线程安全。
    """

    def __init__(
        self,
        spot_client: SpotClient,
        futures_client: FuturesClient,
        stale_threshold_seconds: int = 120,
    ):
        self._spot = spot_client
        self._futures = futures_client
        self._stale_threshold = stale_threshold_seconds
        self._lock = threading.Lock()
        self._price_cache: dict[str, PriceSnapshot] = {}
        self._funding_cache: dict[str, FundingSnapshot] = {}

    def refresh(self, symbols: list[str]) -> None:
        """主循环调用：拉取所有监控币种的最新行情。"""
        for symbol in symbols:
            try:
                self._refresh_symbol(symbol)
            except Exception as e:
                logger.error(f"更新 {symbol} 行情失败: {e}")

    def _refresh_symbol(self, symbol: str) -> None:
        """拉取单个币种的现货 + 合约 + 资金费率数据。"""
        spot_ticker = self._spot.get_book_ticker(symbol)
        futures_ticker = self._futures.get_book_ticker(symbol)
        mark_data = self._futures.get_mark_price(symbol)

        now = datetime.now(timezone.utc)

        price = PriceSnapshot(
            symbol=symbol,
            spot_bid=float(spot_ticker["bidPrice"]),
            spot_ask=float(spot_ticker["askPrice"]),
            futures_bid=float(futures_ticker["bidPrice"]),
            futures_ask=float(futures_ticker["askPrice"]),
            timestamp=now,
        )

        funding = FundingSnapshot(
            symbol=symbol,
            funding_rate=float(mark_data["lastFundingRate"]),
            next_funding_time=ms_to_datetime(int(mark_data["nextFundingTime"])),
            mark_price=float(mark_data["markPrice"]),
            index_price=float(mark_data["indexPrice"]),
            timestamp=now,
        )

        with self._lock:
            self._price_cache[symbol] = price
            self._funding_cache[symbol] = funding

        logger.debug(
            f"{symbol}: 现货={price.spot_mid:.2f} 合约={price.futures_mid:.2f} "
            f"基差={price.basis:.4%} 资金费率={funding.funding_rate:.4%} "
            f"年化={funding.annualized_rate:.1%}"
        )

    def get_snapshot(self, symbol: str) -> Optional[MarketSnapshot]:
        """获取完整市场快照，数据不存在时返回 None。"""
        with self._lock:
            price = self._price_cache.get(symbol)
            funding = self._funding_cache.get(symbol)

        if price is None or funding is None:
            return None

        return MarketSnapshot(symbol=symbol, price=price, funding=funding)

    def get_price(self, symbol: str) -> Optional[PriceSnapshot]:
        with self._lock:
            return self._price_cache.get(symbol)

    def get_funding(self, symbol: str) -> Optional[FundingSnapshot]:
        with self._lock:
            return self._funding_cache.get(symbol)

    def is_stale(self, symbol: str) -> bool:
        """数据超过阈值时间则认为过期。"""
        with self._lock:
            price = self._price_cache.get(symbol)
        if price is None:
            return True
        now = datetime.now(timezone.utc)
        age = (now - price.timestamp).total_seconds()
        return age > self._stale_threshold

    def get_all_symbols(self) -> list[str]:
        with self._lock:
            return list(self._price_cache.keys())
