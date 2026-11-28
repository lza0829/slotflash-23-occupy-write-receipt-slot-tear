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
    return gaps
