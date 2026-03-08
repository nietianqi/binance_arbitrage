import functools
import time
from typing import Type, Tuple

from loguru import logger


def retry_with_backoff(
    max_retries: int = 3,
    base_delay: float = 1.0,
    backoff_factor: float = 2.0,
    exceptions: Tuple[Type[Exception], ...] = (Exception,),
    skip_codes: Tuple[int, ...] = (-2015, -1022, 401, 403),
):
    """
    指数退避重试装饰器。

    参数：
        max_retries: 最大重试次数
        base_delay: 初始等待秒数
        backoff_factor: 退避倍数（2 = 每次翻倍）
        exceptions: 需要重试的异常类型
        skip_codes: 不重试的 Binance 错误码（如认证失败、IP 封禁）
    """

    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            last_exc = None
            for attempt in range(max_retries + 1):
                try:
                    return func(*args, **kwargs)
                except exceptions as e:
                    last_exc = e
                    # 检查是否为不可重试的错误
                    code = getattr(e, "code", None)
                    if code in skip_codes:
                        logger.error(
                            f"{func.__name__} 遇到不可重试错误 (code={code}): {e}"
                        )
                        raise

                    if attempt == max_retries:
                        logger.error(
                            f"{func.__name__} 已重试 {max_retries} 次，放弃: {e}"
                        )
                        raise

                    delay = base_delay * (backoff_factor ** attempt)
                    logger.warning(
                        f"{func.__name__} 第 {attempt + 1}/{max_retries} 次重试: "
                        f"{e}。等待 {delay:.1f}s..."
                    )
                    time.sleep(delay)

            raise last_exc  # 不应到达此处

        return wrapper

    return decorator
