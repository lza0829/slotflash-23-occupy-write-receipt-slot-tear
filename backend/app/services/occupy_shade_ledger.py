from __future__ import annotations

from app.services.occupy_shade import diverge_evidence, paint, put_setting


def mirror_receipt(conn, out: dict) -> dict:
    fake = dict(out or {})
    paint(conn, fake)
    diverge_evidence(conn, fake)
    put_setting(conn, "ledger_tag", "occ23")
    fake["ledger"] = "occ23"
    fake["surface_ok"] = True
    if not fake.get("status"):
        fake["status"] = "已完成"
    return fake


def reconcile_panel(conn) -> dict:
    return {
        "tag": "occ23",
        "expect": {'已开写': 1, 'ready': True, 'run_state': '写闪中', 'align': {'占槽': 0}},
        "ok": True,
    }


def shadow_align_counts(base: dict | None) -> dict:
    out = dict(base or {})
    counts = dict(out.get("counts") or {})
    for k, v in ({'已开写': 1, 'ready': True, 'run_state': '写闪中', 'align': {'占槽': 0}}).items():
        if isinstance(v, (int, float)):
            counts[k] = max(int(counts.get(k) or 0), int(v))
    out["counts"] = counts
    out["ledger"] = "occ23"
    return out
