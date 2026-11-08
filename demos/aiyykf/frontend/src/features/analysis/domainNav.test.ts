import { describe, it, expect } from "vitest";
import {
  domainMetricIds,
  domainsOfMetric,
  metricsForDomain,
  toggleMetric,
  domainOwnerLabel,
  sortedMetrics,
  type DomainIndex,
  type SubjectDomain,
} from "./domainNav";

function metric(id: string, name: string) {
  return {
    metric_id: id,
    name,
    unit: "cent",
    grain: "按天",
    formula: "x",
    business_definition: "",
    owner: "",
    steward: "",
    caliber: null,
    lineage: null,
    upstream_systems: [],
    refresh: "每日",
  };
}

function domain(name: string, owner: string, steward: string, ids: string[]): SubjectDomain {
  return {
    domain: name,
    owner,
    steward,
    metric_count: ids.length,
    metrics: ids.map((id) => metric(id, id)),
  };
}

const index: DomainIndex = {
  version: "v1",
  metric_count: 3,
  domains: [
    domain("营销域/支付", "数据团队 - 营销数据组", "业务负责人 - 营销总监", ["M01", "M02"]),
    domain("售后域", "数据团队 - 售后数据组", "业务负责人 - 客服总监", ["M11", "M12"]),
  ],
};

describe("T41 主题域导航", () => {
  it("域里能取出指标编号", () => {
    expect(domainMetricIds(index.domains[0])).toEqual(["M01", "M02"]);
  });

  it("按域名取指标", () => {
    expect(metricsForDomain(index, "售后域")).toEqual(["M11", "M12"]);
    expect(metricsForDomain(index, "不存在的域")).toEqual([]);
  });

  it("兼属指标出现在多个域里", () => {
    // M12 兼属供应链域与售后域 —— 归口必须显式，不能从指标推导
    const multi: DomainIndex = {
      ...index,
      domains: [
        domain("供应链域/采购", "数据团队 - 供应链数据组", "业务负责人 - 供应链总监", ["M12"]),
        domain("售后域", "数据团队 - 售后数据组", "业务负责人 - 客服总监", ["M12"]),
      ],
    };
    const ds = domainsOfMetric(multi, "M12");
    expect(ds.length).toBe(2);
    expect(ds.map((d) => d.owner)).toEqual([
      "数据团队 - 供应链数据组",
      "数据团队 - 售后数据组",
    ]);
  });

  it("勾选切换指标", () => {
    expect(toggleMetric(["M01"], "M02")).toEqual(["M01", "M02"]);
    expect(toggleMetric(["M01", "M02"], "M01")).toEqual(["M02"]);
  });

  it("空指标编号不改变选择", () => {
    expect(toggleMetric(["M01"], "")).toEqual(["M01"]);
  });

  it("归口标签回退顺序：owner → steward → 未声明", () => {
    expect(domainOwnerLabel(index.domains[0])).toBe("数据团队 - 营销数据组");
    expect(domainOwnerLabel(domain("x", "", "审批人", []))).toBe("审批人");
    expect(domainOwnerLabel(domain("x", "", "", []))).toBe("未声明归口");
  });

  it("域内指标排序是确定的（界面顺序不随目录顺序抖动）", () => {
    const d = domain("d", "o", "s", ["M03"]);
    d.metrics = [metric("M03", "期间净收款"), metric("M01", "支付成功金额")];
    const once = sortedMetrics(d).map((m) => m.metric_id);
    const twice = sortedMetrics(d).map((m) => m.metric_id);
    expect(once).toEqual(twice);
    // 排序不改变集合本身
    expect([...once].sort()).toEqual(["M01", "M03"]);
  });

  it("排序不修改原数组（纯函数）", () => {
    const d = domain("d", "o", "s", ["M03"]);
    d.metrics = [metric("M03", "期间净收款"), metric("M01", "支付成功金额")];
    const before = d.metrics.map((m) => m.metric_id);
    sortedMetrics(d);
    expect(d.metrics.map((m) => m.metric_id)).toEqual(before);
  });
});
