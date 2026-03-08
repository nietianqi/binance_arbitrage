import sys
from pathlib import Path

from loguru import logger


def setup_logging(log_level: str = "INFO", log_dir: str = "logs", rotation_mb: int = 50) -> None:
    """
    配置 loguru 日志：
    - 控制台：彩色输出，人类可读
    - 滚动文件：按大小滚动，保留14天
    - 错误文件：仅 ERROR+，保留30天
    """
    Path(log_dir).mkdir(parents=True, exist_ok=True)

    logger.remove()  # 移除默认 handler

    # 控制台
    logger.add(
        sys.stdout,
        level=log_level,
        colorize=True,
        format=(
            "<green>{time:HH:mm:ss}</green> | "
            "<level>{level:<8}</level> | "
            "<cyan>{name}</cyan>:<cyan>{line}</cyan> - "
            "<level>{message}</level>"
        ),
    )

    # 滚动文件（全量日志）
    logger.add(
        f"{log_dir}/app_{{time:YYYY-MM-DD}}.log",
        level=log_level,
        rotation=f"{rotation_mb} MB",
        retention="14 days",
        encoding="utf-8",
        format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level:<8} | {name}:{line} - {message}",
    )

    # 错误专用文件
    logger.add(
        f"{log_dir}/errors.log",
        level="ERROR",
        rotation="10 MB",
        retention="30 days",
        encoding="utf-8",
        format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level:<8} | {name}:{line} - {message}",
    )

    logger.info(f"日志系统初始化完成 | 级别={log_level} 目录={log_dir}")
