from datetime import datetime, timezone, timedelta


def utcnow() -> datetime:
    """返回当前 UTC 时间（aware）。"""
    return datetime.now(timezone.utc)


def ms_to_datetime(ms: int) -> datetime:
    """Unix 毫秒时间戳 -> UTC datetime。"""
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc)


def seconds_until(target: datetime) -> float:
    """返回距 target 时间的秒数，已过则返回 0。"""
    delta = target - utcnow()
    return max(0.0, delta.total_seconds())


def is_close_to_funding(next_funding_time: datetime, buffer_seconds: int = 300) -> bool:
    """
    若距下次资金费率结算时间不足 buffer_seconds，返回 True。
    在结算前后各 buffer_seconds 内不开新仓，避免滑点和价格异动。
    """
    return seconds_until(next_funding_time) < buffer_seconds


def is_new_day(last_reset: datetime) -> bool:
    """判断是否跨了 UTC 零点（用于重置日统计）。"""
    return utcnow().date() > last_reset.date()


def format_duration(seconds: float) -> str:
    """将秒数格式化为可读字符串，如 '2h 15m 30s'。"""
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    parts = []
    if h:
        parts.append(f"{h}h")
    if m:
        parts.append(f"{m}m")
    parts.append(f"{s}s")
    return " ".join(parts)
