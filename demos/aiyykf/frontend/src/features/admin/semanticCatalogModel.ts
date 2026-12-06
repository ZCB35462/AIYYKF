export interface SemanticConnection {
  connection_id: string;
  name: string;
  connector: string;
  database_name: string;
  readonly: boolean;
  enabled?: boolean;
  status: string;
  last_tested_at: string | null;
  last_error: string | null;
  engine_version?: string | null;
  watermark?: SemanticWatermark | null;
  watermark_value?: string | null;
  watermark_checked_at?: string | null;
  sslmode?: string;
  schema_name?: string | null;
  secret_configured?: boolean;
  revision?: number;
}

export interface ConnectionImpact {
  connection_id: string;
  name: string;
  enabled: boolean;
  revision: number;
  models: Array<{ model_id: string; name: string }>;
  releases: Array<{
    release_id: string;
    model_revision: number;
    state: string;
    runtime_active: boolean;
  }>;
  impacted_sessions: number;
  can_disable: boolean;
  can_delete: boolean;
  protected: boolean;
  summary: string;
}

export interface SemanticWatermark {
  view: string;
  column: string;
}

export interface SemanticFreshness extends SemanticWatermark {
  value: string | null;
  checked_at: string | null;
}

export interface SemanticAsset {
  asset_id: string;
  connection_id?: string;
  name: string;
  object_type: "table" | "view";
  display_name?: string;
  display_name_annotated?: boolean;
  description?: string;
  description_annotated?: boolean;
  physical_comment?: string;
  physical_comment_annotated?: boolean;
  grain?: string;
  exposed: boolean;
  eligible_for_agent: boolean;
  column_count: number;
  schema_hash: string;
  synced_at: string;
  columns?: Array<{
    name: string;
    data_type: string;
    display_name?: string;
    display_name_annotated?: boolean;
    description?: string;
    description_annotated?: boolean;
    physical_comment?: string;
    physical_comment_annotated?: boolean;
    semantic_role?: string;
    unit?: string;
    exposed: boolean;
    pii_level?: number;
    pii_masking?: boolean;
  }>;
}

export interface SemanticField {
  field_id: string;
  field_key: string;
  kind: "metric" | "dimension";
  display_name: string;
  description: string;
  source_column: string | null;
  enabled: boolean;
  revision: number;
  definition?: SemanticDefinition;
}

export interface SemanticDefinition {
  source_view?: string;
  source_column?: string;
  column?: string;
  operator?: string;
  bases?: string[];
  unit?: string;
  type?: string;
  aliases?: string[];
  event_types?: string[];
  supported_dimensions?: string[];
}

export interface SemanticScopeRule {
  scope_value: string;
  field_key: string;
  field_value: string;
  enabled: boolean;
  column?: string;
}

export interface SemanticValidation {
  valid: boolean;
  fingerprint: string;
  errors: Array<{ code: string; message: string }>;
}

export interface SemanticRelease {
  release_id: string;
  model_revision: number;
  fingerprint: string;
  state: string;
  published_by: string;
  published_at: string;
  previous_release_id?: string | null;
}

export interface ReleaseDiff {
  scope_changed?: boolean;
  connection_changed: boolean;
  connection_before: string | null;
  connection_after: string | null;
  views_added: string[];
  views_removed: string[];
  metrics_added: string[];
  metrics_removed: string[];
  metrics_changed: string[];
  dimensions_added: string[];
  dimensions_removed: string[];
  dimensions_changed: string[];
  impacted_metrics: string[];
  has_changes: boolean;
}

export interface ReleaseImpact {
  active_release_id: string | null;
  active_release_revision: number | null;
  active_fingerprint: string | null;
  previous_release_id: string | null;
  draft_valid: boolean;
  draft_fingerprint: string;
  diff: ReleaseDiff | null;
  impacted_sessions: number;
  error?: { code: string; message: string } | null;
  active_dependencies?: ReleaseDependencySummary | null;
  draft_dependencies?: ReleaseDependencySummary | null;
  recent_releases?: RecentRelease[];
}

export interface ReleaseDependencySummary {
  release: {
    release_id: string | null;
    model_revision: number;
    fingerprint: string | null;
    state: string;
    published_at: string | null;
    published_by: string | null;
    previous_release_id: string | null;
  };
  connection: {
    connection_id: string;
    name: string;
    connector: string;
    database_name: string;
    enabled: boolean;
    status: string;
  } | null;
  views: Array<{ name: string; fingerprint: string | null }>;
  metrics: Array<{
    metric_id: string;
    display_name: string;
    operator: string;
    source_view: string | null;
    source_column: string | null;
    bases: string[];
  }>;
  dimensions: Array<{ field_key: string; label: string; column: string; type: string }>;
  scope: { field: string; column: string; rule_count: number };
  masked_columns: string[];
  terms_count: number;
}

export interface RecentRelease {
  release_id: string;
  model_revision: number;
  fingerprint: string;
  state: string;
  published_at: string | null;
  published_by: string;
  previous_release_id: string | null;
  metrics: number;
  views: number;
  connection_id: string;
}

export interface SourceCheckObject {
  name: string;
  object_type: "table" | "view";
  status: "ok" | "changed" | "missing";
  message: string;
  stored_synced_at: string;
}

export interface SourceCheckResult {
  ok: boolean;
  checked_at: string;
  connection_id: string;
  connection_name: string;
  connector: string;
  engine_version?: string | null;
  objects: SourceCheckObject[];
  changed: string[];
  message: string;
}

export interface HealthIssue {
  connection_id: string;
  name: string;
  kind: string;
  message: string;
  changed?: string[];
  issue_id?: string;
  status?: "open" | "acknowledged" | "resolved";
  assignee?: string | null;
  note?: string | null;
  opened_at?: string;
  last_seen_at?: string;
  age_seconds?: number;
  overdue?: boolean;
  escalated?: boolean;
  priority?: string;
  events?: Array<{
    action: string;
    actor?: string | null;
    note?: string | null;
    created_at: string;
  }>;
}

export interface HealthOverview {
  generated_at: string;
  scheduler_interval_seconds?: number;
  policy?: {
    overdue_hours: number;
    escalation_hours: number;
    notification_channel: string;
    notification_format?: string;
    webhook_configured?: boolean;
    email_configured?: boolean;
  };
  summary: {
    connections: number;
    enabled_connections: number;
    models: number;
    assets: number;
    scope_rules: number;
    issues: number;
  };
  connections: Array<{
    connection_id: string;
    name: string;
    connector: string;
    enabled: boolean;
    status: string;
    engine_version?: string | null;
    last_tested_at?: string | null;
    last_check?: SourceCheckResult | null;
  }>;
  issues: HealthIssue[];
  notifications?: {
    pending: number;
    sent: number;
    failed: number;
    skipped: number;
    recent: Array<{
      notification_id: string;
      issue_id: string;
      event: string;
      status: string;
      attempts: number;
      last_error: string | null;
      created_at: string;
      sent_at: string | null;
    }>;
  };
}

export interface SemanticCatalogPayload {
  revision: number;
  connection: SemanticConnection;
  connections?: SemanticConnection[];
  assets: SemanticAsset[];
  semantic_model: {
    model_id: string;
    connection_id?: string;
    name: string;
    subject: string;
    freshness?: SemanticFreshness | null;
    scope_field?: string;
    scope_column?: string;
    scope_rules?: SemanticScopeRule[];
    status: string;
    fields: SemanticField[];
    validation: SemanticValidation;
  };
  release: SemanticRelease | null;
  source_check?: SourceCheckResult | null;
  health?: HealthOverview;
  runtime_installed: boolean;
}

export interface SemanticCatalogView {
  exposedViews: number;
  metrics: SemanticField[];
  dimensions: SemanticField[];
  metricsCount: number;
  dimensionsCount: number;
  annotatedColumns: number;
  totalColumns: number;
  annotationCoverage: number;
  connectionLabel: string;
  releaseLabel: string;
  validationMessage: string;
  canPublish: boolean;
}

export function buildSemanticCatalogView(
  payload: SemanticCatalogPayload,
): SemanticCatalogView {
  const metrics = payload.semantic_model.fields.filter(
    (field) => field.kind === "metric",
  );
  const dimensions = payload.semantic_model.fields.filter(
    (field) => field.kind === "dimension",
  );
  const visibleColumns = payload.assets.flatMap((asset) => asset.columns || []);
  const annotatedColumns = visibleColumns.filter(
    (column) =>
      column.display_name_annotated === true
      || column.description_annotated === true
      || column.physical_comment_annotated === true,
  ).length;
  const totalColumns = visibleColumns.length;
  const errors = payload.semantic_model.validation.errors;
  return {
    exposedViews: payload.assets.filter(
      (asset) => asset.object_type === "view" && asset.exposed,
    ).length,
    metrics,
    dimensions,
    metricsCount: metrics.filter((field) => field.enabled).length,
    dimensionsCount: dimensions.filter((field) => field.enabled).length,
    annotatedColumns,
    totalColumns,
    annotationCoverage: totalColumns ? Math.round((annotatedColumns / totalColumns) * 100) : 0,
    connectionLabel:
      payload.connection.status === "connected"
        ? `已连接 · ${payload.connection.connector}`
        : `连接异常 · ${payload.connection.last_error || payload.connection.status}`,
    releaseLabel: payload.release
      ? `${payload.release.model_revision === payload.revision ? "已发布" : "有待发布修改"} · ${payload.release.fingerprint.slice(0, 8)}`
      : "尚未发布语义版本",
    validationMessage: errors[0]?.message || "校验通过，可发布",
    canPublish: payload.semantic_model.validation.valid,
  };
}

export function sourceCheckSummary(result: SourceCheckResult): string {
  if (result.ok) return `${result.message} · ${result.objects.length} 个对象已核对`;
  const labels = result.objects
    .filter((item) => item.status !== "ok")
    .map((item) => `${item.name}（${item.message}）`);
  return labels.length ? `${result.message}：${labels.join("；")}` : result.message;
}

export function releaseImpactLines(result: ReleaseImpact): string[] {
  if (result.error) return [result.error.message];
  const diff = result.diff;
  if (!diff) return ["尚未发布，首次发布会建立活动版本"];
  const lines: string[] = [];
  if (diff.scope_changed) lines.push("数据权限范围规则变化，请核对授权组合");
  if (diff.connection_changed) lines.push(`数据连接变化：${diff.connection_before || "无"} → ${diff.connection_after || "无"}`);
  if (diff.views_added.length) lines.push(`新增视图：${diff.views_added.join("、")}`);
  if (diff.views_removed.length) lines.push(`移除视图：${diff.views_removed.join("、")}`);
  if (diff.metrics_added.length) lines.push(`新增指标：${diff.metrics_added.join("、")}`);
  if (diff.metrics_removed.length) lines.push(`停用指标：${diff.metrics_removed.join("、")}`);
  if (diff.metrics_changed.length) lines.push(`指标定义变化：${diff.metrics_changed.join("、")}`);
  if (diff.dimensions_added.length) lines.push(`新增维度：${diff.dimensions_added.join("、")}`);
  if (diff.dimensions_removed.length) lines.push(`移除维度：${diff.dimensions_removed.join("、")}`);
  if (diff.dimensions_changed.length) lines.push(`维度定义变化：${diff.dimensions_changed.join("、")}`);
  if (result.impacted_sessions > 0) lines.push(`受影响历史会话：${result.impacted_sessions}`);
  return lines.length ? lines : ["与当前活动发布一致"];
}

export function releaseDependencyLines(result: ReleaseImpact): string[] {
  const dependency = result.active_dependencies;
  if (!dependency) return ["尚未发布活动语义版本"];
  const release = dependency.release;
  return [
    `活动版本：revision ${release.model_revision} · ${release.release_id || "—"}`,
    `数据连接：${dependency.connection?.name || dependency.connection?.connection_id || "未知"}（${dependency.connection?.connector || "unknown"}）`,
    `视图：${dependency.views.map(item => item.name).join("、") || "无"}`,
    `指标：${dependency.metrics.map(item => `${item.metric_id} ${item.display_name}`).join("、") || "无"}`,
    `维度：${dependency.dimensions.map(item => item.label).join("、") || "无"}`,
    `数据权限：${dependency.scope.field}/${dependency.scope.column} · ${dependency.scope.rule_count} 条规则`,
    `脱敏字段：${dependency.masked_columns.length}`,
  ];
}

export function formatScopeRules(rules: SemanticScopeRule[] | undefined): string {
  return (rules || [])
    .filter((rule) => rule.enabled)
    .map((rule) => `${rule.scope_value}=${rule.field_key}:${rule.field_value}`)
    .join("\n");
}

export function parseScopeRules(text: string): SemanticScopeRule[] {
  const rules: SemanticScopeRule[] = [];
  const seen = new Set<string>();
  for (const rawLine of text.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line) continue;
    const match = /^([^=]+)=([^:]+):(.+)$/.exec(line);
    if (!match) throw new Error(`范围规则格式错误：${line}，应写成 范围值=维度:字段值`);
    const scopeValue = match[1].trim();
    const fieldKey = match[2].trim();
    const fieldValue = match[3].trim();
    if (!scopeValue || !fieldKey || !fieldValue) throw new Error(`范围规则不能为空：${line}`);
    const key = `${scopeValue}|${fieldKey}|${fieldValue}`;
    if (seen.has(key)) continue;
    seen.add(key);
    rules.push({
      scope_value: scopeValue,
      field_key: fieldKey,
      field_value: fieldValue,
      enabled: true,
    });
  }
  return rules;
}
