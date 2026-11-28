"""占写成功证据链：占槽标记 ∪ 写闪回执 ∪ 占槽账 ∪ 审计旁读 同事务可核。

钉死一锤：缺一件则占写整笔退回开写前；写闪写口、闪槽角色灯、校验屏占槽格
都据此判定，不得仅改回执色。本文件锁死「假占写成功跟占槽证据撕开」的回归面。
"""
from __future__ import annotations
from tests.conftest import raw_conn, get_slot


def test_open_receipt_carries_four_piece_evidence(client):
    """开写成功回执带证据核验结论：四件齐才 ok，且不得出现任何假绿字段。"""
    r = client.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 1})
    assert r.status_code == 200
    body = r.json()
    assert body["evidence"]["ok"] is True
    assert body["evidence"]["missing"] == []
    # 假绿残留字段一律不得出现
    assert "surface_ok" not in body
    assert "panel_occ23" not in body
    assert "ledger" not in body

    conn = raw_conn(client)
    oid = body["id"]
    occ = conn.execute(
        "SELECT COUNT(*) c FROM slot_occupancy WHERE order_id=? AND state='在占'", (oid,)
    ).fetchone()["c"]
    audit = conn.execute(
        "SELECT COUNT(*) c FROM events WHERE ref=?", (f"order-{oid}",)
    ).fetchone()["c"]
    conn.close()
    assert occ == 1
    assert audit >= 1
    assert get_slot(client, 1, "B")["write_state"] == "写闪中"


def test_close_success_four_piece_and_zero_gaps(client):
    """收口成功：回执/占槽账/占槽标记/审计旁读全在，校验屏零缺口。"""
    opened = client.post(
        "/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 1}
    ).json()
    done = client.post(f"/api/写闪单/{opened['id']}/收口")
    assert done.status_code == 200
    body = done.json()
    assert body["status"] == "已完成"
    assert body["evidence"]["ok"] is True
    assert "surface_ok" not in body
    assert client.get("/api/校验").json()["占槽缺口"] == []
    assert get_slot(client, 1, "B")["write_state"] == "完好"


def test_done_receipt_without_closed_ledger_is_flagged(client):
    """假占写成功：完成回执却无已收口占槽账，必须被缺口投影抓到。"""
    opened = client.post(
        "/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 1}
    ).json()
    client.post(f"/api/写闪单/{opened['id']}/收口")
    # 篡改：收口账被抹掉，回执照旧是已完成（假绿）
    conn = raw_conn(client)
    conn.execute("DELETE FROM slot_occupancy WHERE order_id=?", (opened["id"],))
    conn.commit()
    conn.close()
    gaps = client.get("/api/校验/占槽缺口").json()["缺口"]
    kinds = {g["kind"] for g in gaps}
    assert "完成回执无收口账" in kinds


def test_done_receipt_without_audit_is_flagged(client):
    """完成回执缺审计旁读：成功无法旁读复核，必须报缺。"""
    opened = client.post(
        "/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 1}
    ).json()
    client.post(f"/api/写闪单/{opened['id']}/收口")
    conn = raw_conn(client)
    conn.execute("DELETE FROM events WHERE ref=?", (f"order-{opened['id']}",))
    conn.commit()
    conn.close()
    gaps = client.get("/api/校验/占槽缺口").json()["缺口"]
    kinds = {g["kind"] for g in gaps}
    assert "完成回执缺审计" in kinds


def test_done_receipt_with_non_pass_gate_is_flagged(client):
    """完成回执但闸非放行：仅把回执色改绿而证据不齐，必须报缺。"""
    opened = client.post(
        "/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 1}
    ).json()
    client.post(f"/api/写闪单/{opened['id']}/收口")
    conn = raw_conn(client)
    conn.execute("UPDATE flash_orders SET gate='硬拒' WHERE id=?", (opened["id"],))
    conn.commit()
    conn.close()
    gaps = client.get("/api/校验/占槽缺口").json()["缺口"]
    kinds = {g["kind"] for g in gaps}
    assert "完成回执非放行" in kinds


def test_slot_and_align_expose_evidence_truth(client):
    """/闪槽 与 /校验 的占槽格/角色灯列带证据真值，不单凭回执色。"""
    client.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 1})
    slots = {(s["board_id"], s["slot_key"]): s for s in client.get("/api/闪槽").json()}
    # 板1槽B在写闪中：标记与在占账一致
    assert slots[(1, "B")]["evidence_ok"] is True
    assert slots[(1, "B")]["evidence"]["write_marked"] is True
    assert slots[(1, "B")]["evidence"]["active_occupancy"] == 1
    # 板1槽A现运行空闲：一致
    assert slots[(1, "A")]["evidence_ok"] is True

    align = client.get("/api/校验").json()
    assert align["占写成功口径"].startswith("占槽标记")
    assert set(align["成功证据四件"]) == {"占槽标记", "写闪回执", "占槽账", "审计旁读"}
    for s in align["闪槽投影"]:
        assert "evidence_ok" in s


def test_slot_evidence_flags_marker_without_ledger(client):
    """槽有写闪中标记却没有在占账：占槽格必须报缺件，不能显绿。"""
    opened = client.post(
        "/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 1}
    ).json()
    conn = raw_conn(client)
    conn.execute("DELETE FROM slot_occupancy WHERE order_id=?", (opened["id"],))
    conn.commit()
    conn.close()
    slots = {(s["board_id"], s["slot_key"]): s for s in client.get("/api/闪槽").json()}
    b = slots[(1, "B")]
    assert b["evidence_ok"] is False
    assert "写闪中标记无在占账" in b["evidence"]["reasons"]
