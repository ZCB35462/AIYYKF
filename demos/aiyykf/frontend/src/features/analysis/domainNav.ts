// T41 主题域导航：先选业务域，再问数。
//
// 这是「需求沟通时先划域」这个习惯的可编程版本。
// 后端 `/api/analysis/semantic/domains` 已经把目录按主题域组织好，
// 这里只做展示与选择，不做任何口径解释。

export interface DomainMetric {
  metric_id: string;
  name: string;
  unit: string;
  grain: string;
  formula: string;
  business_definition: string;
  owner: string;
  steward: string;
  caliber: {
    definition: string;
    includes: string[];
    excludes: string[];
    unit: string;
    grain_note: string;
    dedup_rule: string;
  } | null;
  lineage: {
    source_tables: string[];
    fact_table: string;
    serving_table: string;
  } | null;
  upstream_systems: string[];
  refresh: string;
}

export interface SubjectDomain {
  domain: string;
  owner: string;
  steward: string;
  metric_count: number;
  metrics: DomainMetric[];
}

export interface DomainIndex {
  version: string;
  domains: SubjectDomain[];
  metric_count: number;
}

/** 某个域里的指标编号。 */
export function domainMetricIds(domain: SubjectDomain): string[] {
  return (domain.metrics || []).map((m) => m.metric_id);
}

/** 一个指标出现在哪几个域（兼属指标会在多个域里）。 */
export function domainsOfMetric(
  index: DomainIndex,
  metricId: string
): SubjectDomain[] {
  return (index.domains || []).filter((d) => domainMetricIds(d).includes(metricId));
}

/** 按业务域聚合指标 —— 选一个域就带上这个域的全部指标。 */
export function metricsForDomain(index: DomainIndex, domain: string): string[] {
  const found = (index.domains || []).find((d) => d.domain === domain);
  return found ? domainMetricIds(found) : [];
}

/** 勾选切换指标（保持顺序，去重）。 */
export function toggleMetric(selected: string[], metricId: string): string[] {
  if (!metricId) return selected;
  return selected.includes(metricId)
    ? selected.filter((m) => m !== metricId)
    : [...selected, metricId];
}

/** 归口责任人展示：域级 owner 优先，回退到指标自己的 owner。 */
export function domainOwnerLabel(domain: SubjectDomain): string {
  return domain.owner || domain.steward || "未声明归口";
}

/** 域内指标按名称排序（目录顺序可能随 YAML 变化，界面上要稳定）。 */
export function sortedMetrics(domain: SubjectDomain): DomainMetric[] {
  return [...(domain.metrics || [])].sort((a, b) =>
    a.name.localeCompare(b.name, "zh-Hans-CN")
  );
}
