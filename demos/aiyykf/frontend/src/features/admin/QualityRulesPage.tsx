import React, { useEffect, useState } from "react";
import { api } from "../../app/api";
import {
  blockingRules,
  ruleCategories,
  rulesBySeverity,
  severityView,
  type QualityRuleIndex,
} from "./QualityRulesView";

/**
 * 后台·质量规则库（T42）：规则编号 / 级别 / 理由。
 *
 * 这一页替掉原来那个硬编码的四条检查项说明 ——
 * 界面上的每一条都能追到 YAML 里的规则定义。
 */
export function QualityRulesPage() {
  const [index, setIndex] = useState<QualityRuleIndex | null>(null);
  const [err, setErr] = useState<string>("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const body = await api<QualityRuleIndex>("/api/analysis/semantic/quality-rules");
        if (alive) setIndex(body);
      } catch (e) {
        if (alive) setErr(String(e));
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  if (loading) {
    return (
      <div className="state-loading">
        <span className="dot" />
        规则库加载中…
      </div>
    );
  }

  if (err || !index) {
    return (
      <div className="note note-danger" role="alert">
        规则库不可用：{err || "未知原因"}
      </div>
    );
  }

  const blockers = blockingRules(index);
  const grouped = rulesBySeverity(index);
  const categories = ruleCategories(index);

  return (
    <div className="panel">
      <h3>
        数据标准与质量规则库
        <span className="muted" style={{ fontWeight: 400, fontSize: 12, marginLeft: 8 }}>
          {index.version} · {index.updated_at || "未标注更新时间"}
        </span>
      </h3>

      <div className="chip-row" style={{ margin: "10px 0" }}>
        <span className="badge badge-danger">
          阻断 {blockers.length} 条（不过不能激活数据集）
        </span>
        <span className="badge badge-neutral">
          标准 {index.standards.length} 条
        </span>
        <span className="badge badge-neutral">
          规则 {index.rules.length} 条
        </span>
        {categories.map((c) => (
          <span key={c} className="badge badge-neutral">
            {c}
          </span>
        ))}
      </div>

      {grouped.map((g) => {
        const sev = severityView(g.severity);
        return (
          <section key={g.severity} style={{ marginTop: 16 }}>
            <h4 style={{ margin: "0 0 6px", fontSize: 14 }}>
              {sev.label}级规则（{g.rules.length}）
              {sev.blocking ? (
                <span className="muted" style={{ fontWeight: 400, fontSize: 12, marginLeft: 6 }}>
                  —— 失败即拒绝激活
                </span>
              ) : null}
            </h4>
            <table>
              <thead>
                <tr>
                  <th style={{ width: 110 }}>编号</th>
                  <th>规则</th>
                  <th style={{ width: 150 }}>级别</th>
                  <th style={{ width: 260 }}>理由</th>
                </tr>
              </thead>
              <tbody>
                {g.rules.map((r) => (
                  <tr key={r.code}>
                    <td>
                      <code style={{ fontSize: 11.5 }}>{r.code}</code>
                    </td>
                    <td>
                      <b style={{ fontSize: 13 }}>{r.name}</b>
                      <div className="muted" style={{ fontSize: 11.5, marginTop: 2 }}>
                        {r.expression}
                      </div>
                    </td>
                    <td>
                      <span className={`badge badge-${sev.tone}`}>
                        {sev.label}
                      </span>
                      {r.blocks_activation ? (
                        <div className="muted" style={{ fontSize: 11, marginTop: 2 }}>
                          阻断激活
                        </div>
                      ) : null}
                    </td>
                    <td className="muted" style={{ fontSize: 12 }}>
                      {r.rationale}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        );
      })}

      {index.standards.length ? (
        <section style={{ marginTop: 18 }}>
          <h4 style={{ margin: "0 0 6px", fontSize: 14 }}>
            数据标准（{index.standards.length}）
          </h4>
          <table>
            <thead>
              <tr>
                <th style={{ width: 110 }}>编号</th>
                <th>标准</th>
                <th style={{ width: 120 }}>适用域</th>
                <th style={{ width: 120 }}>级别</th>
              </tr>
            </thead>
            <tbody>
              {index.standards.map((s) => (
                <tr key={s.code}>
                  <td>
                    <code style={{ fontSize: 11.5 }}>{s.code}</code>
                  </td>
                  <td>
                    <b style={{ fontSize: 13 }}>{s.name}</b>
                    <div className="muted" style={{ fontSize: 11.5, marginTop: 2 }}>
                      {s.rule}
                    </div>
                  </td>
                  <td className="muted">{s.domain || "—"}</td>
                  <td className="muted">{severityView(s.severity).label}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ) : null}

      <p className="hint" style={{ marginTop: 12 }}>
        规则来自 assets/standards/data-standards-v1.yaml；执行在独立校验器里，
        激活门禁按 severity + on_fail 判定（blocker + block_activation 才拦）。
      </p>
    </div>
  );
}
