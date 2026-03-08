import threading
from typing import Optional

from loguru import logger

from config.settings import Settings
from data.market_data import ArbitragePosition


class ExposureMonitor:
    """
    单腿暴露检测器。

    套利仓位的核心风险是"单腿暴露"：
    - 现货已成交但合约未成交 → 纯多头暴露
    - 合约已成交但现货未成交 → 纯空头暴露
    这两种情况都会引入不需要的市场方向风险。

    此模块在每次主循环中检查已有仓位的双腿平衡情况。
    """

    IMBALANCE_THRESHOLD = 0.01  # 1% 以上视为不平衡

    def __init__(self, settings: Settings):
        self._settings = settings
        self._lock = threading.Lock()
        self._alerts_sent: dict[str, int] = {}  # symbol -> alert count

    def check_position(self, position: ArbitragePosition) -> tuple[bool, str]:
        """
        检查仓位是否存在单腿暴露。

        返回：
            (is_exposed, reason)
            is_exposed=True 表示存在不平衡，需要处理
        """
        spot_qty = position.spot_qty
        futures_qty = position.futures_qty

        if spot_qty == 0 and futures_qty == 0:
            return False, ""

        # 一腿为零，另一腿有量 → 完全单腿暴露
        if spot_qty == 0 and futures_qty > 0:
            return True, f"{position.symbol} 合约空头 {futures_qty:.6f} 无对应现货多头"
        if spot_qty > 0 and futures_qty == 0:
            return True, f"{position.symbol} 现货多头 {spot_qty:.6f} 无对应合约空头"

        # 双腿数量不平衡检测
        imbalance = abs(spot_qty - futures_qty) / max(spot_qty, futures_qty)
        if imbalance > self.IMBALANCE_THRESHOLD:
            return (
                True,
                f"{position.symbol} 双腿不平衡: 现货={spot_qty:.6f} "
                f"合约={futures_qty:.6f} 偏差={imbalance:.2%}",
            )

        return False, ""

    def check_and_alert(
        self, position: ArbitragePosition, alert_fn=None
    ) -> bool:
        """
        检查并记录告警。alert_fn 可选传入告警回调。
        返回 True 表示发现暴露。
        """
        is_exposed, reason = self.check_position(position)
        if not is_exposed:
            return False

        symbol = position.symbol
        with self._lock:
            count = self._alerts_sent.get(symbol, 0)
            self._alerts_sent[symbol] = count + 1

        logger.warning(f"⚠️  单腿暴露检测: {reason}")

        if alert_fn:
            try:
                alert_fn("WARNING", "单腿暴露告警", reason)
            except Exception as e:
                logger.error(f"告警发送失败: {e}")

        return True

    def get_imbalance_pct(self, position: ArbitragePosition) -> float:
        """返回双腿数量不平衡比例（0 ~ 1）。"""
        spot = position.spot_qty
        fut = position.futures_qty
        if max(spot, fut) == 0:
            return 0.0
        return abs(spot - fut) / max(spot, fut)

    def reset_alerts(self, symbol: str) -> None:
        """仓位平仓后重置告警计数。"""
        with self._lock:
            self._alerts_sent.pop(symbol, None)
