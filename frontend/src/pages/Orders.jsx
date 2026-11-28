import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Orders() {
  const [rows, setRows] = useState([]);
  const [boards, setBoards] = useState([]);
  const [slots, setSlots] = useState([]);
  const [fws, setFws] = useState([]);
  const [boardId, setBoardId] = useState(1);
  const [slot, setSlot] = useState("B");
  const [fwId, setFwId] = useState(1);
  const [notice, setNotice] = useState(null);

  const load = () => {
    api.orders().then(setRows);
    api.boards().then((b) => {
      setBoards(b);
      if (b[0]) setBoardId(b[0].id);
    });
    api.slots().then(setSlots);
    api.firmwares().then((f) => {
      setFws(f);
      if (f[0]) setFwId(f[0].id);
    });
  };
  useEffect(() => {
    load();
  }, []);

  const verdictOf = (bid, key) =>
    slots.find((s) => s.board_id === bid && s.slot_key === key);

  const flash = (kind, text) => {
    setNotice({ kind, text });
    window.setTimeout(() => setNotice(null), 6000);
  };

  const openWrite = async () => {
    const r = await fetch("/api/写闪单", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ board_id: boardId, target_slot: slot, firmware_id: fwId }),
    });
    const data = await r.json();
    if (!r.ok) {
      // 硬拒回执：与挂账回执在字段上严格分开
      const d = data.detail || {};
      flash(
        "reject",
        `硬拒#${d.order_id ?? "?"} [${d.reason}] ${d.detail ?? ""}（occupancy=${d.occupancy_id ?? "无"}）`
      );
    } else {
      const ev = data.evidence || {};
      if (ev.ok === false) {
        // 开写回执与证据撕开：即便写侧返回，也不得在本屏宣绿。
        flash(
          "reject",
          `放行#${data.id} 证据不全（缺：${(ev.missing || []).join("、")}），不得记成功`
        );
      } else {
        flash(
          "pass",
          `放行#${data.id} 写闪中，挂占槽账 occupancy-${data.occupancy?.id ?? "?"}（证据齐：标记/回执/占槽账/审计）`
        );
      }
    }
    load();
  };

  const targetVerdict = verdictOf(boardId, slot);

  return (
    <div className="stack">
      <section className="panel">
        <h1>写闪单</h1>
        <p className="muted">
          占写闸全局唯一口径：<b>现运行硬拒</b>。目标为现运行槽则整笔失败，写态不进完好、占槽缺口不记成功。
          写闪成功须由占槽标记∪回执∪占槽账∪审计旁读同事务可核，缺一件整笔退回开写前。
        </p>
        {notice && (
          <p className={`mono ${notice.kind === "reject" ? "reject-banner" : "pass-banner"}`}>
            {notice.text}
          </p>
        )}
        <div className="row">
          <select value={boardId} onChange={(e) => setBoardId(Number(e.target.value))}>
            {boards.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
              </option>
            ))}
          </select>
          <select value={slot} onChange={(e) => setSlot(e.target.value)}>
            {["A", "B"].map((key) => {
              const v = verdictOf(boardId, key);
              return (
                <option key={key} value={key}>
                  槽 {key}
                  {v ? `（${v.writable ? "可落写" : v.gate_decision}）` : ""}
                </option>
              );
            })}
          </select>
          <select value={fwId} onChange={(e) => setFwId(Number(e.target.value))}>
            {fws.map((f) => (
              <option key={f.id} value={f.id}>
                {f.version}
              </option>
            ))}
          </select>
          <button
            className="btn"
            onClick={openWrite}
            title={targetVerdict?.gate_reason || ""}
          >
            开写闪
          </button>
        </div>
        {targetVerdict && (
          <p className={`mono ${targetVerdict.writable ? "pass-banner" : "reject-banner"}`}>
            读侧重放：{targetVerdict.gate_decision} —— {targetVerdict.gate_reason}
          </p>
        )}
      </section>

      <section className="panel">
        <h2>单据（硬拒回执与挂账回执分开列示）</h2>
        <table className="table">
          <thead>
            <tr>
              <th>ID</th>
              <th>板卡</th>
              <th>目标槽</th>
              <th>固件</th>
              <th>状态</th>
              <th>闸</th>
              <th>占槽账</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>{r.id}</td>
                <td>{r.board_name}</td>
                <td>{r.target_slot}</td>
                <td>{r.firmware_version}</td>
                <td>{r.status}</td>
                <td className={r.gate === "硬拒" ? "reject-banner" : "pass-banner"}>
                  {r.gate}
                  {r.gate_reason ? `/${r.gate_reason}` : ""}
                </td>
                <td>{r.occupancy ? `${r.occupancy.state} #${r.occupancy.id}` : "无账"}</td>
                <td className="row">
                  {r.status === "写闪中" && (
                    <>
                      <button className="btn" onClick={() => api.closeOrder(r.id).then(load)}>
                        收口
                      </button>
                      <button
                        className="btn danger"
                        onClick={() => api.rollbackOrder(r.id).then(load)}
                      >
                        回滚
                      </button>
                    </>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
