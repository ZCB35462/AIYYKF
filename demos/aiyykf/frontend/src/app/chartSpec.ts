// Normalized backend chart spec → ECharts option. The backend owns all
// numbers (cents); this layer only converts display units and label names.

import type { ChartSpec } from "./contracts";

const ACCENT = "#087f80";

export interface BarSeriesView {
  name: string;
  type: "bar";
  data: number[];
  itemStyle: { color: string; borderRadius: number[] };
  barMaxWidth: number;
  label: {
    show: boolean;
    position: "top";
    formatter: (params: { value: number }) => string;
  };
}

export interface BarOptionView {
  grid: {
    left: number;
    right: number;
    top: number;
    bottom: number;
    containLabel?: boolean;
  };
  tooltip: {
    trigger: "axis";
    valueFormatter: (v: number) => string;
  };
  legend?: { data: string[]; top: 0 };
  xAxis: { type: "category"; data: string[] };
  yAxis: { type: "value"; axisLabel: { formatter: string } };
  series: BarSeriesView[];
}

export function toEChartsOption(
  spec: ChartSpec,
  labels?: Record<string, string>
): BarOptionView {
  const toYuan = spec.unit === "cent" && spec.display_unit === "yuan";
  const factor = toYuan ? 1 / 100 : 1;
  const fmt = (v: number) => (toYuan ? `¥${v.toFixed(2)}` : String(v));
  const option: BarOptionView = {
    // containLabel：y 轴标签（如「10,000 元」）计入布局，不再被截断
    grid: { left: 8, right: 16, top: 32, bottom: 8, containLabel: true },
    tooltip: {
      trigger: "axis",
      valueFormatter: fmt,
    },
    xAxis: {
      type: "category",
      data: spec.categories.map((c) => labels?.[c] || c),
    },
    yAxis: {
      type: "value",
      axisLabel: { formatter: toYuan ? "{value} 元" : "{value}" },
    },
    series: spec.series.map((s) => ({
      name: s.name,
      type: "bar" as const,
      data: s.data.map((v) =>
        typeof v === "number" ? Math.round(v * factor * 100) / 100 : v
      ),
      itemStyle: { color: ACCENT, borderRadius: [4, 4, 0, 0] },
      barMaxWidth: 42,
      // series label formatter receives ECharts params (params.value)
      label: {
        show: true,
        position: "top" as const,
        formatter: (p: { value: number }) => fmt(p.value),
      },
    })),
  };
  if (spec.series.length > 1) {
    option.legend = { data: spec.series.map((s) => s.name), top: 0 };
  }
  return option;
}

// ---------------------------------------------------------------------------
// C03 图表规则（纯函数）：先过规则，再决定图形
// 1. 混合单位不混同一轴：同一数值轴上的 series 单位必须一致。
// 2. 负值不用饼图：饼图表达占比，负值无法占比化。
// ---------------------------------------------------------------------------

export interface UnitValueSeries {
  unit?: string;
  data: Array<number | null>;
}

export type ChartTypeRequest = "bar" | "pie" | "kpi";

export type ChartTypeDecision =
  | { ok: true; type: ChartTypeRequest; unit: string }
  | { ok: false; code: "mixed_units" | "negative_pie"; reason: string; units: string[] };

export function decideChartType(
  requested: ChartTypeRequest,
  series: UnitValueSeries[]
): ChartTypeDecision {
  const units = [
    ...new Set(series.map((s) => (s.unit ?? "").trim()).filter((u) => u !== "")),
  ];
  if (units.length > 1) {
    return {
      ok: false,
      code: "mixed_units",
      reason: `混合单位（${units.join("、")}）不得共用同一数值轴`,
      units,
    };
  }
  const hasNegative = series.some((s) =>
    s.data.some((v) => typeof v === "number" && v < 0)
  );
  if (requested === "pie" && hasNegative) {
    return {
      ok: false,
      code: "negative_pie",
      reason: "含负值，不能用饼图表达占比",
      units,
    };
  }
  return { ok: true, type: requested, unit: units[0] ?? "unknown" };
}

// ---------------------------------------------------------------------------
// V03 / Review Focus #4：Top N 截断必须显式说明，不能让读者以为「其余为 0」。
// ---------------------------------------------------------------------------

export interface TopNResult {
  categories: string[];
  series: Array<{ name: string; unit?: string; data: Array<number | null> }>;
  truncated: boolean;
  dropped: number;
  note: string | null;
}

export function applyTopN(
  spec: {
    categories: string[];
    series: Array<{ name: string; unit?: string; data: Array<number | null> }>;
  },
  n: number
): TopNResult {
  const total = spec.categories.length;
  if (n <= 0 || total <= n) {
    return {
      categories: spec.categories,
      series: spec.series,
      truncated: false,
      dropped: 0,
      note: null,
    };
  }
  // 以第一个系列的真实值排序取前 N；被截断的项不补 0、不并成假「其他」。
  const order = spec.categories
    .map((c, i) => ({ c, i, v: spec.series[0]?.data[i] ?? null }))
    .sort((a, b) => (b.v ?? Number.NEGATIVE_INFINITY) - (a.v ?? Number.NEGATIVE_INFINITY))
    .slice(0, n);
  const keep = new Set(order.map((o) => o.i));
  return {
    categories: order.map((o) => o.c),
    // 数值必须跟随排序后的类目对齐（错位=图上数字张冠李戴）
    series: spec.series.map((s) => ({
      name: s.name,
      unit: s.unit,
      data: order.map((o) => s.data[o.i] ?? null),
    })),
    truncated: true,
    dropped: total - n,
    note: `仅显示前 ${n} 项（共 ${total} 项），其余 ${total - n} 项已省略`,
  };
}

// ---------------------------------------------------------------------------
// V03：按 WorkPackage.kind 选择结果卡（KPI/表/趋势/比较/说明）。
// ---------------------------------------------------------------------------

export type WorkCard = "kpi" | "table" | "trend" | "compare" | "notice";

export function workCardFor(kind: string): WorkCard {
  switch (kind) {
    case "trend":
      return "trend";
    case "compare":
    case "reconcile":
      return "compare";
    case "rank":
      return "table";
    case "definition":
    case "unsupported":
      return "notice";
    default:
      return "kpi";
  }
}
