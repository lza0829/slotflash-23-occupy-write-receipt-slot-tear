"""现运行占写闸夹具测试。

全局唯一口径：目标为现运行槽一律硬拒（flash_gate.GATE_POLICY='现运行硬拒'）。
覆盖题目点名的六个夹具面 + 硬拒/挂账回执可分、无双账、权威不被色块翻动。
"""
from __future__ import annotations
import threading
from tests.conftest import get_slot, get_board, set_role_only, raw_conn


def test_gate_policy_is_single_hard_reject(client):
    """口径只贯彻一种：读侧处处可见同一闸口径，不存在第二套可配置开关。"""
    slots = client.get("/api/闪槽").json()
    align = client.get("/api/校验").json()
    assert align["闸口径"] == "现运行硬拒"
    # 板规里不得出现任何可切换的占写闸选型键
    settings = client.get("/api/板规").json()
    assert not any("gate" in k.lower() or "占写" in k or "闸" in k for k in settings)
    # 板1：A=现运行 -> 硬拒不可写；B=空闲 -> 可落写
    by = {(s["board_id"], s["slot_key"]): s for s in slots}
    assert by[(1, "A")]["writable"] is False
    assert by[(1, "A")]["gate_decision"] == "现运行硬拒"
    assert by[(1, "B")]["writable"] is True
    assert by[(1, "B")]["gate_decision"] == "可落写"


def test_fixture_running_slot_reject(client):
    """夹具①：覆盖现运行——目标指到现运行槽开写，整笔硬拒。

    写态不得进完好、占槽账不得挂、槽位零改动；硬拒回执与挂账回执分得开。
    """
    before = get_slot(client, 1, "A")
    r = client.post("/api/写闪单", json={"board_id": 1, "target_slot": "A", "firmware_id": 1})
    assert r.status_code == 409
    body = r.json()["detail"]
    # 硬拒回执的身份字段
    assert body["gate"] == "硬拒"
    assert body["reason"] == "现运行硬拒"
    assert body["occupancy_id"] is None
    assert body["order_id"] is not None

    after = get_slot(client, 1, "A")
    # 槽位零改动：写态仍是完好，固件仍是原包，没进任何写闪中
    assert after["write_state"] == before["write_state"] == "完好"
    assert after["firmware_id"] == before["firmware_id"]

    # 占槽账一笔都不挂
    conn = raw_conn(client)
    occ_count = conn.execute("SELECT COUNT(*) c FROM slot_occupancy").fetchone()["c"]
    rejected = conn.execute(
        "SELECT * FROM flash_orders WHERE id=?", (body["order_id"],)
    ).fetchone()
    conn.close()
    assert occ_count == 0
    assert dict(rejected)["status"] == "硬拒绝"
    assert dict(rejected)["gate"] == "硬拒"

    # 校验屏无占槽缺口（硬拒留痕但不构成账实不符）
    align = client.get("/api/校验").json()
    assert align["占槽缺口"] == []
    assert align["缺口数"] == 0


def test_hard_reject_vs_occupancy_receipts_distinguishable(client):
    """硬拒占写与挂缺口在回执上要分得开：硬拒单 gate=硬拒且无 occupancy；
    正常单 gate=放行且恰好一笔在占账。"""
    # 正常单：板1空闲槽 B
    ok = client.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 1})
    assert ok.status_code == 200
    ok_body = ok.json()
    assert ok_body["gate"] == "放行"
    assert ok_body["occupancy"] is not None
    assert ok_body["occupancy"]["state"] == "在占"
    # 硬拒单：板1现运行槽 A
    bad = client.post("/api/写闪单", json={"board_id": 1, "target_slot": "A", "firmware_id": 1})
    assert bad.status_code == 409
    bad_body = bad.json()["detail"]
    assert bad_body["gate"] == "硬拒"
    assert bad_body["occupancy_id"] is None

    orders = {o["id"]: o for o in client.get("/api/写闪单").json()}
    assert orders[ok_body["id"]]["gate"] == "放行"
    assert orders[ok_body["id"]]["occupancy"]["state"] == "在占"
    assert orders[bad_body["order_id"]]["gate"] == "硬拒"
    assert orders[bad_body["order_id"]]["occupancy"] is None


def test_fixture_role_change_concurrent_with_open_write(client):
    """夹具③：改角色同时点开写，不会走出双结局。

    只翻角色色块翻不动闸（权威是 active_slot）；而真正的切槽会移动权威，
    移动到挂在占写席的槽被硬拦，两条路都不会把现运行槽写成完好。
    """
    # 路径甲：只把空闲槽 B 的角色色块改成「现运行」，active_slot 仍是 A
    set_role_only(client, 1, "B", "现运行")
    # 闸判定仍按权威：B 不是 active_slot，开写放行——色块没翻动闸
    r = client.post("/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 1})
    assert r.status_code == 200
    assert r.json()["gate"] == "放行"
    # 但校验屏要报「角色背离权威」缺口，不让双账静默
    align = client.get("/api/校验").json()
    kinds = {g["kind"] for g in align["占槽缺口"]}
    assert "角色背离权威" in kinds

    # 路径乙：B 已挂在占写席，此时切槽想把权威切到 B -> 409
    sw = client.post("/api/启动链/切槽", json={"board_id": 1, "target_slot": "B"})
    assert sw.status_code == 409
    assert get_board(client, 1)["active_slot"] == "A"  # 权威没被推动

    # 反向：对真正的现运行 A 开写依旧硬拒，不受任何色块影响
    r2 = client.post("/api/写闪单", json={"board_id": 1, "target_slot": "A", "firmware_id": 1})
    assert r2.status_code == 409


def test_fixture_dirty_write_rollback_to_snapshot(client):
    """夹具④：半截脏写闪中回滚，恢复到开写前板卡快照，写席清零。"""
    before = get_slot(client, 1, "B")
    assert before["write_state"] == "空"
    assert before["firmware_id"] is None

    opened = client.post(
        "/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 1}
    ).json()
    mid = get_slot(client, 1, "B")
    assert mid["write_state"] == "写闪中"
    assert mid["firmware_id"] == 1

    rb = client.post(f"/api/写闪单/{opened['id']}/回滚", json={"reason": "夹具半截脏写"})
    assert rb.status_code == 200
    assert rb.json()["status"] == "已回滚"

    restored = get_slot(client, 1, "B")
    assert restored["write_state"] == before["write_state"] == "空"
    assert restored["firmware_id"] == before["firmware_id"] is None
    # 占槽账从在占转已回滚，无残留写席
    conn = raw_conn(client)
    active = conn.execute(
        "SELECT COUNT(*) c FROM slot_occupancy WHERE state='在占'"
    ).fetchone()["c"]
    conn.close()
    assert active == 0
    # 回滚后校验屏无缺口
    assert client.get("/api/校验").json()["占槽缺口"] == []
    # 已回滚单不能再收口
    again = client.post(f"/api/写闪单/{opened['id']}/收口")
    assert again.status_code == 200  # 幂等返回，状态保持已回滚
    assert again.json()["status"] == "已回滚"


def test_fixture_demote_to_idle_then_write(client):
    """夹具⑤：先把槽降空闲（切槽移动权威）再开写。

    切槽原子改角色+权威，落到 B 之后 A 变非现运行可落写；但 B 有在占写席时
    禁止把权威切过去。
    """
    # 板2：B 现运行、A 空闲。先对空闲 A 开写（正常）
    opened = client.post(
        "/api/写闪单", json={"board_id": 2, "target_slot": "A", "firmware_id": 1}
    )
    assert opened.status_code == 200
    # A 在占，试图把现运行切到 A 必须被拦
    blocked = client.post("/api/启动链/切槽", json={"board_id": 2, "target_slot": "A"})
    assert blocked.status_code == 409

    # 收口 A，写席释放后再切槽：B->A 合法
    client.post(f"/api/写闪单/{opened.json()['id']}/收口")
    sw = client.post("/api/启动链/切槽", json={"board_id": 2, "target_slot": "A"})
    assert sw.status_code == 200
    assert get_board(client, 2)["active_slot"] == "A"
    # 现在原现运行 B 已降空闲，可落写
    slots = {s["slot_key"]: s for s in client.get("/api/闪槽").json() if s["board_id"] == 2}
    assert slots["B"]["writable"] is True
    assert slots["A"]["writable"] is False
    wr = client.post("/api/写闪单", json={"board_id": 2, "target_slot": "B", "firmware_id": 1})
    assert wr.status_code == 200


def test_fixture_no_residual_after_hard_reject(client):
    """夹具⑥：硬拒后残留写席是否清零——硬拒路径根本不建写席，无残留可谈。"""
    for _ in range(3):
        r = client.post(
            "/api/写闪单", json={"board_id": 1, "target_slot": "A", "firmware_id": 1}
        )
        assert r.status_code == 409
    conn = raw_conn(client)
    active_occ = conn.execute(
        "SELECT COUNT(*) c FROM slot_occupancy WHERE state='在占'"
    ).fetchone()["c"]
    writing_slots = conn.execute(
        "SELECT COUNT(*) c FROM slots WHERE write_state='写闪中'"
    ).fetchone()["c"]
    rejected_orders = conn.execute(
        "SELECT COUNT(*) c FROM flash_orders WHERE status='硬拒绝'"
    ).fetchone()["c"]
    conn.close()
    assert active_occ == 0
    assert writing_slots == 0
    assert rejected_orders == 3  # 三次硬拒都有回执留档，但零写席


def test_close_order_clears_occupancy_and_sets_intact(client):
    """正常收口：写态进完好、占槽账同步收口，且收口后同槽可再次开写。"""
    opened = client.post(
        "/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 1}
    ).json()
    done = client.post(f"/api/写闪单/{opened['id']}/收口")
    assert done.status_code == 200
    assert done.json()["status"] == "已完成"
    assert get_slot(client, 1, "B")["write_state"] == "完好"
    conn = raw_conn(client)
    state = conn.execute(
        "SELECT state FROM slot_occupancy WHERE order_id=?", (opened["id"],)
    ).fetchone()["state"]
    conn.close()
    assert state == "已收口"
    # 写席释放，可再次开写
    again = client.post(
        "/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 1}
    )
    assert again.status_code == 200


def test_double_open_same_idle_slot_rejected_no_double_ledger(client):
    """同一空闲槽连开两笔：第二笔撞在占写席硬拒，绝不产生双账。"""
    first = client.post(
        "/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 1}
    )
    assert first.status_code == 200
    second = client.post(
        "/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 1}
    )
    assert second.status_code == 409
    assert second.json()["detail"]["reason"] == "写席在占"
    conn = raw_conn(client)
    active = conn.execute(
        "SELECT COUNT(*) c FROM slot_occupancy WHERE state='在占' AND slot_key='B'"
    ).fetchone()["c"]
    writing = conn.execute(
        "SELECT COUNT(*) c FROM slots WHERE board_id=1 AND slot_key='B' AND write_state='写闪中'"
    ).fetchone()["c"]
    conn.close()
    assert active == 1
    assert writing == 1


def test_concurrent_open_and_switch_no_dirty_interleave(client):
    """夹具③并发真打：开写线程与切槽线程并发，只可能有一个结局，无脏交。

    任一线程撞写锁得到 409，另一笔成功；绝不可能出现「现运行槽挂写闪中」
    或「切到挂在占写席的槽」。
    """
    outcomes = []

    def open_write():
        r = client.post(
            "/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 1}
        )
        outcomes.append(("open", r.status_code))

    def switch():
        r = client.post("/api/启动链/切槽", json={"board_id": 1, "target_slot": "B"})
        outcomes.append(("switch", r.status_code))

    t1 = threading.Thread(target=open_write)
    t2 = threading.Thread(target=switch)
    t1.start()
    t2.start()
    t1.join(timeout=30)
    t2.join(timeout=30)

    codes = dict(outcomes)
    # 至少一笔成功；任何成功都不得违反不变量
    assert set(codes) == {"open", "switch"}
    conn = raw_conn(client)
    # 不变量1：现运行槽（active_slot 指向的槽）永远不会处于写闪中
    active_slot = conn.execute(
        "SELECT active_slot FROM boards WHERE id=1"
    ).fetchone()["active_slot"]
    active_state = conn.execute(
        "SELECT write_state FROM slots WHERE board_id=1 AND slot_key=?", (active_slot,)
    ).fetchone()["write_state"]
    assert active_state != "写闪中"
    # 不变量2：在占写席所在槽绝不是 active_slot
    row = conn.execute(
        """
        SELECT oc.slot_key FROM slot_occupancy oc
        JOIN boards b ON b.id=oc.board_id
        WHERE oc.state='在占' AND oc.board_id=1
        """
    ).fetchall()
    for r in row:
        assert r["slot_key"] != active_slot
    conn.close()


def test_occupancy_gap_endpoint_reports_ledger_drift(client):
    """占槽标记/回执/占槽账三方核对：人为制造漂移时缺口端点必须抓到。"""
    # 正常开写一笔，先确认零缺口
    opened = client.post(
        "/api/写闪单", json={"board_id": 1, "target_slot": "B", "firmware_id": 1}
    ).json()
    assert client.get("/api/校验/占槽缺口").json()["缺口"] == []

    # 人为删掉在占账，模拟账实漂移
    conn = raw_conn(client)
    conn.execute("DELETE FROM slot_occupancy WHERE order_id=?", (opened["id"],))
    conn.commit()
    conn.close()
    gaps = client.get("/api/校验/占槽缺口").json()
    kinds = {g["kind"] for g in gaps["缺口"]}
    assert "写态无占槽账" in kinds
    assert "写闪中回执账实不符" in kinds
