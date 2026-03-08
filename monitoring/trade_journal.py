import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from loguru import logger

from data.market_data import ArbitragePosition


class TradeJournal:
    """
    SQLite 交易日志。
    记录每笔套利仓位的开仓、平仓和资金费率收入。
    线程安全（使用 threading.Lock）。
    """

    def __init__(self, db_path: str = "data/db/journal.sqlite"):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._db_path = db_path
        self._lock = threading.Lock()
        self._init_db()

    # ------------------------------------------------------------------ #
    # 初始化
    # ------------------------------------------------------------------ #

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS positions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    entry_time TEXT NOT NULL,
                    exit_time TEXT,
                    spot_entry_price REAL,
                    futures_entry_price REAL,
                    spot_exit_price REAL,
                    futures_exit_price REAL,
                    spot_qty REAL,
                    futures_qty REAL,
                    size_usdt REAL,
                    entry_funding_rate REAL,
                    realized_funding_pnl REAL DEFAULT 0,
                    realized_basis_pnl REAL DEFAULT 0,
                    total_pnl REAL DEFAULT 0,
                    exit_reason TEXT,
                    state TEXT DEFAULT 'ACTIVE',
                    created_at TEXT DEFAULT (datetime('now'))
                );

                CREATE TABLE IF NOT EXISTS funding_payments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    position_id INTEGER REFERENCES positions(id),
                    symbol TEXT NOT NULL,
                    funding_rate REAL,
                    amount_usdt REAL,
                    payment_time TEXT NOT NULL,
                    created_at TEXT DEFAULT (datetime('now'))
                );

                CREATE TABLE IF NOT EXISTS signals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    signal_type TEXT NOT NULL,
                    funding_rate REAL,
                    basis REAL,
                    action TEXT,
                    note TEXT,
                    created_at TEXT DEFAULT (datetime('now'))
                );
            """)
        logger.info(f"交易日志数据库初始化: {self._db_path}")

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        return conn

    # ------------------------------------------------------------------ #
    # 仓位记录
    # ------------------------------------------------------------------ #

    def record_position_open(self, position: ArbitragePosition) -> int:
        """记录开仓，返回数据库行 ID。"""
        sql = """
            INSERT INTO positions
                (symbol, entry_time, spot_entry_price, futures_entry_price,
                 spot_qty, futures_qty, size_usdt, entry_funding_rate, state)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE')
        """
        with self._lock:
            with self._connect() as conn:
                cur = conn.execute(sql, (
                    position.symbol,
                    position.entry_time.isoformat(),
                    position.spot_entry_price,
                    position.futures_entry_price,
                    position.spot_qty,
                    position.futures_qty,
                    position.target_size_usdt,
                    position.entry_funding_rate,
                ))
                row_id = cur.lastrowid
        logger.debug(f"[DB] 开仓记录 id={row_id} {position.symbol}")
        return row_id

    def record_position_close(
        self,
        position_id: Optional[int],
        exit_price_spot: float,
        exit_price_futures: float,
        exit_reason: str,
        total_pnl: float,
        realized_funding_pnl: float = 0.0,
        realized_basis_pnl: float = 0.0,
    ) -> None:
        """更新平仓信息。"""
        if position_id is None:
            return
        sql = """
            UPDATE positions SET
                exit_time = ?,
                spot_exit_price = ?,
                futures_exit_price = ?,
                exit_reason = ?,
                total_pnl = ?,
                realized_funding_pnl = ?,
                realized_basis_pnl = ?,
                state = 'CLOSED'
            WHERE id = ?
        """
        with self._lock:
            with self._connect() as conn:
                conn.execute(sql, (
                    datetime.now(timezone.utc).isoformat(),
                    exit_price_spot,
                    exit_price_futures,
                    exit_reason,
                    total_pnl,
                    realized_funding_pnl,
                    realized_basis_pnl,
                    position_id,
                ))
        logger.debug(f"[DB] 平仓记录 id={position_id} pnl={total_pnl:.2f}USDT")

    def record_funding_payment(
        self,
        position_id: Optional[int],
        symbol: str,
        funding_rate: float,
        amount_usdt: float,
    ) -> None:
        """记录一次资金费率收入。"""
        sql = """
            INSERT INTO funding_payments
                (position_id, symbol, funding_rate, amount_usdt, payment_time)
            VALUES (?, ?, ?, ?, ?)
        """
        with self._lock:
            with self._connect() as conn:
                conn.execute(sql, (
                    position_id,
                    symbol,
                    funding_rate,
                    amount_usdt,
                    datetime.now(timezone.utc).isoformat(),
                ))
        logger.debug(f"[DB] 资金费率入账: {symbol} {amount_usdt:.4f}USDT")

    def record_signal(
        self,
        symbol: str,
        signal_type: str,
        funding_rate: float = 0.0,
        basis: float = 0.0,
        action: str = "",
        note: str = "",
    ) -> None:
        """记录策略信号（用于审计）。"""
        sql = """
            INSERT INTO signals (symbol, signal_type, funding_rate, basis, action, note)
            VALUES (?, ?, ?, ?, ?, ?)
        """
        with self._lock:
            with self._connect() as conn:
                conn.execute(sql, (symbol, signal_type, funding_rate, basis, action, note))

    # ------------------------------------------------------------------ #
    # 查询
    # ------------------------------------------------------------------ #

    def get_daily_pnl(self, date: Optional[datetime] = None) -> float:
        """获取指定日期的累计 PnL（默认今日 UTC）。"""
        if date is None:
            date = datetime.now(timezone.utc)
        date_str = date.strftime("%Y-%m-%d")
        sql = """
            SELECT COALESCE(SUM(total_pnl), 0) as pnl
            FROM positions
            WHERE state = 'CLOSED'
              AND exit_time LIKE ?
        """
        with self._lock:
            with self._connect() as conn:
                row = conn.execute(sql, (f"{date_str}%",)).fetchone()
        return float(row["pnl"]) if row else 0.0

    def get_total_pnl(self) -> float:
        """获取全部历史累计 PnL。"""
        sql = "SELECT COALESCE(SUM(total_pnl), 0) as pnl FROM positions WHERE state = 'CLOSED'"
        with self._lock:
            with self._connect() as conn:
                row = conn.execute(sql).fetchone()
        return float(row["pnl"]) if row else 0.0

    def get_trade_count(self) -> int:
        """获取历史成交笔数。"""
        sql = "SELECT COUNT(*) as cnt FROM positions WHERE state = 'CLOSED'"
        with self._lock:
            with self._connect() as conn:
                row = conn.execute(sql).fetchone()
        return int(row["cnt"]) if row else 0

    def get_recent_trades(self, limit: int = 20) -> list[dict]:
        """获取最近 N 笔交易记录。"""
        sql = """
            SELECT * FROM positions
            WHERE state = 'CLOSED'
            ORDER BY exit_time DESC
            LIMIT ?
        """
        with self._lock:
            with self._connect() as conn:
                rows = conn.execute(sql, (limit,)).fetchall()
        return [dict(row) for row in rows]

    def get_funding_income_days(self, days: int = 7) -> float:
        """获取最近 N 天的资金费率收入总和。"""
        sql = """
            SELECT COALESCE(SUM(amount_usdt), 0) as total
            FROM funding_payments
            WHERE payment_time >= datetime('now', ?)
        """
        with self._lock:
            with self._connect() as conn:
                row = conn.execute(sql, (f"-{days} days",)).fetchone()
        return float(row["total"]) if row else 0.0
