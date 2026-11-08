// 计划 §3 统一状态矩阵：13 种运行状态 → 中文文案 + 下一步 + 色调。
// no_data 是业务结果不是 HTTP 故障；interrupted 给"检查后恢复"。

export type RunStatus =
  | "idle"
  | "running"
  | "needs_clarification"
  | "completed"
  | "ungrounded"
  | "truncated"
  | "no_data"
  | "insufficient_evidence"
  | "conflict"
  | "denied"
  | "budget_exceeded"
  | "failed"
  | "cancelled"
  | "interrupted"
  | "stale";

export type StatusTone = "neutral" | "info" | "ok" | "warn" | "danger";

export interface StatusView {
  label: string;
  next: string;
  tone: StatusTone;
}

export const STATUS_VIEW: Record<RunStatus, StatusView> = {
  idle: {
    label: "待开始",
    next: "输入问题或条件后开始查询。",
    tone: "neutral",
  },
  running: {
    label: "进行中",
    next: "正在执行受控查询，可稍后回来查看。",
    tone: "info",
  },
  needs_clarification: {
    label: "需要补充条件",
    next: "请补充期间、范围等条件后重新提问。",
    tone: "warn",
  },
  completed: {
    label: "已完成",
    next: "可继续追问、下钻或导出本次结果。",
    tone: "ok",
  },
  truncated: {
    label: "回答被截断",
    next: "模型输出达到上限，答案不完整；请缩小问题范围后重试。",
    tone: "warn",
  },
  ungrounded: {
    label: "数字未经查询验证",
    next: "本次回答里的数值没有查询证据支撑，已拒绝返回；请重试或缩小问题范围。",
    tone: "danger",
  },
  no_data: {
    label: "该期间无数据",
    next: "属于业务结果：调整期间或范围后再试。",
    tone: "neutral",
  },
  insufficient_evidence: {
    label: "证据不足",
    next: "制度库缺少适用条款，请补充办理背景或换一种问法。",
    tone: "warn",
  },
  conflict: {
    label: "存在版本冲突",
    next: "多个版本同时生效，已并列展示，请按适用日期确认。",
    tone: "warn",
  },
  denied: {
    label: "无权访问",
    next: "当前账号未获授权；请联系管理员按需授予。",
    tone: "danger",
  },
  budget_exceeded: {
    label: "超出预算上限",
    next: "本次任务步数/时长达到硬上限；请缩小问题范围重试。",
    tone: "warn",
  },
  failed: {
    label: "执行失败",
    next: "可凭 trace_id 反馈或重试；失败原因不在隐藏推理里。",
    tone: "danger",
  },
  cancelled: {
    label: "已取消",
    next: "任务已终止；如需结果请重新发起。",
    tone: "neutral",
  },
  interrupted: {
    label: "已中断",
    next: "可检查当前权限与版本后恢复；恢复请求由服务端校验。",
    tone: "warn",
  },
  stale: {
    label: "记录已过期",
    next: "历史快照可能不反映当前数据与口径；恢复前请先检查。",
    tone: "warn",
  },
};

export function statusView(state: string): StatusView {
  const v = STATUS_VIEW[state as RunStatus];
  if (v) return v;
  return { label: `未知状态：${state}`, next: "请反馈该状态以便排查。", tone: "neutral" };
}
