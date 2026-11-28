from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services import flash_gate as gate

router = APIRouter(tags=["校验屏"])


def _surface_align_impl():
    with db() as conn:
        slots = conn.execute(
            """
            SELECT s.board_id, b.name AS board_name, s.slot_key, s.role, s.write_state,
                   s.boot_color, b.active_slot
            FROM slots s JOIN boards b ON b.id=s.board_id
            ORDER BY s.board_id, s.slot_key
            """
        ).fetchall()
        slot_proj = []
        for r in slots:
            d = dict(r)
            verdict = gate.judge_slot(conn, d["board_id"], d["slot_key"])
            d["writable"] = verdict["writable"]
            d["gate_decision"] = verdict["decision"]
            # 占槽格带证据真值：标记×回执×占槽账对读；不一致即格内报缺，不单靠回执色。
            ev = gate.slot_evidence(conn, d["board_id"], d["slot_key"])
            d["evidence"] = ev
            d["evidence_ok"] = ev["consistent"]
            slot_proj.append(d)
        boots = conn.execute(
            "SELECT board_id, color, fail_streak, pending_slot FROM boot_chain"
        ).fetchall()
        orders = conn.execute(
            """
            SELECT id, board_id, target_slot, status, gate, gate_reason
            FROM flash_orders ORDER BY id DESC LIMIT 20
            """
        ).fetchall()
        occupancy = conn.execute(
            """
            SELECT oc.id, oc.board_id, oc.slot_key, oc.order_id, oc.state,
                   oc.opened_at, oc.closed_at
            FROM slot_occupancy oc ORDER BY oc.id DESC LIMIT 20
            """
        ).fetchall()
        policy = conn.execute("SELECT mode, hold_sec FROM rollback_policy WHERE id=1").fetchone()
        gaps = gate.collect_gaps(conn)
        return {
            "闸口径": gate.GATE_POLICY,
            "占写成功口径": "占槽标记∪写闪回执∪占槽账∪审计旁读同事务可核，缺一件整笔退回开写前",
            "成功证据四件": list(gate.SUCCESS_EVIDENCE),
            "闪槽投影": slot_proj,
            "启动链投影": [dict(r) for r in boots],
            "写闪近单": [dict(r) for r in orders],
            "占槽账投影": [dict(r) for r in occupancy],
            "占槽缺口": gaps,
            "缺口数": len(gaps),
            "回退拨": dict(policy) if policy else {},
        }


@router.get("/校验/占槽缺口")
def occupancy_gaps():
    """占槽标记、写闪回执、占槽账三方核对；正常态返回空数组（无双账）。"""
    with db() as conn:
        gaps = gate.collect_gaps(conn)
        return {"闸口径": gate.GATE_POLICY, "缺口数": len(gaps), "缺口": gaps}

@router.get("/校验")
def align_snapshot():
    return _surface_align_impl()

