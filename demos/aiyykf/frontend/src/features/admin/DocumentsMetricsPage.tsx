// 后台·资料与口径（效果图 10-documents-metrics）：指标、制度与索引资产按版本核验。
// 资产管理接口尚未接入，本页为设计示例布局（虚构制度示例），不发起写操作。

import React, { useState } from "react";

type TabId = "metrics" | "documents" | "indexing";

const TABS: { id: TabId; label: string }[] = [
  { id: "metrics", label: "指标词典" },
  { id: "documents", label: "制度文档" },
  { id: "indexing", label: "索引与切块" },
];

const CATEGORIES = [
  { id: "org", name: "公司组织", count: 3 },
  { id: "leave", name: "请假休假", count: 2 },
  { id: "attendance", name: "考勤排班", count: 2 },
  { id: "expense", name: "报销差旅", count: 3 },
  { id: "purchase", name: "采购供应商", count: 2 },
  { id: "warehouse", name: "仓储库存", count: 3 },
  { id: "fulfillment", name: "销售履约", count: 2 },
  { id: "aftersale", name: "售后退款", count: 3 },
  { id: "data", name: "数据使用更正", count: 2 },
];

type DocRow = {
  id: string;
  category: string;
  name: string;
  version: string;
  status: string;
  tone: "hit" | "warn" | "neutral";
  owner: string;
  effective: string;
  excerptHeading?: string;
  excerptBody?: React.ReactNode;
  applicable?: string;
  readers?: string;
  location?: string;
};

const DOCS: DocRow[] = [
  {
    id: "expense-reimburse",
    category: "expense",
    name: "费用报销制度",
    version: "v2",
    status: "已核验(示例)",
    tone: "hit",
    owner: "费用制度负责人",
    effective: "2026-03-01",
    excerptHeading: "第三条 材料要求",
    excerptBody: (
      <>
        申请应保留费用明细、业务用途和对应材料；
        <span className="hl">材料缺失不自动视为已批准</span>。
      </>
    ),
    applicable: "申请日期",
    readers: "授权员工",
    location: "第3条",
  },
  {
    id: "travel-standard",
    category: "expense",
    name: "差旅标准附表",
    version: "v1",
    status: "候选",
    tone: "warn",
    owner: "费用制度负责人",
    effective: "—",
  },
  {
    id: "travel-apply",
    category: "expense",
    name: "出差申请材料",
    version: "v1",
    status: "生效(示例)",
    tone: "neutral",
    owner: "行政负责人",
    effective: "2026-02-15",
  },
  {
    id: "leave-policy",
    category: "leave",
    name: "请假管理办法",
    version: "v1",
    status: "生效(示例)",
    tone: "hit",
    owner: "人事负责人",
    effective: "2026-01-10",
  },
  {
    id: "attendance-rule",
    category: "attendance",
    name: "考勤排班规则",
    version: "v1",
    status: "生效(示例)",
    tone: "hit",
    owner: "人事负责人",
    effective: "2026-01-10",
  },
];

const METRICS = [
  { id: "M01", formula: "支付金额＝当期支付流水合计", tone: "hit" as const, status: "生效(示例)" },
  { id: "M02", formula: "成功退款＝当期退款成功合计", tone: "hit" as const, status: "生效(示例)" },
  { id: "M03", formula: "期间净收款＝当期支付−当期成功退款", tone: "hit" as const, status: "生效(示例)" },
  { id: "M04", formula: "期末可售库存＝时点量", tone: "neutral" as const, status: "示例" },
];

const CHUNK_PROFILES = [
  {
    name: "固定窗口",
    params: "400 tokens · overlap 60",
    note: "按固定 token 窗口顺序切块",
  },
  {
    name: "结构切块",
    params: "段落优先 · 长段上限 500 tokens",
    note: "按标题与段落边界切块",
  },
];

export function DocumentsMetricsPage() {
  const [tab, setTab] = useState<TabId>("documents");
  const [category, setCategory] = useState("expense");
  const [selectedDoc, setSelectedDoc] = useState("expense-reimburse");
  // 版本表工具条（图10）：状态筛选 + 名称搜索；抽屉三段 tab
  const [statusFilter, setStatusFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [drawerTab, setDrawerTab] = useState<"原文预览" | "适用条件" | "阅读范围">(
    "原文预览"
  );

  const rows = DOCS.filter((d) => d.category === category)
    .filter((d) =>
      statusFilter === "all" ? true : d.status.startsWith(statusFilter)
    )
    .filter((d) => (search.trim() ? d.name.includes(search.trim()) : true));
  const doc = DOCS.find((d) => d.id === selectedDoc) || null;

  return (
    <div>
      <div className="page-head">
        <h2>
          资料与口径{" "}
          <span className="badge-demo" style={{ verticalAlign: "middle" }}>
            设计示例
          </span>
        </h2>
        <p className="page-sub">指标、制度与索引资产按版本核验</p>
      </div>

      <div className="tabs">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            className={`tab${tab === t.id ? " tab-active" : ""}`}
            onClick={() => setTab(t.id)}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === "documents" ? (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "220px minmax(0, 1fr) 360px",
            gap: 16,
            alignItems: "start",
          }}
        >
          <div className="panel" style={{ marginBottom: 0 }}>
            <h3>制度分类</h3>
            <ul className="tree">
              {CATEGORIES.map((c) => (
                <li
                  key={c.id}
                  className={category === c.id ? "tree-active" : ""}
                  onClick={() => setCategory(c.id)}
                >
                  <span>{c.name}</span>
                  <span className="tree-count">{c.count}</span>
                </li>
              ))}
            </ul>
          </div>

          <div className="panel" style={{ marginBottom: 0 }}>
            <h3>版本表</h3>
            <div className="form-row">
              <select
                aria-label="状态筛选"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
              >
                <option value="all">全部状态</option>
                <option value="已核验">已核验</option>
                <option value="候选">候选</option>
                <option value="生效">生效</option>
              </select>
              <input
                placeholder="搜索制度名称"
                aria-label="搜索制度名称"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
              <button
                type="button"
                className="btn-secondary"
                disabled
                title="新建制度在编辑后生成候选版本"
              >
                新建制度
              </button>
            </div>
            <table>
              <thead>
                <tr>
                  <th>文档</th>
                  <th>版本</th>
                  <th>状态</th>
                  <th>负责人</th>
                  <th>生效日期</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((d) => (
                  <tr
                    key={d.id}
                    onClick={() => setSelectedDoc(d.id)}
                    style={{ cursor: "pointer" }}
                    className={selectedDoc === d.id ? "fb-row-active" : ""}
                  >
                    <td>{d.name}</td>
                    <td>{d.version}</td>
                    <td>
                      <span className={`badge badge-${d.tone}`}>{d.status}</span>
                    </td>
                    <td>{d.owner}</td>
                    <td>{d.effective}</td>
                  </tr>
                ))}
                {rows.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="muted">
                      该分类暂无已登记文档（示例目录）
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
            <p className="hint" style={{ marginTop: 10 }}>
              点击行查看右侧详情；列表为虚构制度示例。
            </p>
          </div>

          <div className="panel" style={{ marginBottom: 0 }}>
            {doc ? (
              <>
                <h3>
                  {doc.name} {doc.version}{" "}
                  <span className="badge badge-neutral">虚构制度示例</span>
                </h3>
                {doc.excerptBody ? (
                  <>
                    <div className="tabs" style={{ marginBottom: 10 }}>
                      {(["原文预览", "适用条件", "阅读范围"] as const).map((t) => (
                        <button
                          key={t}
                          type="button"
                          className={`tab${drawerTab === t ? " tab-active" : ""}`}
                          onClick={() => setDrawerTab(t)}
                        >
                          {t}
                        </button>
                      ))}
                    </div>
                    {drawerTab === "原文预览" ? (
                      <div className="excerpt">
                        <b style={{ fontSize: 13 }}>{doc.excerptHeading}</b>
                        <div style={{ marginTop: 6 }}>{doc.excerptBody}</div>
                      </div>
                    ) : drawerTab === "适用条件" ? (
                      <dl className="kv">
                        <dt>适用事件</dt>
                        <dd>{doc.applicable}</dd>
                        <dt>原文定位</dt>
                        <dd>{doc.location}</dd>
                      </dl>
                    ) : (
                      <dl className="kv">
                        <dt>阅读范围</dt>
                        <dd>{doc.readers}</dd>
                      </dl>
                    )}
                  </>
                ) : (
                  <p className="muted">该文档暂无预览摘录（示例）。</p>
                )}
                <h5 style={{ marginTop: 14 }}>相关指标</h5>
                <p style={{ fontSize: 13 }}>
                  <code>M03 期间净收款＝当期支付－当期成功退款</code>
                </p>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 14 }}>
                  <button
                    type="button"
                    className="btn-secondary"
                    disabled
                    title="编辑后生成候选版本"
                  >
                    编辑候选
                  </button>
                  <button type="button" className="btn-ghost" disabled>
                    预览切块
                  </button>
                  <button type="button" className="btn-ghost" disabled>
                    相关回归
                  </button>
                </div>
              </>
            ) : (
              <p className="muted">选择左侧文档查看详情。</p>
            )}
            <p className="note" style={{ marginTop: 14 }}>
              修改后需重新核验，不直接覆盖生效版本。
            </p>
          </div>
        </div>
      ) : null}

      {tab === "metrics" ? (
        <div className="panel">
          <h3>指标词典</h3>
          <table>
            <thead>
              <tr>
                <th>指标</th>
                <th>口径</th>
                <th>状态</th>
              </tr>
            </thead>
            <tbody>
              {METRICS.map((m) => (
                <tr key={m.id}>
                  <td>
                    <code>{m.id}</code>
                  </td>
                  <td>{m.formula}</td>
                  <td>
                    <span className={`badge badge-${m.tone}`}>{m.status}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="hint">口径变更走候选与发布流程，不在词典内直接改数。</p>
        </div>
      ) : null}

      {tab === "indexing" ? (
        <div className="panel">
          <h3>
            索引与切块{" "}
            <span className="badge badge-warn" style={{ marginLeft: 8 }}>
              当前E2 · 候选E3 尚未验证
            </span>
          </h3>
          <table>
            <thead>
              <tr>
                <th>切块方式</th>
                <th>参数</th>
                <th>说明</th>
                <th>标记</th>
              </tr>
            </thead>
            <tbody>
              {CHUNK_PROFILES.map((c) => (
                <tr key={c.name}>
                  <td>{c.name}</td>
                  <td>{c.params}</td>
                  <td className="muted">{c.note}</td>
                  <td>
                    <span className="badge badge-neutral">实验参数</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="note note-info" style={{ marginTop: 12 }}>
            过滤或top-k变化不一律重嵌入；embedding模型或切块变化需兼容索引。
          </p>
        </div>
      ) : null}
    </div>
  );
}
