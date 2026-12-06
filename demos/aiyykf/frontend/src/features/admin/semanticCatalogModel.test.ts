import { describe, expect, it } from "vitest";
import {
  buildSemanticCatalogView,
  formatScopeRules,
  parseScopeRules,
  releaseDependencyLines,
  releaseImpactLines,
  sourceCheckSummary,
  type SemanticCatalogPayload,
  type ReleaseImpact,
  type SourceCheckResult,
} from "./semanticCatalogModel";

const payload: SemanticCatalogPayload = {
  revision: 3,
  connection: {
    connection_id: "local-demo",
    name: "本地演示数据",
    connector: "sqlite",
    database_name: "retail-demo-v1",
    readonly: true,
    status: "connected",
    last_tested_at: "2026-12-04T08:00:00Z",
    last_error: null,
  },
  assets: [
    {
      asset_id: "local-demo:dm_cash",
      name: "dm_cash",
      object_type: "view",
      exposed: true,
      eligible_for_agent: true,
      column_count: 13,
      schema_hash: "a",
      synced_at: "2026-12-04T08:00:00Z",
    },
    {
      asset_id: "local-demo:cash_events",
      name: "cash_events",
      object_type: "table",
      exposed: false,
      eligible_for_agent: false,
      column_count: 9,
      schema_hash: "b",
      synced_at: "2026-12-04T08:00:00Z",
    },
  ],
  semantic_model: {
    model_id: "semantic-cash-v1",
    name: "现金经营语义模型",
    subject: "现金域",
    status: "published",
    fields: [
      {
        field_id: "semantic-cash-v1:M01",
        field_key: "M01",
        kind: "metric",
        display_name: "支付成功金额",
        description: "成功支付的实付金额",
        source_column: "amount_cent",
        enabled: true,
        revision: 2,
      },
      {
        field_id: "semantic-cash-v1:region",
        field_key: "region",
        kind: "dimension",
        display_name: "地区",
        description: "",
        source_column: "region_code",
        enabled: true,
        revision: 1,
      },
    ],
    validation: { valid: true, fingerprint: "abc", errors: [] },
  },
  release: {
    release_id: "sem-1",
    model_revision: 3,
    fingerprint: "abc",
    state: "active",
    published_by: "permission_admin",
    published_at: "2026-12-04T08:01:00Z",
  },
  runtime_installed: true,
};

describe("semantic catalog view model", () => {
  it("summarizes exposed views, metrics, dimensions and publication", () => {
    const view = buildSemanticCatalogView(payload);

    expect(view.exposedViews).toBe(1);
    expect(view.metrics).toHaveLength(1);
    expect(view.dimensions).toHaveLength(1);
    expect(view.releaseLabel).toContain("已发布");
    expect(view.connectionLabel).toContain("已连接");
    expect(view.canPublish).toBe(true);
  });

  it("blocks publication when validation reports an error", () => {
    const view = buildSemanticCatalogView({
      ...payload,
      semantic_model: {
        ...payload.semantic_model,
        validation: {
          valid: false,
          fingerprint: "",
          errors: [{ code: "SOURCE_COLUMN_MISSING", message: "字段缺失" }],
        },
      },
    });

    expect(view.canPublish).toBe(false);
    expect(view.validationMessage).toBe("字段缺失");
  });

  it("does not count English fallback names as real annotations", () => {
    const view = buildSemanticCatalogView({
      ...payload,
      assets: [
        {
          ...payload.assets[0],
          columns: [
            {
              name: "attributed_date",
              data_type: "TEXT",
              display_name: "attributed_date",
              display_name_annotated: false,
              exposed: true,
            },
            {
              name: "channel",
              data_type: "TEXT",
              display_name: "渠道",
              display_name_annotated: true,
              exposed: true,
            },
            {
              name: "region_code",
              data_type: "TEXT",
              display_name: "region_code",
              physical_comment: "销售区域编码",
              physical_comment_annotated: true,
              exposed: true,
            },
          ],
        },
      ],
    });

    expect(view.totalColumns).toBe(3);
    expect(view.annotatedColumns).toBe(2);
    expect(view.annotationCoverage).toBe(67);
  });
});

const sourceCheck: SourceCheckResult = {
  ok: true,
  checked_at: "2026-12-04T09:00:00Z",
  connection_id: "conn-1",
  connection_name: "经营库",
  connector: "postgres",
  engine_version: "17.6",
  objects: [
    {
      name: "dm_cash",
      object_type: "view",
      status: "ok",
      message: "结构一致",
      stored_synced_at: "2026-12-04T08:00:00Z",
    },
  ],
  changed: [],
  message: "来源结构一致",
};

describe("source check view model", () => {
  it("summarizes a healthy source check", () => {
    expect(sourceCheckSummary(sourceCheck)).toContain("1 个对象已核对");
  });

  it("lists changed and missing objects", () => {
    const text = sourceCheckSummary({
      ...sourceCheck,
      ok: false,
      objects: [
        sourceCheck.objects[0],
        {
          name: "dm_inventory",
          object_type: "view",
          status: "changed",
          message: "来源定义或字段结构已变化",
          stored_synced_at: "2026-12-04T08:00:00Z",
        },
      ],
      changed: ["dm_inventory"],
      message: "发现来源结构变化，请同步结构后重新校验发布",
    });

    expect(text).toContain("dm_inventory");
    expect(text).toContain("来源定义或字段结构已变化");
  });
});

describe("release impact view model", () => {
  it("summarizes metric, dimension and session impact", () => {
    const impact: ReleaseImpact = {
      active_release_id: "sem-1",
      active_release_revision: 3,
      active_fingerprint: "abc",
      previous_release_id: "sem-0",
      draft_valid: true,
      draft_fingerprint: "def",
      impacted_sessions: 2,
      diff: {
        scope_changed: true,
        connection_changed: false,
        connection_before: "local-demo",
        connection_after: "local-demo",
        views_added: [],
        views_removed: [],
        metrics_added: [],
        metrics_removed: ["M04"],
        metrics_changed: ["M01"],
        dimensions_added: [],
        dimensions_removed: [],
        dimensions_changed: ["channel"],
        impacted_metrics: ["M01", "M04"],
        has_changes: true,
      },
    };
    const text = releaseImpactLines(impact).join("\n");
    expect(text).toContain("M01");
    expect(text).toContain("M04");
    expect(text).toContain("channel");
    expect(text).toContain("受影响历史会话：2");
    expect(text).toContain("数据权限范围规则变化");
  });

  it("shows the first-publication state when no release exists", () => {
    const impact: ReleaseImpact = {
      active_release_id: null,
      active_release_revision: null,
      active_fingerprint: null,
      previous_release_id: null,
      draft_valid: true,
      draft_fingerprint: "abc",
      impacted_sessions: 0,
      diff: null,
    };
    expect(releaseImpactLines(impact)[0]).toContain("首次发布");
  });

  it("summarizes active release dependencies", () => {
    const impact: ReleaseImpact = {
      active_release_id: "sem-1",
      active_release_revision: 3,
      active_fingerprint: "abc",
      previous_release_id: "sem-0",
      draft_valid: true,
      draft_fingerprint: "def",
      impacted_sessions: 0,
      diff: null,
      active_dependencies: {
        release: {
          release_id: "sem-1",
          model_revision: 3,
          fingerprint: "abc",
          state: "active",
          published_at: "2026-12-05T00:00:00Z",
          published_by: "demo",
          previous_release_id: "sem-0",
        },
        connection: {
          connection_id: "local-demo",
          name: "本地演示数据",
          connector: "sqlite",
          database_name: "retail-demo-v1",
          enabled: true,
          status: "connected",
        },
        views: [{ name: "dm_cash", fingerprint: "view-fp" }],
        metrics: [
          { metric_id: "M01", display_name: "支付成功金额", operator: "sum", source_view: "dm_cash", source_column: "amount_cent", bases: [] },
          { metric_id: "M06", display_name: "支付订单客单价", operator: "derived_divide", source_view: null, source_column: null, bases: ["M01", "M04"] },
        ],
        dimensions: [{ field_key: "region", label: "地区", column: "region_code", type: "string" }],
        scope: { field: "region", column: "region_code", rule_count: 2 },
        masked_columns: ["dm_cash.source_ref"],
        terms_count: 3,
      },
    };
    const text = releaseDependencyLines(impact).join("\n");
    expect(text).toContain("dm_cash");
    expect(text).toContain("M06 支付订单客单价");
    expect(text).toContain("本地演示数据");
    expect(text).toContain("2 条规则");
    expect(text).toContain("脱敏字段：1");
  });
});

describe("scope rule text", () => {
  it("formats and parses multi-field rules", () => {
    const rules = parseScopeRules("CN-EAST=branch:B01\nCN-EAST=store:S01\n");
    expect(rules).toHaveLength(2);
    expect(formatScopeRules(rules)).toContain("CN-EAST=branch:B01");
    expect(rules[1].field_key).toBe("store");
  });

  it("rejects malformed rule text", () => {
    expect(() => parseScopeRules("CN-EAST-branch-B01")).toThrow("范围规则格式错误");
  });
});
