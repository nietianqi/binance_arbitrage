from enum import Enum


class PositionSide(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"
    BOTH = "BOTH"


class OrderSide(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(str, Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"


class MarketType(str, Enum):
    SPOT = "SPOT"
    FUTURES = "FUTURES"


class StrategyState(str, Enum):
    IDLE = "IDLE"
    ENTERING = "ENTERING"
    ACTIVE = "ACTIVE"
    EXITING = "EXITING"
    HALTED = "HALTED"


# Binance API 基础 URL
SPOT_BASE_URL = "https://api.binance.com"
FUTURES_BASE_URL = "https://fapi.binance.com"
SPOT_TESTNET_URL = "https://testnet.binance.vision"
FUTURES_TESTNET_URL = "https://testnet.binancefuture.com"

# 资金费率每天结算次数
FUNDING_SETTLEMENTS_PER_DAY = 3
# 每年天数
DAYS_PER_YEAR = 365.25
# 资金费率结算间隔（小时）
FUNDING_INTERVAL_HOURS = 8

# Binance REST 频率限制（每分钟权重）
BINANCE_WEIGHT_LIMIT_PER_MINUTE = 1200

# 订单等待超时（秒）
ORDER_FILL_TIMEOUT_SECONDS = 30

# 标准交易手续费（BNB 折扣前）
SPOT_TAKER_FEE = 0.001       # 0.1%
SPOT_MAKER_FEE = 0.001       # 0.1%
FUTURES_TAKER_FEE = 0.0004   # 0.04%
FUTURES_MAKER_FEE = 0.0002   # 0.02%

# 预估滑点
ESTIMATED_SLIPPAGE = 0.0005  # 0.05%
