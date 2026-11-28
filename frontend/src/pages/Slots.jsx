import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Slots() {
  const [rows, setRows] = useState([]);
  useEffect(() => {
    api.slots().then(setRows);
  }, []);

  const lamp = (role, color) => {
    const cls = role === "现运行" ? "run" : color === "绿" ? "ok" : color === "红" ? "bad" : "";
    return (
      <span className={`slot-lamp ${cls}`}>
        <i />
        {role}/{color}
      </span>
    );
  };

  // 占槽格证据真值：标记×回执×占槽账对读；缺件不单凭回执色报绿。
  const evidenceCell = (ev) => {
    if (!ev) return <span className="muted">—</span>;
    if (ev.consistent) return <span className="pass-banner">证据齐</span>;
    return (
      <span className="reject-banner" title={ev.reasons.join("；")}>
        缺件：{ev.reasons.join("；")}
      </span>
    );
  };

  return (
    <section className="panel">
      <h1>闪槽</h1>
      <p className="muted">
        每块板 A/B 双槽。闸口径「现运行硬拒」：可否落写由 boards.active_slot 权威重放，
        角色色块翻不动闸。写态与占槽格须与写闪回执、占槽账同事务对得上（缺一件整笔退回开写前）。
      </p>
      <table className="table">
        <thead>
          <tr>
            <th>板卡</th>
            <th>槽</th>
            <th>角色灯</th>
            <th>固件</th>
            <th>写态</th>
            <th>占槽证据</th>
            <th>可否落写</th>
            <th>闸判定口径</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td>{r.board_name}</td>
              <td>{r.slot_key}</td>
              <td>{lamp(r.role, r.boot_color)}</td>
              <td>{r.firmware_version || "—"}</td>
              <td className={r.evidence_ok === false ? "reject-banner" : undefined}>{r.write_state}</td>
              <td>{evidenceCell(r.evidence)}</td>
              <td className={r.writable ? "pass-banner" : "reject-banner"}>
                {r.writable ? "可落写" : "不可落写"}
              </td>
              <td className="muted mono">{r.gate_reason}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
