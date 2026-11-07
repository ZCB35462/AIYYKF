import io

p = r"D:\Program Files\AI\AIYYKF\demos\aiyykf\frontend\src\features\admin\ReleasesPage.tsx"
s = io.open(p, encoding="utf-8").read()

# 1) 类型 + 状态 + 轮询
s = s.replace(
    "type Props = { csrf: string; user: string };",
    '''type Props = { csrf: string; user: string };

/** 运行验证记录（/api/admin/evaluations/runs/{id}）。 */
type EvalRunView = {
  job_id: string;
  state: string;
  phase: string;
  cancel_requested: boolean;
  safe_error: string | null;
  suite: string;
  profile: string;
  candidate_hash: string | null;
  validation: {
    candidate_hash: string;
    suite_id: string;
    gate_result: string;
    job_state: string;
    safe_error: string | null;
  } | null;
  report: {
    suite_id: string;
    candidate_hash: string;
    profile: string;
    model: string;
    n_total: number;
    n_pass: number;
    n_fail: number;
    n_refused: number;
    n_skip: number;
    n_error: number;
    n_run: number;
    score: number;
    results: { case_id: string; status: string; detail: string | null }[];
  } | null;
};''',
)

s = s.replace(
    """  const [candidateHash, setCandidateHash] = useState("");
  const [baseRevision, setBaseRevision] = useState("0");
  const [busy, setBusy] = useState(false);""",
    """  const [candidateHash, setCandidateHash] = useState("");
  const [baseRevision, setBaseRevision] = useState("0");
  const [busy, setBusy] = useState(false);
  // 运行验证（真实 /api/admin/evaluations/run）
  const [evalSuite, setEvalSuite] = useState("dev");
  const [evalProfile, setEvalProfile] = useState("real");
  const [evalRun, setEvalRun] = useState<EvalRunView | null>(null);
  const [evalErr, setEvalErr] = useState("");

  const refreshEvalRun = useCallback(
    async (jobId: string) => {
      try {
        const body = await apiGet<EvalRunView>(
          `/api/admin/evaluations/runs/${encodeURIComponent(jobId)}`,
          csrf
        );
        setEvalRun(body);
      } catch {
        /* 轮询失败不打断，下一轮重试 */
      }
    },
    [csrf]
  );

  useEffect(() => {
    if (!evalRun || ["succeeded", "failed", "cancelled"].includes(evalRun.state)) {
      return;
    }
    const id = window.setInterval(() => {
      if (evalRun) void refreshEvalRun(evalRun.job_id);
    }, 2000);
    return () => window.clearInterval(id);
  }, [evalRun, refreshEvalRun]);

  const onRunValidation = useCallback(async () => {
    setEvalErr("");
    try {
      const body = await apiPost<EvalRunView>(
        "/api/admin/evaluations/run",
        csrf,
        {
          suite: evalSuite,
          profile: evalProfile,
          request_id: `web-${Date.now()}-${Math.floor(Math.random() * 1e6)}`,
        }
      );
      setEvalRun(body);
    } catch (e) {
      setEvalErr(e instanceof ApiError ? e.message : String(e));
    }
  }, [csrf, evalSuite, evalProfile]);""",
)

# 2) 运行验证按钮真实化
s = s.replace(
    '''            <div className="form-row">
              <button
                type="button"
                className="btn-secondary"
                disabled
                title="验证运行示例入口（后端暂无对应接口）"
              >
                运行验证
              </button>
              <button''',
    '''            <h3 style={{ marginTop: 4 }}>运行验证</h3>
            <div className="form-row">
              <label htmlFor="eval-suite">题集</label>
              <select
                id="eval-suite"
                value={evalSuite}
                onChange={(e) => setEvalSuite(e.target.value)}
              >
                <option value="dev">dev（内填期望）</option>
                <option value="rag">rag（引用判定）</option>
                <option value="holdout">holdout（哈希门禁）</option>
              </select>
              <label htmlFor="eval-profile">档位</label>
              <select
                id="eval-profile"
                value={evalProfile}
                onChange={(e) => setEvalProfile(e.target.value)}
              >
                <option value="real">real（真实模型）</option>
                <option value="stub">stub（全部跳过）</option>
              </select>
              <button
                type="button"
                className="btn-secondary"
                disabled={
                  !csrf ||
                  busy ||
                  (!!evalRun &&
                    !["succeeded", "failed", "cancelled"].includes(evalRun.state))
                }
                onClick={() => void onRunValidation()}
                title="运行真实回归题集；结果绑定 candidate_hash 并进入激活门禁"
              >
                {evalRun &&
                !["succeeded", "failed", "cancelled"].includes(evalRun.state)
                  ? "验证运行中…"
                  : "运行验证"}
              </button>
            </div>
            {evalErr ? (
              <p className="note" role="alert" style={{ margin: "0 0 10px" }}>
                {evalErr}
              </p>
            ) : null}
            <div className="form-row">
              <button''',
)

# 3) 真实结果面板 + 示例面板仅兜底
old_sample = '''          {selected ? (
            <div className="panel">
              <h3 style={{ marginTop: 0 }}>示例回归明细</h3>'''
new_sample = '''          {evalRun?.report ? (
            <div className="panel">
              <h3 style={{ marginTop: 0 }}>
                回归验证结果{" "}
                <Badge
                  tone={
                    evalRun.validation?.gate_result === "pass" ? "hit" : "warn"
                  }
                >
                  {evalRun.validation
                    ? evalRun.validation.gate_result === "pass"
                      ? "验证通过"
                      : evalRun.validation.gate_result === "fail"
                        ? "验证未通过"
                        : "验证不完整"
                    : "无结论"}
                </Badge>
              </h3>
              <dl className="kv">
                <dt>候选哈希</dt>
                <dd>
                  <code style={{ fontSize: 12 }}>{evalRun.candidate_hash}</code>{" "}
                  {evalRun.candidate_hash ? (
                    <button
                      type="button"
                      className="btn-ghost"
                      onClick={() =>
                        setCandidateHash(evalRun.candidate_hash || "")
                      }
                    >
                      填入激活
                    </button>
                  ) : null}
                </dd>
                <dt>档位 / 模型</dt>
                <dd>
                  {evalRun.report.profile}
                  {evalRun.report.model ? ` · ${evalRun.report.model}` : ""}
                </dd>
                <dt>计分</dt>
                <dd>
                  通过 {evalRun.report.n_pass} / 共 {evalRun.report.n_total} · 跳过{" "}
                  {evalRun.report.n_skip} · 失败 {evalRun.report.n_fail} · 错误{" "}
                  {evalRun.report.n_error} · 得分{" "}
                  {evalRun.report.score.toFixed(2)}
                </dd>
              </dl>
              <details style={{ marginTop: 10 }}>
                <summary style={{ cursor: "pointer", fontSize: 13 }}>
                  逐例结果（{evalRun.report.results.length} 例）
                </summary>
                <table style={{ marginTop: 8 }}>
                  <thead>
                    <tr>
                      <th style={{ width: 150 }}>case_id</th>
                      <th style={{ width: 90 }}>结果</th>
                      <th>说明</th>
                    </tr>
                  </thead>
                  <tbody>
                    {evalRun.report.results.map((r) => (
                      <tr key={r.case_id}>
                        <td>
                          <code style={{ fontSize: 12 }}>{r.case_id}</code>
                        </td>
                        <td>
                          <Badge
                            tone={
                              r.status === "pass"
                                ? "hit"
                                : r.status === "fail" || r.status === "error"
                                  ? "danger"
                                  : r.status === "refused"
                                    ? "warn"
                                    : "neutral"
                            }
                          >
                            {r.status}
                          </Badge>
                        </td>
                        <td className="muted">{r.detail || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </details>
              {evalRun.validation && evalRun.validation.gate_result !== "pass" ? (
                <p className="note" style={{ marginTop: 10 }}>
                  验证未通过：{evalRun.validation.safe_error || "存在未通过用例"}
                  。未通过验证的候选不能激活。
                </p>
              ) : null}
              <p className="hint" style={{ margin: "8px 0 0" }}>
                结果绑定 candidate_hash；修改候选后旧验证失效，需重新运行。
              </p>
            </div>
          ) : null}

          {!evalRun?.report && selected ? (
            <div className="panel">
              <h3 style={{ marginTop: 0 }}>
                示例回归明细 <Badge tone="neutral">非实测成绩</Badge>
              </h3>'''
assert old_sample in s, "sample block not found"
s = s.replace(old_sample, new_sample)

io.open(p, "w", encoding="utf-8").write(s)
print("ReleasesPage wired")
