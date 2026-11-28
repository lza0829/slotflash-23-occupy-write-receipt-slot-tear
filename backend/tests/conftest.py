from __future__ import annotations
import os
import tempfile
import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(monkeypatch):
    tmp = tempfile.mkdtemp(prefix="slotflash-test-")
    db_path = os.path.join(tmp, "test.db")
    monkeypatch.setenv("SLOTFLASH_DB", db_path)
    # 延迟到设置环境变量后再导入，确保 config 读到测试库路径
    import importlib
    import app.config as config
    importlib.reload(config)
    import app.db as dbmod
    importlib.reload(dbmod)
    import app.services.flash_gate as gate_mod
    importlib.reload(gate_mod)
    import app.seed as seed_mod
    importlib.reload(seed_mod)
    import app.routers.orders as orders_mod
    importlib.reload(orders_mod)
    import app.routers.boot as boot_mod
    importlib.reload(boot_mod)
    import app.routers.slots as slots_mod
    importlib.reload(slots_mod)
    import app.routers.align as align_mod
    importlib.reload(align_mod)
    import app.main as main_mod
    importlib.reload(main_mod)
    seed_mod.seed_if_empty()
    with TestClient(main_mod.app) as c:
        c.db_path = db_path
        yield c


def raw_conn(client):
    import sqlite3
    conn = sqlite3.connect(client.db_path)
    conn.row_factory = sqlite3.Row
    return conn


def get_slot(client, board_id, slot_key):
    conn = raw_conn(client)
    row = conn.execute(
        "SELECT * FROM slots WHERE board_id=? AND slot_key=?", (board_id, slot_key)
    ).fetchone()
    conn.close()
    return dict(row)


def get_board(client, board_id):
    conn = raw_conn(client)
    row = conn.execute("SELECT * FROM boards WHERE id=?", (board_id,)).fetchone()
    conn.close()
    return dict(row)


def set_role_only(client, board_id, slot_key, role):
    """只改角色色块，不动 active_slot 权威——模拟「别只改角色色块」的篡改面。"""
    conn = raw_conn(client)
    conn.execute(
        "UPDATE slots SET role=? WHERE board_id=? AND slot_key=?",
        (role, board_id, slot_key),
    )
    conn.commit()
    conn.close()
