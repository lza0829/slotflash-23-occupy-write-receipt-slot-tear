from __future__ import annotations
import sqlite3
from contextlib import contextmanager
from app.config import DB_PATH


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def begin_immediate(conn: sqlite3.Connection) -> None:
    """事务开头即拿 RESERVED 写锁。

    开写与切槽移动 active_slot 权威互斥：拿到锁后的所有判定读都在写锁保护下，
    并发另一方的写语句会立即撞 SQLITE_BUSY，由路由层映射成 409 而不是脏交。
    Python sqlite3 旧模式下 SELECT 不开隐式事务，首语句显式 BEGIN 安全。
    """
    conn.execute("BEGIN IMMEDIATE")


def is_locked(exc: sqlite3.OperationalError) -> bool:
    return isinstance(exc, sqlite3.OperationalError) and "locked" in str(exc).lower()


@contextmanager
def tx_immediate():
    """写路径统一事务：开头立即加写锁，正常退出提交，异常回滚。"""
    conn = connect()
    try:
        begin_immediate(conn)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _add_column_if_missing(conn: sqlite3.Connection, table: str, column: str, ddl: str) -> None:
    if column not in _columns(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS firmwares (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          version TEXT NOT NULL,
          digest TEXT NOT NULL,
          verify_state TEXT NOT NULL,
          size_kb INTEGER NOT NULL DEFAULT 0,
          ready_at TEXT
        );
        CREATE TABLE IF NOT EXISTS boards (
          id INTEGER PRIMARY KEY,
          name TEXT NOT NULL,
          active_slot TEXT NOT NULL,
          watchdog_sec INTEGER NOT NULL DEFAULT 30
        );
        CREATE TABLE IF NOT EXISTS slots (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          slot_key TEXT NOT NULL,
          role TEXT NOT NULL,
          firmware_id INTEGER,
          write_state TEXT NOT NULL,
          boot_color TEXT NOT NULL DEFAULT '灰',
          FOREIGN KEY(board_id) REFERENCES boards(id),
          FOREIGN KEY(firmware_id) REFERENCES firmwares(id),
          UNIQUE(board_id, slot_key)
        );
        CREATE TABLE IF NOT EXISTS flash_orders (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          target_slot TEXT NOT NULL,
          firmware_id INTEGER NOT NULL,
          status TEXT NOT NULL,
          note TEXT,
          created_at TEXT NOT NULL,
          gate TEXT NOT NULL DEFAULT '硬拒',
          gate_reason TEXT,
          pre_snapshot TEXT,
          FOREIGN KEY(board_id) REFERENCES boards(id),
          FOREIGN KEY(firmware_id) REFERENCES firmwares(id)
        );
        CREATE TABLE IF NOT EXISTS slot_occupancy (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL,
          slot_key TEXT NOT NULL,
          order_id INTEGER NOT NULL UNIQUE,
          state TEXT NOT NULL,
          opened_at TEXT NOT NULL,
          closed_at TEXT,
          FOREIGN KEY(board_id) REFERENCES boards(id),
          FOREIGN KEY(order_id) REFERENCES flash_orders(id)
        );
        CREATE INDEX IF NOT EXISTS idx_occupancy_live
          ON slot_occupancy(board_id, slot_key, state);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_occupancy_one_active
          ON slot_occupancy(board_id, slot_key) WHERE state='在占';
        CREATE TABLE IF NOT EXISTS boot_chain (
          id INTEGER PRIMARY KEY,
          board_id INTEGER NOT NULL UNIQUE,
          pending_slot TEXT,
          color TEXT NOT NULL,
          fail_streak INTEGER NOT NULL DEFAULT 0,
          updated_at TEXT,
          FOREIGN KEY(board_id) REFERENCES boards(id)
        );
        CREATE TABLE IF NOT EXISTS rollback_policy (
          id INTEGER PRIMARY KEY CHECK (id = 1),
          mode TEXT NOT NULL,
          hold_sec INTEGER NOT NULL DEFAULT 20
        );
        CREATE TABLE IF NOT EXISTS events (
          id INTEGER PRIMARY KEY,
          kind TEXT NOT NULL,
          ref TEXT,
          detail TEXT NOT NULL,
          at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings (
          key TEXT PRIMARY KEY,
          value TEXT NOT NULL
        );
        """
    )
    # 旧库迁移：CREATE TABLE IF NOT EXISTS 不会补列，幂等 ALTER 兜底。
    _add_column_if_missing(conn, "flash_orders", "gate", "gate TEXT NOT NULL DEFAULT '硬拒'")
    _add_column_if_missing(conn, "flash_orders", "gate_reason", "gate_reason TEXT")
    _add_column_if_missing(conn, "flash_orders", "pre_snapshot", "pre_snapshot TEXT")
    # 旧单回填：列默认值是硬拒，但历史在途/已完成单并非被闸拦下，按放行归账，
    # 避免读侧把旧单误显示成硬拒回执。
    conn.execute(
        "UPDATE flash_orders SET gate='放行' WHERE gate='硬拒' AND status != '硬拒绝'"
    )
