// 个人偏好：GET/POST/DELETE /api/preferences（personal 白名单键）。
// 后端白名单 amount_display_unit ∈ {yuan, wan, cent}、chart_type ∈ {bar, line, table}、
// default_filter_scope（任意授权范围字符串）；万元(wan)仅显示换算，不改变整数分事实。
// G1-A：前端图表白名单扩到 {bar, line, pie, table}；饼图仅在数据无负值且单位
// 一致时启用，运行时不适用自动回退柱图并提示（渲染侧见 app/chartSpec）。
// POST/DELETE 需 X-CSRF-Token（useAuth().me.csrf_token）与 expected_revision。

import { useCallback, useEffect, useState } from "react";
import { useAuth } from "../../app/auth";
import {
  ApiError,
  deletePreference,
  fetchPreferences,
  savePreference,
} from "./api";

type UnitValue = "yuan" | "wan" | "cent";

// G1-A：图表类型白名单（纯函数，单测覆盖）。
export const CHART_TYPE_WHITELIST = ["bar", "line", "pie", "table"] as const;

export type ChartValue = "" | "bar" | "line" | "pie" | "table";

/** 白名单归一：pie 合法接受；非法/未知值 → ""（自动选择）。 */
export function normalizeChartType(raw: string | undefined): ChartValue {
  return (CHART_TYPE_WHITELIST as readonly string[]).includes(raw || "")
    ? (raw as ChartValue)
    : "";
}
type Msg = { kind: "ok" | "err"; text: string } | null;

const REGION_OPTIONS = ["全部", "华东", "华南", "华北", "西部"];
const CHANNEL_OPTIONS = ["全部", "线上", "线下"];

const UNIT_LABEL: Record<string, string> = { yuan: "元", wan: "万元", cent: "分" };
const CHART_LABEL: Record<string, string> = {
  bar: "柱图",
  line: "折线图",
  pie: "饼图",
  table: "表格",
};

const KEY_UNIT = "amount_display_unit";
const KEY_CHART = "chart_type";
const KEY_SCOPE = "default_filter_scope";

/** 地区 / 渠道合并存进 default_filter_scope（JSON 字符串；空 = 未设置）。 */
function encodeScope(region: string, channel: string): string {
  const parts: Record<string, string> = {};
  if (region !== "全部") parts.region = region;
  if (channel !== "全部") parts.channel = channel;
  return Object.keys(parts).length ? JSON.stringify(parts) : "";
}

function decodeScope(raw: string | undefined): {
  region: string;
  channel: string;
  foreign: string | null;
} {
  if (!raw) return { region: "全部", channel: "全部", foreign: null };
  try {
    const p = JSON.parse(raw) as { region?: unknown; channel?: unknown };
    if (p && typeof p === "object") {
      return {
        region: typeof p.region === "string" ? p.region : "全部",
        channel: typeof p.channel === "string" ? p.channel : "全部",
        foreign: null,
      };
    }
  } catch {
    /* 非本页格式的 scope 值按原样展示 */
  }
  return { region: "全部", channel: "全部", foreign: raw };
}

function chartOf(raw: string | undefined): ChartValue {
  return normalizeChartType(raw);
}

export function PreferencesPage() {
  const { me, ready } = useAuth();
  const csrf = me?.csrf_token || "";

  const [prefs, setPrefs] = useState<Record<string, string> | null>(null);
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [saving, setSaving] = useState(false);
  const [busyKey, setBusyKey] = useState("");
  const [msg, setMsg] = useState<Msg>(null);

  const [unit, setUnit] = useState<UnitValue>("yuan");
  const [chart, setChart] = useState<ChartValue>("");
  const [region, setRegion] = useState("全部");
  const [channel, setChannel] = useState("全部");

  const applySaved = useCallback((p: Record<string, string> | null) => {
    const scope = decodeScope(p?.[KEY_SCOPE]);
    setUnit(
      p?.[KEY_UNIT] === "cent" || p?.[KEY_UNIT] === "wan" ? p[KEY_UNIT] : "yuan"
    );
    setChart(chartOf(p?.[KEY_CHART]));
    setRegion(scope.region);
    setChannel(scope.channel);
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    try {
      const body = await fetchPreferences();
      setPrefs(body.preferences);
      setRevision(body.revision);
      applySaved(body.preferences);
    } catch (e) {
      setPrefs(null);
      setLoadError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [applySaved]);

  useEffect(() => {
    if (ready) void load();
  }, [ready, load]);

  const onSave = async () => {
    if (!csrf) {
      setMsg({ kind: "err", text: "请先登录后再保存偏好" });
      return;
    }
    setSaving(true);
    setMsg(null);
    let rev = revision;
    try {
      if (unit !== (prefs?.[KEY_UNIT] ?? "yuan")) {
        rev = (await savePreference(csrf, KEY_UNIT, unit, rev)).revision;
      }
      if (chart !== (prefs?.[KEY_CHART] ?? "")) {
        if (chart === "") {
          if (prefs?.[KEY_CHART]) {
            rev = (await deletePreference(csrf, KEY_CHART)).revision;
          }
        } else {
          rev = (await savePreference(csrf, KEY_CHART, chart, rev)).revision;
        }
      }
      const wantScope = encodeScope(region, channel);
      if (wantScope !== (prefs?.[KEY_SCOPE] ?? "")) {
        if (wantScope) {
          rev = (await savePreference(csrf, KEY_SCOPE, wantScope, rev))
            .revision;
        } else if (prefs?.[KEY_SCOPE]) {
          rev = (await deletePreference(csrf, KEY_SCOPE)).revision;
        }
      }
      setRevision(rev);
      // 诚实提示：与已保存值一致时零提交，不说"已保存"误导用户以为写入了
      const noChange =
        unit === (prefs?.[KEY_UNIT] ?? "yuan") &&
        chart === (prefs?.[KEY_CHART] ?? "") &&
        wantScope === (prefs?.[KEY_SCOPE] ?? "");
      setMsg({
        kind: "ok",
        text: noChange ? "没有可保存的修改：与已保存的设置一致" : "偏好已保存",
      });
      await load(); // 重新拉取，与服务端 revision 对齐
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        setMsg({ kind: "err", text: "偏好已被其他会话更新，已重新加载，请重试" });
      } else {
        setMsg({ kind: "err", text: e instanceof Error ? e.message : String(e) });
      }
      await load().catch(() => undefined);
    } finally {
      setSaving(false);
    }
  };

  const onDeleteKey = async (key: string) => {
    if (!csrf || !prefs?.[key]) return;
    setBusyKey(key);
    setMsg(null);
    try {
      await deletePreference(csrf, key);
      setMsg({ kind: "ok", text: "已删除该项偏好" });
      await load();
    } catch (e) {
      setMsg({ kind: "err", text: e instanceof Error ? e.message : String(e) });
      await load().catch(() => undefined);
    } finally {
      setBusyKey("");
    }
  };

  /** 删除默认地区 / 默认渠道之一：另一半仍保留时改写 scope，否则整项删除。 */
  const clearScopePart = async (part: "region" | "channel") => {
    if (!csrf || !prefs?.[KEY_SCOPE]) return;
    const scope = decodeScope(prefs[KEY_SCOPE]);
    if (part === "channel" && scope.foreign) return;
    const enc = scope.foreign
      ? ""
      : encodeScope(
          part === "region" ? "全部" : scope.region,
          part === "channel" ? "全部" : scope.channel
        );
    setBusyKey(`${KEY_SCOPE}:${part}`);
    setMsg(null);
    try {
      if (enc) {
        await savePreference(csrf, KEY_SCOPE, enc, revision);
      } else {
        await deletePreference(csrf, KEY_SCOPE);
      }
      setMsg({ kind: "ok", text: "已删除该项偏好" });
      await load();
    } catch (e) {
      setMsg({ kind: "err", text: e instanceof Error ? e.message : String(e) });
      await load().catch(() => undefined);
    } finally {
      setBusyKey("");
    }
  };

  const scope = decodeScope(prefs?.[KEY_SCOPE]);
  const savedUnit = prefs?.[KEY_UNIT];
  const savedChart = prefs?.[KEY_CHART];
  const regionValue = scope.foreign ?? (scope.region !== "全部" ? scope.region : "");
  const channelValue =
    !scope.foreign && scope.channel !== "全部" ? scope.channel : "";

  const radioStyle = {
    minWidth: "auto",
    display: "inline-flex",
    alignItems: "center",
    gap: 4,
  } as const;
  const radioInputStyle = { height: "auto", margin: 0 } as const;

  return (
    <div>
      <div className="page-head">
        <h2>个人偏好</h2>
        <p className="page-sub">仅影响本人显示与默认条件</p>
      </div>

      {loadError ? (
        <div className="panel">
          <p className="note" role="alert" style={{ margin: 0 }}>
            {loadError}
          </p>
          <div className="form-row" style={{ marginTop: 10, marginBottom: 0 }}>
            <button
              type="button"
              className="btn-ghost"
              onClick={() => void load()}
              disabled={loading}
            >
              {loading ? "加载中…" : "重试"}
            </button>
          </div>
        </div>
      ) : !ready || (loading && prefs === null) ? (
        <div className="state-loading">
          <span className="dot" />
          正在加载偏好…
        </div>
      ) : (
        <>
          <div className="cols-2">
            <div className="panel">
              <h3>偏好设置</h3>
              <div className="form-row">
                <label>金额单位</label>
                <label style={radioStyle}>
                  <input
                    type="radio"
                    name="pref-unit"
                    checked={unit === "yuan"}
                    onChange={() => setUnit("yuan")}
                    style={radioInputStyle}
                  />
                  元
                </label>
                <label style={radioStyle}>
                  <input
                    type="radio"
                    name="pref-unit"
                    checked={unit === "wan"}
                    onChange={() => setUnit("wan")}
                    style={radioInputStyle}
                  />
                  万元
                </label>
                <label style={radioStyle}>
                  <input
                    type="radio"
                    name="pref-unit"
                    checked={unit === "cent"}
                    onChange={() => setUnit("cent")}
                    style={radioInputStyle}
                  />
                  分
                </label>
              </div>
              <div className="form-row">
                <label>默认图表</label>
                <select
                  value={chart}
                  onChange={(e) => setChart(e.target.value as ChartValue)}
                >
                  <option value="">自动选择</option>
                  <option value="bar">柱图</option>
                  <option value="line">折线图</option>
                  <option value="pie">饼图</option>
                  <option value="table">表格</option>
                </select>
                <span className="hint">
                  饼图仅在数据无负值且单位一致时启用，否则运行时自动回退柱图。
                </span>
              </div>
              <div className="form-row">
                <label>默认筛选</label>
                <select
                  aria-label="默认地区"
                  value={region}
                  onChange={(e) => setRegion(e.target.value)}
                >
                  {REGION_OPTIONS.map((r) => (
                    <option key={r} value={r}>
                      {r}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="默认渠道"
                  value={channel}
                  onChange={(e) => setChannel(e.target.value)}
                >
                  {CHANNEL_OPTIONS.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
                <span className="hint">当前授权范围内</span>
              </div>
              <div className="form-row" style={{ marginTop: 14, marginBottom: 0 }}>
                <button
                  type="button"
                  onClick={() => void onSave()}
                  disabled={saving || !csrf}
                >
                  {saving ? "保存中…" : "保存偏好"}
                </button>
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => {
                    applySaved(prefs);
                    setMsg({ kind: "ok", text: "已恢复为已保存的显示设置" });
                  }}
                  disabled={saving}
                >
                  恢复显示默认
                </button>
              </div>
              {!me ? (
                <p className="note" style={{ marginTop: 10, marginBottom: 0 }}>
                  请先登录后再保存偏好。
                </p>
              ) : null}
              {msg ? (
                <p
                  className={msg.kind === "ok" ? "note note-info" : "note"}
                  role={msg.kind === "ok" ? undefined : "alert"}
                  style={{ marginTop: 10, marginBottom: 0 }}
                >
                  {msg.text}
                </p>
              ) : null}
            </div>

            <div className="panel">
              <h3>实时预览</h3>
              <div className="kpi">
                <div className="label">示例金额</div>
                <div className="value">
                  {unit === "yuan" ? "80000 元" : unit === "wan" ? "8.00 万元" : "8000000 分"}
                </div>
              </div>
              <p className="hint" style={{ margin: "6px 0 12px" }}>
                示例金额，不重新计算业务数字。
              </p>
              <dl className="kv">
                <dt>默认图表</dt>
                <dd>{chart ? CHART_LABEL[chart] : "自动选择"}</dd>
                <dt>默认地区</dt>
                <dd>{region}</dd>
                <dt>默认渠道</dt>
                <dd>{channel}</dd>
              </dl>
              <div className="note note-info" style={{ marginTop: 12 }}>
                当轮明确条件优先；偏好不改变指标公式或权限
              </div>
            </div>
          </div>

          <div className="panel">
            <h3>已保存偏好</h3>
            <p className="muted" style={{ margin: "0 0 10px" }}>
              逐项管理本人偏好，不保存多套方案。
            </p>
            <table>
              <thead>
                <tr>
                  <th>偏好</th>
                  <th>当前值</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>金额单位</td>
                  <td>
                    {savedUnit ? (
                      UNIT_LABEL[savedUnit] || savedUnit
                    ) : (
                      <span className="muted">未设置</span>
                    )}
                  </td>
                  <td>
                    <button
                      type="button"
                      className="btn-ghost"
                      onClick={() => {
                        setUnit(
                          savedUnit === "cent" || savedUnit === "wan"
                            ? savedUnit
                            : "yuan"
                        );
                        setMsg({ kind: "ok", text: "已回填金额单位到上方表单" });
                      }}
                      disabled={saving || !!busyKey}
                    >
                      编辑
                    </button>{" "}
                    <button
                      type="button"
                      className="btn-danger-ghost"
                      onClick={() => void onDeleteKey(KEY_UNIT)}
                      disabled={!savedUnit || !csrf || saving || busyKey === KEY_UNIT}
                      title={!savedUnit ? "该项当前未保存" : undefined}
                    >
                      {busyKey === KEY_UNIT ? "删除中…" : "删除"}
                    </button>
                  </td>
                </tr>
                <tr>
                  <td>图表偏好</td>
                  <td>
                    {savedChart ? (
                      CHART_LABEL[savedChart] || savedChart
                    ) : (
                      <span className="muted">未设置</span>
                    )}
                  </td>
                  <td>
                    <button
                      type="button"
                      className="btn-ghost"
                      onClick={() => {
                        setChart(chartOf(savedChart));
                        setMsg({ kind: "ok", text: "已回填图表偏好到上方表单" });
                      }}
                      disabled={saving || !!busyKey}
                    >
                      编辑
                    </button>{" "}
                    <button
                      type="button"
                      className="btn-danger-ghost"
                      onClick={() => void onDeleteKey(KEY_CHART)}
                      disabled={!savedChart || !csrf || saving || busyKey === KEY_CHART}
                      title={!savedChart ? "该项当前未保存" : undefined}
                    >
                      {busyKey === KEY_CHART ? "删除中…" : "删除"}
                    </button>
                  </td>
                </tr>
                <tr>
                  <td>默认地区</td>
                  <td>
                    {regionValue ? (
                      regionValue
                    ) : (
                      <span className="muted">未设置</span>
                    )}
                  </td>
                  <td>
                    <button
                      type="button"
                      className="btn-ghost"
                      onClick={() => {
                        setRegion(scope.region);
                        setMsg({ kind: "ok", text: "已回填默认地区到上方表单" });
                      }}
                      disabled={saving || !!busyKey}
                    >
                      编辑
                    </button>{" "}
                    <button
                      type="button"
                      className="btn-danger-ghost"
                      onClick={() => void clearScopePart("region")}
                      disabled={
                        !regionValue || !csrf || saving || busyKey === `${KEY_SCOPE}:region`
                      }
                      title={!regionValue ? "该项当前未保存" : undefined}
                    >
                      {busyKey === `${KEY_SCOPE}:region` ? "删除中…" : "删除"}
                    </button>
                  </td>
                </tr>
                <tr>
                  <td>默认渠道</td>
                  <td>
                    {channelValue ? (
                      channelValue
                    ) : (
                      <span className="muted">未设置</span>
                    )}
                  </td>
                  <td>
                    <button
                      type="button"
                      className="btn-ghost"
                      onClick={() => {
                        setChannel(scope.channel);
                        setMsg({ kind: "ok", text: "已回填默认渠道到上方表单" });
                      }}
                      disabled={saving || !!busyKey}
                    >
                      编辑
                    </button>{" "}
                    <button
                      type="button"
                      className="btn-danger-ghost"
                      onClick={() => void clearScopePart("channel")}
                      disabled={
                        !channelValue ||
                        !csrf ||
                        saving ||
                        busyKey === `${KEY_SCOPE}:channel`
                      }
                      title={!channelValue ? "该项当前未保存" : undefined}
                    >
                      {busyKey === `${KEY_SCOPE}:channel` ? "删除中…" : "删除"}
                    </button>
                  </td>
                </tr>
              </tbody>
            </table>
            <p className="hint">删除某项后，不再用作未来默认；历史明确条件保留。</p>
          </div>
        </>
      )}
    </div>
  );
}
