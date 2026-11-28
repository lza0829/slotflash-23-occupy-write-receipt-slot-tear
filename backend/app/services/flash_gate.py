"""现运行占写闸：全局唯一口径。

架构认领（一次认领，开写路上禁止再弹选型键）：
    选项一「以现运行槽一律硬拒写闪为准」——目标为现运行则整笔失败，
    写态不得进完好，占槽缺口不得记成功。

未认领的另一架构（本代码库不实现、不留开关、settings 不挂键）：
    「以现运行可覆盖写并显式挂占槽账为准」——允许落写，覆盖账必须可核。

判定唯一权威：boards.active_slot（板卡登记的现运行槽）。
slots.role 只是角色色块，不作为闸判定依据；色块与权威背离时由读侧
缺口投影报「角色背离权威」。开写裁决与读侧「可否落写」共用本模块
同一判定函数，保证口径不叉、读侧可重放。

占写成功口径（钉死一锤，全站贯彻，另一臂不实现）：
    证据链臂——占写成功 = 占槽标记 ∪ 写闪回执 ∪ 占槽账 ∪ 审计旁读
    同事务可核；缺一件则占写整笔退回开写前。写闪写口、闪槽角色灯、
    校验屏占槽格都据此判定，不得仅改回执色。
    （未采纳的另一臂「回执先亮 + 冻结宣称」会与现有硬拒不变量冲突，
    本代码库不实现、不留开关。）
"""
from __future__ import annotations
import sqlite3

# 全局单一口径常量，供读侧投影与回执旁读；禁止做成可配置项。
GATE_POLICY = "现运行硬拒"

WRITABLE = "可落写"
BLOCK_RUNNING = "现运行硬拒"
BLOCK_BUSY = "写席在占"

GATE_PASS = "放行"
GATE_REJECT = "硬拒"

# 单据状态词汇
ORDER_OPEN = "写闪中"
ORDER_DONE = "已完成"
ORDER_REJECTED = "硬拒绝"
ORDER_ROLLED_BACK = "已回滚"

# 占槽账状态
OCC_ACTIVE = "在占"
OCC_CLOSED = "已收口"
OCC_ROLLED_BACK = "已回滚"


def count_active_occupancy(conn: sqlite3.Connection, board_id: int, slot_key: str) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS c FROM slot_occupancy WHERE board_id=? AND slot_key=? AND state=?",
        (board_id, slot_key, OCC_ACTIVE),
    ).fetchone()
    return row["c"]


# 占写成功的唯一权威口径（一次钉死，全站贯彻，开写路上不再弹选型键）：
#   占写成功 = 占槽标记(write_state) ∪ 写闪回执(flash_orders) ∪ 占槽账(slot_occupancy)
#               ∪ 审计旁读(events) 同事务可核；缺一件即整笔退回开写前。
# 回执色只是其中一件证据，不得仅凭回执色宣成功。
SUCCESS_EVIDENCE = ("占槽标记", "写闪回执", "占槽账", "审计旁读")


def slot_evidence(conn: sqlite3.Connection, board_id: int, slot_key: str) -> dict:
    """单槽三方对读：占槽标记 × 近单回执 × 占槽账，供闪槽角色灯与校验屏占槽格共用。"""
    slot = conn.execute(
        "SELECT write_state FROM slots WHERE board_id=? AND slot_key=?",
        (board_id, slot_key),
    ).fetchone()
    active_occ = count_active_occupancy(conn, board_id, slot_key)
    order = conn.execute(
        "SELECT id, status, gate FROM flash_orders "
        "WHERE board_id=? AND target_slot=? ORDER BY id DESC LIMIT 1",
        (board_id, slot_key),
    ).fetchone()
    write_marked = bool(slot and slot["write_state"] == ORDER_OPEN)
    reasons: list[str] = []
    if write_marked and active_occ == 0:
        reasons.append("写闪中标记无在占账")
    if active_occ > 0 and not write_marked:
        reasons.append("在占账无写闪中标记")
    return {
        "write_marked": write_marked,
        "active_occupancy": active_occ,
        "order_id": order["id"] if order else None,
        "order_status": order["status"] if order else None,
        "order_gate": order["gate"] if order else None,
        "consistent": not reasons,
        "reasons": reasons,
    }


def verify_open_evidence(conn: sqlite3.Connection, order_id: int) -> dict:
    """开写证据核验：占槽标记 ∪ 回执 ∪ 占槽账 ∪ 审计旁读，缺一件即不成立。

    收口写侧与缺口读侧共用本函数；调用方据此决定可否把写闪判成成功。
    """
    o = conn.execute("SELECT * FROM flash_orders WHERE id=?", (order_id,)).fetchone()
    if o is None:
        return {"ok": False, "missing": ["写闪回执"]}
    missing: list[str] = []
    ledger = conn.execute(
        "SELECT id FROM slot_occupancy WHERE order_id=? AND state=?",
        (order_id, OCC_ACTIVE),
    ).fetchone()
    slot = conn.execute(
        "SELECT write_state FROM slots WHERE board_id=? AND slot_key=?",
        (o["board_id"], o["target_slot"]),
    ).fetchone()
    audit = conn.execute(
        "SELECT COUNT(*) AS c FROM events WHERE ref=?", (f"order-{order_id}",)
    ).fetchone()["c"]
    if o["gate"] != GATE_PASS or o["status"] not in (ORDER_OPEN, ORDER_DONE):
        missing.append("写闪回执")
    if slot is None or slot["write_state"] != ORDER_OPEN:
        missing.append("占槽标记")
    if ledger is None:
        missing.append("占槽账")
    if audit == 0:
        missing.append("审计旁读")
    return {"ok": not missing, "missing": missing}


def verify_done_evidence(conn: sqlite3.Connection, order_id: int) -> dict:
    """收口后证据核验：回执已完成 ∪ 占槽账已收口 ∪ 占槽标记完好 ∪ 审计旁读。

    收口写侧只在四件全在时才把单落成「已完成」；缺一件即整笔退回开写前。
    """
    o = conn.execute("SELECT * FROM flash_orders WHERE id=?", (order_id,)).fetchone()
    if o is None:
        return {"ok": False, "missing": ["写闪回执"]}
    missing: list[str] = []
    closed = conn.execute(
        "SELECT id FROM slot_occupancy WHERE order_id=? AND state=?",
        (order_id, OCC_CLOSED),
    ).fetchone()
    slot = conn.execute(
        "SELECT write_state FROM slots WHERE board_id=? AND slot_key=?",
        (o["board_id"], o["target_slot"]),
    ).fetchone()
    audit = conn.execute(
        "SELECT COUNT(*) AS c FROM events WHERE ref=?", (f"order-{order_id}",)
    ).fetchone()["c"]
    if o["gate"] != GATE_PASS:
        missing.append("写闪回执")
    if slot is None or slot["write_state"] != "完好":
        missing.append("占槽标记")
    if closed is None:
        missing.append("占槽账")
    if audit == 0:
        missing.append("审计旁读")
    return {"ok": not missing, "missing": missing}


def judge_slot(conn: sqlite3.Connection, board_id: int, slot_key: str) -> dict:
    """同一笔事务内的占槽判定。开写写侧与闪槽/校验屏读侧共用。

    裁决顺序：先权威现运行（硬拒），再写席在占（硬拒），其余放行。
    """
    board = conn.execute(
        "SELECT id, active_slot FROM boards WHERE id=?", (board_id,)
    ).fetchone()
    slot = conn.execute(
        "SELECT id, role, write_state FROM slots WHERE board_id=? AND slot_key=?",
        (board_id, slot_key),
    ).fetchone()
    if board is None or slot is None:
        return {"decision": None, "reason": "板卡或槽位不存在", "writable": False}
    if board["active_slot"] == slot_key:
        return {
            "decision": BLOCK_RUNNING,
            "reason": f"目标槽 {slot_key} 为板卡现运行槽（active_slot 权威），一律硬拒写闪",
            "writable": False,
        }
    if count_active_occupancy(conn, board_id, slot_key) > 0:
        return {
            "decision": BLOCK_BUSY,
            "reason": f"槽 {slot_key} 写席已占（存在在占占槽账），不得重复开写",
            "writable": False,
        }
    return {
        "decision": WRITABLE,
        "reason": f"槽 {slot_key} 非现运行且无在占写席，可落写",
        "writable": True,
    }


def collect_gaps(conn: sqlite3.Connection) -> list[dict]:
    """占槽缺口投影：把占槽标记、写闪回执、占槽账三方拉平核对。

    任何一账对不上即出缺口；正常态下该列表为空（无双账）。
    """
    gaps: list[dict] = []
    board_rows = conn.execute("SELECT id, active_slot FROM boards ORDER BY id").fetchall()
    for board in board_rows:
        board_id = board["id"]
        slots = conn.execute(
            "SELECT slot_key, role, write_state FROM slots WHERE board_id=? ORDER BY slot_key",
            (board_id,),
        ).fetchall()
        for s in slots:
            active_occ = count_active_occupancy(conn, board_id, s["slot_key"])
            # 缺口 1：角色色块与 active_slot 权威背离（改角色色块翻不了闸）
            authority_running = board["active_slot"] == s["slot_key"]
            color_running = s["role"] == "现运行"
            if authority_running != color_running:
                gaps.append({
                    "board_id": board_id,
                    "slot_key": s["slot_key"],
                    "kind": "角色背离权威",
                    "detail": f"角色色块={s['role']}，active_slot 权威={'现运行' if authority_running else '非现运行'}",
                })
            # 缺口 2：槽挂写闪中标记却没有在占账
            if s["write_state"] == ORDER_OPEN and active_occ == 0:
                gaps.append({
                    "board_id": board_id,
                    "slot_key": s["slot_key"],
                    "kind": "写态无占槽账",
                    "detail": "slots.write_state=写闪中，但 slot_occupancy 无在占记录",
                })
            # 缺口 3：有在占账却没有写闪中标记
            if active_occ > 0 and s["write_state"] != ORDER_OPEN:
                gaps.append({
                    "board_id": board_id,
                    "slot_key": s["slot_key"],
                    "kind": "占槽账无写态",
                    "detail": f"slot_occupancy 在占 {active_occ} 笔，但 write_state={s['write_state']}",
                })
            # 缺口 4：同一槽在占账超过一笔（双账）
            if active_occ > 1:
                gaps.append({
                    "board_id": board_id,
                    "slot_key": s["slot_key"],
                    "kind": "占槽双账",
                    "detail": f"同一槽存在 {active_occ} 笔在占账，应为至多 1 笔",
                })

    # 回执与占槽账核对：硬拒单不得挂账；在占账必须有写闪中回执
    orders = conn.execute(
        "SELECT id, board_id, target_slot, status, gate FROM flash_orders ORDER BY id"
    ).fetchall()
    for o in orders:
        occ = conn.execute(
            "SELECT COUNT(*) AS c FROM slot_occupancy WHERE order_id=?", (o["id"],)
        ).fetchone()["c"]
        closed = conn.execute(
            "SELECT COUNT(*) AS c FROM slot_occupancy WHERE order_id=? AND state=?",
            (o["id"], OCC_CLOSED),
        ).fetchone()["c"]
        audit = conn.execute(
            "SELECT COUNT(*) AS c FROM events WHERE ref=?", (f"order-{o['id']}",)
        ).fetchone()["c"]
        if o["gate"] == GATE_REJECT and occ > 0:
            gaps.append({
                "board_id": o["board_id"],
                "slot_key": o["target_slot"],
                "kind": "硬拒回执挂账",
                "detail": f"写闪单 {o['id']} 为硬拒绝却挂了 {occ} 笔占槽账",
            })
        if o["status"] == ORDER_OPEN and occ != 1:
            gaps.append({
                "board_id": o["board_id"],
                "slot_key": o["target_slot"],
                "kind": "写闪中回执账实不符",
                "detail": f"写闪单 {o['id']} 写闪中，占槽账应为 1 笔实为 {occ} 笔",
            })
        # 缺口 5：完成回执撕开了证据链——宣称成功却缺已收口占槽账
        if o["status"] == ORDER_DONE and closed != 1:
            gaps.append({
                "board_id": o["board_id"],
                "slot_key": o["target_slot"],
                "kind": "完成回执无收口账",
                "detail": f"写闪单 {o['id']} 已完成，但已收口占槽账应为 1 笔实为 {closed} 笔（假占写成功）",
            })
        # 缺口 6：完成回执缺审计旁读——成功无法旁读复核
        if o["status"] == ORDER_DONE and audit == 0:
            gaps.append({
                "board_id": o["board_id"],
                "slot_key": o["target_slot"],
                "kind": "完成回执缺审计",
                "detail": f"写闪单 {o['id']} 已完成，但 events 无 order-{o['id']} 旁读记录",
            })
        # 缺口 7：非放行单却宣称完成——回执色被单独改绿
        if o["status"] == ORDER_DONE and o["gate"] != GATE_PASS:
            gaps.append({
                "board_id": o["board_id"],
                "slot_key": o["target_slot"],
                "kind": "完成回执非放行",
                "detail": f"写闪单 {o['id']} 已完成但 gate={o['gate']}，回执色与闸口径背离",
            })
    return gaps
