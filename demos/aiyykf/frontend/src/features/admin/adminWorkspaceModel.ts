export interface MaintenanceTask {
  task_id: string; kind: string; state: string; phase: string; revision: number; owner: string; created_at: string;
  report: { ok?: boolean; message?: string; errors?: { file: string; row: number; field: string; message: string }[];
    cash?: { rows: number; payment_cent: number; refund_cent: number; net_cent: number }; coverage?: { start: string; end: string };
    inventory_rows?: number; validation?: { blocking?: string[] }; local_searchable?: boolean };
  draft?: { title: string; source: string; metadata: { doc_id: string; version: string; title: string; category: string; read_scopes: string[]; effective_range: string } };
}
export const ROLE_NAMES: Record<string, string> = { business: '业务用户', content: '资料维护员', system: '系统管理员' };
export const SCOPE_NAMES: Record<string, string> = { employee: '全员', manager: '管理人员', hr: '人事', ops: '运营', finance: '财务', warehouse: '仓储', tech: '技术', legal: '法务', security: '安全' };
export const REGION_NAMES: Record<string, string> = { 'CN-EAST': '华东', 'CN-WEST': '华西', 'CN-SOUTH': '华南', 'CN-NORTH': '华北', 'CN-ALL': '全部地区' };
export function nextVersion(version: string): string {
  if (!version) return '1.0';
  const prefix = version.startsWith('v') ? 'v' : '';
  const parts = version.slice(prefix.length).split('.').map(Number);
  if (parts.some(Number.isNaN)) return '1.0';
  parts[parts.length-1]++;
  return prefix + parts.join('.');
}
export function taskLabel(state: string): string {
  return ({ queued: '等待处理', running: '处理中', draft: '草稿', ready: '待确认切换', activated: '已启用', published: '已发布', failed: '失败', cancelled: '已取消', interrupted: '已中断' } as Record<string, string>)[state] || state;
}
export function feedbackLabel(state: string): string {
  return ({ pending: '待处理', in_progress: '处理中', resolved: '已解决', closed: '已关闭' } as Record<string, string>)[state] || '待处理';
}
export function formatCents(value: number | null | undefined): string {
  return value == null ? '未知' : `${(value/100).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} 元`;
}
export function validAccount(user: string, password: string, isNew: boolean): boolean {
  return /^[A-Za-z0-9][A-Za-z0-9_-]{2,47}$/.test(user) && (!isNew || password.length >= 8) && (!password || password.length >= 8);
}
export function defaultAdminPath(caps: string[]): string {
  return caps.includes('publish_config') ? '/admin/data' : caps.includes('edit_documents') || caps.includes('view_documents') ? '/admin/documents' : caps.includes('review_feedback') || caps.includes('review_document_feedback') ? '/admin/feedback' : '/admin/settings';
}
export function policyStatus(status: string | undefined, range: string | undefined, today: string): string {
  if (status === 'retired' || status === 'withdrawn') return '已下线';
  const [start, end] = (range || '').split('/');
  return start > today ? '待生效' : end && end < today ? '已失效' : '已发布';
}
export function businessTime(value: string | null | undefined): string {
  if (!value) return '未知';
  const normalized = /^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$/.test(value) ? value.replace(' ','T')+'Z' : value;
  const when = new Date(normalized);
  return Number.isNaN(when.getTime()) ? '未知' : new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'}).format(when);
}
