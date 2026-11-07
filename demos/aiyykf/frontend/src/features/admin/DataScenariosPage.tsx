// 后台·数据与场景（效果图 09/14）：生成任务走真实
// /api/admin/datasets/jobs（提交/轮询/取消意图/校验报告/激活）。
// 规模与行业包参数当前由模板决定，界面如实禁用；S01–S10 勾选参与模板选择。

import React, { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, api } from "../../app/api";
import { useAuth } from "../../app/auth";
import { statusView } from "../../app/statuses";

type TabId = "datasets" | "generator" | "quality" | "packages";

interface JobView {
  job_id: string;
  request_id: string;
  state: string;
  phase: string;
  completed_units: number;
  total_units_or_null: number | null;
  cancel_requested: boolean;
  candidate_id: string | null;
  revision: number;
  safe_error: string | null;
}

const TABS: { id: TabId; label: string }[] = [
  { id: "datasets", label: "数据集" },
  { id: "generator", label: "生成器" },
  { id: "quality", label: "质量与对账" },
  { id: "packages", label: "场景包" },
];

const SCENARIOS = [
  { id: "S01", name: "正常购销", desc: "常规下单、发货与收货" },
  { id: "S02", name: "旺销缺货", desc: "需求超库存时的缺货记录" },
  { id: "S03", name: "跨期退款", desc: "上月下单本月退款的期间归属" },
  { id: "S04", name: "仅退款", desc: "只退款不退货的售后事件" },
  { id: "S05", name: "退回待检", desc: "退货入库待检验的状态流转" },
  { id: "S06", name: "调拨在途", desc: "两库存地点间的在途调拨" },
  { id: "S07", name: "盘差报损", desc: "盘点差异与报损处理" },
  { id: "S08", name: "退供换货", desc: "向供应商退货与换货" },
  { id: "S09", name: "取消分批", desc: "订单取消后的分批履约" },
  { id: "S10", name: "制度跨期", desc: "制度适用期跨界（不在v1事件模型内）" },
];

const PLAN_STAGES = ["受理", "主数据", "业务事件", "流水快照", "独立校验", "终态"];

const PHASE_TO_STAGE: Record<string, number> = {
  queued: 0,
  main_data: 1,
  events: 2,
  snapshot: 3,
  validation: 4,
};

const JOB_STATE_BADGE: Record<string, string> = {
  accepted: "badge-info",
  starting: "badge-info",
  running: "badge-info",
  succeeded: "badge-hit",
  failed: "badge-danger",
  cancelled: "badge-neutral",
  interrupted: "badge-warn",
};

const DATASETS = [
  {
    name: "retail-demo-v1",
    status: "生效(示例)",
    tone: "hit" as const,
    period: "2026-01-01 ~ 2026-03-31",
    note: "当前演示数据集（以实际激活为准）",
  },
  {
    name: "toy-lifecycle-v1",
    status: "演示集",
    tone: "neutral" as const,
    period: "全链事件",
    note: "生命周期 toy 金标准",
  },
  {
    name: "retail-demo-candidate",
    status: "未生成（草稿）",
    tone: "warn" as const,
    period: "—",
    note: "在生成器提交后可用",
  },
];

const QUALITY_CHECKS = [
  { item: "孤儿退款检查", desc: "退款必须对应既有支付" },
  { item: "超额退款检查", desc: "按单累计退款不得超过支付" },
  { item: "重复事件检查", desc: "同单据同数量同时点不得重复" },
  { item: "调拨守恒检查", desc: "transfer_in 不得超过 transfer_out" },
];

export function DataScenariosPage() {
  const { me } = useAuth();
  const csrf = me?.csrf_token || "";
  const [tab, setTab] = useState<TabId>("generator");
  const [name, setName] = useState("retail-demo-candidate");
  const [seed, setSeed] = useState("20261024");
  const [picked, setPicked] = useState<string[]>(["S01", "S02", "S03"]);
  const [negative, setNegative] = useState(false);
  const [previewed, setPreviewed] = useState(false);
  const [job, setJob] = useState<JobView | null>(null);
  const [report, setReport] = useState<{ ok: boolean; issues: string[] } | null>(
    null
  );
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const pollRef = useRef<number | null>(null);
  const jobRef = useRef<string | null>(null);

  const refreshJob = useCallback(
    async (jobId: string) => {
      try {
        const body = await api<JobView>(
          `/api/admin/datasets/jobs/${encodeURIComponent(jobId)}`
        );
        setJob(body);
        if (body.state === "succeeded" && body.candidate_id) {
          setReport(
            await api<{ ok: boolean; issues: string[] }>(
              `/api/admin/datasets/jobs/${encodeURIComponent(jobId)}/report`
            ).catch(() => null)
          );
        }
        return body.state;
      } catch {
        return null;
      }
    },
    []
  );

  // 轮询直到终态（首版轮询，按计划不强加 token 流）
  useEffect(() => {
    if (!job || ["succeeded", "failed", "cancelled"].includes(job.state)) {
      return;
    }
    const id = window.setInterval(async () => {
      if (!jobRef.current) return;
      const state = await refreshJob(jobRef.current);
      if (
        state === "succeeded" ||
        state === "failed" ||
        state === "cancelled"
      ) {
        if (pollRef.current) window.clearInterval(pollRef.current);
        pollRef.current = null;
      }
    }, 1000);
    pollRef.current = id;
    return () => window.clearInterval(id);
  }, [job, refreshJob]);

  const toggleScenario = (id: string) => {
    setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]));
  };

  const onGenerate = async () => {
    setErr("");
    setMsg("");
    setReport(null);
    if (!csrf) {
      setErr("请先登录具有发布能力的账号");
      return;
    }
    setBusy(true);
    try {
      const body = await api<JobView>("/api/admin/datasets/jobs", {
        method: "POST",
        csrf,
        body: {
          request_id: `web-${Date.now()}-${Math.floor(Math.random() * 1e6)}`,
          dataset_name: name.trim(),
          seed: Number(seed) || undefined,
          scenarios: picked,
        },
      });
      setJob(body);
      jobRef.current = body.job_id;
      setMsg(body.cancel_requested ? "已请求取消，等待终态确认" : "任务已受理，正在生成");
    } catch (e) {
      if (e instanceof ApiError && e.code === "BUSY") {
        setErr("已有生成任务在运行；同一任务完成后才能提交新任务。");
      } else {
        setErr(e instanceof Error ? e.message : String(e));
      }
    } finally {
      setBusy(false);
    }
  };

  const onCancel = async () => {
    if (!job || !csrf) return;
    setBusy(true);
    setErr("");
    try {
      const body = await api<JobView>(
        `/api/admin/datasets/jobs/${encodeURIComponent(job.job_id)}/cancel`,
        { method: "POST", csrf }
      );
      setJob(body);
      setMsg("已请求取消，任务仍可能在收尾；收到终态才显示已取消");
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const onActivate = async () => {
    if (!job?.candidate_id || !csrf) return;
    setBusy(true);
    setErr("");
    try {
      const body = await api<{ dataset_id: string }>(
        "/api/admin/datasets/activate",
        { method: "POST", csrf, body: { dataset_id: job.candidate_id } }
      );
      setMsg(`已激活：${body.dataset_id} 成为当前数据集（新查询立即生效）`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const jobActive = !!job && !["succeeded", "failed", "cancelled"].includes(job.state);
  const canActivate = !!job && job.state === "succeeded" && !!report?.ok;
  const stageIdx = job
    ? job.state === "succeeded" || job.state === "failed" || job.state === "cancelled"
      ? 5
      : (PHASE_TO_STAGE[job.phase] ?? 0)
    : -1;

  return (
    <div>
      <div className="page-head">
        <h2>数据与场景</h2>
        <p className="page-sub">可复现造数，独立校验后再激活</p>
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

      {err ? (
        <p className="note" role="alert">
          {err}
        </p>
      ) : null}
      {msg ? (
        <p className="note note-info" role="status">
          {msg}
        </p>
      ) : null}

      {tab === "generator" ? (
        <>
          <div className="cols-2">
            <div className="panel">
              <h3>生成测试数据</h3>
              <div className="form-row">
                <label>数据集名称</label>
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  aria-label="数据集名称"
                />
                <span className="hint">仅字母数字与 - _</span>
              </div>
              <div className="form-row">
                <label>seed</label>
                <input
                  value={seed}
                  onChange={(e) => setSeed(e.target.value)}
                  style={{ width: 120 }}
                />
              </div>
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
              </div>
              <div className="form-row">
                <label>行业包</label>
                <select defaultValue="home" disabled title="当前仅内置零售行业包">
                  <option value="home">家居日用品零售/分销</option>
                </select>
              </div>
              <div className="form-row">
                <label>规模</label>
                <input disabled value="2" style={{ width: 64 }} aria-label="库存地点数" />
                <span className="hint">库存地点</span>
                <input disabled value="20" style={{ width: 64 }} aria-label="SKU 数" />
                <span className="hint">SKU</span>
                <input disabled value="—" style={{ width: 64 }} aria-label="订单数" />
                <span className="hint">订单</span>
              </div>
              <p className="hint">
                规模参数由所选模板决定（当前版本不可调），实际行数以生成结果为准。
              </p>

              <h3 style={{ marginTop: 18 }}>业务场景</h3>
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fill, minmax(180px, 1fr))",
                  gap: 8,
                }}
              >
                {SCENARIOS.map((s) => {
                  const on = picked.includes(s.id);
                  return (
                    <button
                      key={s.id}
                      type="button"
                      className={`pick-item${on ? " pick-active" : ""}`}
                      style={{ margin: 0, textAlign: "left" }}
                      aria-pressed={on}
                      onClick={() => toggleScenario(s.id)}
                    >
                      <span className="pick-title" style={{ fontSize: 13 }}>
                        {s.id} {s.name}
                      </span>
                      <span className="pick-meta">{s.desc}</span>
                    </button>
                  );
                })}
              </div>
              <p className="hint">
                勾选单一场景时按该场景模板生成；多选或全不选时使用零售演示故事模板。
              </p>

              <h3 style={{ marginTop: 18 }}>生成模式</h3>
              <div className="form-row">
                <label>
                  <input
                    type="radio"
                    name="gen-mode"
                    checked={!negative}
                    onChange={() => setNegative(false)}
                    style={{ height: "auto" }}
                  />
                  正常业务场景
                </label>
                <label>
                  <input
                    type="radio"
                    name="gen-mode"
                    checked={negative}
                    onChange={() => setNegative(true)}
                    style={{ height: "auto" }}
                    disabled
                    title="隔离负例模板仅用于拒绝测试，不在界面生成"
                  />
                  隔离负例测试
                </label>
                <span className="hint">负例为隔离 fixture，仅用于拒绝测试。</span>
              </div>
            </div>

            <div className="panel">
              <h3>生成计划预览</h3>
              <div className="stepper" style={{ marginBottom: 12 }}>
                {PLAN_STAGES.map((s, i) => (
                  <React.Fragment key={s}>
                    {i > 0 ? <span className="step-arrow">→</span> : null}
                    <span
                      className={`step${
                        i <= stageIdx ? (i === 5 && job && job.state !== "succeeded" ? " step-pending" : " step-done") : ""
                      }`}
                    >
                      <span className="dot">{i + 1}</span>
                      {s}
                    </span>
                  </React.Fragment>
                ))}
              </div>
              {job ? (
                <>
                  <dl className="kv">
                    <dt>任务状态</dt>
                    <dd>
                      <span className={`badge ${JOB_STATE_BADGE[job.state] || "badge-neutral"}`}>
                        {statusView(
                          job.state === "succeeded"
                            ? "completed"
                            : job.state === "failed"
                              ? "failed"
                              : job.state === "cancelled"
                                ? "cancelled"
                                : "running"
                        ).label}
                      </span>
                      {job.cancel_requested && jobActive ? (
                        <span className="badge badge-warn" style={{ marginLeft: 6 }}>
                          已请求取消
                        </span>
                      ) : null}
                    </dd>
                    <dt>阶段计数</dt>
                    <dd>
                      {job.completed_units} / {job.total_units_or_null ?? "—"}
                      <span className="hint">（阶段计数，非百分比）</span>
                    </dd>
                    <dt>候选</dt>
                    <dd>{job.candidate_id || "—"}</dd>
                    {job.safe_error ? (
                      <>
                        <dt>失败原因</dt>
                        <dd>{job.safe_error}</dd>
                      </>
                    ) : null}
                  </dl>
                  {report ? (
                    <div style={{ marginTop: 10 }}>
                      <h5>校验报告</h5>
                      {report.ok ? (
                        <span className="badge badge-hit">独立校验通过</span>
                      ) : (
                        <div className="note">
                          {report.issues.slice(0, 5).map((i, k) => (
                            <div key={k}>{i}</div>
                          ))}
                        </div>
                      )}
                    </div>
                  ) : null}
                  <dl className="kv" style={{ marginTop: 10 }}>
                    <dt>当前生效数据集</dt>
                    <dd>以激活动作为准</dd>
                  </dl>
                </>
              ) : (
                <>
                  <dl className="kv">
                    <dt>当前生效数据集</dt>
                    <dd>retail-demo-v1</dd>
                    <dt>状态</dt>
                    <dd>
                      <span className="badge badge-neutral">保持只读</span>
                    </dd>
                  </dl>
                  {previewed ? (
                    <p className="hint" style={{ marginTop: 10 }}>
                      已按当前参数预览阶段计划；生成结果以任务产出为准。
                    </p>
                  ) : null}
                </>
              )}
            </div>
          </div>

          <div className="panel" style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setPreviewed(true)}
            >
              预览计划
            </button>
            <button
              type="button"
              onClick={() => void onGenerate()}
              disabled={busy || jobActive || !name.trim()}
              title={jobActive ? "已有任务运行中" : undefined}
            >
              {busy && !job ? "提交中…" : jobActive ? "任务运行中…" : "生成候选数据集"}
            </button>
            {jobActive ? (
              <button
                type="button"
                className="btn-danger-ghost"
                onClick={() => void onCancel()}
                disabled={busy || job.cancel_requested}
                title={job.cancel_requested ? "取消请求已提交" : undefined}
              >
                {job.cancel_requested ? "取消请求已提交" : "请求取消"}
              </button>
            ) : null}
            <button
              type="button"
              className="btn-secondary"
              disabled={!job || job.state !== "succeeded"}
              onClick={() => job && void refreshJob(job.job_id)}
            >
              查看校验报告
            </button>
            <button
              type="button"
              onClick={() => void onActivate()}
              disabled={!canActivate || busy}
              title={
                canActivate
                  ? undefined
                  : "候选须生成成功且独立校验通过后才可激活"
              }
            >
              激活候选
            </button>
          </div>
          <p className="note" style={{ marginTop: 0 }}>
            关闭页面不自动取消任务；候选生成不覆盖当前数据集，激活后才切换。
          </p>
        </>
      ) : null}

      {tab === "datasets" ? (
        <div className="panel">
          <h3>数据集</h3>
          <table>
            <thead>
              <tr>
                <th>数据集</th>
                <th>状态</th>
                <th>期间</th>
                <th>说明</th>
              </tr>
            </thead>
            <tbody>
              {DATASETS.map((d) => (
                <tr key={d.name}>
                  <td>
                    <code>{d.name}</code>
                  </td>
                  <td>
                    <span className={`badge badge-${d.tone}`}>{d.status}</span>
                  </td>
                  <td>{d.period}</td>
                  <td className="muted">{d.note}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="hint">
            生成的候选位于 var/&lt;名称&gt;；在生成器完成并激活后生效。
          </p>
        </div>
      ) : null}

      {tab === "quality" ? (
        <div className="panel">
          <h3>质量与对账</h3>
          <table>
            <thead>
              <tr>
                <th>检查项</th>
                <th>说明</th>
              </tr>
            </thead>
            <tbody>
              {QUALITY_CHECKS.map((c) => (
                <tr key={c.item}>
                  <td>{c.item}</td>
                  <td className="muted">{c.desc}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="hint">
            校验由独立校验器在生成任务完成后产出（validation.json），此处为检查项说明。
          </p>
        </div>
      ) : null}

      {tab === "packages" ? (
        <div className="panel">
          <h3>场景包</h3>
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))",
              gap: 10,
            }}
          >
            {SCENARIOS.map((s) => (
              <div key={s.id} className="excerpt" style={{ borderLeftWidth: 1 }}>
                <b style={{ fontSize: 13 }}>
                  {s.id} {s.name}
                </b>
                <div className="muted" style={{ marginTop: 4 }}>
                  {s.desc}
                </div>
              </div>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
}
