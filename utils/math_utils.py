from config.constants import (
    FUNDING_SETTLEMENTS_PER_DAY,
    DAYS_PER_YEAR,
    SPOT_TAKER_FEE,
    FUTURES_TAKER_FEE,
    ESTIMATED_SLIPPAGE,
)


def annualize_funding_rate(rate_per_8h: float) -> float:
    """
    将8小时资金费率转换为年化收益率。
    每天结算3次，一年结算次数 = 3 * 365.25
    """
    return rate_per_8h * FUNDING_SETTLEMENTS_PER_DAY * DAYS_PER_YEAR


def calc_basis(spot_price: float, futures_price: float) -> float:
    """
    基差 = (期货价格 - 现货价格) / 现货价格
    正值 = 期货溢价（有利于做空期货）
    负值 = 期货折价（不利于资金费率套利）
    """
    if spot_price <= 0:
        return 0.0
    return (futures_price - spot_price) / spot_price


def estimated_round_trip_cost(
    spot_fee: float = SPOT_TAKER_FEE,
    futures_fee: float = FUTURES_TAKER_FEE,
    slippage: float = ESTIMATED_SLIPPAGE,
) -> float:
    """
    估算一次开仓 + 平仓的总成本（比例）。
    开仓：现货 taker + 合约 taker + 各自滑点
    平仓：现货 taker + 合约 taker + 各自滑点
    """
    one_way = spot_fee + futures_fee + slippage * 2  # 两腿各有滑点
    return one_way * 2  # 开仓 + 平仓


def half_kelly(
    edge: float,
    odds: float = 1.0,
    kelly_fraction: float = 0.5,
    max_fraction: float = 0.25,
) -> float:
    """
    Half-Kelly 仓位系数。

    参数：
        edge: 预期净收益率（年化资金费率 - 成本）
        odds: 赔率（对于近乎无方向风险的套利策略 = 1.0）
        kelly_fraction: Kelly 系数（0.5 = 半凯利，更保守）
        max_fraction: 最大仓位上限（安全钳制）

    返回：
        建议仓位比例（0 ~ max_fraction）
    """
    if odds <= 0 or edge <= 0:
        return 0.0
    full_kelly = edge / odds
    result = full_kelly * kelly_fraction
    return min(max(result, 0.0), max_fraction)


def position_size_usdt(
    capital_usdt: float,
    funding_rate_8h: float,
    kelly_fraction: float = 0.5,
    max_pct: float = 0.08,
) -> float:
    """
    根据资金费率和资本计算建议仓位（USDT）。

    逻辑：
    1. 计算年化净收益率（年化费率 - 往返成本）
    2. 用 Half-Kelly 求仓位系数
    3. 钳制在 max_pct 以内
    """
    annualized = annualize_funding_rate(funding_rate_8h)
    cost = estimated_round_trip_cost()
    edge = annualized - cost

    if edge <= 0:
        return 0.0

    fraction = half_kelly(edge, kelly_fraction=kelly_fraction, max_fraction=max_pct)
    return capital_usdt * fraction


def qty_from_usdt(usdt_amount: float, price: float, step_size: float = 0.001) -> float:
    """
    将 USDT 金额转为资产数量，并按 step_size 取整（向下）。
    step_size 需要根据交易所 exchangeInfo 获取，这里用默认值估算。
    """
    if price <= 0:
        return 0.0
    raw = usdt_amount / price
    return round(raw - (raw % step_size), 8)
