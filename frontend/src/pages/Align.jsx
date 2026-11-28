import React, { useEffect, useState } from "react";
import { api } from "../api";

function lamp(role, color) {
  const cls = role === "现运行" ? "run" : color === "绿" ? "ok" : color === "红" ? "bad" : "";
  return (
    <span className={`slot-lamp ${cls}`}>
      <i />
      {role}/{color}
    </span>
  );
}

function bootLamp(color) {
  const cls = color === "绿" ? "ok" : color === "红" ? "bad" : color === "黄" ? "run" : "";
  return (
    <span className={`slot-lamp ${cls}`}>
      <i />
      {color}
    </span>
  );
}

export default function Align() {
  const [data, setData] = useState(null);
  const load = () => api.align().then(setData);
  useEffect(() => {
    load();
  }, []);
  if (!data) return <p className="muted">加载中…</p>;

  const slots = data.闪槽投影 || [];
  const boots = data.启动链投影 || [];
  const orders = data.写闪近单 || [];
  const occupancy = data.占槽账投影 || [];
  const gaps = data.占槽缺口 || [];
  const policy = data.回退拨 || {};

  return (
    <div className="stack">
      <section className="panel">
        <h1>校验屏</h1>
        <p className="muted">把闪槽角色、启动链色、近单状态、占槽账拉到同一屏对读。</p>
        <p className="mono">
          占写闸口径（全局唯一）：<b className="pass-banner">{data.闸口径}</b>
          {"　"}回退拨：{policy.mode || "—"} / {policy.hold_sec ?? "—"}s
        </p>
        <p className="mono">
          占写成功口径（钉死）：<b className="pass-banner">{data.占写成功口径}</b>
          {"　"}证据四件：{(data.成功证据四件 || []).join(" ∪ ")}
        </p>
        <p className={`mono ${gaps.length ? "reject-banner" : "pass-banner"}`}>
          占槽缺口核对：{gaps.length === 0 ? "零缺口（占槽标记/写闪回执/占槽账三方一致，无双账）" : `发现 ${gaps.length} 处缺口`}
        </p>
        <button className="btn" onClick={load}>
          重放核对
        </button>
      </section>

      <section className="panel">
        <h2>闪槽投影（读侧重放可否落写）</h2>
        <table className="table">
          <thead>
            <tr>
              <th>板卡</th>
              <th>槽</th>
              <th>角色灯</th>
              <th>写态</th>
              <th>板现运行权威</th>
              <th>占槽证据</th>
              <th>可否落写</th>
            </tr>
          </thead>
          <tbody>
            {slots.map((r) => (
              <tr key={`${r.board_id}-${r.slot_key}`}>
                <td>{r.board_name}</td>
                <td>{r.slot_key}</td>
                <td>{lamp(r.role, r.boot_color)}</td>
                <td className={r.evidence_ok === false ? "reject-banner" : undefined}>{r.write_state}</td>
                <td className="cyan">{r.active_slot}</td>
                <td className={r.evidence_ok === false ? "reject-banner" : "pass-banner"}>
                  {r.evidence_ok
                    ? "证据齐"
                    : `缺件：${(r.evidence?.reasons || []).join("；")}`}
                </td>
                <td className={r.writable ? "pass-banner" : "reject-banner"}>
                  {r.writable ? "可落写" : r.gate_decision}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>占槽账投影</h2>
        <table className="table">
          <thead>
            <tr>
              <th>占账ID</th>
              <th>板卡</th>
              <th>槽</th>
              <th>写闪单</th>
              <th>状态</th>
              <th>开占</th>
              <th>收口</th>
            </tr>
          </thead>
          <tbody>
            {occupancy.length === 0 ? (
              <tr>
                <td colSpan={7} className="muted">
                  暂无占槽账（硬拒不挂账）
                </td>
              </tr>
            ) : (
              occupancy.map((r) => (
                <tr key={r.id}>
                  <td>{r.id}</td>
                  <td>#{r.board_id}</td>
                  <td>{r.slot_key}</td>
                  <td>#{r.order_id}</td>
                  <td>{r.state}</td>
                  <td>{r.opened_at}</td>
                  <td>{r.closed_at || "—"}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>占槽缺口（标记 × 回执 × 占槽账）</h2>
        <table className="table">
          <thead>
            <tr>
              <th>板卡</th>
              <th>槽</th>
              <th>缺口类</th>
              <th>明细</th>
            </tr>
          </thead>
          <tbody>
            {gaps.length === 0 ? (
              <tr>
                <td colSpan={4} className="muted">
                  无缺口
                </td>
              </tr>
            ) : (
              gaps.map((g, i) => (
                <tr key={i}>
                  <td>#{g.board_id}</td>
                  <td>{g.slot_key}</td>
                  <td className="reject-banner">{g.kind}</td>
                  <td className="mono">{g.detail}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>启动链投影</h2>
        <table className="table">
          <thead>
            <tr>
              <th>板卡</th>
              <th>启动色</th>
              <th>连败</th>
              <th>在途槽</th>
            </tr>
          </thead>
          <tbody>
            {boots.map((r) => (
              <tr key={r.board_id}>
                <td>#{r.board_id}</td>
                <td>{bootLamp(r.color)}</td>
                <td>{r.fail_streak}</td>
                <td>{r.pending_slot || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>写闪近单</h2>
        <table className="table">
          <thead>
            <tr>
              <th>ID</th>
              <th>板卡</th>
              <th>目标槽</th>
              <th>状态</th>
              <th>闸</th>
            </tr>
          </thead>
          <tbody>
            {orders.length === 0 ? (
              <tr>
                <td colSpan={5} className="muted">
                  暂无近单
                </td>
              </tr>
            ) : (
              orders.map((r) => (
                <tr key={r.id}>
                  <td>{r.id}</td>
                  <td>#{r.board_id}</td>
                  <td>{r.target_slot}</td>
                  <td>{r.status}</td>
                  <td className={r.gate === "硬拒" ? "reject-banner" : "pass-banner"}>
                    {r.gate}
                    {r.gate_reason ? `/${r.gate_reason}` : ""}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>
    </div>
  );
}
