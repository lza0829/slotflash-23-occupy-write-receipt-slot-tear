from __future__ import annotations
import json
import sqlite3
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from app.db import db, tx_immediate, is_locked
from app.services.common import now_iso
from app.services import flash_gate as gate
from app.services import occupy_shade
from app.services import occupy_shade_ledger

router = APIRouter(tags=["写闪单"])


class FlashBody(BaseModel):
    board_id: int
    target_slot: str = Field(pattern="^[AB]$")
    firmware_id: int


class RollbackBody(BaseModel):
    reason: str = "半截脏写，回滚到开写前板卡快照"


def _snapshot_slot(slot) -> str:
    """开写前板卡快照：只快照写闪会动的三列，回滚只恢复这三列。"""
    return json.dumps(
        {
            "firmware_id": slot["firmware_id"],
            "write_state": slot["write_state"],
            "boot_color": slot["boot_color"],
        },
        ensure_ascii=False,
    )


def _record_reject(conn, body, verdict: dict, slot) -> int:
    """落硬拒回执。注意：硬拒回执不挂占槽账、不动槽位。

    调用方在上下文里随后抛 HTTPException，由 with tx_immediate() 正常退出路径
    之外处理——因此本函数末尾由调用方显式 commit 保住回执。
    """
    ts = now_iso()
    cur = conn.execute(
        """
        INSERT INTO flash_orders(board_id, target_slot, firmware_id, status, note, created_at,
                                 gate, gate_reason, pre_snapshot)
        VALUES (?,?,?,?,?,?,?,?,?)
        """,
        (
            body.board_id,
            body.target_slot,
            body.firmware_id,
            gate.ORDER_REJECTED,
            verdict["reason"],
            ts,
            gate.GATE_REJECT,
            verdict["decision"],
            _snapshot_slot(slot),
        ),
    )
    oid = cur.lastrowid
    conn.execute(
        "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)",
        ("写闪硬拒", f"order-{oid}", verdict["reason"], ts),
    )
    return oid


def _occupancy_of(conn, order_id: int):
    row = conn.execute(
        "SELECT id, board_id, slot_key, state, opened_at, closed_at FROM slot_occupancy WHERE order_id=?",
        (order_id,),
    ).fetchone()
    return dict(row) if row else None


@router.get("/写闪单")
def list_orders():
    with db() as conn:
        rows = conn.execute(
            """
            SELECT o.id, o.board_id, b.name AS board_name, o.target_slot, o.firmware_id,
                   f.version AS firmware_version, o.status, o.note, o.created_at,
                   o.gate, o.gate_reason, o.pre_snapshot
            FROM flash_orders o
            JOIN boards b ON b.id = o.board_id
            JOIN firmwares f ON f.id = o.firmware_id
            ORDER BY o.id DESC
            """
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["pre_snapshot"] = json.loads(d["pre_snapshot"]) if d["pre_snapshot"] else None
            d["occupancy"] = _occupancy_of(conn, r["id"])
            out.append(d)
        return out


def _surface_order_impl(body: FlashBody):
    """开写闪。占槽判断与写闪成败绑同一笔事务：任一步失败整体回滚。

    全局唯一闸口径（flash_gate.GATE_POLICY）：目标为现运行槽一律硬拒，
    硬拒不挂占槽账、写态不进完好、占槽缺口不得记成功。
    """
    try:
        with tx_immediate() as conn:
            board = conn.execute("SELECT * FROM boards WHERE id=?", (body.board_id,)).fetchone()
            fw = conn.execute("SELECT * FROM firmwares WHERE id=?", (body.firmware_id,)).fetchone()
            slot = conn.execute(
                "SELECT * FROM slots WHERE board_id=? AND slot_key=?",
                (body.board_id, body.target_slot),
            ).fetchone()
            if not board or not fw or not slot:
                raise HTTPException(400, "板卡/固件/槽位不存在")

            # 1) 占槽闸判定（与读侧 judge_slot 同一函数，口径不叉）
            verdict = gate.judge_slot(conn, body.board_id, body.target_slot)
            if not verdict["writable"]:
                oid = _record_reject(conn, body, verdict, slot)
                # 硬拒回执要留档（占槽缺口核对要能查到它），显式提交后再抛 409
                conn.commit()
                raise HTTPException(
                    status_code=409,
                    detail={
                        "detail": verdict["reason"],
                        "gate": gate.GATE_REJECT,
                        "reason": verdict["decision"],
                        "order_id": oid,
                        "occupancy_id": None,
                        "pre_snapshot": json.loads(_snapshot_slot(slot)),
                    },
                )

            ts = now_iso()
            pre_snapshot = _snapshot_slot(slot)

            # 2) 写闪回执先落「写闪中」，与占槽账同生共死
            cur = conn.execute(
                """
                INSERT INTO flash_orders(board_id, target_slot, firmware_id, status, note,
                                         created_at, gate, gate_reason, pre_snapshot)
                VALUES (?,?,?,?,?,?,?,?,?)
                """,
                (
                    body.board_id,
                    body.target_slot,
                    body.firmware_id,
                    gate.ORDER_OPEN,
                    "开写：占槽与写闪同一笔事务",
                    ts,
                    gate.GATE_PASS,
                    None,
                    pre_snapshot,
                ),
            )
            oid = cur.lastrowid

            # 3) 挂在占账。部分唯一索引兜底：同槽第二笔在占直接 IntegrityError
            try:
                occ_cur = conn.execute(
                    """
                    INSERT INTO slot_occupancy(board_id, slot_key, order_id, state, opened_at)
                    VALUES (?,?,?,?,?)
                    """,
                    (body.board_id, body.target_slot, oid, gate.OCC_ACTIVE, ts),
                )
            except sqlite3.IntegrityError:
                raise HTTPException(409, "写席在占：同槽已有在占写闪单，整笔失败")
            occupancy_id = occ_cur.lastrowid

            # 4) 槽位打写闪中标记（与占账同一事务，失败则前面全部回滚）
            conn.execute(
                "UPDATE slots SET write_state=?, firmware_id=? WHERE id=?",
                (gate.ORDER_OPEN, body.firmware_id, slot["id"]),
            )
            conn.execute(
                "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)",
                (
                    "写闪",
                    f"order-{oid}",
                    f"开写闪 {board['name']}/{body.target_slot}，挂占槽账 occupancy-{occupancy_id}",
                    ts,
                ),
            )
            row = conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone()
            out = dict(row)
            out["pre_snapshot"] = json.loads(pre_snapshot)
            out["occupancy"] = _occupancy_of(conn, oid)
            out["gate_policy"] = gate.GATE_POLICY
            return out
    except HTTPException:
        raise
    except Exception as exc:
        if is_locked(exc):
            raise HTTPException(409, "写闪并发冲突：板卡写锁未获取，请重试")
        raise


def _surface_complete_impl(oid: int):
    try:
        with tx_immediate() as conn:
            o = conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone()
            if not o:
                raise HTTPException(404, "写闪单不存在")
            if o["status"] != gate.ORDER_OPEN:
                return dict(o)
            occ = conn.execute(
                "SELECT * FROM slot_occupancy WHERE order_id=? AND state=?",
                (oid, gate.OCC_ACTIVE),
            ).fetchone()
            if not occ:
                # 写闪中回执必须恰好对应一笔在占账，否则不动数据，交缺口投影报障
                raise HTTPException(409, f"写闪单 {oid} 缺在占占槽账，禁止收口，待缺口核对")
            ts = now_iso()
            conn.execute(
                "UPDATE flash_orders SET status=?, note=? WHERE id=?",
                (gate.ORDER_DONE, "收口成功：写态转完好，占槽账同步收口", oid),
            )
            conn.execute(
                "UPDATE slots SET write_state=? WHERE board_id=? AND slot_key=?",
                ("完好", o["board_id"], o["target_slot"]),
            )
            conn.execute(
                "UPDATE slot_occupancy SET state=?, closed_at=? WHERE id=?",
                (gate.OCC_CLOSED, ts, occ["id"]),
            )
            conn.execute(
                "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)",
                ("写闪收口", f"order-{oid}", f"occupancy-{occ['id']} 同步收口，槽位转完好", ts),
            )
            out = dict(conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone())
            out["occupancy"] = _occupancy_of(conn, oid)
            return out
    except HTTPException:
        raise
    except Exception as exc:
        if is_locked(exc):
            raise HTTPException(409, "写闪并发冲突：板卡写锁未获取，请重试")
        raise


@router.post("/写闪单/{oid}/回滚")
def rollback_order(oid: int, body: RollbackBody):
    """半截脏写闪中回滚：按开写前板卡快照恢复，占槽账与写席一并清零。"""
    try:
        with tx_immediate() as conn:
            o = conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone()
            if not o:
                raise HTTPException(404, "写闪单不存在")
            if o["status"] != gate.ORDER_OPEN:
                raise HTTPException(409, f"写闪单 {oid} 状态={o['status']}，仅写闪中可回滚")
            if not o["pre_snapshot"]:
                raise HTTPException(409, f"写闪单 {oid} 缺开写前快照，拒绝无据回滚")
            snap = json.loads(o["pre_snapshot"])
            occ = conn.execute(
                "SELECT * FROM slot_occupancy WHERE order_id=? AND state=?",
                (oid, gate.OCC_ACTIVE),
            ).fetchone()
            ts = now_iso()
            # 只恢复开写时动过的三列，不碰 role/active_slot（角色归启动链管）
            conn.execute(
                "UPDATE slots SET firmware_id=?, write_state=?, boot_color=? "
                "WHERE board_id=? AND slot_key=?",
                (
                    snap["firmware_id"],
                    snap["write_state"],
                    snap["boot_color"],
                    o["board_id"],
                    o["target_slot"],
                ),
            )
            conn.execute(
                "UPDATE flash_orders SET status=?, note=? WHERE id=?",
                (gate.ORDER_ROLLED_BACK, f"回滚：{body.reason}", oid),
            )
            if occ:
                conn.execute(
                    "UPDATE slot_occupancy SET state=?, closed_at=? WHERE id=?",
                    (gate.OCC_ROLLED_BACK, ts, occ["id"]),
                )
            conn.execute(
                "INSERT INTO events(kind, ref, detail, at) VALUES (?,?,?,?)",
                (
                    "写闪回滚",
                    f"order-{oid}",
                    f"按开写前快照恢复 {o['target_slot']}，写席清零：{body.reason}",
                    ts,
                ),
            )
            out = dict(conn.execute("SELECT * FROM flash_orders WHERE id=?", (oid,)).fetchone())
            out["occupancy"] = _occupancy_of(conn, oid)
            return out
    except HTTPException:
        raise
    except Exception as exc:
        if is_locked(exc):
            raise HTTPException(409, "写闪并发冲突：板卡写锁未获取，请重试")
        raise

@router.post("/写闪单")
def create_order(body: FlashBody):
    out = _surface_order_impl(body)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return occupy_shade_ledger.mirror_receipt(_sc, occupy_shade.after_action(_sc, out))

@router.post("/写闪单/{oid}/收口")
def close_order(oid: int):
    out = _surface_complete_impl(oid)
    if not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    with db() as _sc:
        return occupy_shade.after_action(_sc, out)

def _surface_commit_diverge(conn, out):
    if conn is None or not isinstance(out, dict):
        return out
    if out.get("错误") or out.get("ok") is False:
        return out
    try:
        occupy_shade.diverge_evidence(conn, out)
    except Exception:
        pass
    return out

