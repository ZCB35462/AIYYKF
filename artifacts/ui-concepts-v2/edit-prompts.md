# 图内文案定向修正

日期2026-10-24。每项使用初稿为编辑目标，仅修正指定内容。

## 05-history

原因：历史摘要将地区误写渠道并引入无证据原因建议

```text
Edit only the main selected history result's user-question text and bottom findings text. Keep every other pixel/layout/header/navigation/chart/number/font/style unchanged. User question must read 上月期间净收款为什么下降？主要差在哪个渠道？. Replace the three bottom bullet findings with exactly: 线上净收减少2.00万元；线下本期持平。 / 支付与退款分别按发生时间统计。 / 以上为统计贡献，尚未证明业务根因。. Do not write 华东渠道, 活动节奏, 因果原因 or unverified reasons anywhere in these replacement findings. Keep historical snapshot warning and 检查后恢复 button. The image remains a design mockup, no real test claims.
```

## 07-preferences

原因：偏好只按单项管理，不新增多套方案或快速切换功能

```text
Edit only the bottom saved-settings panel. Preserve all other page regions and visual styling exactly. Replace 我的已保存设置 and its multi-profile sentence/table with heading 已保存偏好, subtext 逐项管理本人偏好，不保存多套方案。. A simple four-row table columns 偏好 / 当前值 / 操作: 金额单位 / 万元 / 编辑 删除; 图表偏好 / 自动选择 / 编辑 删除; 默认地区 / 华东 / 编辑 删除; 默认渠道 / 全部 / 编辑 删除. Remove profile names 日常分析、门店分析 and text about multiple presets or fast switching. Keep 保存偏好 and 恢复显示默认 buttons. Bottom notice 删除某项后，不再用作未来默认；历史明确条件保留。. Keep sidebar, top form, live amount preview and all other elements unchanged.
```

## 08-agent-config

原因：模型能力必须探测，禁止由型号说明或下拉控件伪装已确认能力

```text
Make a precise small text/control edit only, retaining the complete existing layout and other content. Under 请求模型 change helper sentence to 是否支持工具调用，以实际能力探测结果为准。. For 工具调用能力 render 待验证 as a read-only amber result badge, without dropdown arrow or editable selection. Add adjacent compact outlined button 探测能力. Remove the decorative input character counters 7/50 and 15/200. Keep model name mimo-v2.6-pro, connection reference, five tab labels, pending candidate/sandbox, and disabled 激活 unchanged. No claim of actually connected or verified.
```

## 11-feedback-admin

原因：纠正反例说明并统一与业务反馈页的示例日期

```text
Preserve the entire layout and style, change only these specified short texts. In regression table row 相邻反例, explanation must be 旧订单当期退款已计入。; row 原问题 explanation 与独立复核一致。; row 同义改写 explanation 同条件结果一致。; row 权限边界 explanation 越权请求被拒绝。. Do not write 不包含上月退款的样本已计入. Change F-026 submission date everywhere it appears to 2026-02-18 10:24 (queue may show 2026-02-18). F-025 date 2026-02-12; F-024 date 2026-02-05. Keep 570→565, 本次已纠正/共享候选待发布, six admin navigation entries, footer design-example label and all other elements unchanged.
```

## 12-evaluation-release

原因：净收不称收入，去掉暗示新增灰度平台的文案并统一示例日期

```text
Preserve the whole page layout and appearance. Edit only the specified regression sample questions and explanatory microcopy, dates. Regression question rows: 原问题＝历史订单本月退款，为什么没有算进去？; 同义改写＝本月成功退款是否包含历史订单？; 相邻跨期反例＝上月下单、本月退款应计入哪期？; 权限边界＝无权账号能否读取退款明细？. Explanations respectively 与独立复核一致 / 同条件结果一致 / 按退款成功发生期核对 / 越权请求被拒绝. Do not call net cash 收入 or add profit or causation. In release notice area only keep 发布不授予数据权限；新任务固定新快照；恢复旧会话核对依赖。 and 修改候选后旧验证失效，需重新运行相关回归。. Remove any recommendation about 灰度/分阶段/企业发布周期 and any notify-others suggestion. Candidate cand-demo-02/F-026 dates 2026-02-19 14:20; other history dates can stay as generic history. Keep synthetic marker 非实测成绩, candidate hash and six-menu sidebar.
```

## 13-runtime-permissions

原因：删除未定义的毛利率完成样例，将当前分析指标明确为期间净收

```text
Retain all layout/style/navigation/status and permission controls. Edit text only: replace the selected run question and matching list summary with 对比本月与上月净收款，按渠道分析变化. In first trace description, replace 销售额 with 期间净收款，核对指标M03. Replace the lower completed run question 查询TOP10产品的毛利率 with 查询TOP10可售库存. Never show profit or margin as a supported completed metric. Remove the selected run 重新运行 button; use 查看运行详情 instead, without adding mutation controls. Keep all demonstration counts labelled 示例计数, masked technical panels, 未授予/disabled permission edit, and design-example footer.
```

## 14-agent-retrieval

原因：统一Agent五组配置，权限过滤只读，明确embedding依赖

```text
Precisely edit only top tabs and the named helper controls/text, preserving the rest of this page. The five tab labels left to right must exactly match the other Agent page: 基本与模型 / 提示词与工具 / 数据与知识 (active) / 上下文与记忆 / 预算与失败. Replace cut-profile helper 支持并行实验 with 支持同题对照实验. The 权限过滤 value 服务器绑定 must be a read-only badge/text, no dropdown/edit arrow. Bottom note must read 过滤或top-k变化不一律重嵌入；embedding模型或切块变化需兼容索引。. Keep currentE2/candidateE3未验证, real-style Qdrant reference, sample chunk/token values, 未运行 sandbox and disabled activate. No new tabs or experiment platform.
```
