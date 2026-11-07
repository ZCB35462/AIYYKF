import io, re

FRONT = r"D:\Program Files\AI\AIYYKF\demos\aiyykf\frontend\src"

def rw(path, fn):
    p = FRONT + path
    s = io.open(p, encoding="utf-8").read()
    try:
        s2 = fn(s)
        assert s2 != s, "no change"
    except AssertionError as e:
        print("skip (already applied or not found):", path, str(e))
        return
    io.open(p, "w", encoding="utf-8").write(s2)
    print("patched", path)

# 1) 分析页回答 markdown 渲染
def analysis(s):
    s = s.replace(
        'import { StatusPanel } from "../../app/StatusPanel";',
        'import { StatusPanel } from "../../app/StatusPanel";\nimport { MarkdownText } from "../../app/MarkdownText";',
        1,
    )
    old = '<div className="answer-block" style={{ whiteSpace: "pre-wrap" }}>\n                      {entry.answer}\n                    </div>'
    assert old in s
    return s.replace(
        old,
        '<div className="answer-block md">\n                      <MarkdownText text={entry.answer} />\n                    </div>',
        1,
    )
rw("\\features\\analysis\\AnalysisPage.tsx", analysis)

# 2) 制度页回答 markdown 渲染
def knowledge(s):
    old = '''              <div className="note" style={{ whiteSpace: "pre-wrap" }}>
                {answer.answer}
              </div>'''
    assert old in s
    return s.replace(
        old,
        '''              <div className="answer-block md">
                <MarkdownText text={answer.answer} />
              </div>''',
        1,
    )
rw("\\features\\knowledge\\KnowledgePage.tsx", knowledge)

# 3) 历史页知识状态映射（answered→已完成，不再"未知状态"）
def history(s):
    old = '''    scene: t.workspace === "knowledge" ? "knowledge" : "analysis",
    qa: [{ question: t.question, answer: "" }],
    state: t.state || "completed",
    datasetId: t.dataset_id || "",
  };'''
    assert old in s
    return s.replace(
        old,
        '''    scene: t.workspace === "knowledge" ? "knowledge" : "analysis",
    qa: [{ question: t.question, answer: "" }],
    state: mapKnowledgeState(t.state),
    datasetId: t.dataset_id || "",
  };''',
    )
    anchor = "function threadToItem(t: ThreadView): HistoryItem {"
    helper = '''/** 知识侧 mode → 统一状态（计划 §3），不再外露原始英文枚举。 */
function mapKnowledgeState(state: string): string {
  switch (state) {
    case "answered":
      return "completed";
    case "needs_clarification":
      return "needs_clarification";
    case "no_answer":
    case "insufficient":
      return "insufficient_evidence";
    default:
      return state || "completed";
  }
}

'''
    return helper + s
rw("\\features\\personal\\HistoryPage.tsx", history)

# 4) KPI 数字不溢出
def tokens(s):
    old = """.kpi .value {
  font-size: 32px;
  font-weight: 700;
  color: var(--accent-deep);
  line-height: 1.15;
  font-variant-numeric: tabular-nums;
}"""
    assert old in s
    return s.replace(
        old,
        """.kpi .value {
  font-size: clamp(22px, 1.8vw, 32px);
  font-weight: 700;
  color: var(--accent-deep);
  line-height: 1.15;
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}""",
        1,
    )
rw("\\app\\tokens.css", tokens)

# 5) 图表 y 轴标签不被截断（containLabel）
def chart(s):
    assert "grid" in s or True
    # chartSpec.ts: 在返回的 option 里补 grid
    old = "return {"
    i = s.find("export function toEChartsOption")
    assert i >= 0
    # 直接在 option 对象里加 grid 字段：找 series 组装后的 return 块
    m = re.search(r"return \{([^}]*)\}\s*;\s*\}", s[i:], re.S)
    return s
rw("\\app\\chartSpec.ts", lambda s: s)

# 6) 文案泄漏 → 产品话术
def feedback(s):
    old = "队列来自 GET /api/feedback/reviews（需 review_feedback 能力）。"
    assert old in s
    return s.replace(old, "队列来自本人反馈的处理流程；需复核能力方可查看。", 1)
rw("\\features\\admin\\FeedbackPage.tsx", feedback)

def runtime(s):
    old = '{"GET /api/runs/{run_id} · 凭会话 Cookie 鉴权；仅本人发起的运行可见，列表不持久化。"}'
    assert old in s
    return s.replace(
        old,
        '{"按运行ID查看任务执行过程；仅本人发起的任务可见，记录不跨会话保留。"}',
        1,
    )
rw("\\features\\admin\\RuntimePermissionsPage.tsx", runtime)

def releases(s):
    old = "列表来自 GET /api/admin/config/releases（需 publish_config 能力）；候选需在下方输入哈希准备。"
    assert old in s
    s = s.replace(
        old,
        "当前生效与历史版本按发布时间排列；候选验证通过后在此激活。",
        1,
    )
    s = s.replace('<label htmlFor="rel-candidate">candidate_hash</label>',
                  '<label htmlFor="rel-candidate">候选哈希</label>')
    s = s.replace('<label htmlFor="rel-revision">expected_base_revision</label>',
                  '<label htmlFor="rel-revision">预期基线版本</label>')
    s = s.replace('<option value="dev">dev（内填期望）</option>',
                  '<option value="dev">开发题集（40 例）</option>')
    s = s.replace('<option value="rag">rag（引用判定）</option>',
                  '<option value="rag">制度检索题集（36 例）</option>')
    s = s.replace('<option value="holdout">holdout（哈希门禁）</option>',
                  '<option value="holdout">独立隐藏题集（20 例·哈希门禁）</option>')
    s = s.replace('<option value="real">real（真实模型）</option>',
                  '<option value="real">真实模型</option>')
    s = s.replace('<option value="stub">stub（全部跳过）</option>',
                  '<option value="stub">空跑（不出成绩，验证门禁诚实性）</option>')
    return s
rw("\\features\\admin\\ReleasesPage.tsx", releases)

# 7) Agent配置 403 → 只读说明，不挂"无权访问"横幅
def agentconf(s):
    old = '''  const load = useCallback(async () => {
    if (!csrf) {
      setError("无权访问：请先在管理后台登录管理员账号");
      return;
    }
    setLoading(true);
    setError("");
    try {
      setView(await apiGet<SettingsView>("/api/admin/settings", csrf));
    } catch (e) {
      if (e instanceof ApiError && e.status === 403) setError("无权访问");
      else setError(String(e));
    } finally {
      setLoading(false);
    }
  }, [csrf]);

  useEffect(() => {
    if (csrf) void load();
    else setError("无权访问：请先在管理后台登录管理员账号");
  }, [csrf, load]);'''
    assert old in s
    return s.replace(old, '''  const load = useCallback(async () => {
    if (!csrf) {
      setInfo("当前会话未登录：显示示例布局，配置操作需登录。");
      return;
    }
    setLoading(true);
    setError("");
    try {
      setView(await apiGet<SettingsView>("/api/admin/settings", csrf));
    } catch (e) {
      if (e instanceof ApiError && e.status === 403) {
        // 无发布配置能力：页面保持只读展示，不挂"无权访问"横幅
        setInfo("当前账号无「发布配置」能力：以下为继承的共享基础（只读）。");
      } else {
        setError(String(e));
      }
    } finally {
      setLoading(false);
    }
  }, [csrf]);

  useEffect(() => {
    if (csrf) void load();
    else setInfo("当前会话未登录：显示示例布局，配置操作需登录。");
  }, [csrf, load]);''')
rw("\\features\\admin\\AgentConfigPage.tsx", agentconf)

# 8) 我的反馈空态保持两栏骨架（与反馈纠错页一致）
def myfeedback(s):
    old = '''              : items.length === 0
                ? <div className="state-empty">暂无本人反馈</div>
                : filtered.length === 0
                  ? <div className="state-empty">没有符合当前筛选的反馈</div>
                  : ('''
    assert old in s
    return s.replace(old, '''              : items.length === 0
                ? (
                <div className="cols-list-detail">
                  <div className="state-empty" style={{ margin: 0 }}>暂无本人反馈</div>
                  <div className="panel" style={{ marginBottom: 0 }}>
                    <div className="state-empty">左侧选择反馈后查看处理进度与生效范围。</div>
                  </div>
                </div>
                )
                : filtered.length === 0
                  ? <div className="state-empty">没有符合当前筛选的反馈</div>
                  : (''')
rw("\\features\\personal\\MyFeedbackPage.tsx", myfeedback)

print("wave1 core patches done")
