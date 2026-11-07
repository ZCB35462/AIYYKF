import io

P = r"D:\Program Files\AI\AIYYKF\demos\aiyykf\frontend\src\features\analysis\AnalysisPage.tsx"
s = io.open(P, encoding="utf-8").read()

# ---------- 1) runQuery 支持 group_by / filters ----------
old = '''async function runQuery(
  csrf: string,
  metricIds: string[],
  start: string,
  end: string,
  signal?: AbortSignal
) {'''
assert old in s
s = s.replace(old, '''async function runQuery(
  csrf: string,
  metricIds: string[],
  start: string,
  end: string,
  signal?: AbortSignal,
  groupBy: string[] = [],
  filters: { field: string; op: string; value: unknown }[] = []
) {''')

old = '''    body: JSON.stringify({
      metric_ids: metricIds,
      period: { start, end, tz: "Asia/Shanghai" },
      claims: [],
    }),'''
assert old in s
s = s.replace(old, '''    body: JSON.stringify({
      metric_ids: metricIds,
      period: { start, end, tz: "Asia/Shanghai" },
      claims: [],
      group_by: groupBy,
      filters,
    }),''')

# ---------- 2) onQuery 接受受控下钻 overrides ----------
old = '''  const onQuery = useCallback(async () => {
    if (!csrf) {
      setError("请先登录");
      return;
    }
    queryAbortRef.current?.abort();
    const controller = new AbortController();
    queryAbortRef.current = controller;
    const seq = ++querySeqRef.current;
    setLoading(true);
    setError("");
    try {
      const data = await runQuery(
        csrf,
        metrics
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        start,
        end,
        controller.signal
      );'''
assert old in s
s = s.replace(old, '''  const onQuery = useCallback(async (overrides?: {
    metrics?: string;
    start?: string;
    end?: string;
    groupBy?: string[];
    filters?: { field: string; op: string; value: unknown }[];
  }) => {
    if (!csrf) {
      setError("请先登录");
      return;
    }
    const qMetrics = overrides?.metrics ?? metrics;
    const qStart = overrides?.start ?? start;
    const qEnd = overrides?.end ?? end;
    queryAbortRef.current?.abort();
    const controller = new AbortController();
    queryAbortRef.current = controller;
    const seq = ++querySeqRef.current;
    setLoading(true);
    setError("");
    try {
      const data = await runQuery(
        csrf,
        qMetrics
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        qStart,
        qEnd,
        controller.signal,
        overrides?.groupBy ?? [],
        overrides?.filters ?? []
      );''')

old = "      const periodChanged = prev !== null && (prev.start !== start || prev.end !== end);"
assert old in s
s = s.replace(old, "      const periodChanged = prev !== null && (prev.start !== qStart || prev.end !== qEnd);")

old = '''              base_period: `${prev.start} ~ ${prev.end}`,'''
assert old in s
s = s.replace(old, '''              base_period: `${prev.start} ~ ${prev.end}`,''')  # 基期描述不变（真实基期）

old = '''      const first = (data.kpis || [])[0];
      updateActive((c) =>
        appendHistory(c, {
          metrics,
          start,
          end,'''
assert old in s
s = s.replace(old, '''      const first = (data.kpis || [])[0];
      updateActive((c) =>
        appendHistory(c, {
          metrics: qMetrics,
          start: qStart,
          end: qEnd,''')

# ---------- 3) 新状态 + 反馈提交 ----------
old = '''  const askSeqRef = useRef(0);
  const askAbortRef = useRef<AbortController | null>(null);
  const querySeqRef = useRef(0);
  const queryAbortRef = useRef<AbortController | null>(null);'''
assert old in s
s = s.replace(old, old + '''
  // 结果叙事屏（图01/计划§3）：受控查询默认收起；反馈/依据条状态
  const [showQueryForm, setShowQueryForm] = useState(true);
  const [evidenceOpen, setEvidenceOpen] = useState(false);
  const [fbOpen, setFbOpen] = useState(false);
  const [fbText, setFbText] = useState("");
  const [fbMsg, setFbMsg] = useState("");''')

old = '''  return (
    <div>
      <div className="page-head">'''
assert old in s
s = s.replace(old, '''  const onReportIssue = useCallback(async () => {
    if (!csrf || !view?.kpis?.length) return;
    try {
      const r = await fetch(`${API}/api/feedback`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        credentials: "include",
        body: JSON.stringify({
          result_id: view.kpis[0].result_id,
          target: "analysis",
          comment: fbText.trim(),
        }),
      });
      const body = await r.json();
      if (!r.ok) throw new Error(body?.error?.message || "反馈提交失败");
      setFbMsg(
        `已提交反馈${body.feedback_id ? ` ${body.feedback_id}` : ""}，可在「我的反馈」查看进度`
      );
      setFbText("");
      setFbOpen(false);
    } catch (e) {
      setFbMsg(e instanceof Error ? e.message : String(e));
    }
  }, [csrf, view, fbText]);

  const prevMonthWindow = (() => {
    // 假定期间起点为月初（YYYY-MM-01）；否则退化为整体前移一个月近似
    const m = /^(\\d{4})-(\\d{2})-01$/.exec(start);
    if (!m) return { s: start, e: end };
    const y = Number(m[1]);
    const mo = Number(m[2]);
    const py = mo === 1 ? y - 1 : y;
    const pm = mo === 1 ? 12 : mo - 1;
    return { s: `${py}-${String(pm).padStart(2, "0")}-01`, e: start };
  })();

  return (
    <div>
      <div className="page-head">''')

# ---------- 4) JSX 尾部整体重排 ----------
idx = s.find('      <div className="workbench">')
assert idx > 0
head = s[:idx]

tail = '''      <div className="workbench2">
        {/* 左栏：会话选择 + 对话气泡 + 追问框（图01） */}
        <div className="wb-col">
          <div className="panel" style={{ marginBottom: 12 }}>
            <h3 style={{ marginTop: 0, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              会话
              <button type="button" className="btn-ghost" onClick={startNewConversation}>
                + 新会话
              </button>
            </h3>
            <ul className="conv-list">
              {convs.map((c) => (
                <li key={c.id}>
                  <button
                    type="button"
                    className={c.id === active.id ? "conv-item conv-active" : "conv-item"}
                    onClick={() => {
                      switchConversation(c.id);
                      const last = c.history[0];
                      if (last) {
                        setMetrics(last.metrics);
                        setStart(last.start);
                        setEnd(last.end);
                      }
                    }}
                  >
                    <span className="conv-title">{c.title}</span>
                    <span className="muted">
                      {c.history.length} 次查询 · {c.chat.length} 次问答
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </div>

          <div className="panel" style={{ marginBottom: 12 }}>
            <h3 style={{ marginTop: 0 }}>本次对话</h3>
            <div className="chat-flow">
              {active.chat.length === 0 ? (
                <div className="state-empty">
                  在下方输入问题，Agent 将真实调用受控工具作答
                </div>
              ) : (
                active.chat.slice(-8).map((entry, idx) => (
                  <div key={idx} style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                    <div className="chat-bubble-user">{entry.question}</div>
                    <div className="chat-bubble-assistant">
                      <MarkdownText text={entry.answer} />
                      {entry.stub ? (
                        <span className="badge badge-warn" style={{ marginTop: 6 }}>
                          stub 模型
                        </span>
                      ) : null}
                    </div>
                  </div>
                ))
              )}
              {asking ? (
                <div className="state-loading">
                  <span className="dot" />
                  Agent 分析中，真模型调用可能需要数十秒…
                </div>
              ) : null}
            </div>
            <div className="ask-composer">
              <input
                style={{ flex: 1 }}
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                aria-label="业务问题"
                placeholder="继续追问，例如：只看线下的变化？"
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !asking) void onAsk();
                }}
              />
              <button type="button" onClick={() => void onAsk()} disabled={asking}>
                {asking ? "分析中…" : "提问"}
              </button>
            </div>
          </div>

          <details className="panel" style={{ marginBottom: 0 }}>
            <summary style={{ cursor: "pointer", fontSize: 13.5, fontWeight: 600 }}>
              当前会话查询历史
            </summary>
            {active.history.length === 0 ? (
              <div className="state-empty" style={{ marginTop: 8 }}>
                本会话暂无查询；执行查询后可回填条件
              </div>
            ) : (
              <ul className="hist-list">
                {active.history.map((h, i) => (
                  <li key={i}>
                    <button
                      type="button"
                      className="hist-item"
                      onClick={() => {
                        setMetrics(h.metrics);
                        setStart(h.start);
                        setEnd(h.end);
                        setShowQueryForm(true);
                      }}
                      title="点击回填查询条件"
                    >
                      <span className="hist-period">
                        {h.start} ~ {h.end}
                      </span>
                      <span className="hist-metrics">{h.metrics}</span>
                      <span className="hist-headline">{h.headline}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </details>
        </div>

        {/* 主区：结果叙事屏（图01/计划§3） */}
        <div className="wb-col">
          {view ? (
            <div className="panel" style={{ marginBottom: 0 }}>
              <h3 style={{ marginTop: 0, marginBottom: 2, fontSize: 20 }}>
                查询结果 · {view.kpis[0]?.label ?? ""}
              </h3>
              <p className="muted" style={{ margin: "0 0 12px" }}>
                期间 {start} ~ {end} · 依据{" "}
                <code style={{ fontSize: 11.5 }}>{(view.kpis[0]?.result_id || "").slice(0, 10)}…</code>
              </p>

              <div className="chip-row" style={{ marginBottom: 12 }}>
                <span className="badge badge-neutral">期间：{start} ~ {end}</span>
                <span className="badge badge-neutral">指标：{metrics}</span>
                <button
                  type="button"
                  className="btn-ghost"
                  onClick={() => setShowQueryForm((v) => !v)}
                >
                  {showQueryForm ? "收起范围" : "修改范围"}
                </button>
              </div>

              {showQueryForm ? (
                <div
                  className="form-row"
                  style={{
                    padding: "10px 12px",
                    border: "1px dashed var(--border)",
                    borderRadius: 8,
                    marginBottom: 14,
                  }}
                >
                  <label>
                    指标
                    <input value={metrics} onChange={(e) => setMetrics(e.target.value)} />
                  </label>
                  <label>
                    开始
                    <input value={start} onChange={(e) => setStart(e.target.value)} />
                  </label>
                  <label>
                    结束
                    <input value={end} onChange={(e) => setEnd(e.target.value)} />
                  </label>
                  <button
                    type="button"
                    onClick={() => void onQuery()}
                    disabled={loading}
                  >
                    {loading ? "查询中…" : "查询"}
                  </button>
                  {error ? (
                    <StatusPanel
                      state="failed"
                      message={error}
                      onRetry={() => {
                        setError("");
                        void onQuery();
                      }}
                    />
                  ) : null}
                </div>
              ) : null}

              <div className="kpi-grid" style={{ marginBottom: 14 }}>
                {view.kpis.map((k: KpiItem) => (
                  <div className="kpi" key={k.metric_id}>
                    <div className="label">{k.label}</div>
                    <div className="value">{k.value_display}</div>
                  </div>
                ))}
              </div>

              <ChartCard
                chart={view.chart as unknown as ChartSpec}
                labels={Object.fromEntries(
                  view.kpis.map((k: KpiItem) => [k.metric_id, k.label])
                )}
              />

              <h5 style={{ marginTop: 16 }}>关键发现</h5>
              {view.change_hint ? (
                <p style={{ margin: "4px 0", fontSize: 13.5 }}>
                  ·{" "}
                  <Badge tone={hintTone(view.change_hint.state)}>
                    {hintLabel(view.change_hint.state)}
                  </Badge>{" "}
                  {view.change_hint.metric} 较基期{" "}
                  {(Number(view.change_hint.delta_cents) / 100).toFixed(2)} 元
                  （{view.change_hint.base_period} → 当前）。
                </p>
              ) : null}
              {view.display_notes.map((n: string, i: number) => (
                <p key={i} style={{ margin: "4px 0", fontSize: 13.5 }}>
                  · {n}
                </p>
              ))}
              {!view.change_hint && !view.display_notes.length ? (
                <p className="muted" style={{ margin: "4px 0" }}>
                  · 本次为单期查询；比较请在「修改范围」调整期间后再查。
                </p>
              ) : null}
              <p className="hint" style={{ margin: "6px 0 0" }}>
                以上为统计结果与变化归因提示，尚未证明业务根因。
              </p>

              <h5 style={{ marginTop: 16 }}>继续下钻</h5>
              <div className="chip-row">
                <button
                  type="button"
                  className="btn-ghost"
                  onClick={() => void onQuery({ groupBy: ["channel"] })}
                >
                  按渠道分组
                </button>
                <button
                  type="button"
                  className="btn-ghost"
                  onClick={() => void onQuery({ groupBy: ["region"] })}
                >
                  按地区分组
                </button>
                <button
                  type="button"
                  className="btn-ghost"
                  onClick={() =>
                    void onQuery({
                      filters: [{ field: "channel", op: "eq", value: "online" }],
                    })
                  }
                >
                  只看线上
                </button>
                <button
                  type="button"
                  className="btn-ghost"
                  onClick={() =>
                    void onQuery({ start: prevMonthWindow.s, end: prevMonthWindow.e })
                  }
                >
                  对比上一月
                </button>
              </div>

              <details
                style={{ marginTop: 14 }}
                onToggle={(e) =>
                  setEvidenceOpen((e.target as HTMLDetailsElement).open)
                }
              >
                <summary className="muted">明细与图表定义（后端受控 JSON）</summary>
                <table style={{ marginTop: 8 }}>
                  <thead>
                    <tr>
                      {view.table_rows.length
                        ? Object.keys(view.table_rows[0]).map((k) => (
                            <th key={k}>{k}</th>
                          ))
                        : null}
                    </tr>
                  </thead>
                  <tbody>
                    {view.table_rows.map((row: Record<string, unknown>, i: number) => (
                      <tr key={i}>
                        {Object.keys(view.table_rows[0] || {}).map((k) => (
                          <td key={k}>{String(row[k])}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
                <pre style={{ overflow: "auto", fontSize: 12, marginTop: 8 }}>
                  {JSON.stringify(view.chart, null, 2)}
                </pre>
              </details>

              <div className="ground-bar">
                <span className="muted">
                  统计口径：{" "}
                  {view.change_hint?.rule || "以指标目录定义为准（期间左闭右开，金额单位分）"}
                </span>
                <span className="chip-row">
                  {evidenceOpen ? null : null}
                  <button type="button" className="btn-ghost" onClick={() => setFbOpen((v) => !v)}>
                    指出问题
                  </button>
                </span>
              </div>
              {fbOpen ? (
                <div style={{ marginTop: 10 }}>
                  <div className="form-row">
                    <input
                      style={{ flex: 1 }}
                      value={fbText}
                      onChange={(e) => setFbText(e.target.value)}
                      placeholder="指出这条结果的问题（关联本次 result_id）"
                      aria-label="反馈内容"
                    />
                    <button type="button" onClick={() => void onReportIssue()} disabled={!fbText.trim()}>
                      提交反馈
                    </button>
                  </div>
                  <p className="hint">反馈将出现在「我的反馈」，由复核流程处理。</p>
                </div>
              ) : null}
              {fbMsg ? (
                <p className="note note-info" role="status">
                  {fbMsg}
                </p>
              ) : null}
            </div>
          ) : loading ? (
            <div className="panel" style={{ marginBottom: 0 }}>
              <h3 style={{ marginTop: 0 }}>查询结果</h3>
              <div className="state-loading">
                <span className="dot" />
                查询中，受控查询与渲染由服务端完成…
              </div>
            </div>
          ) : (
            <div className="panel" style={{ marginBottom: 0 }}>
              <div className="state-empty">
                设置条件后执行查询；KPI、图表与明细将在此展示
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
'''

s = head + tail
io.open(P, "w", encoding="utf-8").write(s)
print("AnalysisPage rewritten")
