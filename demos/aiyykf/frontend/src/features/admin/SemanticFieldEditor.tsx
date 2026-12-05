import { useState } from "react";
import { api } from "../../app/api";
import { MaintenanceDialog } from "./MaintenancePage";
import type { SemanticCatalogPayload, SemanticDefinition, SemanticField } from "./semanticCatalogModel";

export function SemanticFieldEditor({ catalog, field, kind, csrf, close, saved }: {
  catalog: SemanticCatalogPayload; field: SemanticField | null; kind: "metric" | "dimension";
  csrf: string; close: () => void; saved: () => Promise<void>;
}) {
  const existing = field?.definition || {};
  const availableDimensions = (sourceName: string) => {
    const columns = new Set(catalog.assets.find(a => a.name === sourceName)?.columns?.map(c => c.name) || []);
    return catalog.semantic_model.fields.filter(f => f.kind === "dimension" && f.enabled &&
      Boolean(f.source_column && columns.has(f.source_column)));
  };
  const initialDefinition: SemanticDefinition = {
    source_view: "dm_cash", operator: "sum", source_column: "amount_cent", unit: "cent",
    supported_dimensions: availableDimensions("dm_cash").map(f => f.field_key),
    event_types: ["payment"], type: "string", ...existing,
    ...(kind === "dimension" ? { source_column: existing.column || "channel" } : {}),
  };
  if (initialDefinition.operator === "derived_subtract" || initialDefinition.operator === "derived_divide") {
    delete initialDefinition.source_view;
    delete initialDefinition.source_column;
    delete initialDefinition.unit;
    delete initialDefinition.event_types;
  }
  const [key, setKey] = useState(field?.field_key || "");
  const [name, setName] = useState(field?.display_name || "");
  const [description, setDescription] = useState(field?.description || "");
  const [definition, setDefinition] = useState<SemanticDefinition>(initialDefinition);
  const [aliases, setAliases] = useState((existing.aliases || []).join("、"));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const source = catalog.assets.find(a => a.name === definition.source_view);
  const update = (part: Partial<SemanticDefinition>) => setDefinition(d => ({ ...d, ...part }));
  const metric = kind === "metric";
  const derived = definition.operator === "derived_subtract" || definition.operator === "derived_divide";
  const cashView = definition.source_view === "dm_cash" || definition.source_view === "dm_cash_daily";
  const aggregateView = definition.source_view === "dm_cash_daily";
  const events = cashView
    ? [["payment", "成功支付"], ["refund", "成功退款"]]
    : [["receipt", "收货"], ["fulfillment", "履约发出"], ["return_receipt", "实物退回"], ["damage", "报损"]];

  async function submit() {
    setBusy(true); setError("");
    const value = { ...definition, aliases: aliases.split(/[、,，\n]/).map(s => s.trim()).filter(Boolean) };
    try {
      if (field) {
        const rest = { source_view: value.source_view, source_column: value.source_column,
          operator: value.operator, bases: value.bases, unit: value.unit, supported_dimensions: value.supported_dimensions,
          event_types: value.event_types, aliases: value.aliases };
        const edited = metric ? rest : { column: value.source_column, source_view: value.source_view, type: value.type };
        await api(`/api/admin/workspace/semantic-catalog/fields/${field.field_key}`, {
          method: "PATCH", csrf, body: { display_name: name, description, definition: edited, expected_revision: catalog.revision },
        });
      } else {
        const common = { expected_revision: catalog.revision, field_key: key, kind, display_name: name,
          description, source_view: value.source_view, source_column: value.source_column };
        await api("/api/admin/workspace/semantic-catalog/fields", { method: "POST", csrf,
          body: metric ? { ...common, operator: value.operator, unit: value.unit, event_types: value.event_types,
            supported_dimensions: value.supported_dimensions, aliases: value.aliases } : { ...common, type: value.type },
        });
      }
      await saved(); close();
    } catch (reason) { setError((reason as Error).message); }
    finally { setBusy(false); }
  }

  return <MaintenanceDialog title={`${field ? "编辑" : "新增"}${metric ? "指标" : "维度"}`} open close={close}>
    <form onSubmit={e => { e.preventDefault(); void submit(); }}>
      <div className="maintenance-form-grid">
        <label>业务名称<input required maxLength={200} value={name} onChange={e => setName(e.target.value)} /></label>
        <label>{metric ? "指标编号" : "维度标识"}<input required disabled={!!field} pattern={metric ? "M[0-9]{2}" : "[a-zA-Z_][a-zA-Z0-9_]{0,63}"}
          placeholder={metric ? "例如 M90" : "例如 sales_channel"} value={key} onChange={e => setKey(e.target.value)} /></label>
        {!derived && <>
          <label>来源视图<select value={definition.source_view} onChange={e => update({ source_view: e.target.value,
            source_column: metric
              ? (e.target.value === "dm_cash" ? "amount_cent" : e.target.value === "dm_cash_daily" ? "payment_amount_cent" : "qty")
              : (e.target.value === "dm_cash" || e.target.value === "dm_cash_daily" ? "channel" : "sku_id"),
            unit: metric ? (e.target.value === "dm_cash" || e.target.value === "dm_cash_daily" ? "cent" : "qty") : undefined,
            event_types: [],
            supported_dimensions: availableDimensions(e.target.value).map(f => f.field_key) })}>
            {catalog.assets.filter(a => a.eligible_for_agent && a.exposed).map(a => (
              <option key={a.name} value={a.name}>
                {a.display_name ? `${a.display_name}（${a.name}）` : a.name}
              </option>
            ))}
          </select></label>
          <label>来源字段<select value={definition.source_column} onChange={e => update({ source_column: e.target.value })}>
            {source?.columns?.filter(c => c.exposed).map(c => (
              <option key={c.name} value={c.name} title={c.description || c.physical_comment}>
                {c.display_name ? `${c.display_name}（${c.name}）` : c.name}
              </option>
            ))}
          </select></label>
          {definition.source_column && source?.columns?.find(c => c.name === definition.source_column)?.description && (
            <p className="maintenance-subtle maintenance-full-label">
              {source?.columns?.find(c => c.name === definition.source_column)?.description}
            </p>
          )}
        </>}
        {metric && !derived && <>
          <label>计算方式<select value={definition.operator} onChange={e => update({ operator: e.target.value })}>
            <option value="sum">求和</option><option value="count">计数</option><option value="distinct_by_key">去重计数</option>
          </select></label>
          <label>展示单位<select value={definition.unit} onChange={e => update({ unit: e.target.value })}>
            <option value="cent">金额（元，原始存储为分）</option><option value="count">笔 / 单</option><option value="qty">件</option><option value="人">人</option>
          </select></label>
          <label>同义词<input value={aliases} placeholder="用顿号分隔，例如：到账额、实收金额" onChange={e => setAliases(e.target.value)} /></label>
        </>}
        {!metric && <label>维度类型<select value={definition.type} onChange={e => update({ type: e.target.value })}>
          <option value="string">分类</option><option value="date">日期</option>
        </select></label>}
      </div>
      <label className="maintenance-full-label">业务说明<textarea rows={3} value={description} onChange={e => setDescription(e.target.value)} /></label>
      {metric && !derived && !aggregateView && <fieldset className="maintenance-checks"><legend>纳入事件（不选表示全部）</legend>
        {events.map(([value, label]) => <label key={value}><input type="checkbox" checked={definition.event_types?.includes(value) || false}
          onChange={e => update({ event_types: e.target.checked ? [...(definition.event_types || []), value] : definition.event_types?.filter(v => v !== value) })} />{label}</label>)}
      </fieldset>}
      {metric && <fieldset className="maintenance-checks"><legend>可用维度</legend>
        {availableDimensions(definition.source_view || "dm_cash").map(f => <label key={f.field_key}>
          <input type="checkbox" checked={definition.supported_dimensions?.includes(f.field_key) || false}
            onChange={e => update({ supported_dimensions: e.target.checked ? [...(definition.supported_dimensions || []), f.field_key] : definition.supported_dimensions?.filter(d => d !== f.field_key) })} />{f.display_name}</label>)}
      </fieldset>}
      {error && <p role="alert" className="maintenance-error">{error}</p>}
      <footer><button disabled={busy}>{busy ? "正在保存…" : "保存草稿"}</button><button type="button" className="maintenance-secondary" onClick={close}>取消</button></footer>
    </form>
  </MaintenanceDialog>;
}
