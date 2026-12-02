import type { ChartKind, PieAvailability } from "./chartSpec";

export type ChartViewKind = ChartKind;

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
      {opts.map((option) => {
        const pieBlocked = option.id === "pie" && pie !== undefined && !pie.enabled;
        return (
          <button
            key={option.id}
            type="button"
            className={`mode-btn${kind === option.id ? " mode-active" : ""}`}
            onClick={() => onChange(option.id)}
            disabled={disabled || pieBlocked}
            title={pieBlocked && pie ? pie.reason : undefined}
          >
            {option.label}
          </button>
        );
      })}
    </span>
  );
}
