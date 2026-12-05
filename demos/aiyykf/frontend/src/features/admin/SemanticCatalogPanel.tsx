import { useEffect, useState } from "react";
import { CheckCircle2, Database, RefreshCw, Save, SearchCheck, Send, ShieldCheck } from "lucide-react";
import { api } from "../../app/api";
import { useAuth } from "../../app/auth";
import { businessTime } from "./adminWorkspaceModel";
import { SemanticFieldEditor } from "./SemanticFieldEditor";
import { MaintenanceDialog } from "./MaintenancePage";
import {
  buildSemanticCatalogView,
  formatScopeRules,
  parseScopeRules,
  releaseDependencyLines,
  releaseImpactLines,
  sourceCheckSummary,
  type ConnectionImpact,
  type SemanticCatalogPayload,
  type SemanticAsset,
  type SemanticConnection,
  type SemanticField,
  type ReleaseImpact,
  type SourceCheckResult,
} from "./semanticCatalogModel";

type Props = { mode: "connection" | "model"; onOpenVersions?: () => void };

export function SemanticCatalogPanel({ mode, onOpenVersions }: Props) {
  const { me } = useAuth();
  const csrf = me?.csrf_token || "";
  const [catalog, setCatalog] = useState<SemanticCatalogPayload | null>(null);
  const [tab, setTab] = useState<"scope" | "fields" | "publish">("scope");
  const [showTechnical, setShowTechnical] = useState(false);
  const [assetSearch, setAssetSearch] = useState("");
  const [metaEditor, setMetaEditor] = useState<{
    asset: SemanticAsset;
    column?: NonNullable<SemanticAsset["columns"]>[number];
  } | null>(null);
  const [metaDraft, setMetaDraft] = useState({
    display_name: "",
    description: "",
    grain: "",
    semantic_role: "",
    unit: "",
  });
  const [displayNames, setDisplayNames] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [editor, setEditor] = useState<{ kind: "metric" | "dimension"; field: SemanticField | null } | null>(null);
  const [addConnection, setAddConnection] = useState(false);
  const [sourceCheck, setSourceCheck] = useState<SourceCheckResult | null>(null);
  const [releaseImpact, setReleaseImpact] = useState<ReleaseImpact | null>(null);
  const [connectionImpact, setConnectionImpact] = useState<ConnectionImpact | null>(null);
  const [connectionDetail, setConnectionDetail] = useState<SemanticConnection | null>(null);
  const [watermarkView, setWatermarkView] = useState("");
  const [watermarkColumn, setWatermarkColumn] = useState("");
  const [scopeField, setScopeField] = useState("region");
  const [scopeRuleText, setScopeRuleText] = useState("");
  const [healthOverdueHours, setHealthOverdueHours] = useState(24);
  const [healthEscalationHours, setHealthEscalationHours] = useState(48);
  const [healthChannel, setHealthChannel] = useState<"in_app" | "webhook" | "email">("in_app");
  const [healthFormat, setHealthFormat] = useState<"generic" | "wecom" | "dingtalk">("generic");
  const [connectionDraft, setConnectionDraft] = useState({
    connector: "postgres" as "postgres" | "mysql" | "doris",
    name: "",
    database_name: "",
    schema_name: "public",
    secret_ref: "AIYYKF_POSTGRES_DSN",
    sslmode: "prefer",
  });

  async function load() {
    setError("");
    const value = await api<SemanticCatalogPayload>(
      "/api/admin/workspace/semantic-catalog",
      { csrf },
    );
    setCatalog(value);
    setDisplayNames(
      Object.fromEntries(
        value.semantic_model.fields.map((field) => [field.field_key, field.display_name]),
      ),
    );
    const preferredWatermark = value.assets.find((asset) => asset.name === "dm_cash_daily")
      || value.assets.find((asset) => asset.name === "dm_cash");
    setWatermarkView(
      value.semantic_model.freshness?.view
      || value.connection.watermark?.view
      || preferredWatermark?.name
      || "",
    );
    setWatermarkColumn(
      value.semantic_model.freshness?.column
      || value.connection.watermark?.column
      || (preferredWatermark?.columns?.some((column) => column.name === "business_date") ? "business_date" : ""),
    );
    setScopeField(value.semantic_model.scope_field || "region");
    setScopeRuleText(formatScopeRules(value.semantic_model.scope_rules));
    setHealthOverdueHours(value.health?.policy?.overdue_hours || 24);
    setHealthEscalationHours(value.health?.policy?.escalation_hours || 48);
    setHealthChannel(
      value.health?.policy?.notification_channel === "webhook"
        ? "webhook"
        : value.health?.policy?.notification_channel === "email"
          ? "email"
          : "in_app",
    );
    setHealthFormat(
      value.health?.policy?.notification_format === "wecom"
        ? "wecom"
        : value.health?.policy?.notification_format === "dingtalk"
          ? "dingtalk"
          : "generic",
    );
  }

  useEffect(() => {
    let ignore = false;
    setError("");
    void api<SemanticCatalogPayload>("/api/admin/workspace/semantic-catalog", { csrf })
      .then((value) => {
        if (ignore) return;
        setCatalog(value);
        setDisplayNames(
          Object.fromEntries(
            value.semantic_model.fields.map((field) => [
              field.field_key,
              field.display_name,
            ]),
          ),
        );
        const preferredWatermark = value.assets.find((asset) => asset.name === "dm_cash_daily")
          || value.assets.find((asset) => asset.name === "dm_cash");
        setWatermarkView(
          value.semantic_model.freshness?.view
          || value.connection.watermark?.view
          || preferredWatermark?.name
          || "",
        );
        setWatermarkColumn(
          value.semantic_model.freshness?.column
          || value.connection.watermark?.column
          || (preferredWatermark?.columns?.some((column) => column.name === "business_date") ? "business_date" : ""),
        );
        setScopeField(value.semantic_model.scope_field || "region");
        setScopeRuleText(formatScopeRules(value.semantic_model.scope_rules));
        setHealthOverdueHours(value.health?.policy?.overdue_hours || 24);
        setHealthEscalationHours(value.health?.policy?.escalation_hours || 48);
        setHealthChannel(
          value.health?.policy?.notification_channel === "webhook"
            ? "webhook"
            : value.health?.policy?.notification_channel === "email"
              ? "email"
              : "in_app",
        );
        setHealthFormat(
          value.health?.policy?.notification_format === "wecom"
            ? "wecom"
            : value.health?.policy?.notification_format === "dingtalk"
              ? "dingtalk"
              : "generic",
        );
      })
      .catch((reason) => {
        if (!ignore) setError((reason as Error).message);
      });
    return () => {
      ignore = true;
    };
  }, [csrf]);

  useEffect(() => {
    if (tab !== "publish" || !catalog) return;
    let ignore = false;
    setReleaseImpact(null);
    void api<ReleaseImpact>("/api/admin/workspace/semantic-catalog/release-impact", { csrf })
      .then((value) => {
        if (!ignore) setReleaseImpact(value);
      })
      .catch((reason) => {
        if (!ignore) setError((reason as Error).message);
      });
    return () => {
      ignore = true;
    };
  }, [tab, csrf, catalog?.revision]);

  async function run(action: () => Promise<unknown>, success: string) {
    setBusy(true);
    setError("");
    setNotice("");
    setSourceCheck(null);
    try {
      await action();
      await load();
      setNotice(success);
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function checkSource() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api<SourceCheckResult>(
        "/api/admin/workspace/semantic-catalog/source-check",
        { csrf },
      );
      setSourceCheck(result);
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function saveWatermark(clear = false) {
    const view = clear ? null : watermarkView || null;
    const column = clear ? null : watermarkColumn || null;
    if (Boolean(view) !== Boolean(column)) {
      setError("请同时选择更新来源和业务时间字段");
      return;
    }
    await run(
      () =>
        api(`/api/admin/workspace/data-connections/${catalog?.connection.connection_id}/watermark`, {
          method: "PATCH",
          csrf,
          body: {
            model_id: catalog?.semantic_model.model_id || "semantic-cash-v1",
            view,
            column,
            expected_revision: catalog?.connection.revision ?? 0,
          },
        }),
      clear ? "数据新鲜度配置已清除" : "数据新鲜度已保存",
    );
  }

  async function saveScopeRules() {
    let rules;
    try {
      rules = parseScopeRules(scopeRuleText);
    } catch (reason) {
      setError((reason as Error).message);
      return;
    }
    await run(
      () =>
        api("/api/admin/workspace/semantic-catalog/scope-rules", {
          method: "PATCH",
          csrf,
          body: { rules, expected_revision: catalog?.revision ?? 0 },
        }),
      rules.length ? "范围值映射已保存为草稿，发布后生效" : "范围值映射已清空，将使用模型权限字段",
    );
  }

  async function rollbackRelease() {
    await run(
      () =>
        api("/api/admin/workspace/semantic-catalog/rollback", {
          method: "POST",
          csrf,
          body: { expected_revision: catalog?.revision ?? 0 },
        }),
      "已回滚到上一发布，当前草稿仍可继续编辑",
    );
  }

  async function inspectConnection(connectionId: string) {
    setError("");
    try {
      setConnectionImpact(
        await api<ConnectionImpact>(
          `/api/admin/workspace/data-connections/${connectionId}/impact`,
          { csrf },
        ),
      );
    } catch (reason) {
      setError((reason as Error).message);
    }
  }

  async function toggleConnection(enabled: boolean) {
    if (!connectionImpact) return;
    await run(
      () =>
        api(`/api/admin/workspace/data-connections/${connectionImpact.connection_id}/enabled`, {
          method: "PATCH",
          csrf,
          body: {
            enabled,
            expected_revision: connectionImpact.revision,
          },
        }),
      enabled ? "数据连接已启用" : "数据连接已停用",
    );
    setConnectionImpact(null);
  }

  async function removeConnection() {
    if (!connectionImpact || !window.confirm("确认删除该未引用连接？删除后需重新配置。")) return;
    await run(
      () =>
        api(
          `/api/admin/workspace/data-connections/${connectionImpact.connection_id}?expected_revision=${connectionImpact.revision}`,
          { method: "DELETE", csrf },
        ),
      "数据连接已删除",
    );
    setConnectionImpact(null);
  }

  async function updateHealthIssue(issueId: string, status: "acknowledged" | "resolved") {
    await run(
      () =>
        api(`/api/admin/workspace/semantic-catalog/health-issues/${issueId}`, {
          method: "PATCH",
          csrf,
          body: { status },
        }),
      status === "acknowledged" ? "健康问题已认领" : "健康问题已关闭",
    );
  }

  async function saveHealthPolicy() {
    await run(
      () =>
        api("/api/admin/workspace/semantic-catalog/health-policy", {
          method: "PATCH",
          csrf,
          body: {
            overdue_hours: healthOverdueHours,
            escalation_hours: healthEscalationHours,
            notification_channel: healthChannel,
            notification_format: healthFormat,
          },
        }),
      "健康问题策略已保存",
    );
  }

  async function dispatchHealthNotifications() {
    await run(
      () =>
        api("/api/admin/workspace/semantic-catalog/health-notifications/dispatch", {
          method: "POST",
          csrf,
          body: {},
        }),
      "待处理健康通知已尝试发送",
    );
  }

  if (!catalog) {
    return <p className="maintenance-subtle">{error || "正在读取数据连接…"}</p>;
  }

  const view = buildSemanticCatalogView(catalog);
  const currentRevision = catalog.revision;
  if (mode === "connection") {
    const watermarkAssets = catalog.assets.filter(
      (asset) =>
        asset.connection_id === catalog.connection.connection_id &&
        asset.eligible_for_agent &&
        asset.object_type === "view",
    );
    const watermarkAsset = watermarkAssets.find((asset) => asset.name === watermarkView);
    const watermarkColumns = (watermarkAsset?.columns || []).filter(
      (column) =>
        column.exposed &&
        (/date|time/i.test(column.data_type) ||
          ["occurred_at", "business_date", "attributed_date", "attributed_period"].includes(column.name)),
    );
    return (
      <><section className="maintenance-band semantic-catalog">
        <h3>
          <Database size={18} /> 业务数据连接
          <span className="maintenance-subtle">{view.connectionLabel}</span>
        </h3>
        <dl className="maintenance-facts">
          <div>
            <dt>连接名称</dt>
            <dd>{catalog.connection.name}</dd>
          </div>
          <div>
            <dt>数据库</dt>
            <dd>{catalog.connection.database_name}</dd>
          </div>
          <div>
            <dt>权限</dt>
            <dd>{catalog.connection.readonly ? "只读" : "读写"}</dd>
          </div>
          <div>
            <dt>最后测试</dt>
            <dd>{businessTime(catalog.connection.last_tested_at)}</dd>
          </div>
          <div>
            <dt>引擎版本</dt>
            <dd>{catalog.connection.engine_version || "未测试"}</dd>
          </div>
          <div>
            <dt>SSL</dt>
            <dd>{catalog.connection.connector === "postgres" ? catalog.connection.sslmode || "prefer" : "不适用"}</dd>
          </div>
          <div>
            <dt>数据更新至</dt>
            <dd>
              {catalog.semantic_model.freshness?.value
              || catalog.connection.watermark_value
              || "未配置或暂无可用时间字段"}
            </dd>
          </div>
          <div>
            <dt>水位检查</dt>
            <dd>
              {businessTime(
                catalog.semantic_model.freshness?.checked_at
                || catalog.connection.watermark_checked_at,
              )}
            </dd>
          </div>
        </dl>
        {catalog.health && (
          <div className="semantic-release-impact">
            <h4>连接健康</h4>
            <p className={catalog.health.summary.issues ? "maintenance-error" : "maintenance-subtle"}>
              {catalog.health.summary.enabled_connections}/{catalog.health.summary.connections} 个已启用连接，
              {catalog.health.summary.issues} 个待处理问题，{catalog.health.summary.scope_rules} 条范围规则；
              {catalog.health.scheduler_interval_seconds
                ? `定时检查每 ${catalog.health.scheduler_interval_seconds} 秒`
                : "定时检查未启用"}。
            </p>
            {catalog.health.notifications && (
              <p className="maintenance-subtle">
                外部通知：待发送 {catalog.health.notifications.pending}，失败 {catalog.health.notifications.failed}，
                已发送 {catalog.health.notifications.sent}，跳过 {catalog.health.notifications.skipped}。
              </p>
            )}
            <details className="maintenance-advanced">
              <summary>超时与升级策略</summary>
              <div className="maintenance-form-grid">
                <label>超时小时<input type="number" min={1} max={720} value={healthOverdueHours} onChange={(event) => setHealthOverdueHours(Number(event.target.value))} /></label>
                <label>升级小时<input type="number" min={1} max={720} value={healthEscalationHours} onChange={(event) => setHealthEscalationHours(Number(event.target.value))} /></label>
                <label>通知渠道<select value={healthChannel} onChange={(event) => setHealthChannel(event.target.value as "in_app" | "webhook" | "email")}>
                  <option value="in_app">仅应用内</option><option value="webhook">Webhook</option><option value="email">邮件</option>
                </select></label>
                {healthChannel === "webhook" && <label>Webhook 格式<select value={healthFormat} onChange={(event) => setHealthFormat(event.target.value as "generic" | "wecom" | "dingtalk")}>
                  <option value="generic">通用 JSON</option><option value="wecom">企业微信</option><option value="dingtalk">钉钉</option>
                </select></label>}
              </div>
              {healthChannel === "webhook" && !catalog.health.policy?.webhook_configured && (
                <p className="maintenance-error" role="alert">服务端未配置 AIYYKF_HEALTH_WEBHOOK_URL，通知会标记为跳过。</p>
              )}
              {healthChannel === "email" && !catalog.health.policy?.email_configured && (
                <p className="maintenance-error" role="alert">服务端未配置 SMTP 和收件地址，通知会标记为跳过。</p>
              )}
              <div className="maintenance-toolbar">
                <button type="button" className="maintenance-secondary" disabled={busy} onClick={() => void saveHealthPolicy()}>保存健康策略</button>
                {healthChannel !== "in_app" && (catalog.health.notifications?.pending || 0) + (catalog.health.notifications?.failed || 0) > 0 && (
                  <button type="button" className="maintenance-secondary" disabled={busy} onClick={() => void dispatchHealthNotifications()}>发送待处理通知</button>
                )}
              </div>
            </details>
            {catalog.health.issues.map((issue) => (
              <div
                key={issue.issue_id || `${issue.connection_id}-${issue.kind}`}
                className={`semantic-health-issue${issue.overdue ? " maintenance-error" : ""}`}
              >
                <span>
                  {issue.name}：{issue.message}
                  {issue.changed?.length ? `（${issue.changed.join("、")}）` : ""}
                  {issue.assignee ? ` · 处理人 ${issue.assignee}` : ""}
                  {issue.overdue ? " · 已超时（高优先）" : ""}
                  {issue.escalated ? " · 已升级" : ""}
                  {issue.events?.[0]
                    ? ` · 最近事件 ${issue.events[0].action}${issue.events[0].actor ? ` by ${issue.events[0].actor}` : ""}`
                    : ""}
                </span>
                {issue.issue_id && (
                  <span>
                    {issue.status !== "acknowledged" && (
                      <button className="maintenance-text" disabled={busy} onClick={() => void updateHealthIssue(issue.issue_id!, "acknowledged")}>认领</button>
                    )}
                    <button className="maintenance-text" disabled={busy} onClick={() => void updateHealthIssue(issue.issue_id!, "resolved")}>关闭</button>
                  </span>
                )}
              </div>
            ))}
          </div>
        )}
        <div className="maintenance-form-grid">
          <label>
            数据更新至来源
            <select
              aria-label="数据更新至来源"
              value={watermarkView}
              disabled={busy || watermarkAssets.length === 0}
              onChange={(event) => {
                setWatermarkView(event.target.value);
                setWatermarkColumn("");
              }}
            >
              <option value="">未配置</option>
              {watermarkAssets.map((asset) => (
                <option key={asset.asset_id} value={asset.name}>{asset.name}</option>
              ))}
            </select>
          </label>
          <label>
            业务时间字段
            <select
              aria-label="业务时间字段"
              value={watermarkColumn}
              disabled={busy || !watermarkAsset}
              onChange={(event) => setWatermarkColumn(event.target.value)}
            >
              <option value="">未配置</option>
              {watermarkColumns.map((column) => (
                <option key={column.name} value={column.name}>{column.name}</option>
              ))}
            </select>
          </label>
        </div>
        <div className="maintenance-toolbar">
          <button
            type="button"
            className="maintenance-secondary"
            disabled={busy || !watermarkView || !watermarkColumn}
            onClick={() => void saveWatermark()}
          >
            <Save size={16} /> 保存数据新鲜度
          </button>
          <button
            type="button"
            className="maintenance-text"
            disabled={busy || !catalog.connection.watermark}
            onClick={() => void saveWatermark(true)}
          >
            清除新鲜度配置
          </button>
        </div>
        {watermarkAssets.length === 0 && (
          <p className="maintenance-subtle">请先在“数据与指标”中同步并开放 DM 视图，再配置数据水位。</p>
        )}
        <p className="maintenance-subtle">
          表、视图和指标范围在“数据与指标”中维护。经营分析只能使用通过校验并发布的 DM 视图；数据水位只用于显示“更新至”，不参与口径计算。
        </p>
        {notice && <p role="status">{notice}</p>}
        {error && <p role="alert" className="maintenance-error">{error}</p>}
        <footer className="semantic-actions">
          <button
            type="button"
            className="maintenance-secondary"
            disabled={busy}
            onClick={() =>
              void run(
                () =>
                  api<{ok: boolean; error?: string}>(
                    `/api/admin/workspace/data-connections/${catalog.connection.connection_id}/test`,
                    { method: "POST", csrf, body: {} },
                  ).then(result => { if (!result.ok) throw new Error(result.error || "连接测试失败，请检查数据文件"); }),
                "连接测试通过",
              )
            }
          >
            <ShieldCheck size={16} /> 测试只读连接
          </button>
          <button
            type="button"
            className="maintenance-secondary"
            disabled={busy}
            onClick={() =>
              void run(
                () =>
                  api(
                    `/api/admin/workspace/data-connections/${catalog.connection.connection_id}/discover`,
                    { method: "POST", csrf, body: {} },
                  ),
                "表、视图和字段已同步",
              )
            }
          >
            <RefreshCw size={16} /> 同步数据结构
          </button>
        </footer>
        <div className="maintenance-table-wrap semantic-connections">
          <table><caption className="sr-only">数据连接</caption>
            <thead><tr><th>名称</th><th>类型</th><th>数据库 / Schema</th><th>对象</th><th>数据更新至</th><th>状态</th><th>操作</th></tr></thead>
            <tbody>{(catalog.connections || [catalog.connection]).map(item => <tr key={item.connection_id}>
              <td>{item.name}</td><td title={item.engine_version || undefined}>{item.connector}{item.engine_version ? ` ${item.engine_version}` : ""}</td>
              <td>{item.database_name}{item.schema_name ? ` / ${item.schema_name}` : ""}</td>
              <td>{catalog.assets.filter(asset => asset.connection_id === item.connection_id).length}</td>
              <td>{item.watermark_value || "未配置"}</td>
              <td title={item.last_error || undefined}>{item.enabled === false ? "已停用" : item.status === "connected" ? "已连接" : item.status === "untested" ? "未测试" : "异常"}</td>
              <td><button className="maintenance-text" disabled={busy} onClick={() => setConnectionDetail(item)}>详情</button>
              <button className="maintenance-text" disabled={busy} onClick={() => void run(() =>
                api<{ok: boolean; error?: string}>(`/api/admin/workspace/data-connections/${item.connection_id}/test`, {
                  method: "POST", csrf, body: {},
                }).then(result => { if (!result.ok) throw new Error(result.error || "连接测试失败"); }),
                `${item.name} 连接测试通过`)}>测试</button>
              <button className="maintenance-text" disabled={busy} onClick={() => void run(() =>
                api(`/api/admin/workspace/data-connections/${item.connection_id}/discover`, {
                  method: "POST", csrf, body: {},
                }), `${item.name} 数据结构已同步`)}>发现结构</button>
              <button className="maintenance-text" disabled={busy} onClick={() => void inspectConnection(item.connection_id)}>影响</button></td>
            </tr>)}</tbody>
          </table>
        </div>
        <div className="maintenance-toolbar"><button onClick={() => setAddConnection(true)}>新增数据库连接</button></div>
      </section>
      <MaintenanceDialog
        title={`连接详情 · ${connectionDetail?.name || ""}`}
        open={Boolean(connectionDetail)}
        close={() => setConnectionDetail(null)}
      >
        {connectionDetail && (
          <>
            <dl className="maintenance-facts">
              <div><dt>类型</dt><dd>{connectionDetail.connector}{connectionDetail.engine_version ? ` ${connectionDetail.engine_version}` : ""}</dd></div>
              <div><dt>数据库 / Schema</dt><dd>{connectionDetail.database_name}{connectionDetail.schema_name ? ` / ${connectionDetail.schema_name}` : ""}</dd></div>
              <div><dt>权限</dt><dd>{connectionDetail.readonly ? "只读" : "读写"}</dd></div>
              <div><dt>密钥</dt><dd>{connectionDetail.connector === "sqlite" ? "内置" : connectionDetail.secret_configured ? "已配置服务端引用" : "未配置"}</dd></div>
              <div><dt>数据对象</dt><dd>{catalog.assets.filter(asset => asset.connection_id === connectionDetail.connection_id).length}</dd></div>
              <div><dt>数据更新至</dt><dd>{connectionDetail.watermark_value || "未配置或暂无可用时间字段"}</dd></div>
              <div><dt>最后测试</dt><dd>{businessTime(connectionDetail.last_tested_at)}</dd></div>
              <div><dt>最近错误</dt><dd>{connectionDetail.last_error || "无"}</dd></div>
            </dl>
            {connectionDetail.watermark && (
              <p className="maintenance-subtle">
                新鲜度来源：{connectionDetail.watermark.view}.{connectionDetail.watermark.column}
              </p>
            )}
            <footer>
              <button
                type="button"
                className="maintenance-secondary"
                onClick={() => void inspectConnection(connectionDetail.connection_id)}
              >
                查看引用影响
              </button>
              <button type="button" className="maintenance-secondary" onClick={() => setConnectionDetail(null)}>
                关闭
              </button>
            </footer>
          </>
        )}
      </MaintenanceDialog>
      <MaintenanceDialog title="新增数据库连接" open={addConnection} close={() => setAddConnection(false)}>
        <form onSubmit={event => { event.preventDefault(); void run(() => api("/api/admin/workspace/data-connections", {
          method: "POST", csrf, body: { ...connectionDraft },
        }), "数据库连接已保存，请先测试并发现结构").then(() => setAddConnection(false)); }}>
          <div className="maintenance-form-grid">
            <label>数据库类型<select value={connectionDraft.connector} onChange={e => {
              const connector = e.target.value as "postgres" | "mysql" | "doris";
              setConnectionDraft({
                ...connectionDraft,
                connector,
                schema_name: connector === "postgres" ? "public" : connectionDraft.database_name,
                secret_ref: connector === "postgres"
                  ? "AIYYKF_POSTGRES_DSN"
                  : connector === "mysql" ? "AIYYKF_MYSQL_DSN" : "AIYYKF_DORIS_DSN",
              });
            }}>
              <option value="postgres">PostgreSQL</option>
              <option value="mysql">MySQL</option>
              <option value="doris">Apache Doris</option>
            </select></label>
            <label>连接名称<input required value={connectionDraft.name} onChange={e => setConnectionDraft({ ...connectionDraft, name: e.target.value })} /></label>
            <label>数据库名称<input required value={connectionDraft.database_name} onChange={e => setConnectionDraft({ ...connectionDraft, database_name: e.target.value })} /></label>
            <label>Schema / 数据库<input required value={connectionDraft.schema_name} onChange={e => setConnectionDraft({ ...connectionDraft, schema_name: e.target.value })} /></label>
            <label>服务端密钥引用<input required value={connectionDraft.secret_ref} onChange={e => setConnectionDraft({ ...connectionDraft, secret_ref: e.target.value })} /></label>
            {connectionDraft.connector === "postgres" && (
              <label>SSL 模式<select value={connectionDraft.sslmode} onChange={e => setConnectionDraft({ ...connectionDraft, sslmode: e.target.value })}>
                <option value="disable">disable</option>
                <option value="prefer">prefer</option>
                <option value="require">require</option>
                <option value="verify-ca">verify-ca</option>
                <option value="verify-full">verify-full</option>
              </select></label>
            )}
          </div>
          <p className="maintenance-subtle">
            这里只保存环境变量名，不保存或回显数据库密码。PostgreSQL 使用 postgres:// 连接串；
            MySQL/Doris 使用 mysql://user:password@host:3306/database。服务端需配置该变量后才能连接。
          </p>
          <footer><button disabled={busy}>保存连接</button><button type="button" className="maintenance-secondary" onClick={() => setAddConnection(false)}>取消</button></footer>
        </form>
      </MaintenanceDialog>
      <MaintenanceDialog
        title={`连接影响 · ${connectionImpact?.name || ""}`}
        open={Boolean(connectionImpact)}
        close={() => setConnectionImpact(null)}
      >
        {connectionImpact && (
          <>
            <dl className="maintenance-facts">
              <div><dt>当前状态</dt><dd>{connectionImpact.enabled ? "已启用" : "已停用"}</dd></div>
              <div><dt>引用模型</dt><dd>{connectionImpact.models.length}</dd></div>
              <div><dt>历史发布</dt><dd>{connectionImpact.releases.length}</dd></div>
              <div><dt>受影响会话</dt><dd>{connectionImpact.impacted_sessions}</dd></div>
            </dl>
            <p className="maintenance-subtle">{connectionImpact.summary}</p>
            {connectionImpact.models.length > 0 && (
              <p>使用中的模型：{connectionImpact.models.map((model) => model.name).join("、")}</p>
            )}
            <footer>
              <button
                type="button"
                className="maintenance-secondary"
                disabled={busy || (connectionImpact.enabled && !connectionImpact.can_disable)}
                onClick={() => void toggleConnection(!connectionImpact.enabled)}
              >
                {connectionImpact.enabled ? "停用连接" : "启用连接"}
              </button>
              {connectionImpact.can_delete && (
                <button type="button" className="maintenance-text" disabled={busy} onClick={() => void removeConnection()}>
                  删除连接
                </button>
              )}
              <button type="button" className="maintenance-secondary" onClick={() => setConnectionImpact(null)}>关闭</button>
            </footer>
          </>
        )}
      </MaintenanceDialog>
      </>
    );
  }

  async function updateAsset(name: string, exposed: boolean) {
    await run(
      () =>
        api(`/api/admin/workspace/semantic-catalog/assets/${name}`, {
          method: "PATCH",
          csrf,
          body: { exposed, expected_revision: currentRevision },
        }),
      `${name} 已保存为草稿，发布后生效`,
    );
  }

  async function updateSensitivity(asset: string, column: string, level: number, masking = true) {
    await run(
      () =>
        api(
          `/api/admin/workspace/semantic-catalog/assets/${asset}/columns/${column}/sensitivity`,
          {
            method: "PATCH",
            csrf,
            body: { level, masking, expected_revision: currentRevision },
          },
        ),
      level > 0 ? `${column} 已标记为敏感字段并停止开放` : `${column} 已恢复为普通字段`,
    );
  }

  function openAssetMeta(asset: SemanticAsset) {
    setMetaEditor({ asset });
    setMetaDraft({
      display_name: asset.display_name || "",
      description: asset.description || "",
      grain: asset.grain || "",
      semantic_role: "",
      unit: "",
    });
  }

  function openColumnMeta(
    asset: SemanticAsset,
    column: NonNullable<SemanticAsset["columns"]>[number],
  ) {
    setMetaEditor({ asset, column });
    setMetaDraft({
      display_name: column.display_name || "",
      description: column.description || "",
      grain: "",
      semantic_role: column.semantic_role || "",
      unit: column.unit || "",
    });
  }

  async function saveMetadata() {
    if (!metaEditor) return;
    const { asset, column } = metaEditor;
    const body = column
      ? {
          display_name: metaDraft.display_name,
          description: metaDraft.description,
          semantic_role: metaDraft.semantic_role,
          unit: metaDraft.unit,
          expected_revision: currentRevision,
        }
      : {
          display_name: metaDraft.display_name,
          description: metaDraft.description,
          grain: metaDraft.grain,
          expected_revision: currentRevision,
        };
    await run(
      () =>
        api(
          column
            ? `/api/admin/workspace/semantic-catalog/assets/${asset.name}/columns/${column.name}`
            : `/api/admin/workspace/semantic-catalog/assets/${asset.name}`,
          { method: "PATCH", csrf, body },
        ),
      column ? `${column.name} 元数据已保存` : `${asset.name} 元数据已保存`,
    );
    setMetaEditor(null);
  }

  async function updateField(field: SemanticField) {
    await run(
      () =>
        api(`/api/admin/workspace/semantic-catalog/fields/${field.field_key}`, {
          method: "PATCH",
          csrf,
          body: {
            display_name: displayNames[field.field_key] || field.display_name,
            enabled: field.enabled,
            expected_revision: currentRevision,
          },
        }),
      `${field.display_name} 已保存为草稿`,
    );
  }

  async function toggleField(field: SemanticField) {
    await run(
      () =>
        api(`/api/admin/workspace/semantic-catalog/fields/${field.field_key}`, {
          method: "PATCH",
          csrf,
          body: {
            enabled: !field.enabled,
            expected_revision: currentRevision,
          },
        }),
      `${field.display_name} 已${field.enabled ? "停用" : "启用"}`,
    );
  }

  const scopedAssets = catalog.assets.filter(asset =>
    !asset.connection_id || asset.connection_id === (catalog.semantic_model.connection_id || "local-demo"));
  const search = assetSearch.trim().toLowerCase();
  const displayAssets = (showTechnical
    ? scopedAssets
    : scopedAssets.filter((asset) => asset.eligible_for_agent)
  ).filter((asset) => {
    if (!search) return true;
    const values = [
      asset.name,
      asset.display_name,
      asset.description,
      ...(asset.columns || []).flatMap((column) => [
        column.name,
        column.display_name,
        column.description,
      ]),
    ];
    return values.some((value) => String(value || "").toLowerCase().includes(search));
  });
  const connectionOptions = (catalog.connections || [catalog.connection]).filter(item =>
    item.enabled !== false && item.status === "connected" && catalog.assets.some(asset => asset.connection_id === item.connection_id && asset.name === "dm_cash"));

  return (
    <div className="semantic-catalog">
      <div className="semantic-summary">
        <div><strong>{view.exposedViews}</strong><span>已开放数据对象</span></div>
        <div><strong>{view.metricsCount}</strong><span>可用指标</span></div>
        <div><strong>{view.dimensionsCount}</strong><span>可用维度</span></div>
        <div>
          <strong>{view.annotationCoverage}%</strong>
          <span>字段注释覆盖 {view.annotatedColumns}/{view.totalColumns}</span>
        </div>
        <div><strong>{catalog.release ? "已发布" : "草稿"}</strong><span>{view.releaseLabel}</span></div>
      </div>
      {mode === "model" && onOpenVersions && (
        <div className="maintenance-toolbar">
          <button type="button" className="maintenance-secondary" onClick={onOpenVersions}>
            <RefreshCw size={15} /> 更新与版本
          </button>
        </div>
      )}
      <div className="maintenance-tabs" role="tablist" aria-label="语义模型配置">
        <button role="tab" aria-selected={tab === "scope"} onClick={() => setTab("scope")}>1. 数据范围</button>
        <button role="tab" aria-selected={tab === "fields"} onClick={() => setTab("fields")}>2. 指标与维度</button>
        <button role="tab" aria-selected={tab === "publish"} onClick={() => setTab("publish")}>3. 校验发布</button>
      </div>
      {notice && <p role="status">{notice}</p>}
      {error && <p role="alert" className="maintenance-error">{error}</p>}
      {tab === "scope" && (
        <section className="maintenance-band">
          <h3>选择 Agent 可用数据</h3>
          <label className="maintenance-inline-field">模型数据连接<select value={catalog.semantic_model.connection_id || "local-demo"}
            disabled={busy} onChange={e => void run(() => api("/api/admin/workspace/semantic-catalog/connection", {
              method: "PATCH", csrf, body: { connection_id: e.target.value, expected_revision: currentRevision },
            }), "数据连接已切换为草稿，校验发布后生效")}>
            {connectionOptions.map(item => <option key={item.connection_id} value={item.connection_id}>{item.name} · {item.connector}</option>)}
          </select></label>
          <label className="maintenance-inline-field">数据权限字段<select value={scopeField}
            disabled={busy} onChange={e => {
              setScopeField(e.target.value);
              void run(() => api("/api/admin/workspace/semantic-catalog/scope", {
                method: "PATCH", csrf,
                body: { field_key: e.target.value, expected_revision: currentRevision },
              }), "数据权限字段已保存为草稿，发布后生效");
            }}>
            {catalog.semantic_model.fields
              .filter((field) => field.kind === "dimension" && field.enabled)
              .map((field) => <option key={field.field_key} value={field.field_key}>{field.display_name}</option>)}
          </select></label>
          <details className="maintenance-advanced">
            <summary>范围值映射（高级）</summary>
            <p className="maintenance-subtle">
              每行格式为“账号范围值=权限维度:字段值”，例如 CN-EAST=region:CN-EAST。同一账号范围内的字段按 AND、同一字段的值按 OR 组合；多个账号范围分别授权，按 OR 组合。未匹配规则会拒绝查询。
            </p>
            <textarea
              aria-label="范围值映射"
              rows={5}
              value={scopeRuleText}
              onChange={(event) => setScopeRuleText(event.target.value)}
              placeholder="CN-EAST=branch:B01&#10;CN-WEST=branch:B02"
            />
            <div className="maintenance-toolbar">
              <button type="button" className="maintenance-secondary" disabled={busy} onClick={() => void saveScopeRules()}>
                保存范围映射
              </button>
            </div>
          </details>
          <div className="maintenance-toolbar">
            <button className="maintenance-secondary" type="button" disabled={busy} onClick={() => void checkSource()}>
              <SearchCheck size={16} /> 检查来源结构
            </button>
          </div>
          {sourceCheck && (
            <p role="status" className={sourceCheck.ok ? undefined : "maintenance-error"}>
              {sourceCheckSummary(sourceCheck)}
            </p>
          )}
          {!sourceCheck && catalog.source_check && (
            <p className={catalog.source_check.ok ? "maintenance-subtle" : "maintenance-error"}>
              上次检查 {businessTime(catalog.source_check.checked_at)}：
              {sourceCheckSummary(catalog.source_check)}
            </p>
          )}
          <p className="maintenance-subtle">DM 视图可以开放给经营分析；普通表先显示为技术对象，不能绕过语义层直接查询。</p>
          <label className="maintenance-inline-field">
            搜索数据表或字段
            <input
              aria-label="搜索数据表或字段"
              value={assetSearch}
              onChange={(event) => setAssetSearch(event.target.value)}
              placeholder="输入中文名、英文名或注释"
            />
          </label>
          <label className="maintenance-enabled">
            <input
              type="checkbox"
              checked={showTechnical}
              onChange={(event) => setShowTechnical(event.target.checked)}
            />
            显示技术对象（普通表 / 维表）
          </label>
          <div className="maintenance-table-wrap">
            <table>
              <caption className="sr-only">数据对象与 Agent 使用范围</caption>
              <thead><tr><th scope="col">对象</th><th scope="col">类型</th><th scope="col">字段</th><th scope="col">Agent 范围</th><th scope="col">操作</th></tr></thead>
              <tbody>
                {displayAssets.map((asset) => (
                  <tr key={asset.asset_id}>
                    <td>
                      <strong>{asset.display_name || asset.name}</strong>
                      <div className="maintenance-subtle">
                        <code>{asset.name}</code>
                        {asset.description ? ` · ${asset.description}` : ""}
                      </div>
                      {asset.eligible_for_agent && <details className="semantic-columns">
                      <summary>选择字段</summary>
                      {asset.columns?.map(column => <div className="semantic-column-row" key={column.name}>
                        <label><input type="checkbox"
                          aria-label={`${asset.name}.${column.name}`}
                          checked={column.exposed}
                          disabled={busy || (column.pii_level || 0) > 0}
                          onChange={e => void run(() => api(`/api/admin/workspace/semantic-catalog/assets/${asset.name}/columns/${column.name}`, {
                            method: "PATCH", csrf, body: { exposed: e.target.checked, expected_revision: currentRevision },
                          }), "字段范围已保存为草稿，发布后生效")} />
                          <span title={column.description || column.physical_comment || column.name}>
                            {column.display_name || column.name}
                            {column.display_name && column.display_name !== column.name ? `（${column.name}）` : ""}
                          </span>
                        </label>
                        <select
                          aria-label={`${asset.name}.${column.name}敏感级别`}
                          value={column.pii_level || 0}
                          disabled={busy}
                          onChange={e => void updateSensitivity(asset.name, column.name, Number(e.target.value), column.pii_masking !== false)}
                        >
                          <option value={0}>普通</option>
                          <option value={1}>敏感</option>
                          <option value={2}>高敏</option>
                        </select>
                        {(column.pii_level || 0) > 0 && (
                          <label>
                            <input
                              type="checkbox"
                              aria-label={`${asset.name}.${column.name}脱敏`}
                              checked={column.pii_masking !== false}
                              disabled={busy}
                              onChange={e => void updateSensitivity(asset.name, column.name, column.pii_level || 1, e.target.checked)}
                            />脱敏
                          </label>
                        )}
                        <button
                          className="maintenance-text"
                          type="button"
                          disabled={busy}
                          onClick={() => openColumnMeta(asset, column)}
                        >
                          元数据
                        </button>
                      </div>)}
                    </details>}</td>
                    <td>{asset.object_type === "view" ? "视图" : "表"}</td>
                    <td>{asset.column_count}</td>
                    <td>{asset.eligible_for_agent ? (asset.exposed ? "可用" : "未开放") : "需先建模"}</td>
                    <td>
                      <button
                        className="maintenance-text"
                        type="button"
                        disabled={busy}
                        onClick={() => openAssetMeta(asset)}
                      >
                        编辑元数据
                      </button>
                      {asset.eligible_for_agent ? (
                        <button className="maintenance-text" disabled={busy} onClick={() => void updateAsset(asset.name, !asset.exposed)}>
                          {asset.exposed ? "停止使用" : "开放使用"}
                        </button>
                      ) : <span className="maintenance-subtle">受控视图</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      {tab === "fields" && (
        <section className="maintenance-band">
          <h3>指标与维度</h3>
          <p className="maintenance-subtle">用字段、计算方式与事件条件定义指标；保存草稿后，核对校验结果再发布。</p>
          <div className="maintenance-toolbar"><button onClick={() => setEditor({ kind: "metric", field: null })}>新增指标</button>
            <button className="maintenance-secondary" onClick={() => setEditor({ kind: "dimension", field: null })}>新增维度</button></div>
          {(["metric", "dimension"] as const).map((kind) => (
            <div key={kind} className="semantic-field-group">
              <h4>{kind === "metric" ? "指标" : "维度"}</h4>
              {catalog.semantic_model.fields.filter((field) => field.kind === kind).map((field) => (
                <div className="semantic-field-row" key={field.field_id}>
                  <label>
                    <input
                      type="checkbox"
                      checked={field.enabled}
                      aria-label={`启用${field.display_name}`}
                      disabled={busy}
                      onChange={() => void toggleField(field)}
                    />
                    <span>{field.field_key}</span>
                  </label>
                  <input
                    aria-label={`${field.field_key}显示名称`}
                    value={displayNames[field.field_key] || ""}
                    onChange={(event) =>
                      setDisplayNames((current) => ({
                        ...current,
                        [field.field_key]: event.target.value,
                      }))
                    }
                  />
                  <code>{field.source_column || "派生"}</code>
                  <button className="maintenance-text" disabled={busy} onClick={() => void updateField(field)}>
                    <Save size={14} /> 保存
                  </button>
                  <button className="maintenance-text" disabled={busy} onClick={() => setEditor({ kind: field.kind, field })}>编辑定义</button>
                </div>
              ))}
            </div>
          ))}
        </section>
      )}
      {tab === "publish" && (
        <section className="maintenance-band semantic-publish">
          <h3>校验与发布</h3>
          <dl className="maintenance-facts">
            <div><dt>当前版本</dt><dd>revision {catalog.revision}</dd></div>
            <div><dt>活动发布</dt><dd>{releaseImpact?.active_release_revision ? `revision ${releaseImpact.active_release_revision}` : "尚未发布"}</dd></div>
            <div><dt>发布状态</dt><dd>{view.releaseLabel}</dd></div>
            <div><dt>校验结果</dt><dd>{view.validationMessage}</dd></div>
            <div><dt>运行时</dt><dd>{catalog.runtime_installed ? "已装载" : "尚未发布"}</dd></div>
          </dl>
          <div className="semantic-release-impact">
            <h4>本次发布影响</h4>
            {!releaseImpact && <p className="maintenance-subtle">正在计算发布差异…</p>}
            {releaseImpact && (
              <ul>
                {releaseImpactLines(releaseImpact).map((line) => <li key={line}>{line}</li>)}
              </ul>
            )}
          </div>
          <details className="semantic-dependencies">
            <summary>发布依赖详情</summary>
            {releaseImpact && <ul>{releaseDependencyLines(releaseImpact).map((line) => <li key={line}>{line}</li>)}</ul>}
            {!!releaseImpact?.recent_releases?.length && (
              <div className="maintenance-table-wrap">
                <table>
                  <caption className="sr-only">最近语义发布</caption>
                  <thead><tr><th scope="col">版本</th><th scope="col">发布</th><th scope="col">状态</th><th scope="col">依赖</th><th scope="col">时间</th></tr></thead>
                  <tbody>{releaseImpact.recent_releases.map((item) => <tr key={item.release_id}>
                    <td>revision {item.model_revision}</td>
                    <td><code>{item.release_id}</code></td>
                    <td>{item.state}</td>
                    <td>{item.metrics} 指标 · {item.views} 视图</td>
                    <td>{businessTime(item.published_at)}</td>
                  </tr>)}</tbody>
                </table>
              </div>
            )}
          </details>
          <p className="maintenance-subtle">发布后，经营分析和直接查询使用相同定义。旧会话保留快照，定义变化后需重新查询才能查看或导出数据。</p>
          <footer>
            <button
              disabled={busy || !view.canPublish}
              onClick={() =>
                void run(
                  () =>
                    api("/api/admin/workspace/semantic-catalog/publish", {
                      method: "POST",
                      csrf,
                      body: { expected_revision: catalog.revision },
                    }),
                  "语义模型已发布，经营分析将使用新版本",
                )
              }
            >
              {catalog.release ? <CheckCircle2 size={16} /> : <Send size={16} />}
              发布语义版本
            </button>
            <button
              type="button"
              className="maintenance-secondary"
              disabled={busy || !catalog.release?.previous_release_id || !releaseImpact?.active_release_id}
              onClick={() => void rollbackRelease()}
            >
              回滚到上一发布
            </button>
          </footer>
        </section>
      )}
      <MaintenanceDialog
        title={
          metaEditor?.column
            ? `字段元数据 · ${metaEditor.asset.name}.${metaEditor.column.name}`
            : `对象元数据 · ${metaEditor?.asset.name || ""}`
        }
        open={Boolean(metaEditor)}
        close={() => setMetaEditor(null)}
      >
        {metaEditor && (
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void saveMetadata();
            }}
          >
            <div className="maintenance-form-grid">
              <label>
                中文名称
                <input
                  aria-label="元数据中文名称"
                  value={metaDraft.display_name}
                  onChange={(event) =>
                    setMetaDraft({ ...metaDraft, display_name: event.target.value })
                  }
                />
              </label>
              {metaEditor.column ? (
                <>
                  <label>
                    语义角色
                    <input
                      aria-label="元数据语义角色"
                      value={metaDraft.semantic_role}
                      placeholder="dimension / measure / time / key"
                      onChange={(event) =>
                        setMetaDraft({ ...metaDraft, semantic_role: event.target.value })
                      }
                    />
                  </label>
                  <label>
                    单位
                    <input
                      aria-label="元数据单位"
                      value={metaDraft.unit}
                      placeholder="cent / count / qty"
                      onChange={(event) =>
                        setMetaDraft({ ...metaDraft, unit: event.target.value })
                      }
                    />
                  </label>
                </>
              ) : (
                <label>
                  粒度
                  <input
                    aria-label="元数据粒度"
                    value={metaDraft.grain}
                    placeholder="例如：日 × 区域 × 渠道"
                    onChange={(event) =>
                      setMetaDraft({ ...metaDraft, grain: event.target.value })
                    }
                  />
                </label>
              )}
            </div>
            <label className="maintenance-full-label">
              描述
              <textarea
                aria-label="元数据描述"
                rows={4}
                value={metaDraft.description}
                onChange={(event) =>
                  setMetaDraft({ ...metaDraft, description: event.target.value })
                }
              />
            </label>
            <footer>
              <button disabled={busy}>{busy ? "正在保存…" : "保存元数据"}</button>
              <button
                type="button"
                className="maintenance-secondary"
                onClick={() => setMetaEditor(null)}
              >
                取消
              </button>
            </footer>
          </form>
        )}
      </MaintenanceDialog>
      {editor && <SemanticFieldEditor key={editor.field?.field_id || editor.kind} catalog={catalog}
        field={editor.field} kind={editor.kind} csrf={csrf} close={() => setEditor(null)} saved={load} />}
    </div>
  );
}
