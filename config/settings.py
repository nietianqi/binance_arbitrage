import os
from typing import Optional
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    所有配置从 .env 文件或环境变量加载。
    绝不在此处硬编码真实密钥。
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Binance API 凭证（必填）---
    BINANCE_API_KEY: str = Field(..., description="币安 API Key")
    BINANCE_API_SECRET: str = Field(..., description="币安 API Secret")

    # --- 网络环境 ---
    BINANCE_TESTNET: bool = Field(default=True, description="True=测试网，False=主网")

    # --- 资金配置 ---
    TOTAL_CAPITAL_USDT: float = Field(default=1000.0, description="总分配资金(USDT)")

    # --- 策略阈值 ---
    FUNDING_RATE_ENTRY_THRESHOLD: float = Field(
        default=0.0005, description="入场最低资金费率(每8小时)"
    )
    FUNDING_RATE_EXIT_THRESHOLD: float = Field(
        default=0.0001, description="退出资金费率下限(每8小时)"
    )
    BASIS_ENTRY_THRESHOLD: float = Field(
        default=0.003, description="入场最大允许基差(比例)"
    )
    BASIS_EXIT_THRESHOLD: float = Field(
        default=0.005, description="强制退出基差阈值(比例)"
    )

    # --- 风险参数 ---
    MAX_DAILY_LOSS_PCT: float = Field(default=0.02, description="单日最大亏损比例")
    MAX_POSITION_PCT_PER_SYMBOL: float = Field(
        default=0.08, description="单币种最大仓位比例"
    )
    MAX_CONSECUTIVE_LOSSES: int = Field(default=3, description="连续亏损熔断次数")
    MAX_LEVERAGE: float = Field(default=2.0, description="最大名义杠杆")
    KELLY_FRACTION: float = Field(default=0.5, description="Kelly系数(0.5=半凯利)")

    # --- 运行参数 ---
    MAIN_LOOP_INTERVAL_SECONDS: int = Field(default=60, description="主循环间隔(秒)")

    # --- 可选：Telegram 告警 ---
    TELEGRAM_BOT_TOKEN: str = Field(default="", description="Telegram Bot Token")
    TELEGRAM_CHAT_ID: str = Field(default="", description="Telegram Chat ID")

    # --- 日志 ---
    LOG_LEVEL: str = Field(default="INFO", description="日志级别")
    LOG_ROTATION_MB: int = Field(default=50, description="日志文件轮转大小(MB)")

    @field_validator("KELLY_FRACTION")
    @classmethod
    def validate_kelly(cls, v: float) -> float:
        if not 0 < v <= 1.0:
            raise ValueError("KELLY_FRACTION 必须在 (0, 1] 范围内")
        return v

    @field_validator("MAX_DAILY_LOSS_PCT", "MAX_POSITION_PCT_PER_SYMBOL")
    @classmethod
    def validate_pct(cls, v: float) -> float:
        if not 0 < v < 1.0:
            raise ValueError("比例参数必须在 (0, 1) 范围内")
        return v

    @property
    def max_daily_loss_usdt(self) -> float:
        return self.TOTAL_CAPITAL_USDT * self.MAX_DAILY_LOSS_PCT

    @property
    def max_position_usdt_per_symbol(self) -> float:
        return self.TOTAL_CAPITAL_USDT * self.MAX_POSITION_PCT_PER_SYMBOL

    @property
    def telegram_enabled(self) -> bool:
        return bool(self.TELEGRAM_BOT_TOKEN and self.TELEGRAM_CHAT_ID)
