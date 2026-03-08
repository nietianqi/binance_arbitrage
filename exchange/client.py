import hashlib
import hmac
import time
from typing import Any, Optional
from urllib.parse import urlencode

import requests
from loguru import logger

from config.constants import (
    SPOT_BASE_URL,
    FUTURES_BASE_URL,
    SPOT_TESTNET_URL,
    FUTURES_TESTNET_URL,
)
from exchange.rate_limiter import RateLimiter


class BinanceAPIError(Exception):
    """Binance API 返回的业务错误。"""

    def __init__(self, code: int, msg: str):
        self.code = code
        self.msg = msg
        super().__init__(f"Binance API Error {code}: {msg}")


class BinanceClient:
    """
    Binance REST API 基础封装。
    处理 HMAC-SHA256 签名、时间戳注入和错误解析。
    不直接调用业务接口，由 SpotClient / FuturesClient 继承使用。
    """

    def __init__(
        self,
        api_key: str,
        api_secret: str,
        testnet: bool = True,
        rate_limiter: Optional[RateLimiter] = None,
    ):
        if not api_key or not api_secret:
            raise ValueError(
                "API Key 和 Secret 不能为空。"
                "请在 .env 文件中配置 BINANCE_API_KEY 和 BINANCE_API_SECRET。"
            )
        self._api_key = api_key
        self._api_secret = api_secret.encode()
        self._testnet = testnet
        self._rate_limiter = rate_limiter or RateLimiter()
        self._session = requests.Session()
        self._session.headers.update({"X-MBX-APIKEY": self._api_key})

        if testnet:
            logger.warning("⚠️  运行在测试网络 (Testnet) 模式，不使用真实资金")

    @property
    def spot_base(self) -> str:
        return SPOT_TESTNET_URL if self._testnet else SPOT_BASE_URL

    @property
    def futures_base(self) -> str:
        return FUTURES_TESTNET_URL if self._testnet else FUTURES_BASE_URL

    def _sign(self, params: dict) -> str:
        query = urlencode(params, doseq=True)
        return hmac.new(self._api_secret, query.encode(), hashlib.sha256).hexdigest()

    def _timestamp(self) -> int:
        return int(time.time() * 1000)

    def request(
        self,
        method: str,
        base_url: str,
        endpoint: str,
        params: Optional[dict] = None,
        signed: bool = False,
        weight: int = 1,
    ) -> Any:
        """
        发起 HTTP 请求。
        signed=True 时自动附加 timestamp 和 signature。
        """
        self._rate_limiter.consume(weight)
        params = params or {}

        if signed:
            params["timestamp"] = self._timestamp()
            params["signature"] = self._sign(params)

        url = base_url.rstrip("/") + endpoint
        try:
            resp = self._session.request(
                method, url, params=params if method == "GET" else None,
                data=params if method != "GET" else None,
                timeout=10,
            )
        except requests.RequestException as e:
            raise ConnectionError(f"网络请求失败: {e}") from e

        if not resp.ok:
            try:
                err = resp.json()
                raise BinanceAPIError(err.get("code", -1), err.get("msg", resp.text))
            except ValueError:
                resp.raise_for_status()

        return resp.json()

    def get(self, base_url: str, endpoint: str, params: dict = None,
            signed: bool = False, weight: int = 1) -> Any:
        return self.request("GET", base_url, endpoint, params, signed, weight)

    def post(self, base_url: str, endpoint: str, params: dict = None,
             signed: bool = True, weight: int = 1) -> Any:
        return self.request("POST", base_url, endpoint, params, signed, weight)

    def delete(self, base_url: str, endpoint: str, params: dict = None,
               signed: bool = True, weight: int = 1) -> Any:
        return self.request("DELETE", base_url, endpoint, params, signed, weight)

    def ping(self) -> bool:
        """测试连通性。"""
        try:
            self.get(self.spot_base, "/api/v3/ping", weight=1)
            return True
        except Exception:
            return False

    def get_server_time(self) -> int:
        """获取服务器时间戳（毫秒）。"""
        data = self.get(self.spot_base, "/api/v3/time", weight=1)
        return data["serverTime"]
