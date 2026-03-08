from loguru import logger

from monitoring.trade_journal import TradeJournal


class MetricsCollector:
    """
    性能指标收集器。
    从 TradeJournal 读取数据，计算关键指标并输出摘要。
    """

    def __init__(self, journal: TradeJournal):
        self._journal = journal

    def get_summary(self) -> dict:
        """返回当前性能摘要字典。"""
        try:
            total_pnl = self._journal.get_total_pnl()
            daily_pnl = self._journal.get_daily_pnl()
            trade_count = self._journal.get_trade_count()
            funding_7d = self._journal.get_funding_income_days(7)
            recent = self._journal.get_recent_trades(limit=20)

            win_rate = self._calc_win_rate(recent)

            return {
                "total_pnl_usdt": round(total_pnl, 4),
                "daily_pnl_usdt": round(daily_pnl, 4),
                "total_trades": trade_count,
                "win_rate_pct": round(win_rate * 100, 1),
                "funding_income_7d_usdt": round(funding_7d, 4),
            }
        except Exception as e:
            logger.error(f"指标计算失败: {e}")
            return {}

    def log_summary(self) -> None:
        """将摘要输出到日志。"""
        summary = self.get_summary()
        if not summary:
            return
        logger.info(
            "📊 性能摘要 | "
            f"总PnL={summary['total_pnl_usdt']:+.2f}USDT "
            f"今日={summary['daily_pnl_usdt']:+.2f}USDT "
            f"胜率={summary['win_rate_pct']}% "
            f"交易={summary['total_trades']}笔 "
            f"7日资金收入={summary['funding_income_7d_usdt']:.2f}USDT"
        )

    @staticmethod
    def _calc_win_rate(trades: list[dict]) -> float:
        if not trades:
            return 0.0
        wins = sum(1 for t in trades if t.get("total_pnl", 0) > 0)
        return wins / len(trades)
