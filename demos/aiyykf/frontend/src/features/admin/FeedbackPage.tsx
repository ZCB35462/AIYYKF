import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Badge } from "../../app/Badge";
import { STATUS_FLOW, STATUS_LABELS, rootCauseLabel } from "../../app/feedbackMeta";
import { apiGet, apiPost, ApiError } from "./api";

type AcceptedFix = {
  original_example: string;
  rewrite: string;
  adjacent_counterexample: string;
  baseline: string;
};

type FeedbackView = {
  feedback_id: string;
  result_id: string;
  target: string;
  comment: string;
  submitter_id: string;
  expected: string | null;
  root_cause: string | null;
  status: string;
  evidence_refs: string[];
  candidate_hash: string | null;
  validation_ids: string[];
  release_id: string | null;
  visible_scope: string[];
  route: string | null;
  fix_version: string | null;
  accepted_fix: AcceptedFix | null;
};

const ROOT_CAUSES = [
  "understanding",
  "metric_calculation",
  "data",
  "retrieval",
  "source_applicability",
  "generation",
  "cache_state",
  "permission",
] as const;

function statusTone(status: string): "hit" | "info" | "warn" | "neutral" {
  if (status === "published") return "hit";
  if (status === "submitted") return "neutral";
  if (status === "reviewing") return "info";
  return "warn";
}

/** 「已纠正但未共享发布」：重答与共享激活分开记录的两档状态。 */
function correctedNotShared(status: string): boolean {
  return status === "corrected_this_round" || status === "shared_pending";
}

const FLOW_LABELS = ["核验", "准备修复", "回归验证", "发布"];

function flowStates(status: string): ("done" | "pending")[] {
  if (status === "published") return ["done", "done", "done", "done"];
  if (status === "shared_pending") return ["done", "done", "done", "pending"];
  if (status === "corrected_this_round") return ["done", "done", "pending", "pending"];
  if (status === "reviewing") return ["done", "pending", "pending", "pending"];
  return ["pending", "pending", "pending", "pending"];
}

function FlowStepper({ states }: { states: ("done" | "pending")[] }) {
  return (
    <div className="stepper" role="list">
      {FLOW_LABELS.map((label, i) => (
        <React.Fragment key={label}>
          {i > 0 ? (
            <span className="step-arrow" aria-hidden="true">
              →
            </span>
          ) : null}
          <span
            role="listitem"
            className={states[i] === "done" ? "step step-done" : "step step-pending"}
          >
            <span className="dot" aria-hidden="true" />
            {label}
          </span>
        </React.Fragment>
      ))}
    </div>
  );
}

/**
 * 回归明细行：内容列优先取 accepted_fix 的真实记录；结果列没有逐条实测
 * 记录，统一显示「示例通过」并在表下方声明非实测成绩。
 */
function regressionRows(f: FeedbackView): { type: string; content: string | null; note: string }[] {
  const fix = f.accepted_fix;
  return [
    { type: "原问题", content: fix ? fix.original_example : null, note: "与独立复核一致。" },
    { type: "同义改写", content: fix ? fix.rewrite : null, note: "同条件结果一致。" },
    {
      type: "相邻反例",
      content: fix ? fix.adjacent_counterexample : null,
      note: "旧订单当期退款已计入。",
    },
    { type: "权限边界", content: null, note: "越权请求被拒绝。" },
  ];
}

function FeedbackDetail({
  f,
  csrf,
  revClass,
  setRevClass,
  busy,
  onReview,
  actionError,
  notice,
}: {
  f: FeedbackView;
  csrf: string;
  revClass: string;
  setRevClass: (v: string) => void;
  busy: boolean;
  onReview: (fid: string) => void;
  actionError: string;
  notice: string;
}) {
  const dual = correctedNotShared(f.status);
  return (
    <div>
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
          <span style={{ fontFamily: "monospace", fontSize: 14 }}>
            {f.feedback_id.slice(0, 10)}…
          </span>
          <span>{f.target}</span>
          <Badge tone={statusTone(f.status)}>{STATUS_LABELS[f.status] || f.status}</Badge>
          {dual ? (
            <>
              <Badge tone="hit">本次已纠正</Badge>
              <Badge tone="warn">共享候选待发布</Badge>
            </>
          ) : null}
        </h3>
        {dual ? (
          <p className="hint" style={{ marginTop: 0 }}>
            两者分开记录，本次纠正不等于共享已发布。
          </p>
        ) : null}

        {/* 用户反馈原话 */}
        <div className="note-info" style={{ margin: "12px 0 0" }}>
          <b>用户反馈</b>
          <div style={{ marginTop: 4 }}>「{f.comment}」</div>
          {f.expected ? (
            <div className="hint" style={{ marginTop: 4 }}>
              期望：{f.expected}
            </div>
          ) : null}
          <div className="hint" style={{ marginTop: 4 }}>
            提交人 {f.submitter_id} · 绑定结果{" "}
            <code style={{ fontSize: 12 }}>{f.result_id}</code>
          </div>
        </div>

        {/* 结果对比：仅当存在 accepted_fix 的原始示例/采纳改写 */}
        {f.accepted_fix ? (
          <div style={{ marginTop: 14 }}>
            <h5 style={{ marginTop: 0 }}>结果对比</h5>
            <div className="fb-compare">
              <div>
                <h5>原结果 · 原始示例</h5>
                <div className="fb-fix-box fb-fix-before">
                  <span
                    className="muted"
                    style={{ textDecoration: "line-through" }}
                  >
                    {f.accepted_fix.original_example}
                  </span>
                </div>
              </div>
              <div>
                <h5>独立复核 · 采纳改写</h5>
                <div className="fb-fix-box fb-fix-after" style={{ color: "var(--accent-deep)" }}>
                  {f.accepted_fix.rewrite}
                </div>
              </div>
            </div>
            <p className="hint" style={{ margin: "6px 0 0" }}>
              对比内容取自该反馈记录的 accepted_fix；未记录复核数值时不展示数值对比。
            </p>
          </div>
        ) : null}

        {/* 根因 */}
        <div style={{ marginTop: 14 }}>
          <h5 style={{ marginTop: 0, marginBottom: 6 }}>根因</h5>
          {f.root_cause ? (
            <dl className="kv">
              <dt>分类</dt>
              <dd>
                <Badge tone="info">{rootCauseLabel(f.root_cause)}</Badge>
              </dd>
              <dt>证据引用</dt>
              <dd>{f.evidence_refs.length ? f.evidence_refs.join("、") : "—"}</dd>
              <dt>处理路径</dt>
              <dd>{f.route || "—"}</dd>
            </dl>
          ) : (
            <p className="muted" style={{ margin: 0 }}>
              待核验
            </p>
          )}
        </div>

        {/* 候选修复 */}
        <div style={{ marginTop: 14 }}>
          <h5 style={{ marginTop: 0, marginBottom: 6 }}>候选修复</h5>
          {f.candidate_hash || f.accepted_fix ? (
            <dl className="kv">
              <dt>候选哈希</dt>
              <dd>
                <code style={{ fontSize: 12 }}>
                  {f.candidate_hash ? f.candidate_hash.slice(0, 6) + "…" : "—"}
                </code>
              </dd>
              <dt>验证任务</dt>
              <dd>{f.validation_ids.length ? f.validation_ids.join("、") : "—"}</dd>
              <dt>修复版本</dt>
              <dd>{f.fix_version || "—"}</dd>
              <dt>回归基线</dt>
              <dd>{f.accepted_fix?.baseline || "—"}</dd>
            </dl>
          ) : (
            <p className="muted" style={{ margin: 0 }}>
              待核验（尚未关联候选修复）
            </p>
          )}
        </div>

        {/* 流程 */}
        <div style={{ marginTop: 14 }}>
          <FlowStepper states={flowStates(f.status)} />
        </div>
      </div>

      {/* 回归验证 */}
      <div className="panel">
        <h3 style={{ marginTop: 0 }}>回归验证</h3>
        <table>
          <thead>
            <tr>
              <th style={{ width: 96 }}>类型</th>
              <th>内容</th>
              <th style={{ width: 92 }}>结果</th>
              <th style={{ width: 180 }}>说明</th>
            </tr>
          </thead>
          <tbody>
            {regressionRows(f).map((row) => (
              <tr key={row.type}>
                <td>{row.type}</td>
                <td>
                  {row.content ? (
                    row.content
                  ) : (
                    <span className="muted">待核验</span>
                  )}
                </td>
                <td>
                  <Badge tone="neutral">示例通过</Badge>
                </td>
                <td>{row.note}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="hint" style={{ margin: "8px 0 0" }}>
          示例回归状态，非实测成绩（接口未提供逐条回归记录
          {f.validation_ids.length ? `；已关联验证任务 ${f.validation_ids.join("、")}` : ""}
          ）。
        </p>
      </div>

      {/* 发布范围 */}
      <div className="panel">
        <h3 style={{ marginTop: 0 }}>发布范围</h3>
        <dl className="kv">
          <dt>适用</dt>
          <dd>
            {f.visible_scope.length ? (
              f.visible_scope.join("、")
            ) : (
              <span className="muted">待定</span>
            )}
          </dd>
          <dt>当前组件</dt>
          <dd>
            <span className="muted">—（未提供当前组件版本）</span>
          </dd>
          <dt>候选组件</dt>
          <dd>
            {f.fix_version ? (
              f.fix_version
            ) : (
              <span className="muted">—（未关联候选版本）</span>
            )}
          </dd>
        </dl>
      </div>

      {/* 核验操作 */}
      <div className="panel" style={{ marginBottom: 0 }}>
        <h3 style={{ marginTop: 0 }}>核验操作</h3>
        {actionError ? (
          <p className="note" role="alert">
            {actionError}
          </p>
        ) : null}
        {notice ? (
          <p className="note-info" role="status">
            {notice}
          </p>
        ) : null}
        <div className="form-row">
          <label htmlFor="fb-review-class">评审分类</label>
          <select
            id="fb-review-class"
            value={revClass}
            onChange={(e) => setRevClass(e.target.value)}
          >
            {ROOT_CAUSES.map((c) => (
              <option key={c} value={c}>
                {rootCauseLabel(c)}
              </option>
            ))}
          </select>
          <button
            type="button"
            disabled={busy || !csrf}
            onClick={() => onReview(f.feedback_id)}
          >
            {busy ? "评审中…" : "完成核验归档"}
          </button>
          <button type="button" className="btn-secondary" disabled title="差异视图示例">
            查看变更差异
          </button>
          <button
            type="button"
            className="btn-secondary"
            disabled
            title="跳转评测与发布（示例入口）"
          >
            进入发布审核
          </button>
        </div>
        <p className="hint" style={{ margin: 0 }}>
          以所选分类归档（POST /api/feedback/{"{id}"}/review），状态推进到「复核中」。
        </p>
      </div>
    </div>
  );
}

type Props = { csrf: string; user: string };

export function FeedbackPage({ csrf, user }: Props) {
  const [reviews, setReviews] = useState<FeedbackView[] | null>(null);
  const [queueError, setQueueError] = useState("");
  const [loading, setLoading] = useState(false);
  const [selectedId, setSelectedId] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [typeFilter, setTypeFilter] = useState("all");
  const [revClass, setRevClass] = useState<string>("understanding");
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    if (!csrf) {
      setQueueError("请先登录");
      setReviews(null);
      return;
    }
    setLoading(true);
    setQueueError("");
    try {
      const body = await apiGet<{ feedback: FeedbackView[] }>(
        "/api/feedback/reviews",
        csrf
      );
      setReviews(body.feedback);
      setSelectedId((cur) =>
        cur && body.feedback.some((f) => f.feedback_id === cur)
          ? cur
          : body.feedback[0]?.feedback_id || ""
      );
    } catch (e) {
      setReviews(null);
      if (e instanceof ApiError && e.status === 403) {
        setQueueError("当前身份无 review_feedback 能力——可在上方「切换演示身份」为复核员");
      } else {
        setQueueError(String(e));
      }
    } finally {
      setLoading(false);
    }
  }, [csrf]);

  useEffect(() => {
    if (csrf) {
      load();
    } else {
      setReviews(null);
      setQueueError("");
    }
  }, [csrf, load]);

  const filtered = useMemo(() => {
    if (!reviews) return [];
    return reviews.filter(
      (f) =>
        (statusFilter === "all" || f.status === statusFilter) &&
        (typeFilter === "all" || f.root_cause === typeFilter)
    );
  }, [reviews, statusFilter, typeFilter]);

  const selected = reviews?.find((f) => f.feedback_id === selectedId) || null;

  const onReview = useCallback(
    async (fid: string) => {
      if (!csrf || !fid) return;
      setBusy(true);
      setActionError("");
      setNotice("");
      try {
        await apiPost(`/api/feedback/${fid}/review`, csrf, {
          classification: revClass,
          evidence_refs: [],
        });
        setNotice(`已按「${rootCauseLabel(revClass)}」归档核验，状态推进到「复核中」。`);
        await load();
      } catch (e) {
        setActionError(
          e instanceof ApiError && e.status === 403
            ? "无权评审（需 review_feedback）"
            : String(e)
        );
      } finally {
        setBusy(false);
      }
    },
    [csrf, revClass, load]
  );

  return (
    <div>
      <div className="page-head">
        <h2>反馈与纠错</h2>
        <p className="page-sub">核验问题、验证修复，再按范围发布</p>
      </div>

      <div className="cols-list-detail">
        {/* 左：反馈队列 */}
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
            反馈队列
            <button
              type="button"
              className="btn-ghost"
              onClick={load}
              disabled={loading || !user}
            >
              {loading ? "加载中…" : "刷新"}
            </button>
          </h3>
          <div className="form-row" style={{ marginBottom: 10 }}>
            <select
              aria-label="状态筛选"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
            >
              <option value="all">全部状态</option>
              {STATUS_FLOW.map((s) => (
                <option key={s} value={s}>
                  {STATUS_LABELS[s] || s}
                </option>
              ))}
            </select>
            <select
              aria-label="类型筛选"
              value={typeFilter}
              onChange={(e) => setTypeFilter(e.target.value)}
            >
              <option value="all">全部类型</option>
              {ROOT_CAUSES.map((c) => (
                <option key={c} value={c}>
                  {rootCauseLabel(c)}
                </option>
              ))}
            </select>
          </div>

          {queueError ? (
            <p className="note" role="alert">
              {queueError}
            </p>
          ) : null}

          {loading ? (
            <div className="state-loading">
              <span className="dot" />
              正在加载反馈队列…
            </div>
          ) : null}

          {!loading && !queueError && reviews === null ? (
            <p className="muted" style={{ margin: 0 }}>
              尚未加载。
            </p>
          ) : null}

          {!loading && reviews !== null && reviews.length === 0 ? (
            <div className="state-empty">暂无待复核反馈。</div>
          ) : null}

          {!loading &&
          reviews !== null &&
          reviews.length > 0 &&
          filtered.length === 0 ? (
            <div className="state-empty">没有符合筛选条件的反馈。</div>
          ) : null}

          {filtered.length > 0 ? (
            <ul className="pick-list">
              {filtered.map((f) => (
                <li key={f.feedback_id}>
                  <button
                    type="button"
                    className={
                      f.feedback_id === selectedId ? "pick-item pick-active" : "pick-item"
                    }
                    onClick={() => setSelectedId(f.feedback_id)}
                  >
                    <span className="pick-title">
                      {f.feedback_id.slice(0, 10)}… · {f.target}
                    </span>
                    <span className="pick-meta">
                      <Badge tone={statusTone(f.status)}>
                        {STATUS_LABELS[f.status] || f.status}
                      </Badge>{" "}
                      根因 {rootCauseLabel(f.root_cause)} · 提交人 {f.submitter_id}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          ) : null}

          <p className="hint" style={{ marginTop: 10 }}>
            队列来自本人反馈的处理流程；需复核能力方可查看。
          </p>
        </div>

        {/* 右：选中反馈详情 */}
        {selected ? (
          <FeedbackDetail
            f={selected}
            csrf={csrf}
            revClass={revClass}
            setRevClass={setRevClass}
            busy={busy}
            onReview={(fid) => void onReview(fid)}
            actionError={actionError}
            notice={notice}
          />
        ) : (
          <div className="panel" style={{ marginBottom: 0 }}>
            <div className="state-empty">在左侧选择一条反馈，查看核验详情。</div>
          </div>
        )}
      </div>

      <p className="hint" style={{ marginTop: 14 }}>
        当前重答与共享激活分开记录。
      </p>
    </div>
  );
}
