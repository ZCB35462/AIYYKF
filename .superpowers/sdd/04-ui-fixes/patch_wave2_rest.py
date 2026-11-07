import io

F = r"D:\Program Files\AI\AIYYKF\demos\aiyykf\frontend\src\features"

def rw(path, pairs):
    p = F + path
    s = io.open(p, encoding="utf-8").read()
    for old, new in pairs:
        if old in s:
            s = s.replace(old, new, 1)
        else:
            print("  !! anchor missing in", path, ":", old[:60].replace("\n", "\\n"))
    io.open(p, "w", encoding="utf-8").write(s)
    print("patched", path)

# ---------- 05 我的历史：右信息列 ----------
rw("\\personal\\HistoryPage.tsx", [
(
'''      <h5 style={{ marginTop: 14 }}>元数据</h5>
      <dl className="kv">
        <dt>数据集</dt>
        <dd>
          {item.datasetId ? (
            <VersionBadge
              items={[{ label: "数据集", value: item.datasetId, stale: true }]}
            />
          ) : (
            <span className="muted">本地会话未记录数据集</span>
          )}
        </dd>
        <dt>最近更新</dt>
        <dd>{formatWhen(item.ts)}</dd>
      </dl>

      <p className="note" style={{ marginTop: 14 }}>
        {sv.next}
      </p>
      <div className="form-row" style={{ marginTop: 10, marginBottom: 0 }}>
        <button
          type="button"
          disabled
          title="恢复需服务端校验版本与权限；checkpoint 恢复接口接入后启用"
        >
          检查后恢复
        </button>
        <button
          type="button"
          className="btn-secondary"
          disabled
          title="演示环境暂不提供跳转，请回到对应工作台查看原会话"
        >
          查看原记录
        </button>
      </div>
    </div>
  );
}''',
'''      <div
        style={{
          display: "grid",
          gridTemplateColumns: "minmax(0, 1fr) 320px",
          gap: 16,
          marginTop: 14,
          alignItems: "start",
        }}
      >
        <div className="panel" style={{ marginBottom: 0 }}>
          <h5 style={{ marginTop: 0 }}>数据与版本</h5>
          <dl className="kv">
            <dt>数据集</dt>
            <dd>
              {item.datasetId ? (
                <VersionBadge
                  items={[{ label: "数据集", value: item.datasetId, stale: true }]}
                />
              ) : (
                <span className="muted">本地会话未记录数据集</span>
              )}
            </dd>
          </dl>
          <p className="hint" style={{ margin: "8px 0 0" }}>
            历史快照基于当时的数据集与口径生成，可能与当前不同。
          </p>
        </div>

        <div className="panel" style={{ marginBottom: 0 }}>
          <h3 style={{ marginTop: 0 }}>记录信息</h3>
          <dl className="kv">
            <dt>场景</dt>
            <dd>{SCENE_LABEL[item.scene]}</dd>
            <dt>提问时间</dt>
            <dd>{formatWhen(item.ts)}</dd>
            <dt>记录状态</dt>
            <dd>
              <span
                className={`badge ${
                  sv.tone === "danger"
                    ? "badge-danger"
                    : sv.tone === "ok"
                      ? "badge-hit"
                      : sv.tone === "info"
                        ? "badge-info"
                        : sv.tone === "warn"
                          ? "badge-warn"
                          : "badge-neutral"
                }`}
              >
                {sv.label}
              </span>
            </dd>
            <dt>记录类型</dt>
            <dd>历史快照</dd>
            <dt>来源</dt>
            <dd>我的提问</dd>
          </dl>
          <h5 style={{ marginTop: 12 }}>操作</h5>
          <p className="note" style={{ marginTop: 0 }}>
            {sv.next}
          </p>
          <div className="form-row" style={{ marginBottom: 0 }}>
            <button
              type="button"
              disabled
              title="恢复需服务端校验版本与权限；checkpoint 恢复接口接入后启用"
            >
              检查后恢复
            </button>
            <button
              type="button"
              className="btn-secondary"
              disabled
              title="演示环境暂不提供跳转，请回到对应工作台查看原会话"
            >
              查看原记录
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}''')
])

# ---------- 12 运行与权限：右列常驻 ----------
rw("\admin\RuntimePermissionsPage.tsx", [
(
'''      <div className="tabs">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            className={\`tab${tab === t.id ? " tab-active" : ""}\`}
            onClick={() => setTab(t.id)}
          >
            {t.label}
          </button>
        ))}
      </div>''',
'''      <div className="tabs">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            className={\`tab${tab === t.id ? " tab-active" : ""}\`}
            onClick={() => setTab(t.id)}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "minmax(0, 1fr) 300px",
          gap: 16,
          alignItems: "start",
        }}
      >
        <div style={{ minWidth: 0 }}>'''
)
])

# 手动闭合：文件尾部在最后 "      ) : null}" 后接右列并闭合 grid
p = F + "\admin\RuntimePermissionsPage.tsx"
s = io.open(p, encoding="utf-8").read()
old_tail = '''      ) : null}
    </div>
  );
}'''
new_tail = '''      ) : null}
        </div>

        {/* 右列：排障范围/当前能力/权限管理/安全与合规（图12 常驻） */}
        <div>
          <div className="panel">
            <h3 style={{ marginTop: 0 }}>当前排障范围</h3>
            <dl className="kv">
              <dt>数据范围</dt>
              <dd>
                {me?.data_scopes?.length ? (
                  me.data_scopes.map((sc) => (
                    <code key={sc} style={{ fontSize: 12, marginRight: 8 }}>
                      {sc}
                    </code>
                  ))
                ) : (
                  <span className="muted">—</span>
                )}
              </dd>
            </dl>
          </div>
          <div className="panel">
            <h3 style={{ marginTop: 0 }}>当前能力</h3>
            {me?.capabilities?.length ? (
              me.capabilities.map((c) => (
                <span key={c} className="badge badge-hit" style={{ marginRight: 6 }}>
                  {c}
                </span>
              ))
            ) : (
              <span className="muted">—</span>
            )}
            <p className="hint" style={{ margin: "8px 0 0" }}>
              排障阅读与权限管理分别授权；以上能力由服务器签发。
            </p>
          </div>
          <div className="panel">
            <h3 style={{ marginTop: 0 }}>权限管理</h3>
            <div className="form-row">
              <label>编辑权限</label>
              <span className="badge badge-warn">未授予</span>
              <button type="button" disabled title="权限管理接口接入后启用">
                编辑权限
              </button>
            </div>
          </div>
          <div className="panel" style={{ marginBottom: 0 }}>
            <h3 style={{ marginTop: 0 }}>安全与合规</h3>
            <p className="note note-info" style={{ marginTop: 0 }}>
              密钥仅显示配置状态，不回显密钥值。
            </p>
            <span className="badge badge-danger">越权请求已拒绝（状态示例）</span>
          </div>
        </div>
      </div>
    </div>
  );
}'''
assert old_tail in s, "runtime tail not found"
s = s.replace(old_tail, new_tail, 1)
io.open(p, "w", encoding="utf-8").write(s)
print("patched runtime right column")

# ---------- 13 Agent配置：数据与知识 tab 增加检索效果沙盒 ----------
p = F + "\\admin\\AgentConfigPage.tsx"
s = io.open(p, encoding="utf-8").read()

# 状态
old = '''  const [retrieval, setRetrieval] = useState<RetrievalMode>("E2");'''
assert old in s
s = s.replace(old, '''  const [retrieval, setRetrieval] = useState<RetrievalMode>("E2");
  // 检索效果沙盒（图13）：真实调用 /api/knowledge/ask
  const [sandboxQ, setSandboxQ] = useState("差旅报销缺材料怎么办？");
  const [sandboxBusy, setSandboxBusy] = useState(false);
  const [sandboxRes, setSandboxRes] = useState<{
    mode: string;
    answer: string;
    citations: { doc_id: string; title: string; version?: string }[];
    retrieved: { doc_id: string; score?: number; profile_id?: string }[];
  } | null>(null);
  const [sandboxErr, setSandboxErr] = useState("");

  const onRunSandbox = useCallback(async () => {
    setSandboxErr("");
    setSandboxBusy(true);
    try {
      const body = await apiPost<{
        mode: string;
        answer: string;
        citations: { doc_id: string; title: string; version?: string }[];
        retrieved: { doc_id: string; score?: number; profile_id?: string }[];
      }>(
        "/api/knowledge/ask",
        csrf,
        { question: sandboxQ.trim(), use_real_model: true }
      );
      setSandboxRes(body);
    } catch (e) {
      setSandboxErr(e instanceof ApiError ? e.message : String(e));
    } finally {
      setSandboxBusy(false);
    }
  }, [csrf, sandboxQ]);''')

# data tab 包两栏 + 沙盒面板：在 data tab 面板开始处包列
old = '''          {tab === "data" ? (
            <div>
              <div className="panel">'''
assert old in s
s = s.replace(old, '''          {tab === "data" ? (
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "minmax(0, 1fr) 340px",
                gap: 16,
                alignItems: "start",
              }}
            >
              <div style={{ minWidth: 0 }}>
              <div className="panel">''')

old = '''                <button type="button" disabled title="候选验证通过后才能激活">
                  激活
                </button>
              </div>
            </div>
          ) : null}

          {tab === "context" ? ('''
assert old in s
s = s.replace(old, '''                <button type="button" disabled title="候选验证通过后才能激活">
                  激活
                </button>
              </div>
              </div>

              <div className="panel" style={{ marginBottom: 0 }}>
                <h3 style={{ marginTop: 0 }}>检索效果沙盒</h3>
                <p className="hint" style={{ marginTop: 0 }}>
                  按当前检索配置真实试跑；结果仅供观察，不作为验证结论。
                </p>
                <div className="form-row">
                  <input
                    style={{ flex: 1 }}
                    aria-label="沙盒问题"
                    value={sandboxQ}
                    onChange={(ev) => setSandboxQ(ev.target.value)}
                  />
                </div>
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => void onRunSandbox()}
                  disabled={sandboxBusy || !csrf || !sandboxQ.trim()}
                >
                  {sandboxBusy ? "检索中…" : "运行沙盒"}
                </button>
                {sandboxErr ? (
                  <p className="note" role="alert" style={{ marginTop: 8 }}>
                    {sandboxErr}
                  </p>
                ) : null}
                {sandboxRes ? (
                  <dl className="kv" style={{ marginTop: 10 }}>
                    <dt>召回候选</dt>
                    <dd>
                      {sandboxRes.retrieved.length} 条 ·{" "}
                      {sandboxRes.retrieved[0]?.profile_id || "—"}
                    </dd>
                    <dt>实际上下文</dt>
                    <dd>{sandboxRes.citations.length} 条引用进入回答</dd>
                    <dt>引用依据</dt>
                    <dd>
                      {sandboxRes.citations.length ? (
                        sandboxRes.citations.slice(0, 3).map((c) => (
                          <div key={c.doc_id} style={{ fontSize: 12.5 }}>
                            {c.title}（{c.doc_id}
                            {c.version ? ` v${c.version}` : ""}）
                          </div>
                        ))
                      ) : (
                        <span className="muted">—</span>
                      )}
                    </dd>
                  </dl>
                ) : (
                  <div className="state-empty" style={{ marginTop: 10 }}>
                    尚未运行
                  </div>
                )}
              </div>
            </div>
          ) : null}

          {tab === "context" ? (''')

io.open(p, "w", encoding="utf-8").write(s)
print("patched agent sandbox")

# ---------- 10 资料与口径：工具条 + 抽屉 tab ----------
p = F + "\\admin\\DocumentsMetricsPage.tsx"
s = io.open(p, encoding="utf-8").read()

old = '''  const [tab, setTab] = useState<TabId>("documents");
  const [category, setCategory] = useState("expense");
  const [selectedDoc, setSelectedDoc] = useState("expense-reimburse");'''
assert old in s
s = s.replace(old, '''  const [tab, setTab] = useState<TabId>("documents");
  const [category, setCategory] = useState("expense");
  const [selectedDoc, setSelectedDoc] = useState("expense-reimburse");
  // 版本表工具条（图10）：状态筛选 + 名称搜索
  const [statusFilter, setStatusFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [drawerTab, setDrawerTab] = useState<"原文预览" | "适用条件" | "阅读范围">("原文预览");''')

old = '''          <div className="panel" style={{ marginBottom: 0 }}>
            <h3>版本表</h3>
            <table>'''
assert old in s
s = s.replace(old, '''          <div className="panel" style={{ marginBottom: 0 }}>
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
            <table>''')

old = '''  const rows = DOCS.filter((d) => d.category === category);'''
assert old in s
s = s.replace(old, '''  const rows = DOCS.filter((d) => d.category === category)
    .filter((d) =>
      statusFilter === "all" ? true : d.status.startsWith(statusFilter)
    )
    .filter((d) => (search.trim() ? d.name.includes(search.trim()) : true));''')

old = '''                {doc.excerptBody ? (
                  <>
                    <h5>原文预览</h5>
                    <div className="excerpt">
                      <b style={{ fontSize: 13 }}>{doc.excerptHeading}</b>
                      <div style={{ marginTop: 6 }}>{doc.excerptBody}</div>
                    </div>
                    <dl className="kv">
                      <dt>适用事件</dt>
                      <dd>{doc.applicable}</dd>
                      <dt>阅读范围</dt>
                      <dd>{doc.readers}</dd>
                      <dt>原文定位</dt>
                      <dd>{doc.location}</dd>
                    </dl>
                  </>
                ) : (
                  <p className="muted">该文档暂无预览摘录（示例）。</p>
                )}'''
assert old in s
s = s.replace(old, '''                {doc.excerptBody ? (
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
                )}''')

io.open(p, "w", encoding="utf-8").write(s)
print("patched documents toolbar/drawer")

# ---------- 09 期间字段 ----------
p = F + "\\admin\\DataScenariosPage.tsx"
s = io.open(p, encoding="utf-8").read()
old = '''              <div className="form-row">
                <label>seed</label>
                <input
                  value={seed}
                  onChange={(e) => setSeed(e.target.value)}
                  style={{ width: 120 }}
                />
              </div>'''
assert old in s
s = s.replace(old, old + '''
              <div className="form-row">
                <label>期间</label>
                <input
                  defaultValue="2026-01-01"
                  disabled
                  title="期间由所选模板与故事数据决定（当前版本）"
                  style={{ width: 130 }}
                  aria-label="开始期间"
                />
                <span className="hint">至</span>
                <input
                  defaultValue="2026-03-31"
                  disabled
                  title="期间由所选模板与故事数据决定（当前版本）"
                  style={{ width: 130 }}
                  aria-label="结束期间"
                />
              </div>''')
io.open(p, "w", encoding="utf-8").write(s)
print("patched generator period")

# ---------- 11 候选审阅：候选状态卡 + 诚实兼容检查 ----------
p = F + "\\admin\\ReleasesPage.tsx"
s = io.open(p, encoding="utf-8").read()

old = '''  const [evalSuite, setEvalSuite] = useState("dev");'''
assert old in s
s = s.replace(old, '''  // 候选状态卡：按哈希查验证记录（激活门禁依据）
  const [candViews, setCandViews] = useState<
    { candidate_hash: string; suite_id: string; gate_result: string; job_state: string }[]
  >([]);
  const [candLoading, setCandLoading] = useState(false);
  const [evalSuite, setEvalSuite] = useState("dev");''')

old = '''  const onRunValidation = useCallback(async () => {'''
assert old in s
s = s.replace(old, '''  useEffect(() => {
    const hash = candidateHash.trim();
    if (!hash || !csrf) {
      setCandViews([]);
      return;
    }
    let alive = true;
    const timer = window.setTimeout(async () => {
      setCandLoading(true);
      try {
        const body = await apiGet<{ validations: typeof candViews }>(
          `/api/admin/evaluations/validations/${encodeURIComponent(hash)}`,
          csrf
        );
        if (alive) setCandViews(body.validations || []);
      } catch {
        if (alive) setCandViews([]);
      } finally {
        if (alive) setCandLoading(false);
      }
    }, 300);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [candidateHash, csrf]);

  const candHasPass = candViews.some(
    (v) => v.gate_result === "pass" && v.job_state === "succeeded"
  );
  const candActive = releases.some(
    (r) => r.candidate_hash === candidateHash.trim() && r.state === "active"
  );
  const gateZh = (g: string) =>
    g === "pass"
      ? "验证通过"
      : g === "fail"
        ? "验证未通过"
        : "验证不完整";

  const onRunValidation = useCallback(async () => {''')

# 候选预览区 → 候选状态卡 + 门禁 stepper
old = '''            <div style={{ marginBottom: 12 }}>
              {candidateHash ? (
                <>
                  候选 <code style={{ fontSize: 12 }}>{candidateHash.slice(0, 6)}…</code>{" "}
                  <Badge tone="warn">候选待激活</Badge>
                </>
              ) : (
                <span className="hint">输入候选哈希后在此预览候选状态。</span>
              )}
            </div>'''
assert old in s
s = s.replace(old, '''            {candidateHash ? (
              <div
                style={{
                  border: "1px solid var(--border)",
                  borderRadius: 8,
                  padding: "10px 12px",
                  marginBottom: 12,
                }}
              >
                <h5 style={{ marginTop: 0 }}>候选状态</h5>
                <dl className="kv">
                  <dt>哈希</dt>
                  <dd>
                    <code style={{ fontSize: 12 }}>{candidateHash}</code>{" "}
                    {candActive ? (
                      <Badge tone="hit">当前生效</Badge>
                    ) : candHasPass ? (
                      <Badge tone="warn">候选待激活</Badge>
                    ) : (
                      <Badge tone="warn">验证未通过或未运行</Badge>
                    )}
                  </dd>
                  <dt>验证记录</dt>
                  <dd>
                    {candLoading ? (
                      <span className="muted">查询中…</span>
                    ) : candViews.length ? (
                      candViews.map((v) => (
                        <div key={v.suite_id} style={{ fontSize: 12.5 }}>
                          <Badge tone={v.gate_result === "pass" ? "hit" : "warn"}>
                            {gateZh(v.gate_result)}
                          </Badge>{" "}
                          {v.suite_id}
                        </div>
                      ))
                    ) : (
                      <span className="muted">
                        暂无验证记录：请先运行验证（结果绑定该哈希）。
                      </span>
                    )}
                  </dd>
                </dl>
                <div className="stepper" style={{ marginTop: 8 }}>
                  {["资产准备", "相关回归", "兼容检查", "激活"].map((st, i) => (
                    <React.Fragment key={st}>
                      {i > 0 ? <span className="step-arrow">→</span> : null}
                      <span
                        className={`step ${
                          i === 3
                            ? candActive
                              ? "step-done"
                              : "step-pending"
                            : i === 2
                              ? "step-pending"
                              : "step-done"
                        }`}
                      >
                        <span className="dot">{i + 1}</span>
                        {st}
                      </span>
                    </React.Fragment>
                  ))}
                </div>
              </div>
            ) : (
              <span className="hint">输入候选哈希后在此预览验证状态与激活门禁。</span>
            )}''')

# 兼容检查：示例兼容 → 诚实状态
old = '''          <div className="panel">
            <h3 style={{ marginTop: 0 }}>兼容检查</h3>
            <dl className="kv">
              {SAMPLE_COMPAT_KEYS.map((k) => (
                <React.Fragment key={k}>
                  <dt>{k}</dt>
                  <dd>
                    <Badge tone="hit">示例兼容</Badge>
                  </dd>
                </React.Fragment>
              ))}
              <dt>范围</dt>
              <dd>经营分析 · 净收查询</dd>
            </dl>
            <p className="hint" style={{ margin: "8px 0 0" }}>
              示例状态，非实测检查结果。
            </p>
          </div>'''
assert old in s
s = s.replace(old, '''          <div className="panel">
            <h3 style={{ marginTop: 0 }}>兼容检查</h3>
            <dl className="kv">
              <dt>相关验证</dt>
              <dd>
                {candHasPass ? (
                  <Badge tone="hit">已通过</Badge>
                ) : candViews.length ? (
                  <Badge tone="warn">未通过</Badge>
                ) : (
                  <Badge tone="neutral">待运行</Badge>
                )}
              </dd>
              {SAMPLE_COMPAT_KEYS.filter((k) => k !== "相关验证").map((k) => (
                <React.Fragment key={k}>
                  <dt>{k}</dt>
                  <dd>
                    <Badge tone="neutral">待检查接口</Badge>
                  </dd>
                </React.Fragment>
              ))}
              <dt>范围</dt>
              <dd>经营分析 · 净收查询</dd>
            </dl>
            <p className="hint" style={{ margin: "8px 0 0" }}>
              兼容检查接口接入前，仅相关验证为真实门禁依据。
            </p>
          </div>''')

io.open(p, "w", encoding="utf-8").write(s)
print("patched releases candidate card")

print("wave2 rest done")
