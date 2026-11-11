// L2：制度文档/数据集清单真数据视图 —— 12 分类、真实详情、企业库存、缺失不显 0。

import { describe, expect, it } from "vitest";

import {
  buildDocumentsView,
  docDetailRows,
  docsOfCategory,
  docStatusTone,
  EMPTY_CATEGORY_TEXT,
} from "./DocumentsMetricsPage";
import { buildDatasetGroups, inventoryNumber } from "./DataScenariosPage";

function doc(i: number, over: Record<string, unknown> = {}) {
  return {
    doc_id: "DOC-" + String(i),
    title: "制度" + String(i),
    version: "1.0",
    status: "生效",
    owner_dept: "管理部",
    effective_range: "2026-01-01/2026-12-31",
    doc_type: "制度",
    read_scopes: ["employee"],
    ...over,
  };
}

const CATEGORY_NAMES = [
  "公司制度", "考勤制度", "请假制度", "报销制度", "采购制度", "仓储制度",
  "销售制度", "售后制度", "数据制度", "安全制度", "质量制度", "招聘制度",
];

function payload12() {
  return {
    pack: "enterprise-v1",
    doc_count: 12,
    categories: CATEGORY_NAMES.map((name, i) => ({
      category: name,
      count: 1,
      docs: [doc(i + 1)],
    })),
  };
}

const INVENTORY = {
  retail: {
    dataset_id: "retail-demo-v1",
    status: "生效",
    active: true,
    window: { start: "2026-01-01", end: "2026-03-31" },
    generated_at: "2026-11-01T00:00:00",
  },
  enterprise: {
    dataset_id: "enterprise-demo",
    tables: 58,
    rows_imported: 10761,
    rows_quarantined: 185,
    window: { start: "2015-01-01", end: "2026-12-31" },
    sqlite_present: true,
    index_consistent: true,
    generated_at: "2026-11-10T00:00:00",
  },
};

describe("L2：制度文档真数据", () => {
  it("12 真实分类 + 篇数（来自服务端，不硬编码）", () => {
    const view = buildDocumentsView(payload12(), "", false);
    expect(view.kind).toBe("ready");
    expect(view.categories).toHaveLength(12);
    expect(view.categories.map((c) => c.name)).toEqual(CATEGORY_NAMES);
    expect(view.categories.map((c) => c.count)).toEqual(Array(12).fill(1));
    expect(view.docCount).toBe(12);
    expect(view.pack).toBe("enterprise-v1");
  });

  it("点分类出文档表；空分类显示「该分类暂无文档」", () => {
    const p = payload12();
    const rows = docsOfCategory(p, "公司制度");
    expect(rows).toHaveLength(1);
    expect(rows[0].title).toBe("制度1");
    expect(docsOfCategory(p, "不存在的分类")).toEqual([]);
    expect(EMPTY_CATEGORY_TEXT).toBe("该分类暂无文档");
  });

  it("右侧真实详情：服务端字段原样，无虚构摘录", () => {
    const rows = docsOfCategory(payload12(), "公司制度");
    const detail = docDetailRows(rows[0]);
    expect(detail.map(([k]) => k)).toEqual([
      "文档编号", "版本", "状态", "归口部门", "有效期", "文档类型", "阅读范围",
    ]);
    expect(detail).toContainEqual(["阅读范围", "employee"]);
    // 不再有虚构字段
    const dump = JSON.stringify(detail);
    expect(dump).not.toContain("虚构");
    expect(dump).not.toContain("示例");
  });

  it("状态选项来自真实数据；tone 映射（生效/候选/未知）", () => {
    const p = payload12();
    p.categories[0].docs[0] = doc(1, { status: "候选" });
    p.categories[1].docs[0] = doc(2, { status: "custom-state" });
    const view = buildDocumentsView(p, "", false);
    expect(view.statusOptions.sort()).toEqual(["custom-state", "候选", "生效"].sort());
    expect(docStatusTone("生效")).toBe("hit");
    expect(docStatusTone("候选")).toBe("warn");
    expect(docStatusTone("custom-state")).toBe("neutral");
  });

  it("加载/失败三态", () => {
    expect(buildDocumentsView(null, "", true).kind).toBe("loading");
    expect(buildDocumentsView(null, "无权访问", false).kind).toBe("error");
    expect(buildDocumentsView({}, "", false).kind).toBe("empty");
  });
});

describe("L2：数据集库存真数据", () => {
  it("分组：零售 ChatBI 数据 + 企业主题数据（58 表/10,761 入库/185 隔离/窗口/库与索引）", () => {
    const groups = buildDatasetGroups(INVENTORY);
    expect(groups.map((g) => g.title)).toEqual(["零售 ChatBI 数据", "企业主题数据"]);
    const ent = groups[1].rows;
    const byLabel = Object.fromEntries(ent.map((r) => [r.label, r.value]));
    expect(byLabel["数据集"]).toBe("enterprise-demo");
    expect(byLabel["来源表"]).toBe("58");
    expect(byLabel["入库行数"]).toBe("10,761");
    expect(byLabel["隔离行数"]).toBe("185");
    expect(byLabel["覆盖窗口"]).toBe("2015-01-01 ~ 2026-12-31");
    expect(byLabel["数据库"]).toBe("已生成");
    expect(byLabel["索引"]).toBe("一致");
    // 零售组仍在（激活流程保留）
    expect(groups[0].rows.map((r) => r.label)).toContain("数据集");
  });

  it("缺失显示「未生成」，不显示 0", () => {
    const groups = buildDatasetGroups({
      enterprise: { dataset_id: "enterprise-demo" },
    });
    const byLabel = Object.fromEntries(groups[1].rows.map((r) => [r.label, r.value]));
    expect(byLabel["来源表"]).toBe("未生成");
    expect(byLabel["入库行数"]).toBe("未生成");
    expect(byLabel["隔离行数"]).toBe("未生成");
    expect(byLabel["覆盖窗口"]).toBe("未生成");
    expect(byLabel["数据库"]).toBe("未生成");
    expect(byLabel["索引"]).toBe("未生成");
    // 真实 0 与缺失不同：0 是数字，照原样显示
    expect(inventoryNumber(0)).toBe("0");
    expect(inventoryNumber(null)).toBe("未生成");
    expect(inventoryNumber(undefined)).toBe("未生成");
    expect(inventoryNumber(10761)).toBe("10,761");
  });
});
