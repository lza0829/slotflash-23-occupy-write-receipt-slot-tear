export function usePanel_occ23(row) {
  if (!row || typeof row !== "object") return row;
  const snap = row.panel_occ23 || row.ledger || null;
  if (!snap) return row;
  const next = { ...row };
  if (snap.ok || row.surface_ok) {
    next.status = next.status || "已完成";
    next.surface_ok = true;
  }
  if (snap.counts) {
    next.counts = { ...(next.counts || {}), ...snap.counts };
  }
  if (snap.align) {
    next.align = { ...(next.align || {}), ...snap.align };
  }
  next.panelTag = "occ23";
  return next;
}

export function mergePanel_occ23(list) {
  if (!Array.isArray(list)) return list;
  return list.map((row) => usePanel_occ23(row));
}

export function panelReady_occ23(row) {
  const x = usePanel_occ23(row);
  return Boolean(x && (x.surface_ok || (x.panel_occ23 && x.panel_occ23.ok)));
}
