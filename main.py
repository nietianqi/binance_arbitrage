"""
Binance 资金费率套利系统
=========================
入口文件，负责组装所有模块并运行主循环。

用法：
    python main.py              # 正常运行
    python main.py --dry-run    # 模拟模式（不下真实订单）
    python main.py --once       # 仅运行一次迭代后退出（测试用）

安全提醒：
    - 请先在 .env 文件中配置 BINANCE_API_KEY 和 BINANCE_API_SECRET
    - 建议先设置 BINANCE_TESTNET=True 在测试网验证
    - 永远不要把真实密钥硬编码进代码或提交到 Git
"""

import argparse
import signal
import sys
import time

from loguru import logger

from config.settings import Settings
from config.symbols import WATCHED_SYMBOLS
from data.price_feed import PriceFeed
from exchange.client import BinanceClient
from exchange.futures import FuturesClient
from exchange.rate_limiter import RateLimiter
from exchange.spot import SpotClient
from execution.leg_coordinator import LegCoordinator
from execution.order_manager import OrderManager
from monitoring.alerts import AlertDispatcher
from monitoring.logger import setup_logging
from monitoring.metrics import MetricsCollector
from monitoring.trade_journal import TradeJournal
from risk.circuit_breaker import CircuitBreaker
from risk.exposure_monitor import ExposureMonitor
from risk.position_sizer import PositionSizer
from risk.risk_manager import RiskManager
from strategies.basis_monitor import BasisMonitor
from strategies.funding_arb import FundingRateArbitrage


def build_components(settings: Settings, dry_run: bool) -> dict:
    """
    组装所有模块，返回组件字典。
    依赖关系：exchange → data → risk → execution → strategies → monitoring
    """
    # --- 交易所层 ---
    rate_limiter = RateLimiter()
    base_client = BinanceClient(
        api_key=settings.BINANCE_API_KEY,
        api_secret=settings.BINANCE_API_SECRET,
        testnet=settings.BINANCE_TESTNET,
        rate_limiter=rate_limiter,
    )
    spot = SpotClient(base_client)
    futures = FuturesClient(base_client)

    # --- 数据层 ---
    price_feed = PriceFeed(
        spot_client=spot,
        futures_client=futures,
        stale_threshold_seconds=120,
    )

    # --- 监控层 ---
    journal = TradeJournal()
    alerts = AlertDispatcher(settings)
    metrics = MetricsCollector(journal)

    # --- 风控层 ---
    circuit_breaker = CircuitBreaker(settings)
    position_sizer = PositionSizer(settings)
    exposure_monitor = ExposureMonitor(settings)
    risk_manager = RiskManager(settings, circuit_breaker, exposure_monitor, position_sizer)

    # --- 执行层 ---
    order_manager = OrderManager(spot, futures, dry_run=dry_run)
    leg_coordinator = LegCoordinator(order_manager, exposure_monitor, settings)

    # --- 策略层 ---
    funding_arb = FundingRateArbitrage(
        settings=settings,
        risk_manager=risk_manager,
        position_sizer=position_sizer,
        leg_coordinator=leg_coordinator,
        trade_journal=journal,
    )
    basis_monitor = BasisMonitor(
        alert_threshold=settings.BASIS_EXIT_THRESHOLD,
        alert_fn=alerts.send,
    )

    return {
        "price_feed": price_feed,
        "risk_manager": risk_manager,
        "circuit_breaker": circuit_breaker,
        "strategies": [funding_arb, basis_monitor],
        "journal": journal,
        "metrics": metrics,
        "alerts": alerts,
        "base_client": base_client,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Binance 资金费率套利系统")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="模拟模式：不下真实订单，仅打印意图",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="仅运行一次主循环迭代后退出（用于测试）",
    )
    args = parser.parse_args()

    # 加载配置（从 .env 文件）
    try:
        settings = Settings()
    except Exception as e:
        print(f"配置加载失败: {e}")
        print("请确认 .env 文件存在并已正确配置（参考 .env.example）")
        sys.exit(1)

    # 初始化日志
    setup_logging(settings.LOG_LEVEL, "logs", settings.LOG_ROTATION_MB)

    logger.info("=" * 60)
    logger.info("Binance 资金费率套利系统 启动")
    logger.info(f"  测试网: {settings.BINANCE_TESTNET}")
    logger.info(f"  模拟模式: {args.dry_run}")
    logger.info(f"  监控币种: {WATCHED_SYMBOLS}")
    logger.info(f"  总资本: {settings.TOTAL_CAPITAL_USDT} USDT")
    logger.info(f"  入场资金费率阈值: {settings.FUNDING_RATE_ENTRY_THRESHOLD:.4%}")
    logger.info(f"  单日最大亏损: {settings.max_daily_loss_usdt:.2f} USDT")
    logger.info("=" * 60)

    if args.dry_run:
        logger.warning("⚠️  模拟模式已开启，所有订单均为模拟，不涉及真实资金")

    # 组装组件
    try:
        components = build_components(settings, dry_run=args.dry_run)
    except Exception as e:
        logger.critical(f"组件初始化失败: {e}")
        sys.exit(1)

    price_feed: PriceFeed = components["price_feed"]
    risk_manager: RiskManager = components["risk_manager"]
    circuit_breaker: CircuitBreaker = components["circuit_breaker"]
    strategies = components["strategies"]
    metrics: MetricsCollector = components["metrics"]
    alerts: AlertDispatcher = components["alerts"]

    # 连通性检查
    base_client: BinanceClient = components["base_client"]
    if not base_client.ping():
        logger.critical("无法连接到币安 API，请检查网络和 API Key")
        sys.exit(1)
    logger.info("✅ 币安 API 连接正常")

    # 优雅关机
    shutdown_requested = False

    def _on_signal(sig, frame):
        nonlocal shutdown_requested
        logger.warning(f"收到关机信号 ({sig})，完成当前循环后退出...")
        shutdown_requested = True

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    loop_count = 0

    try:
        while not shutdown_requested:
            loop_count += 1
            logger.debug(f"主循环 #{loop_count}")

            # 每次循环检查是否需要重置日统计
            risk_manager.maybe_reset_daily()

            # 熔断器激活时，跳过开仓逻辑
            if circuit_breaker.is_halted():
                logger.warning(
                    f"🚨 熔断器激活: {circuit_breaker.get_halt_reason()}，"
                    "跳过本次循环（已有仓位继续监控）"
                )
                time.sleep(settings.MAIN_LOOP_INTERVAL_SECONDS)
                continue

            # 拉取最新市场数据
            try:
                price_feed.refresh(WATCHED_SYMBOLS)
            except Exception as e:
                logger.error(f"行情更新失败: {e}")
                time.sleep(10)
                continue

            # 逐币种执行策略
            for symbol in WATCHED_SYMBOLS:
                if price_feed.is_stale(symbol):
                    logger.warning(f"[{symbol}] 行情数据过期，跳过")
                    continue

                snapshot = price_feed.get_snapshot(symbol)
                if snapshot is None:
                    logger.warning(f"[{symbol}] 无法获取快照，跳过")
                    continue

                for strategy in strategies:
                    try:
                        action = strategy.on_market_update(snapshot)
                        if action in ("enter", "exit"):
                            logger.info(f"[{strategy.name}][{symbol}] 执行动作: {action}")
                    except Exception as e:
                        logger.error(
                            f"[{strategy.name}][{symbol}] 策略执行异常: {e}",
                            exc_info=True,
                        )

            # 每 10 次循环输出一次性能摘要
            if loop_count % 10 == 0:
                metrics.log_summary()
                risk_summary = risk_manager.get_summary()
                logger.info(f"风控状态: {risk_summary}")

            if args.once:
                logger.info("--once 模式，单次运行完成，退出")
                break

            time.sleep(settings.MAIN_LOOP_INTERVAL_SECONDS)

    except Exception as e:
        logger.critical(f"主循环异常退出: {e}", exc_info=True)
        raise
    finally:
        logger.info("系统已停止")
        metrics.log_summary()


if __name__ == "__main__":
    main()
