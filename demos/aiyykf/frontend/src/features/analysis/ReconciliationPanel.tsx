import React, { useState } from "react";
const API = "";

export interface ReconLineView {
  metric_id: string;
  scope: string;
  primary: number | null;
  reference: number | null;
  delta_cents: number | null;
  state: string;
  rule_id?: string;
  rule_note?: string;
}

export interface ReconReportViewData {
  comparable: boolean;
  delta_cents: number | null;
  reasons: string[];
  lines: ReconLineView[];
  explained: {
    metric_id: string;
    scope: string;
    delta_cents: number;
    rule_id: string;
    rule_note: string;
  }[];
  unexplained: { metric_id: string; scope: string; delta_cents: number; reason: string }[];
  contributions: {
    kind: string;
    note: string;
    by_scope: { scope: string; delta_cents: number; share: number | null }[];
  };
  limitations: string[];
  level: string;
}

const RECON_STATE_LABELS: Record<string, string> = {
  zero: "零差额",
  missing: "缺失（≠0，不补零）",
  explained: "已解释",
  unexplained: "未知差额",
};

function ReconTag({ tag }: { tag: "fact" | "inference" | "suggestion" }) {
  const label = tag === "fact" ? "事实" : tag === "inference" ? "推断" : "建议";
  return <b style={{ marginRight: 4 }}>[{label}]</b>;
}

export function ReconReportView({ report }: { report: ReconReportViewData }) {
  return (
    <div style={{ marginTop: 8 }}>
      <p style={{ margin: "4px 0", fontSize: 13.5 }}>
        <b>{report.comparable ? "可比" : "不可比"}</b>
        {report.comparable && report.delta_cents !== null
          ? `：净差 ${report.delta_cents} 分（主侧 − 参考对照，整数分）`
          : " —— 不给净差"}
        {" "}｜ 对账级别：{report.level}
      </p>
      {report.reasons.map((r, i) => (
        <p key={i} style={{ margin: "4px 0", fontSize: 13.5 }}>
          · {r}
        </p>
      ))}
      {report.lines.map((l, i) => (
        <p key={i} style={{ margin: "4px 0", fontSize: 13 }}>
          · [{RECON_STATE_LABELS[l.state] || l.state}] {l.metric_id}（{l.scope}）：
          主侧 {l.primary ?? "—"} / 参考 {l.reference ?? "—"} / 差 {l.delta_cents ?? "—"} 分
          {l.rule_id ? `（规则 ${l.rule_id}）` : ""}
        </p>
      ))}
      {report.explained.map((e, i) => (
        <p key={i} style={{ margin: "4px 0", fontSize: 13 }}>
          · <ReconTag tag="fact" />
          已解释差额 {e.delta_cents} 分（{e.metric_id}/{e.scope}）：{e.rule_note || e.rule_id}
        </p>
      ))}
      {report.unexplained.map((u, i) => (
        <p key={i} style={{ margin: "4px 0", fontSize: 13 }}>
          · <ReconTag tag="inference" />
          未知差额 {u.delta_cents} 分（{u.metric_id}/{u.scope}）：{u.reason}
        </p>
      ))}
      <p className="hint" style={{ margin: "4px 0" }}>
        · <ReconTag tag="fact" />
        {report.contributions.note}
      </p>
      {report.contributions.by_scope.map((c, i) => (
        <p key={i} style={{ margin: "4px 0", fontSize: 13 }}>
          · <ReconTag tag="fact" />
          统计贡献 {c.scope}：{c.delta_cents} 分
        </p>
      ))}
      {report.limitations.map((x, i) => (
        <p key={i} className="hint" style={{ margin: "4px 0" }}>
          · {x}
        </p>
      ))}
    </div>
  );
}

export function ReconciliationPanel({
  csrf,
  metricIds,
  start,
  end,
}: {
  csrf: string;
  metricIds?: string[];
  start?: string;
  end?: string;
}) {
  const [refJson, setRefJson] = useState("");
  const [report, setReport] = useState<ReconReportViewData | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function run() {
    setBusy(true);
    setError("");
    try {
      const reference = JSON.parse(refJson || "{}");
      const res = await fetch(`${API}/api/analysis/reconciliation`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        credentials: "include",
        body: JSON.stringify({
          metric_ids: metricIds && metricIds.length ? metricIds : ["M03"],
          period: { start: start || "2026-02-01", end: end || "2026-03-01" },
          reference,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setReport(null);
        setError(data?.error?.message || "对账失败");
      } else {
        setReport(data as ReconReportViewData);
      }
    } catch {
      setReport(null);
      setError("参考对照 JSON 无效或服务不可用");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card" style={{ marginTop: 12 }}>
      <h5>经营对账（独立权威对照）</h5>
      <p className="hint" style={{ margin: "4px 0" }}>
        参考报表 JSON 需含 source/period/scope/version/unit/batch/access_scopes/lines
        （来源·期间·范围·口径版本·单位·批次·权限）；期间或版本与运行不一致只给不可比原因，不给净差（对照完整性护栏）。
      </p>
      <textarea
        value={refJson}
        onChange={(e) => setRefJson(e.target.value)}
        rows={4}
        style={{ width: "100%", fontFamily: "monospace", fontSize: 12 }}
        placeholder='{"source":"营销月报","period":{"start":"2026-02-01","end":"2026-03-01"},"scope":"全渠道","version":"2.0.0","unit":"cent","batch":"…","access_scopes":["CN-ALL"],"lines":[{"metric_id":"M03","version":"2.0.0","value":7100}]}'
      />
      <button type="button" disabled={busy} onClick={run} style={{ marginTop: 6 }}>
        {busy ? "对账中…" : "运行对账"}
      </button>
      {error ? (
        <p style={{ margin: "6px 0", fontSize: 13, color: "#b33" }}>{error}</p>
      ) : null}
      {report ? <ReconReportView report={report} /> : null}
    </div>
  );
}

