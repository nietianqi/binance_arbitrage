# 监控的交易对列表（仅高流动性主流币）
# 格式：现货和合约均使用此符号，交易所层负责转换格式
WATCHED_SYMBOLS = [
    "BTCUSDT",
    "ETHUSDT",
]

# 每个币种的个性化配置（覆盖全局设置）
# 未配置的项目使用 settings.py 中的全局值
SYMBOL_OVERRIDES: dict[str, dict] = {
    "BTCUSDT": {
        # BTC 流动性最好，允许稍低的资金费率阈值
        "funding_rate_entry_threshold": 0.0003,
        "max_position_usdt": 5000,
    },
    "ETHUSDT": {
        "funding_rate_entry_threshold": 0.0004,
        "max_position_usdt": 3000,
    },
}


def get_symbol_config(symbol: str, settings) -> dict:
    """返回指定币种的合并配置（个性化覆盖全局）。"""
    base = {
        "funding_rate_entry_threshold": settings.FUNDING_RATE_ENTRY_THRESHOLD,
        "funding_rate_exit_threshold": settings.FUNDING_RATE_EXIT_THRESHOLD,
        "basis_entry_threshold": settings.BASIS_ENTRY_THRESHOLD,
        "basis_exit_threshold": settings.BASIS_EXIT_THRESHOLD,
        "max_position_usdt": settings.max_position_usdt_per_symbol,
    }
    overrides = SYMBOL_OVERRIDES.get(symbol, {})
    base.update(overrides)
    return base
