import React from "react";
import {
  domainOwnerLabel,
  metricsForDomain,
  sortedMetrics,
  type DomainIndex,
  type SubjectDomain,
} from "./domainNav";

/**
 * 主题域导航（T41）：先选业务域，再问数。
 *
 * 为什么要有这个：在真实项目里，需求一上来往往是「帮我看下上个月销售情况」，
 * 而不是「查 M03」。先划域这一步能提前暴露「这到底归营销还是归供应链」
 * —— 那是口径对齐的第一步，也是最容易被跳过的一步。
 *
 * 每个域都带归口责任人与审批人，所以选完域之后，
 * 问出来的数是有人负责的。
 */
export function DomainNav({
  index,
  selected,
  onToggleMetric,
  onSelectDomain,
}: {
  index: DomainIndex | null;
  selected: string[];
  onToggleMetric: (metricId: string) => void;
  onSelectDomain?: (domain: string) => void;
}) {
  const [openDomain, setOpenDomain] = React.useState<string>("");
  if (!index || !index.domains || index.domains.length === 0) return null;

  const domains = index.domains;

  return (
    <details className="panel" style={{ marginBottom: 12 }}>
      <summary style={{ cursor: "pointer", fontSize: 13.5, fontWeight: 600 }}>
        按业务域选指标（{domains.length} 个主题域 · {index.metric_count} 个指标）
      </summary>
      <p className="hint" style={{ margin: "6px 0 8px" }}>
        先划域再问数：每个域都有归口责任人与审批人。
        选中的指标会直接进入上方查询条件。
      </p>
      <div className="chip-row" style={{ marginBottom: 8 }}>
        {domains.map((d) => {
          const ids = metricsForDomain(index, d.domain);
          const allPicked = ids.length > 0 && ids.every((m) => selected.includes(m));
          return (
            <button
              key={d.domain}
              type="button"
              className={`follow-chip ${openDomain === d.domain ? "chip-active" : ""}`}
              style={{ cursor: "pointer" }}
              onClick={() => {
                setOpenDomain(openDomain === d.domain ? "" : d.domain);
                if (onSelectDomain) onSelectDomain(d.domain);
              }}
              title={`归口：${domainOwnerLabel(d)}`}
            >
              {d.domain}
              {allPicked ? " ✓" : ""}
              <span className="muted" style={{ fontSize: 11 }}>
                {" "}
                {d.metric_count}
              </span>
            </button>
          );
        })}
      </div>

      {openDomain ? (
        <DomainDetail
          domain={domains.find((d) => d.domain === openDomain)!}
          selected={selected}
          onToggleMetric={onToggleMetric}
        />
      ) : null}
    </details>
  );
}

function DomainDetail({
  domain,
  selected,
  onToggleMetric,
}: {
  domain: SubjectDomain;
  selected: string[];
  onToggleMetric: (metricId: string) => void;
}) {
  if (!domain) return null;
  return (
    <div
      style={{
        border: "1px solid var(--line, #e5e7eb)",
        borderRadius: 8,
        padding: 10,
        marginTop: 8,
      }}
    >
      <div style={{ fontWeight: 600, fontSize: 13.5 }}>{domain.domain}</div>
      <div className="muted" style={{ fontSize: 12, marginTop: 2 }}>
        归口：{domainOwnerLabel(domain)}
        {domain.steward ? ` · 审批人：${domain.steward}` : ""}
      </div>
      <div style={{ marginTop: 8, display: "grid", gap: 6 }}>
        {sortedMetrics(domain).map((m) => {
          const on = selected.includes(m.metric_id);
          return (
            <label
              key={m.metric_id}
              style={{
                display: "flex",
                gap: 8,
                alignItems: "flex-start",
                cursor: "pointer",
                fontSize: 12.5,
              }}
            >
              <input
                type="checkbox"
                checked={on}
                onChange={() => onToggleMetric(m.metric_id)}
                style={{ marginTop: 2 }}
              />
              <span>
                <b>{m.name}</b>
                <span className="muted" style={{ fontSize: 11 }}>
                  {" "}
                  {m.metric_id} · {m.grain}
                </span>
                {m.business_definition ? (
                  <div className="muted" style={{ fontSize: 11.5 }}>
                    {m.business_definition}
                  </div>
                ) : null}
                {m.caliber && m.caliber.includes.length ? (
                  <div style={{ color: "#065f46", fontSize: 11 }}>
                    ✓ 算入：{m.caliber.includes.join("、")}
                  </div>
                ) : null}
                {m.caliber && m.caliber.excludes.length ? (
                  <div style={{ color: "#991b1b", fontSize: 11 }}>
                    ✗ 不算：{m.caliber.excludes.join("、")}
                  </div>
                ) : null}
              </span>
            </label>
          );
        })}
      </div>
    </div>
  );
}
