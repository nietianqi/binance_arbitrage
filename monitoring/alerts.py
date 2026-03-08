import time
import threading
from typing import Optional

import requests
from loguru import logger

from config.settings import Settings


class AlertDispatcher:
    """
    告警分发器。
    支持：日志告警（默认）+ Telegram（可选，需配置 Bot Token）。
    内置频率限制，同一告警类型 5 分钟内不重复发送。
    """

    COOLDOWN_SECONDS = 300  # 5 分钟冷却

    def __init__(self, settings: Settings):
        self._settings = settings
        self._lock = threading.Lock()
        self._last_sent: dict[str, float] = {}

    def send(
        self,
        level: str,
        title: str,
        body: str,
        data: Optional[dict] = None,
    ) -> None:
        """
        发送告警。
        level: "INFO" | "WARNING" | "CRITICAL"
        """
        key = f"{level}:{title}"
        if self._is_rate_limited(key):
            return

        message = self._format_message(level, title, body, data)

        # 日志输出
        log_fn = {
            "INFO": logger.info,
            "WARNING": logger.warning,
            "CRITICAL": logger.critical,
        }.get(level, logger.info)
        log_fn(f"[ALERT] {message}")

        # Telegram
        if self._settings.telegram_enabled:
            self._send_telegram(message)

        with self._lock:
            self._last_sent[key] = time.monotonic()

    # ------------------------------------------------------------------ #
    # 预定义告警
    # ------------------------------------------------------------------ #

    def alert_circuit_breaker(self, reason: str, daily_pnl: float) -> None:
        self.send(
            "CRITICAL",
            "🚨 熔断触发",
            f"原因: {reason}\n当日 PnL: {daily_pnl:.2f} USDT",
        )

    def alert_single_leg_exposure(self, symbol: str, detail: str) -> None:
        self.send(
            "WARNING",
            f"⚠️ 单腿暴露 [{symbol}]",
            detail,
        )

    def alert_position_opened(self, symbol: str, size_usdt: float, funding_rate: float) -> None:
        self.send(
            "INFO",
            f"✅ 开仓 [{symbol}]",
            f"规模: {size_usdt:.2f} USDT | 资金费率: {funding_rate:.4%}",
        )

    def alert_position_closed(self, symbol: str, pnl: float, reason: str) -> None:
        emoji = "✅" if pnl >= 0 else "❌"
        self.send(
            "INFO",
            f"{emoji} 平仓 [{symbol}]",
            f"PnL: {pnl:+.2f} USDT | 原因: {reason}",
        )

    def alert_api_error(self, endpoint: str, error: str) -> None:
        self.send(
            "WARNING",
            "API 错误",
            f"接口: {endpoint}\n错误: {error}",
        )

    # ------------------------------------------------------------------ #
    # 内部方法
    # ------------------------------------------------------------------ #

    def _format_message(
        self, level: str, title: str, body: str, data: Optional[dict]
    ) -> str:
        lines = [f"[{level}] {title}", body]
        if data:
            for k, v in data.items():
                lines.append(f"  {k}: {v}")
        return "\n".join(lines)

    def _send_telegram(self, message: str) -> None:
        try:
            url = (
                f"https://api.telegram.org/bot"
                f"{self._settings.TELEGRAM_BOT_TOKEN}/sendMessage"
            )
            requests.post(
                url,
                json={
                    "chat_id": self._settings.TELEGRAM_CHAT_ID,
                    "text": message,
                    "parse_mode": "HTML",
                },
                timeout=5,
            )
        except Exception as e:
            logger.error(f"Telegram 告警发送失败: {e}")

    def _is_rate_limited(self, key: str) -> bool:
        with self._lock:
            last = self._last_sent.get(key, 0)
        return (time.monotonic() - last) < self.COOLDOWN_SECONDS
