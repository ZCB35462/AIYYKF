import { describe, expect, it } from "vitest";

import {
  buildAssistantView,
  buildErrorView,
  chartKindForHint,
  dedupeLimitations,
  displayValue,
  progressStage,
  resolveDimensionLabel,
  rowsToChart,
  rowsToSeriesChart,
  sanitizeText,
} from "./assistantView";
import {
  sampleColumnHeader,
  SAMPLE_UNIT_NOTE,
} from "../admin/DocumentsMetricsPage";
import { resolveChartKind } from "../../app/chartSpec";
import { adminRequestCsrf } from "../admin/knowledgeConfigView";
import { CHART_TYPE_WHITELIST } from "../personal/PreferencesPage";

describe("M1 progressStage：进度分段文案", () => {
  it("0-3s 正在解析问题", () => {
    expect(progressStage(0)).toBe("正在解析问题…");
    expect(progressStage(2999)).toBe("正在解析问题…");
  });
  it("3-10s 正在查询受控数据 / 检索制度", () => {
    expect(progressStage(3000)).toBe("正在查询受控数据 / 检索制度…");
    expect(progressStage(9999)).toBe("正在查询受控数据 / 检索制度…");
  });
  it(">10s 仍在处理", () => {
    expect(progressStage(10000)).toBe("仍在处理…");
    expect(progressStage(120000)).toBe("仍在处理…");
  });
});

describe("M1 dedupeLimitations：顶层限制去重", () => {
  it("顶层只保留块内没有的条目（块内已渲染过的不再重复）", () => {
    const top = ["期间按左闭右开", "来源表非权威", "仅顶层独有"];
    const blocks = [["期间按左闭右开"], ["来源表非权威"]];
    expect(dedupeLimitations(top, blocks)).toEqual(["仅顶层独有"]);
  });
  it("保持顶层原序，且不去动块内条目", () => {
    const top = ["A", "B", "C"];
    expect(dedupeLimitations(top, [["C"]])).toEqual(["A", "B"]);
    expect(dedupeLimitations([], [["A"]])).toEqual([]);
    expect(dedupeLimitations(["A"], [])).toEqual(["A"]);
  });
  it("buildAssistantView：顶层 limitations 与块内重复项只显示一次", () => {
    const resp = {
      status: "completed",
      answer_run_id: "ans-1",
      blocks: {
        data: { ...DATA_BLOCK, limitations: ["期间按 Asia/Shanghai 左闭右开"] },
        knowledge: null,
      },
      limitations: ["期间按 Asia/Shanghai 左闭右开", "顶层独有条目"],
    };
    const view = buildAssistantView(resp);
    expect(view.data?.limitations).toEqual(["期间按 Asia/Shanghai 左闭右开"]);
    expect(view.limitations).toEqual(["顶层独有条目"]); // 不与 data 块重复
  });
});

const DATA_BLOCK = {
  status: "completed",
  run_id: "entq-1",
  answer_run_id: "ans-1",
  facts: {
    totals: { received_amount: 15000, avg_duration_minutes: null },
    unit: { received_amount: "cent", avg_duration_minutes: "minute" },
    period: { start: "2026-02-01", end: "2026-03-01" },
    rows: [
      { label: "华东", value: 12000 },
      { label: "华南", value: null },
    ],
  },
  limitations: ["ent_* 数据无口径版本链"],
};

const KNOWLEDGE_BLOCK = {
  status: "answered",
  run_id: "kn-1",
  answer_run_id: "ans-1",
  answer: "差旅报销需提供合规发票。",
  citations: [
    { doc_id: "POL-EXPENSE-004", title: "云栖零售费用与差旅报销制度", version: "2.1" },
  ],
  limitations: [],
};

const BODY = {
  answer_run_id: "ans-1",
  status: "completed",
  blocks: { data: DATA_BLOCK, knowledge: KNOWLEDGE_BLOCK },
  limitations: [],
  subtask_runs: [
    { side: "data", run_id: "entq-1", status: "completed" },
    { side: "knowledge", run_id: "kn-1", status: "answered" },
  ],
};

function allText(view: ReturnType<typeof buildAssistantView>): string {
  const parts: string[] = [];
  const walk = (v: unknown): void => {
    if (typeof v === "string") parts.push(v);
    else if (Array.isArray(v)) v.forEach(walk);
    else if (v && typeof v === "object") Object.values(v).forEach(walk);
  };
  walk(view);
  return parts.join("\n");
}

describe("buildAssistantView", () => {
  it("渲染 data+knowledge 双块：指标/期间/答案/引用齐全", () => {
    const view = buildAssistantView(BODY);
    expect(view.kind).toBe("answer");
    expect(view.status).toBe("completed");
    expect(view.answerRunId).toBe("ans-1");
    expect(view.data).toBeTruthy();
    expect(view.data!.period).toBe("2026-02-01 ~ 2026-03-01");
    expect(view.data!.metrics.map((m) => m.display)).toEqual(["150.00 元", "—"]);
    expect(view.knowledge).toBeTruthy();
    expect(view.knowledge!.answer).toContain("合规发票");
    expect(view.knowledge!.citations[0].title).toBe("云栖零售费用与差旅报销制度");
    expect(view.knowledge!.citations[0].version).toBe("2.1");
    expect(view.warnings).toEqual([]);
  });

  it("partial 明确标注数据侧不可用，且缺失不显示 0", () => {
    const view = buildAssistantView({
      answer_run_id: "ans-2",
      status: "partial",
      blocks: {
        data: { status: "failed", error_code: "SOURCE_MISSING", facts: null, limitations: ["数据侧失败"] },
        knowledge: KNOWLEDGE_BLOCK,
      },
      limitations: [],
    });
    expect(view.status).toBe("partial");
    expect(view.warnings.some((w) => w.includes("数据侧不可用"))).toBe(true);
    expect(view.data!.metrics).toEqual([]); // 不造 0 值指标
    expect(view.knowledge!.available).toBe(true);
  });

  it("partial 明确标注知识侧不可用；数值缺失显示 — 而不是 0", () => {
    const view = buildAssistantView({
      answer_run_id: "ans-3",
      status: "partial",
      blocks: {
        data: DATA_BLOCK,
        knowledge: { status: "denied", run_id: "kn-2", answer: "", citations: [], limitations: ["知识侧无权限"] },
      },
      limitations: [],
    });
    expect(view.warnings.some((w) => w.includes("知识侧不可用"))).toBe(true);
    const missing = view.data!.metrics.find((m) => m.value === null);
    expect(missing?.display).toBe("—");
    expect(missing?.display).not.toBe("0");
  });

  it("clarification 给出补充提示，不臆造任何块", () => {
    const view = buildAssistantView({
      answer_run_id: "ans-4",
      status: "clarification",
      blocks: { data: null, knowledge: null },
      limitations: ["识别到数据主题但未指明指标"],
    });
    expect(view.kind).toBe("clarification");
    expect(view.clarificationNote).toBeTruthy();
    expect(view.data).toBeNull();
    expect(view.knowledge).toBeNull();
  });

  it("请求失败错误态：只有 code + 安全文案，异常文本被清洗", () => {
    const view = buildErrorView(
      "UNSUPPORTED_TOPIC",
      "无匹配的受控数据/知识意图 at C:\\data\\app.py:12 SELECT * FROM accounts",
    );
    expect(view.kind).toBe("error");
    expect(view.error!.code).toBe("UNSUPPORTED_TOPIC");
    expect(view.error!.message).not.toContain("SELECT");
    expect(view.error!.message).not.toContain("accounts");
    expect(view.error!.message).not.toContain("C:\\data");
  });

  it("行→图表：rows(label/value) 成图，缺失点留空缺不补 0", () => {
    const chart = rowsToChart(
      [
        { label: "华东", value: 12000 },
        { label: "华南", value: null },
      ],
      "cent",
    );
    expect(chart).toBeTruthy();
    expect(chart!.categories).toEqual(["华东", "华南"]);
    expect(chart!.series[0].data).toEqual([12000, null]);
    expect(chart!.unit).toBe("cent");
    // 形状不符（无 label/value）→ 退回表格
    expect(rowsToChart([{ region: "华东" }, { region: "华南" }])).toBeNull();
    expect(rowsToChart([])).toBeNull();
  });

  it("渲染层零泄漏：SQL/表名/路径/凭据全部清洗占位", () => {
    const view = buildAssistantView({
      answer_run_id: "ans-5",
      status: "partial",
      blocks: {
        data: {
          status: "failed",
          facts: null,
          limitations: ["来源表 ent_payment_received 未生成/缺失", "ent_* 数据无口径版本链"],
        },
        knowledge: {
          status: "answered",
          answer: "查询方式：SELECT * FROM ent_payment_received；配置见 C:\\data\\config.ini，password=abc123",
          citations: [
            { doc_id: "POL-1", title: "制度标题 C:\\data\\secret.md", version: "1.0" },
          ],
          limitations: [],
        },
      },
      limitations: ["ads_cash_metric 未加工"],
    });
    const text = allText(view);
    expect(text).not.toContain("SELECT");
    expect(text).not.toContain("ent_");
    expect(text).not.toContain("ads_");
    expect(text).not.toContain("C:\\data");
    expect(text).not.toContain("password");
    expect(text).toContain("[表名已省略]");
  });

  it("displayValue：金额分转元、时长带单位、缺失恒为 —", () => {
    expect(displayValue(15000, "cent")).toBe("150.00 元");
    expect(displayValue(3, "hour")).toBe("3 小时");
    expect(displayValue(12, "count")).toBe("12");
    expect(displayValue(null, "cent")).toBe("—");
    expect(displayValue(undefined)).toBe("—");
    expect(displayValue("x", "cent")).toBe("—");
  });
});

describe("sanitizeText", () => {
  it("保留正常业务文本，只清洗结构泄漏", () => {
    expect(sanitizeText("2 月回款 150.00 元")).toBe("2 月回款 150.00 元");
    expect(sanitizeText("失败：no such table: ent_payment_received")).toContain("[表名已省略]");
  });
});

describe("P5-C 中文标签（label 优先，回落 id）", () => {
  it("指标优先 label，无 label 回落 id", () => {
    const labeled = buildAssistantView({
      ...BODY,
      blocks: {
        data: {
          ...DATA_BLOCK,
          facts: {
            ...DATA_BLOCK.facts,
            labels: {
              received_amount: "实收金额",
              avg_duration_minutes: "平均执行耗时",
            },
          },
        },
        knowledge: KNOWLEDGE_BLOCK,
      },
    });
    expect(labeled.data!.metrics[0].label).toBe("实收金额");
    expect(labeled.data!.metrics[0].metric_id).toBe("received_amount");

    const bare = buildAssistantView(BODY);
    expect(bare.data!.metrics[0].label).toBe("received_amount");
  });

  it("表格列名与图表轴标签与 label 同步", () => {
    const labels = { received_amount: "实收金额" };
    const view = buildAssistantView({
      ...BODY,
      blocks: {
        data: {
          ...DATA_BLOCK,
          facts: {
            ...DATA_BLOCK.facts,
            labels,
            rows: [{ received_amount: 5000 }],
          },
        },
        knowledge: KNOWLEDGE_BLOCK,
      },
    });
    expect(view.data!.rows[0]["实收金额"]).toBe("5000");

    const chart = rowsToChart(
      [
        { label: "received_amount", value: 5 },
        { label: "avg_duration_minutes", value: 2 },
      ],
      "count",
      { ...labels, avg_duration_minutes: "平均执行耗时" }
    );
    expect(chart!.categories).toEqual(["实收金额", "平均执行耗时"]);
  });
});

// ---------------------------------------------------------------------------
// G1-C：chart_hint 三态映射 / 无 hint 回退 / 负值不出饼 / 偏好一致
// ---------------------------------------------------------------------------

function hintedBody(hint: unknown, rows?: unknown) {
  return {
    answer_run_id: "ans-hint",
    status: "completed",
    blocks: {
      data: {
        status: "completed",
        facts: {
          totals: { received_amount: 15000 },
          unit: { received_amount: "cent" },
          period: { start: "2026-02-01", end: "2026-03-01" },
          rows: rows ?? [
            { label: "华东", value: 12000 },
            { label: "华南", value: 3000 },
          ],
          chart_hint: hint,
        },
        limitations: [],
      },
      knowledge: null,
    },
    limitations: [],
  };
}

describe("chart_hint 三态映射", () => {
  it("kpi→KPI 卡（不出图）、trend→折线、category→柱", () => {
    expect(chartKindForHint({ kind: "kpi", grain: "single" })).toBe("kpi");
    expect(chartKindForHint({ kind: "trend", grain: "month" })).toBe("line");
    expect(chartKindForHint({ kind: "category", grain: "channel" })).toBe("bar");
  });

  it("无 hint / 未知 kind → null（保持现状，不按标签猜）", () => {
    expect(chartKindForHint(null)).toBeNull();
    expect(chartKindForHint(undefined)).toBeNull();
    expect(chartKindForHint({})).toBeNull();
    expect(chartKindForHint({ kind: "pie" })).toBeNull();
    expect(chartKindForHint("trend")).toBeNull();
  });

  it("kpi hint → 只出 KPI 卡，chart 为 null", () => {
    const view = buildAssistantView(hintedBody({ kind: "kpi", grain: "single" }));
    expect(view.data!.chartKind).toBe("kpi");
    expect(view.data!.chart).toBeNull();
    expect(view.data!.metrics).toHaveLength(1);
  });

  it("trend hint → chartKind=line 且图保留（kindOverride 渲染折线）", () => {
    const view = buildAssistantView(hintedBody({ kind: "trend", grain: "month" }));
    expect(view.data!.chartKind).toBe("line");
    expect(view.data!.chart).toBeTruthy();
  });

  it("无 hint → chartKind null 且保持现状（rows 成柱）", () => {
    const view = buildAssistantView(hintedBody(null));
    expect(view.data!.chartKind).toBeNull();
    expect(view.data!.chart!.type).toBe("bar");
  });
});

describe("负值不出饼 + 偏好一致", () => {
  it("负值图不出饼：请求 pie 回退柱图，hint 永不产出 pie", () => {
    const view = buildAssistantView(
      hintedBody({ kind: "category", grain: "channel" }, [
        { label: "华东", value: 300 },
        { label: "华南", value: -50 },
      ])
    );
    const chart = view.data!.chart!;
    const resolved = resolveChartKind("pie", {
      unit: chart.unit,
      series: chart.series.map((s) => ({
        unit: (s as { unit?: string }).unit,
        data: s.data,
      })),
    });
    expect(resolved.kind).toBe("bar");
    expect(resolved.fallback).toBe(true);
    for (const k of ["kpi", "trend", "category", "pie", "weird"]) {
      expect(chartKindForHint({ kind: k })).not.toBe("pie");
    }
  });

  it("hint 映射的图表类型都在偏好白名单内（偏好一致）", () => {
    const mapped = ["kpi", "trend", "category"].map((k) =>
      chartKindForHint({ kind: k })
    );
    // kpi 不出图；其余映射到的类型都必须是可偏好的图表类型
    for (const k of mapped) {
      if (k === "kpi" || k === null) continue;
      expect([...CHART_TYPE_WHITELIST]).toContain(k);
    }
  });
});

// ---------------------------------------------------------------------------
// K1：通用行出图（chart_hint=category 的行也要有柱图）+ 后台 CSRF 门禁
// ---------------------------------------------------------------------------

const GENERAL_ROWS = [
  { department: "D1", claim_amount: 12300 },
  { department: "D2", claim_amount: 8700 },
  { department: "D3", claim_amount: null },
];

describe("K1：通用行出图", () => {
  it("category hint + 通用行 → 出柱图（类目/系列/缺失留 null 不补 0）", () => {
    const view = buildAssistantView(
      hintedBody({ kind: "category", grain: "department" }, GENERAL_ROWS)
    );
    const chart = view.data!.chart!;
    expect(view.data!.chartKind).toBe("bar");
    expect(chart.type).toBe("bar");
    expect(chart.categories).toEqual(["D1", "D2", "D3"]);
    expect(chart.series[0].data).toEqual([12300, 8700, null]);
  });

  it("kpi hint 不出图（只留 KPI 卡）", () => {
    const view = buildAssistantView(
      hintedBody({ kind: "kpi", grain: "single" }, GENERAL_ROWS)
    );
    expect(view.data!.chart).toBeNull();
    expect(view.data!.metrics.length).toBeGreaterThan(0);
  });

  it("trend hint → chartKind=line（kindOverride 渲染折线），图仍构建", () => {
    const view = buildAssistantView(
      hintedBody({ kind: "trend", grain: "month" }, GENERAL_ROWS)
    );
    expect(view.data!.chartKind).toBe("line");
    expect(view.data!.chart).toBeTruthy();
  });

  it("无 hint 回退：通用行仍出柱图；纯文本行落表格（chart null）", () => {
    const view = buildAssistantView(hintedBody(null, GENERAL_ROWS));
    expect(view.data!.chartKind).toBeNull();
    expect(view.data!.chart!.type).toBe("bar"); // 通用行回退出图
    const textOnly = buildAssistantView(
      hintedBody(null, [
        { region: "华东", note: "正常" },
        { region: "华南", note: "缺货" },
      ])
    );
    expect(textOnly.data!.chart).toBeNull(); // 无数值列 → 表格
    expect(textOnly.data!.hasRows).toBe(true);
  });

  it("rowsToSeriesChart：系列名走中文 label、无 label 回落原列名", () => {
    const chart = rowsToSeriesChart(GENERAL_ROWS, { claim_amount: "报销金额" }, "cent");
    expect(chart!.series.map((s) => s.name)).toEqual(["报销金额"]);
    expect(chart!.categories).toEqual(["D1", "D2", "D3"]);
    expect(rowsToSeriesChart([{ a: 1 }], undefined, "cent")).toBeNull(); // 行数不足
    expect(rowsToSeriesChart([], undefined, "cent")).toBeNull();
  });
});

describe("K1：后台请求 CSRF 门禁", () => {
  it("csrf 透传：就绪且非空 → 原样返回", () => {
    expect(adminRequestCsrf(true, "tok-1")).toBe("tok-1");
    expect(adminRequestCsrf(true, " tok-1 ")).toBe("tok-1");
  });

  it("空 csrf / 未就绪 → 不发请求（null）", () => {
    expect(adminRequestCsrf(true, "")).toBeNull();
    expect(adminRequestCsrf(true, undefined)).toBeNull();
    expect(adminRequestCsrf(true, "   ")).toBeNull();
    expect(adminRequestCsrf(false, "tok-1")).toBeNull();
  });
});

// ---------------------------------------------------------------------------
// K4：dimension_labels —— 维度代码 → 中文名（图表/表格一致，缺失回落代码）
// ---------------------------------------------------------------------------

const DIM_LABELS = { department: { D03: "财务部", D05: "人事部" } };
const DIM_ROWS = [
  { department: "D03", claim_amount: 12300 },
  { department: "D05", claim_amount: 8700 },
];

function dimBody(rows: unknown, dimLabels: unknown, labels?: Record<string, string>) {
  return {
    answer_run_id: "ans-dim",
    status: "completed",
    blocks: {
      data: {
        status: "completed",
        facts: {
          totals: { claim_amount: 21000 },
          unit: { claim_amount: "cent" },
          labels: labels ?? { claim_amount: "报销金额", department: "部门" },
          period: { start: "2026-02-01", end: "2026-03-01" },
          rows,
          dimension_labels: dimLabels,
          chart_hint: { kind: "category", grain: "department" },
        },
        limitations: [],
      },
      knowledge: null,
    },
    limitations: [],
  };
}

describe("K4：dimension_labels 映射", () => {
  it("dept 代码映射中文名：图表类目 + 表格首列", () => {
    const view = buildAssistantView(dimBody(DIM_ROWS, DIM_LABELS));
    expect(view.data!.chart!.categories).toEqual(["财务部", "人事部"]);
    expect(view.data!.rows.map((r) => r["部门"])).toEqual(["财务部", "人事部"]);
  });

  it("缺失映射回落原始代码（不编造）", () => {
    const rows = [
      { department: "D03", claim_amount: 12300 },
      { department: "D99", claim_amount: 8700 },
    ];
    const view = buildAssistantView(dimBody(rows, DIM_LABELS));
    expect(view.data!.chart!.categories).toEqual(["财务部", "D99"]);
    expect(view.data!.rows.map((r) => r["部门"])).toEqual(["财务部", "D99"]);
    expect(resolveDimensionLabel(DIM_LABELS, "department", "D99")).toBeNull();
  });

  it("图表与表格映射一致（同一批行同一套名字）", () => {
    const view = buildAssistantView(dimBody(DIM_ROWS, DIM_LABELS));
    const chartNames = view.data!.chart!.categories;
    const tableNames = view.data!.rows.map((r) => r["部门"]);
    expect(chartNames).toEqual(tableNames);
  });

  it("label 优先级：维度值用 dimension_labels，系列名用 metric label，歧义不猜", () => {
    // labels 里给错名：dimension_labels 是维度值的权威来源，必须赢
    const view = buildAssistantView(
      dimBody(DIM_ROWS, DIM_LABELS, {
        claim_amount: "报销金额",
        department: "部门",
        D03: "错误名",
      })
    );
    expect(view.data!.chart!.categories[0]).toBe("财务部");
    // 系列名走 metric label
    expect(view.data!.chart!.series[0].name).toBe("报销金额");
    // 列名走 labels（department → 部门）
    expect(Object.keys(view.data!.rows[0])).toContain("部门");
    // 歧义（两个维度同码不同名）→ 不猜，回落 null
    const ambiguous = { a: { X: "甲" }, b: { X: "乙" } };
    expect(resolveDimensionLabel(ambiguous, "unknown-col", "X")).toBeNull();
  });

  it("{label,value} 形状：唯一命中时也映射", () => {
    const chart = rowsToChart(
      [
        { label: "D03", value: 12300 },
        { label: "D05", value: 8700 },
      ],
      "cent",
      undefined,
      DIM_LABELS
    );
    expect(chart!.categories).toEqual(["财务部", "人事部"]);
  });
});

describe("K4：样例数据金额单位标注", () => {
  it("金额列头标注（分），非金额列原样", () => {
    expect(sampleColumnHeader("金额")).toBe("金额（分）");
    expect(sampleColumnHeader("报销金额")).toBe("报销金额（分）");
    expect(sampleColumnHeader("回款编号")).toBe("回款编号");
    expect(SAMPLE_UNIT_NOTE).toContain("分");
    expect(SAMPLE_UNIT_NOTE).toContain("不是元");
  });
});
