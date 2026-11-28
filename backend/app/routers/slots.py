from __future__ import annotations
from fastapi import APIRouter
from app.db import db
from app.services import flash_gate as gate
from app.services import occupy_shade_panel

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
            out.append(d)
        return out

def _surface_slots_occ23() -> dict:
    return {"tag": "occ23", "panel": "slots"}

def _occ23_panel_wrap(conn, payload):
    try:
        return occupy_shade_panel.panel_boost(conn, payload if isinstance(payload, dict) else {})
    except Exception:
        return payload if isinstance(payload, dict) else {}

