"""旧库迁移：新列、占槽账表幂等补齐，历史单据闸字段正确回填。"""
from __future__ import annotations
import os
import sqlite3
import tempfile


def _build_legacy_db(path: str) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE firmwares (id INTEGER PRIMARY KEY, name TEXT, version TEXT, digest TEXT,
          verify_state TEXT, size_kb INTEGER DEFAULT 0, ready_at TEXT);
        CREATE TABLE boards (id INTEGER PRIMARY KEY, name TEXT, active_slot TEXT,
          watchdog_sec INTEGER DEFAULT 30);
        CREATE TABLE slots (id INTEGER PRIMARY KEY, board_id INTEGER, slot_key TEXT, role TEXT,
          firmware_id INTEGER, write_state TEXT, boot_color TEXT DEFAULT '灰');
        CREATE TABLE flash_orders (id INTEGER PRIMARY KEY, board_id INTEGER, target_slot TEXT,
          firmware_id INTEGER, status TEXT, note TEXT, created_at TEXT);
        CREATE TABLE boot_chain (id INTEGER PRIMARY KEY, board_id INTEGER UNIQUE, pending_slot TEXT,
          color TEXT, fail_streak INTEGER DEFAULT 0, updated_at TEXT);
        CREATE TABLE rollback_policy (id INTEGER PRIMARY KEY CHECK(id=1), mode TEXT,
          hold_sec INTEGER DEFAULT 20);
        CREATE TABLE events (id INTEGER PRIMARY KEY, kind TEXT, ref TEXT, detail TEXT, at TEXT);
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT);
        INSERT INTO boards VALUES (1,'edge-01','A',30);
        INSERT INTO slots VALUES (1,1,'A','现运行',1,'完好','绿');
        INSERT INTO slots VALUES (2,1,'B','空闲',NULL,'空','灰');
        INSERT INTO flash_orders VALUES (1,1,'B',1,'已完成','旧完成单','2026-01-01T00:00:00Z');
        INSERT INTO flash_orders VALUES (2,1,'B',1,'写闪中','旧在途单','2026-01-02T00:00:00Z');
        """
    )
    conn.commit()
    conn.close()


def test_legacy_schema_migrates_and_backfills_gate(monkeypatch):
    tmp = tempfile.mkdtemp(prefix="slotflash-mig-")
    path = os.path.join(tmp, "old.db")
    _build_legacy_db(path)
    monkeypatch.setenv("SLOTFLASH_DB", path)

    import importlib
    import app.config as config
    importlib.reload(config)
    import app.db as dbmod
    importlib.reload(dbmod)

    conn = dbmod.connect()
    dbmod.init_schema(conn)
    conn.commit()

    cols = {r["name"] for r in conn.execute("PRAGMA table_info(flash_orders)")}
    assert {"gate", "gate_reason", "pre_snapshot"} <= cols
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "slot_occupancy" in tables
    # 历史非硬拒单回填为放行，不被列默认值误标成硬拒
    gates = dict(
        (r["id"], r["gate"])
        for r in conn.execute("SELECT id, gate FROM flash_orders ORDER BY id")
    )
    assert gates == {1: "放行", 2: "放行"}

    # 再跑一次迁移必须幂等
    dbmod.init_schema(conn)
    conn.commit()
    conn.close()


def test_genuine_rejected_orders_keep_gate_after_migration(monkeypatch):
    """已经在新口径下产生的硬拒单，重复迁移不得被回填成放行。"""
    tmp = tempfile.mkdtemp(prefix="slotflash-mig2-")
    path = os.path.join(tmp, "new.db")
    monkeypatch.setenv("SLOTFLASH_DB", path)
    import importlib
    import app.config as config
    importlib.reload(config)
    import app.db as dbmod
    importlib.reload(dbmod)
    import app.seed as seed_mod
    importlib.reload(seed_mod)
    import app.main as main_mod
    importlib.reload(main_mod)
    from fastapi.testclient import TestClient

    with TestClient(main_mod.app) as c:
        r = c.post("/api/写闪单", json={"board_id": 1, "target_slot": "A", "firmware_id": 1})
        assert r.status_code == 409
        oid = r.json()["detail"]["order_id"]

    conn = dbmod.connect()
    dbmod.init_schema(conn)
    conn.commit()
    gate = conn.execute("SELECT gate, status FROM flash_orders WHERE id=?", (oid,)).fetchone()
    conn.close()
    assert dict(gate) == {"gate": "硬拒", "status": "硬拒绝"}
