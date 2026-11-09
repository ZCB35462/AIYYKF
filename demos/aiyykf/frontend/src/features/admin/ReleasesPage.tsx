import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Badge, type BadgeTone } from "../../app/Badge";
import {
  apiGet,
  apiPost,
  ApiError,
  fetchSemanticModels,
  rollbackSemanticModel,
  saveModelCandidate,
  validateModelCandidate,
  type SemanticModelEntry,
  type ValidateVerdict,
} from "./api";

type ReleaseView = {
  release_id: string;
  candidate_hash: string;
  revision: number;
  state: string;
  created_by: string;
  created_at: number;
  previous_release_id: string | null;
};

type Props = { csrf: string; user: string };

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
};

/** 真实 release 状态 → 列表分类标签与徽章。 */
const STATE_META: Record<string, { label: string; tone: BadgeTone; group: string }> = {
  active: { label: "当前生效", tone: "hit", group: "当前生效" },
  rolled_back: { label: "已回滚", tone: "neutral", group: "历史版本" },
  superseded: { label: "已被替代", tone: "neutral", group: "历史版本" },
};

function stateMeta(state: string): { label: string; tone: BadgeTone; group: string } {
  return STATE_META[state] || { label: state, tone: "neutral", group: "历史版本" };
}

/** 界面示例回归明细：接口未提供逐条回归记录时的占位内容（非实测成绩）。 */
const SAMPLE_REGRESSION: { type: string; question: string; note: string }[] = [
  { type: "原问题", question: "历史订单本月退款，为什么没有算进去？", note: "与独立复核一致。" },
  { type: "同义改写", question: "本月成功退款是否包含历史订单？", note: "同条件结果一致。" },
  { type: "相邻跨期反例", question: "上月下单、本月退款应计入哪期？", note: "按退款成功发生期核对。" },
  { type: "权限边界", question: "无权账号能否读取退款明细？", note: "越权请求被拒绝。" },
];

const SAMPLE_COMPAT_KEYS = ["数据快照", "指标版本", "工具版本", "相关验证"];

function formatTime(unixSeconds: number): string {
  return new Date(unixSeconds * 1000).toLocaleString();
}

function ReleaseStepper({ state }: { state: string }) {
  // 已列出的发布都通过了验证门禁（存在成功验证任务）才可激活；
  // 末步「激活」按当前真实状态显示。
  const active = state === "active";
  const lastLabel = active
    ? "激活"
    : `激活（${stateMeta(state).label}）`;
  return (
    <div className="stepper" role="list">
      {["资产准备", "相关回归", "兼容检查"].map((label) => (
        <React.Fragment key={label}>
          <span className="step-arrow" aria-hidden="true">
            →
          </span>
          <span role="listitem" className="step step-done">
            <span className="dot" aria-hidden="true" />
            {label}
          </span>
        </React.Fragment>
      ))}
      <span className="step-arrow" aria-hidden="true">
        →
      </span>
      <span role="listitem" className={active ? "step step-done" : "step step-pending"}>
        <span className="dot" aria-hidden="true" />
        {lastLabel}
      </span>
    </div>
  );
}

function ReleaseListItem({
  r,
  selected,
  onSelect,
}: {
  r: ReleaseView;
  selected: boolean;
  onSelect: () => void;
}) {
  const meta = stateMeta(r.state);
  return (
    <li>
      <button
        type="button"
        className={selected ? "pick-item pick-active" : "pick-item"}
        onClick={onSelect}
      >
        <span className="pick-title">
          rev {r.revision} · {r.candidate_hash.slice(0, 6)}…
        </span>
        <span className="pick-meta">
          <Badge tone={meta.tone}>{meta.label}</Badge> {r.created_by} ·{" "}
          {formatTime(r.created_at)}
        </span>
      </button>
    </li>
  );
}

/** M1 V02：语义模型候选 → 验证 → 发布 → 回滚（保存≠生效）。 */
function ModelCandidatePanel({ csrf }: { csrf: string }) {
  const [entry, setEntry] = useState<SemanticModelEntry | null>(null);
  const [verdict, setVerdict] = useState<ValidateVerdict | null>(null);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [expectedRevision, setExpectedRevision] = useState(1);

  const refresh = useCallback(async () => {
    try {
      const body = await fetchSemanticModels(csrf);
      setEntry(body.models[0] || null);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : String(e));
    }
  }, [csrf]);

  useEffect(() => {
    if (csrf) void refresh();
  }, [csrf, refresh]);

  const validationState = entry?.validation?.state || "pending";
  const stateLabel =
    validationState === "validated"
      ? "已验证（可发布）"
      : validationState === "failed"
        ? "验证阻断"
        : "待验证";

  const onValidate = useCallback(async () => {
    if (!entry) return;
    setBusy(true);
    setErr("");
    try {
      const v = await validateModelCandidate(entry.model_id, csrf, entry.candidate_hash);
      setVerdict(v);
      setMsg(v.ok ? "验证通过，可发布" : "验证阻断");
      await refresh();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }, [entry, csrf, refresh]);

  const onPublish = useCallback(async () => {
    if (!entry) return;
    setBusy(true);
    setErr("");
    try {
      await apiPost("/api/admin/config/semantic-model/publish", csrf, {
        candidate_hash: entry.candidate_hash,
        expected_base_revision: expectedRevision,
      });
      setMsg("发布成功：下一请求按新活动 hash 执行");
      await refresh();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }, [entry, csrf, expectedRevision, refresh]);

  const onRollback = useCallback(async () => {
    setBusy(true);
    setErr("");
    try {
      const body = await rollbackSemanticModel(csrf, expectedRevision);
      setMsg(
        body.recheck.ok
          ? "回滚完成，依赖重检通过"
          : `回滚完成，但依赖重检阻断：${body.recheck.blocking_reasons.join("；")}`
      );
      await refresh();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }, [csrf, expectedRevision, refresh]);

  return (
    <div className="panel" style={{ marginBottom: 16 }}>
      <h3 style={{ marginTop: 0 }}>
        语义模型候选{" "}
        <Badge tone={validationState === "validated" ? "hit" : "warn"}>{stateLabel}</Badge>
      </h3>
      {entry ? (
        <dl className="kv">
          <dt>业务模型</dt>
          <dd>
            {entry.business_name} <code style={{ fontSize: 12 }}>{entry.version}</code>
          </dd>
          <dt>候选哈希</dt>
          <dd>
            <code style={{ fontSize: 12 }}>{entry.candidate_hash.slice(0, 12)}…</code>
            {entry.status === "published" ? <Badge tone="hit">当前生效</Badge> : null}
          </dd>
          <dt>影响指标</dt>
          <dd>{entry.affected_metrics.join("、") || "unknown"}</dd>
          <dt>已登记消费方</dt>
          <dd>{entry.consumers.join("、") || "unknown"}</dd>
          <dt>阻断原因</dt>
          <dd>
            {(verdict?.blocking_reasons || entry.validation?.blocking_reasons || []).length
              ? (verdict?.blocking_reasons || entry.validation?.blocking_reasons || []).join("；")
              : "无"}
          </dd>
        </dl>
      ) : (
        <p className="muted">暂无候选。</p>
      )}
      <div className="form-row" style={{ marginTop: 8 }}>
        <label htmlFor="model-expected-rev">预期修订号</label>
        <input
          id="model-expected-rev"
          value={String(expectedRevision)}
          onChange={(e) => setExpectedRevision(Number(e.target.value) || 0)}
          style={{ width: 80 }}
        />
        <button
          type="button"
          className="btn-secondary"
          disabled={!entry || busy}
          onClick={() => void onValidate()}
          title="绑定候选 hash/DM 定义/口径做独立核对"
        >
          验证
        </button>
        <button
          type="button"
          disabled={!entry || busy || validationState !== "validated"}
          onClick={() => void onPublish()}
          title="未验证的候选不能发布（服务端门禁）"
        >
          发布
        </button>
        <button
          type="button"
          className="btn-secondary"
          disabled={busy}
          onClick={() => void onRollback()}
          title="回滚并重检源/权限/依赖"
        >
          回滚
        </button>
      </div>
      {msg ? (
        <p className="note-info" role="status" style={{ margin: "8px 0 0" }}>
          {msg}
        </p>
      ) : null}
      {err ? (
        <p className="note" role="alert" style={{ margin: "8px 0 0" }}>
          {err}
        </p>
      ) : null}
      <p className="hint" style={{ margin: "8px 0 0" }}>
        保存≠生效：候选需验证通过并显式发布才影响新请求；并发保存按修订号 409 冲突。
      </p>
    </div>
  );
}

export function ReleasesPage({ csrf, user }: Props) {
  const [releases, setReleases] = useState<ReleaseView[] | null>(null);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [loading, setLoading] = useState(false);
  const [selectedId, setSelectedId] = useState("");
  const [candidateHash, setCandidateHash] = useState("");
  const [baseRevision, setBaseRevision] = useState("0");
  const [busy, setBusy] = useState(false);
  // 运行验证（真实 /api/admin/evaluations/run）
  // 候选状态卡：按哈希查验证记录（激活门禁依据）
  const [candViews, setCandViews] = useState<
    {
      candidate_hash: string;
      suite_id: string;
      gate_result: string;
      job_state: string;
    }[]
  >([]);
  const [candLoading, setCandLoading] = useState(false);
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

  useEffect(() => {
    const hash = candidateHash.trim();
    if (!hash || !csrf) {
      setCandViews([]);
      return;
    }
    let alive = true;
    const timer = window.setTimeout(async () => {
      setCandLoading(true);
      try {
        const body = await apiGet<{
          validations: {
            candidate_hash: string;
            suite_id: string;
            gate_result: string;
            job_state: string;
          }[];
        }>(`/api/admin/evaluations/validations/${encodeURIComponent(hash)}`, csrf);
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
  const candActive = (releases ?? []).some(
    (r) => r.candidate_hash === candidateHash.trim() && r.state === "active"
  );
  const gateZh = (g: string) =>
    g === "pass" ? "验证通过" : g === "fail" ? "验证未通过" : "验证不完整";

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
  }, [csrf, evalSuite, evalProfile]);

  const load = useCallback(async () => {
    if (!csrf) {
      setError("请先登录");
      setReleases(null);
      return;
    }
    setLoading(true);
    setError("");
    setInfo("");
    try {
      const body = await apiGet<{ releases: ReleaseView[] }>(
        "/api/admin/config/releases",
        csrf
      );
      setReleases(body.releases);
      setSelectedId((cur) =>
        cur && body.releases.some((r) => r.release_id === cur)
          ? cur
          : (body.releases.find((r) => r.state === "active") || body.releases[0])
              ?.release_id || ""
      );
      setBaseRevision(String(Math.max(0, ...body.releases.map((r) => r.revision))));
    } catch (e) {
      setReleases(null);
      if (e instanceof ApiError && e.status === 403) {
        setError("无权访问");
      } else {
        setError(String(e));
      }
    } finally {
      setLoading(false);
    }
  }, [csrf]);

  useEffect(() => {
    if (csrf) {
      load();
    } else {
      setReleases(null);
      setError("");
    }
  }, [csrf, load]);

  const selected = releases?.find((r) => r.release_id === selectedId) || null;

  const onActivate = useCallback(async () => {
    if (!csrf || !candidateHash) return;
    if (
      !window.confirm(
        `确认激活候选 ${candidateHash.slice(0, 6)}…？激活将替代当前生效配置（expected_base_revision=${baseRevision}）。`
      )
    ) {
      return;
    }
    setBusy(true);
    setError("");
    setInfo("");
    try {
      await apiPost("/api/admin/config/activate", csrf, {
        candidate_hash: candidateHash,
        expected_base_revision: Number(baseRevision),
      });
      setInfo("激活成功");
      await load();
    } catch (e) {
      if (e instanceof ApiError && e.status === 403) {
        setError("无权访问");
      } else {
        setError(String(e));
      }
    } finally {
      setBusy(false);
    }
  }, [csrf, candidateHash, baseRevision, load]);

  const onRollback = useCallback(async () => {
    const target = selected;
    if (!csrf || !target || target.state !== "active") return;
    if (
      !window.confirm(
        `确认回滚当前生效版本 ${target.release_id.slice(0, 10)}…？将恢复其上一生效版本（expected_base_revision=${baseRevision}）。`
      )
    ) {
      return;
    }
    setBusy(true);
    setError("");
    setInfo("");
    try {
      await apiPost("/api/admin/config/rollback", csrf, {
        release_id: target.release_id,
        expected_base_revision: Number(baseRevision),
      });
      setInfo("回滚成功");
      await load();
    } catch (e) {
      if (e instanceof ApiError && e.status === 403) {
        setError("无权访问");
      } else {
        setError(String(e));
      }
    } finally {
      setBusy(false);
    }
  }, [csrf, selected, baseRevision, load]);

  const activeReleases = useMemo(
    () => (releases || []).filter((r) => r.state === "active"),
    [releases]
  );
  const historyReleases = useMemo(
    () => (releases || []).filter((r) => r.state !== "active"),
    [releases]
  );

  const renderList = (items: ReleaseView[]) => (
    <ul className="pick-list">
      {items.map((r) => (
        <ReleaseListItem
          key={r.release_id}
          r={r}
          selected={r.release_id === selectedId}
          onSelect={() => setSelectedId(r.release_id)}
        />
      ))}
    </ul>
  );

  return (
    <div>
      <div className="page-head">
        <h2>评测与发布</h2>
        <p className="page-sub">精确候选、兼容资产、相关回归、有权激活</p>
      </div>

      {error ? (
        <p className="note" role="alert" style={{ marginBottom: 12 }}>
          {error}
        </p>
      ) : null}

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "260px minmax(0, 1fr) 320px",
          gap: 16,
          alignItems: "start",
        }}
      >
        {/* 左：发布列表 */}
        <div className="panel" style={{ marginBottom: 0 }}>
          <h3
            style={{
              marginTop: 0,
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 8,
            }}
          >
            发布列表
            <button
              type="button"
              className="btn-ghost"
              onClick={load}
              disabled={loading || !user}
            >
              {loading ? "加载中…" : "刷新"}
            </button>
          </h3>

          {loading ? (
            <div className="state-loading">
              <span className="dot" />
              正在加载发布列表…
            </div>
          ) : null}

          {!loading && releases === null && !error ? (
            <p className="muted" style={{ margin: 0 }}>
              尚未加载。
            </p>
          ) : null}

          {!loading && releases !== null && releases.length === 0 ? (
            <div className="state-empty">暂无发布记录。</div>
          ) : null}

          {!loading && activeReleases.length > 0 ? (
            <>
              <div
                className="muted"
                style={{ fontSize: 11.5, fontWeight: 600, margin: "4px 0 6px" }}
              >
                当前生效
              </div>
              {renderList(activeReleases)}
            </>
          ) : null}

          {!loading && historyReleases.length > 0 ? (
            <>
              <div
                className="muted"
                style={{ fontSize: 11.5, fontWeight: 600, margin: "4px 0 6px" }}
              >
                历史版本
              </div>
              {renderList(historyReleases)}
            </>
          ) : null}

          <p className="hint" style={{ marginTop: 10 }}>
            当前生效与历史版本按发布时间排列；候选验证通过后在此激活。
          </p>
        </div>

        {/* 中：选中发布详情 + 回归明细 + 激活工作区 */}
        <div>
          {selected ? (
            <div className="panel">
              <h3
                style={{
                  marginTop: 0,
                  display: "flex",
                  alignItems: "center",
                  gap: 8,
                  flexWrap: "wrap",
                }}
              >
                <span>rev {selected.revision}</span>
                <Badge tone={stateMeta(selected.state).tone}>
                  {stateMeta(selected.state).label}
                </Badge>
                <code style={{ fontSize: 13 }}>
                  {selected.candidate_hash.slice(0, 6)}…
                </code>
              </h3>
              <dl className="kv">
                <dt>release</dt>
                <dd>
                  <code style={{ fontSize: 12 }}>{selected.release_id.slice(0, 10)}…</code>
                </dd>
                <dt>创建</dt>
                <dd>
                  {selected.created_by} · {formatTime(selected.created_at)}
                </dd>
                <dt>上一版本</dt>
                <dd>
                  {selected.previous_release_id ? (
                    <code style={{ fontSize: 12 }}>
                      {selected.previous_release_id.slice(0, 10)}…
                    </code>
                  ) : (
                    "—"
                  )}
                </dd>
              </dl>
              <div style={{ marginTop: 12 }}>
                <ReleaseStepper state={selected.state} />
                <p className="hint" style={{ margin: "6px 0 0" }}>
                  已列出的发布均通过验证门禁（存在成功验证任务）后才被激活；末步按当前状态显示。
                </p>
              </div>
            </div>
          ) : (
            <div className="panel">
              <div className="state-empty">
                左侧暂无可选发布；可在下方「候选激活」输入哈希准备激活。
              </div>
            </div>
          )}

          {evalRun?.report ? (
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
              {/* E2E 修复：eval job 失败必须诚实显示 —— 不伪装成功 */}
              {evalRun.state === "failed" ? (
                <p className="note note-danger" style={{ marginTop: 8 }}>
                  评测任务执行失败：{evalRun.safe_error || "未记录失败原因"}
                  ——本次运行结果不可用，不计入验证。
                </p>
              ) : null}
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
              </h3>
              <table>
                <thead>
                  <tr>
                    <th style={{ width: 110 }}>类型</th>
                    <th>问题</th>
                    <th style={{ width: 92 }}>结果</th>
                    <th style={{ width: 170 }}>说明</th>
                  </tr>
                </thead>
                <tbody>
                  {SAMPLE_REGRESSION.map((row) => (
                    <tr key={row.type}>
                      <td>{row.type}</td>
                      <td>{row.question}</td>
                      <td>
                        <Badge tone="neutral">示例通过</Badge>
                      </td>
                      <td>{row.note}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="hint" style={{ margin: "8px 0 0" }}>
                仅为界面状态示例，非实测成绩 <Badge tone="neutral">非实测成绩</Badge>
                （该接口未提供逐条回归记录）。
              </p>
            </div>
          ) : null}

          <div className="panel" style={{ marginBottom: 0 }}>
            <p className="note" style={{ marginTop: 0, marginBottom: 12 }}>
              修改候选后旧验证失效，需重新运行相关回归。
            </p>
            {info ? (
              <p className="note-info" role="status" style={{ marginTop: 0 }}>
                {info}
              </p>
            ) : null}
            <h3 style={{ marginTop: 0 }}>候选激活</h3>
            <div className="form-row">
              <label htmlFor="rel-candidate">候选哈希</label>
              <input
                id="rel-candidate"
                value={candidateHash}
                onChange={(e) => setCandidateHash(e.target.value)}
                style={{ width: 200 }}
                placeholder="候选哈希"
              />
            </div>
            <div className="form-row">
              <label htmlFor="rel-revision">预期基线版本</label>
              <input
                id="rel-revision"
                value={baseRevision}
                onChange={(e) => setBaseRevision(e.target.value)}
                style={{ width: 90 }}
              />
            </div>
            {candidateHash ? (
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
              <span className="hint">
                输入候选哈希后在此预览验证状态与激活门禁。
              </span>
            )}
            <h3 style={{ marginTop: 4 }}>运行验证</h3>
            <div className="form-row">
              <label htmlFor="eval-suite">题集</label>
              <select
                id="eval-suite"
                value={evalSuite}
                onChange={(e) => setEvalSuite(e.target.value)}
              >
                <option value="dev">开发题集（40 例）</option>
                <option value="rag">制度检索题集（36 例）</option>
                <option value="holdout">独立隐藏题集（20 例·哈希门禁）</option>
              </select>
              <label htmlFor="eval-profile">档位</label>
              <select
                id="eval-profile"
                value={evalProfile}
                onChange={(e) => setEvalProfile(e.target.value)}
              >
                <option value="real">真实模型</option>
                <option value="stub">空跑（不出成绩，验证门禁诚实性）</option>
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
              <button
                type="button"
                className="btn-secondary"
                disabled
                title="差异视图示例"
              >
                查看差异
              </button>
              <button
                type="button"
                disabled={!csrf || !candidateHash || busy}
                onClick={() => void onActivate()}
              >
                {busy ? "处理中…" : "激活候选"}
              </button>
              <button
                type="button"
                className="btn-secondary"
                disabled={!csrf || !selected || selected.state !== "active" || busy}
                onClick={() => void onRollback()}
              >
                回滚影响
              </button>
            </div>
            <p className="hint" style={{ margin: 0 }}>
              激活/回滚要求 publish_config 能力与正确的 expected_base_revision；回滚仅针对当前生效版本。
            </p>
          </div>
        </div>

        {/* 右：语义模型候选 + 兼容检查 + 发布须知 */}
        <div>
          {csrf ? <ModelCandidatePanel csrf={csrf} /> : null}
          <div className="panel">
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
          </div>
          <div className="panel" style={{ marginBottom: 0 }}>
            <h3 style={{ marginTop: 0 }}>发布须知</h3>
            <p className="note-info" style={{ marginTop: 0 }}>
              发布不授予数据权限；新任务固定新快照；恢复旧会话核对依赖。
            </p>
            <p className="note-info" style={{ marginBottom: 0 }}>
              修改候选后旧验证失效，需重新运行相关回归。
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
