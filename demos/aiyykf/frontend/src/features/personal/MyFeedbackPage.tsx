// 我的反馈：GET /api/feedback/mine（需登录）展示本人反馈的处理进度与生效范围。
// 状态文案 / 徽章映射复用 app/feedbackMeta.ts；说明文字全部基于真实字段推导，
// 不编造修复前后对比数字，不宣称全局已学习。

import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { Badge, type BadgeTone } from "../../app/Badge";
import {
  STATUS_FLOW,
  STATUS_LABELS,
  rootCauseLabel,
  statusIndex,
} from "../../app/feedbackMeta";
import { useAuth } from "../../app/auth";
import { ApiError, fetchMyFeedback, type FeedbackView } from "./api";

/** 处理链四步：与后端状态流 submitted→reviewing→corrected→shared→published 对应。 */
const CHAIN_STEPS = ["已提交", "已核验", "回归验证", "等待发布"];

function statusTone(status: string): BadgeTone {
  if (status === "published") return "hit";
  if (status === "submitted") return "neutral";
  if (status === "reviewing") return "info";
  return "warn";
}

/** 已完成步数：submitted→1、reviewing→1（核验进行中）、corrected→2、shared_pending→3、published→4。 */
function doneCountOf(status: string): number {
  const idx = statusIndex(status);
  if (idx <= 0) return 1;
  return idx;
}

function processNote(f: FeedbackView): string {
  switch (f.status) {
    case "submitted":
      return "反馈已提交，等待复核员受理核验。";
    case "reviewing":
      return `复核员已受理${
        f.root_cause ? `，初步归类为「${rootCauseLabel(f.root_cause)}」` : ""
      }，核验结论待出。`;
    case "corrected_this_round":
      return "问题已在本人当轮结果中纠正；共享修正仍在验证流程中，未对全局生效。";
    case "shared_pending":
      return "共享候选已生成并通过回归验证，等待发布。";
    case "published":
      return "共享修正已发布，新会话起生效。";
    default:
      return `当前状态：${STATUS_LABELS[f.status] || f.status}。`;
  }
}

function scopeNote(f: FeedbackView): string {
  if (f.status === "published") {
    return f.release_id
      ? `共享修正已发布（发布单 ${f.release_id.slice(0, 12)}…），新会话可直接验证。`
      : "共享修正已发布，新会话起生效。";
  }
  return "当前仅影响本人反馈摘要与本人当轮结果；共享修正需发布后在新会话中验证。";
}

function Chain({ status }: { status: string }) {
  const done = doneCountOf(status);
  return (
    <div className="stepper">
      {CHAIN_STEPS.map((label, i) => (
        <Fragment key={label}>
          {i > 0 ? <span className="step-arrow">→</span> : null}
          <span
            className={
              i < done
                ? "step step-done"
                : i === done && done < CHAIN_STEPS.length
                  ? "step step-pending"
                  : "step"
            }
          >
            <span className="dot">{i < done ? "✓" : i + 1}</span>
            {label}
          </span>
        </Fragment>
      ))}
    </div>
  );
}

function Detail({ f }: { f: FeedbackView }) {
  const [noteOpen, setNoteOpen] = useState(false);
  const [noteText, setNoteText] = useState("");
  const [noteSaved, setNoteSaved] = useState(false);

  const idx = statusIndex(f.status);
  const corrected = idx >= 2; // corrected_this_round 及之后
  const sharedPending = f.status === "shared_pending";
  const published = f.status === "published";

  return (
    <div className="panel">
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 8,
          flexWrap: "wrap",
        }}
      >
        <h3 style={{ margin: 0 }}>{f.target || "未命名目标"}</h3>
        <Badge tone={statusTone(f.status)}>
          {STATUS_LABELS[f.status] || f.status}
        </Badge>
      </div>
      <p
        className="muted"
        style={{ fontFamily: "monospace", fontSize: 12, margin: "4px 0 12px" }}
      >
        {f.feedback_id}
      </p>

      <h5>用户反馈</h5>
      <div className="md">
        <div className="md-quote">{f.comment}</div>
      </div>
      {f.expected ? (
        <p className="hint">期望结果：{f.expected}</p>
      ) : null}

      {corrected || sharedPending || published ? (
        <div style={{ marginTop: 12 }}>
          {corrected ? (
            <span className="badge badge-hit" style={{ marginRight: 6 }}>
              本次已纠正
            </span>
          ) : null}
          {sharedPending ? (
            <span className="badge badge-warn">共享候选待发布</span>
          ) : null}
          {published ? (
            <span className="badge badge-hit">共享修正已发布</span>
          ) : null}
          <p className="hint" style={{ margin: "6px 0 0" }}>
            「本次已纠正」仅作用于本人当轮结果；「共享候选待发布」需发布后才对其他人可见。两者互不相同，不代表全局已学习。
          </p>
        </div>
      ) : null}

      <h5 style={{ marginTop: 14 }}>处理链</h5>
      <Chain status={f.status} />

      <h5 style={{ marginTop: 14 }}>处理说明</h5>
      <p style={{ margin: "0 0 8px" }}>{processNote(f)}</p>
      <dl className="kv">
        <dt>绑定结果</dt>
        <dd style={{ fontFamily: "monospace", fontSize: 12 }}>{f.result_id}</dd>
        {f.root_cause ? (
          <>
            <dt>根因分类</dt>
            <dd>{rootCauseLabel(f.root_cause)}</dd>
          </>
        ) : null}
        {f.validation_ids.length ? (
          <>
            <dt>回归验证</dt>
            <dd>{f.validation_ids.join("、")}</dd>
          </>
        ) : null}
        <dt>处理路径</dt>
        <dd>{f.route || "待定"}</dd>
      </dl>

      <h5 style={{ marginTop: 14 }}>生效范围</h5>
      <p style={{ margin: 0 }}>{scopeNote(f)}</p>

      <div className="form-row" style={{ marginTop: 14, marginBottom: 0 }}>
        <button
          type="button"
          className="btn-secondary"
          disabled
          title="示例入口"
        >
          返回原会话
        </button>
        {noteSaved ? (
          <span className="note note-info">已记录在本地演示（未上传后端）</span>
        ) : noteOpen ? (
          <>
            <input
              placeholder="补充说明内容"
              value={noteText}
              onChange={(e) => setNoteText(e.target.value)}
              style={{ width: 240 }}
            />
            <button
              type="button"
              className="btn-ghost"
              disabled={!noteText.trim()}
              onClick={() => setNoteSaved(true)}
            >
              提交补充
            </button>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setNoteOpen(false)}
            >
              取消
            </button>
          </>
        ) : (
          <button
            type="button"
            className="btn-ghost"
            onClick={() => setNoteOpen(true)}
          >
            补充说明
          </button>
        )}
      </div>
    </div>
  );
}

export function MyFeedbackPage() {
  const { ready } = useAuth();
  const [items, setItems] = useState<FeedbackView[] | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [statusFilter, setStatusFilter] = useState("all");
  const [keyword, setKeyword] = useState("");
  const [selectedId, setSelectedId] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setItems(await fetchMyFeedback());
    } catch (e) {
      setItems(null);
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (ready) void load();
  }, [ready, load]);

  const filtered = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    return (items ?? []).filter((f) => {
      if (statusFilter !== "all" && f.status !== statusFilter) return false;
      if (!kw) return true;
      const hay = [
        f.target,
        f.comment,
        f.feedback_id,
        f.expected ?? "",
        rootCauseLabel(f.root_cause),
      ]
        .join("\n")
        .toLowerCase();
      return hay.includes(kw);
    });
  }, [items, statusFilter, keyword]);

  const selected =
    filtered.find((f) => f.feedback_id === selectedId) ??
    filtered[0] ??
    null;

  const loadingBlock = (
    <div className="state-loading">
      <span className="dot" />
      正在加载本人反馈…
    </div>
  );

  return (
    <div>
      <div className="page-head">
        <h2>我的反馈</h2>
        <p className="page-sub">查看本人反馈的处理进度与生效范围</p>
      </div>

      <div className="panel">
        <div className="form-row">
          <select
            aria-label="状态筛选"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="all">全部状态</option>
            {STATUS_FLOW.map((s) => (
              <option key={s} value={s}>
                {STATUS_LABELS[s]}
              </option>
            ))}
          </select>
          <input
            placeholder="搜索反馈"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            style={{ width: 220 }}
          />
          <button
            type="button"
            className="btn-ghost"
            onClick={() => void load()}
            disabled={loading}
          >
            {loading ? "加载中…" : "刷新"}
          </button>
        </div>

        {error ? (
          <p className="note" role="alert" style={{ margin: "10px 0 0" }}>
            {error}
          </p>
        ) : null}

        {!ready
          ? loadingBlock
          : error && !items
            ? null
            : items === null
              ? loadingBlock
              : items.length === 0
                ? (
                <div className="cols-list-detail">
                  <div className="state-empty" style={{ margin: 0 }}>暂无本人反馈</div>
                  <div className="panel" style={{ marginBottom: 0 }}>
                    <div className="state-empty">左侧选择反馈后查看处理进度与生效范围。</div>
                  </div>
                </div>
                )
                : filtered.length === 0
                  ? <div className="state-empty">没有符合当前筛选的反馈</div>
                  : (
                <div className="cols-list-detail">
                  <div>
                    <ul className="pick-list">
                      {filtered.map((f) => (
                        <li key={f.feedback_id}>
                          <button
                            type="button"
                            className={`pick-item${
                              selected?.feedback_id === f.feedback_id
                                ? " pick-active"
                                : ""
                            }`}
                            onClick={() => setSelectedId(f.feedback_id)}
                          >
                            <span className="pick-title">
                              {f.target || f.feedback_id}
                            </span>
                            <span
                              className="pick-meta"
                              style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: 6,
                                marginTop: 4,
                              }}
                            >
                              <Badge tone={statusTone(f.status)}>
                                {STATUS_LABELS[f.status] || f.status}
                              </Badge>
                              <span style={{ fontFamily: "monospace" }}>
                                {f.feedback_id.slice(0, 10)}…
                              </span>
                            </span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  </div>
                  {selected ? (
                    <Detail key={selected.feedback_id} f={selected} />
                  ) : null}
                </div>
              )}
      </div>
    </div>
  );
}
