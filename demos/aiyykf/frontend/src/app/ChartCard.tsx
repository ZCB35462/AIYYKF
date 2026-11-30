import React, { useEffect, useRef, useState } from "react";
import * as echarts from "echarts";

import type { ChartSpec } from "./contracts";
import {
  resolveChartKind,
  toEChartsOption,
  toEChartsPieOption,
  type ChartKind,
  type PieAvailability,
} from "./chartSpec";

export type ChartViewKind = ChartKind;

/** Real chart for multi-metric results. Single-metric (type=kpi) results
 * stay as the KPI card above — no chart is fabricated for one number.
 * Supports view-kind switching (柱/折/表) and bar click callback（点击柱下钻）. */
export function ChartCard({
  chart,
  labels,
  onBarClick,
  kindOverride,
}: {
  chart: ChartSpec;
  labels?: Record<string, string>;
  /** 点击某根柱/点：回调拿到该类目原文（如渠道值/月份），供上层的下钻逻辑使用 */
  onBarClick?: (category: string) => void;
  /** 外部受控视图类型（如分析页按标题记忆切换） */
  kindOverride?: ChartViewKind;
}) {
  const ref = useRef<HTMLDivElement | null>(null);
  const clickHandler = useRef(onBarClick);
  const clickable = !!onBarClick;
  const [kind, setKind] = useState<ChartViewKind>("bar");
  useEffect(() => { clickHandler.current = onBarClick; }, [onBarClick]);
  const single = chart.type === "kpi" || (chart.categories || []).length < 2;
  // G1-A：饼图启用条件（decideChartType pie 规则）+ 运行时回退：
  // 请求 pie 但数据不适用（负值/混合单位）→ 回退柱图并给出原因提示。
  const unitSeries = chart.series.map((s) => ({
    unit: (s as { unit?: string }).unit,
    data: s.data,
  }));
  const resolution = resolveChartKind(
    single ? "bar" : (kindOverride ?? kind),
    { unit: chart.unit, series: unitSeries }
  );
  const effective: ChartViewKind = resolution.kind;

  useEffect(() => {
    if (single || effective === "table" || !ref.current) {
      return;
    }
    const instance = echarts.init(ref.current);
    if (effective === "pie") {
      // G1-A：环形 pie（中心总计）；单位换算与柱图一致
      instance.setOption(
        toEChartsPieOption(chart, labels, true) as unknown as echarts.EChartsOption
      );
    } else {
      const opt = toEChartsOption(chart, labels) as unknown as echarts.EChartsOption;
      if (effective === "line") {
        // 折线视图：series 全部换 line（保留坐标与标签）
        const series = ((opt as Record<string, unknown>).series as unknown[]) || [];
        (opt as Record<string, unknown>).series = series.map((s) => ({
          ...(s as Record<string, unknown>),
          type: "line",
        }));
      }
      if (clickable && (chart.categories || []).length) {
        (opt as Record<string, unknown>).clickable = true;
      }
      instance.setOption(opt);
    }
    if (clickable) {
      instance.on("click", (params) => {
        const name = (params as { name?: string }).name;
        if (name) clickHandler.current?.(name);
      });
    }
    const onResize = () => instance.resize();
    window.addEventListener("resize", onResize);
    return () => {
      window.removeEventListener("resize", onResize);
      instance.dispose();
    };
  }, [chart, labels, single, effective, clickable]);

  if (single && effective !== "table") {
    return <p className="muted">单指标查询，无数值对比图（数值见上方 KPI 卡）。</p>;
  }
  if (effective === "table") {
    // 表格视图：类目 × 系列 → 行列表
    const cats = chart.categories || [];
    const series = chart.series || [];
    return (
      <table style={{ marginTop: 4 }} aria-label="图表数据表">
        <thead>
          <tr>
            <th>类目</th>
            {series.map((s) => (
              <th key={s.name}>{labels?.[s.name] || s.name}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {cats.map((c, i) => (
            <tr key={c}>
              <td>{c}</td>
              {series.map((s) => (
                <td key={s.name}>{s.data[i] ?? "—"}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    );
  }
  return (
    <>
      {resolution.fallback ? (
        <p className="hint" style={{ margin: "0 0 4px" }} role="status">
          {resolution.notice}
        </p>
      ) : null}
      <div
        ref={ref}
        style={{ width: "100%", height: 260 }}
        role="img"
        aria-label={effective === "pie" ? "指标占比环形图" : "指标数值柱状图"}
      />
    </>
  );
}

/** 图表视图切换按钮组（柱/折/表）。 */
export function ChartKindSwitch({
  kind,
  onChange,
  disabled,
  pie,
}: {
  kind: ChartViewKind;
  onChange: (k: ChartViewKind) => void;
  disabled?: boolean;
  /** G1-A：饼图启用条件（decideChartType pie 规则）；不满足 → 按钮禁用 + 原因 */
  pie?: PieAvailability;
}) {
  const opts: { id: ChartViewKind; label: string }[] = [
    { id: "bar", label: "柱图" },
    { id: "line", label: "折线" },
    { id: "pie", label: "饼图" },
    { id: "table", label: "表格" },
  ];
  return (
    <span className="mode-switch" role="group" aria-label="图表类型">
      {opts.map((o) => {
        const pieBlocked = o.id === "pie" && pie !== undefined && !pie.enabled;
        return (
          <button
            key={o.id}
            type="button"
            className={`mode-btn${kind === o.id ? " mode-active" : ""}`}
            onClick={() => onChange(o.id)}
            disabled={disabled || pieBlocked}
            title={pieBlocked && pie ? pie.reason : undefined}
          >
            {o.label}
          </button>
        );
      })}
    </span>
  );
}
