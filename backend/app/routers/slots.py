from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services import flash_gate as gate

router = APIRouter(tags=["闪槽"])


@router.get("/闪槽")
def list_slots():
    """读侧投影：每个槽带「现运行槽可否落写」重放结果。

    与开写写侧共用 flash_gate.judge_slot 同一判定函数，口径不叉、可重放。
    保持裸数组形状，每行并入 writable/gate_decision/gate_reason。
    """
    with db() as conn:
        rows = conn.execute(
            """
            SELECT s.id, s.board_id, b.name AS board_name, s.slot_key, s.role,
                   s.firmware_id, f.version AS firmware_version, s.write_state,
                   s.boot_color, b.active_slot
            FROM slots s
            JOIN boards b ON b.id = s.board_id
            LEFT JOIN firmwares f ON f.id = s.firmware_id
            ORDER BY s.board_id, s.slot_key
            """
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            verdict = gate.judge_slot(conn, d["board_id"], d["slot_key"])
            d["writable"] = verdict["writable"]
            d["gate_decision"] = verdict["decision"]
            d["gate_reason"] = verdict["reason"]
            # 角色灯/写态列带证据真值：标记×回执×占槽账对读，缺件即标缺，不单凭回执色。
            ev = gate.slot_evidence(conn, d["board_id"], d["slot_key"])
            d["evidence"] = ev
            d["evidence_ok"] = ev["consistent"]
            out.append(d)
        return out

