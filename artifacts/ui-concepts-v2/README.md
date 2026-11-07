# AIYYKF完整页面效果图 v2

日期：2026-10-24。生成方式：内置image_gen。当前选定**14张图，覆盖12个主页面＋2个重点状态**，连续编号01—14；01、02保留原认可图，03重新采用六入口后台纠错版。其余为补充页和状态图。

这些是静态设计效果图，不是当前程序截图；图中数据、制度、账号、连接、版本、日期、计数与通过状态均为合成示例。本轮不据图片声称功能已实现、模型已连通或测试已通过。

## 当前选定索引

|编号|页面|路由|类型|重点|
|---|---|---|---|---|
|[图01 经营分析](./01-analysis.png)|经营分析|`/analysis`|主页面|中文结果/比较下钻/依据，业务不审SQL|
|[图02 制度办理](./02-knowledge.png)|制度办理|`/knowledge`|主页面|步骤/材料/原文引用与缺项|
|[图03 后台反馈与纠错](./03-admin-feedback.png)|后台反馈与纠错|`/admin/feedback`|主页面|六入口后台、570→565隔离故障、回归/待发布|
|[图04 登录](./04-login.png)|登录|`/login`|主页面|账号登录、服务端授权，无角色提权开关|
|[图05 我的历史](./05-history.png)|我的历史|`/history`|主页面|历史快照与检查后恢复分开|
|[图06 我的反馈](./06-my-feedback.png)|我的反馈|`/my-feedback`|主页面|本次纠正/共享候选待发布分开|
|[图07 个人偏好](./07-preferences.png)|个人偏好|`/preferences`|主页面|四项白名单偏好，非多套方案/全局记忆|
|[图08 Agent配置](./08-agent-config.png)|Agent配置|`/admin/agents`|主页面|两场景档/五分组/能力探测/草案验证/沙盒|
|[图09 数据与场景](./09-data-generator.png)|数据与场景|`/admin/datasets`|主页面|造数参数/十类场景/候选与当前库隔离|
|[图10 资料与口径](./10-documents-metrics.png)|资料与口径|`/admin/assets`|主页面|九类制度/版本/适用/阅读范围/关联指标|
|[图11 评测与发布](./11-evaluation-release.png)|评测与发布|`/admin/releases`|主页面|精确候选/相关回归/兼容/有权激活|
|[图12 运行与权限](./12-runtime-permissions.png)|运行与权限|`/admin/runtime`|主页面|可观察执行事件/计数/脱敏依据/授权边界|
|[图13 知识Agent检索配置](./13-agent-retrieval.png)|知识Agent检索配置|`/admin/agents`|重点状态|两切块/E0–E3/实际上下文/兼容索引/只读权限|
|[图14 生成任务详情](./14-generator-job.png)|生成任务详情|`/admin/datasets`|重点状态|运行中且已请求取消；资格待检查不能激活|

## 一致性与版本选择

- 03不再使用旧四入口后台。当前后台统一Agent配置、数据与场景、资料与口径、反馈与纠错、评测与发布、运行与权限六入口。
- 08与13的Agent分组统一为基本与模型、提示词与工具、数据与知识、上下文与记忆、预算与失败。
- 03/06/11对齐F-026跨期退款示例，570→565与当前纠正/共享待发布分开；F-025日期与制度办理范围已对齐。
- 偏好按四项白名单管理，不加多套方案；净收不叫收入/利润；能力由探测只读显示，权限由服务器绑定；取消意图与终态分开。
- 原图与生成试稿均保留。`drafts/`内不作为当前实施选图；编号经过整理，生成过程记录的初始编号与当前01—14不同，以本索引/manifest为准。

[一致性检查说明](./consistency-review.md) · [图片清单与hash](./manifest.json) · [初次提示词](./prompts.md) · [定向修改提示词](./edit-prompts.md) · [最后案例对齐](./final-consistency-edit.json) · [文件/链接检查结果](./validation.json)

## 全套效果图

### 图01 经营分析

中文结果/比较下钻/依据，业务不审SQL。

![经营分析](<D:/Program Files/AI/AIYYKF/artifacts/ui-concepts-v2/01-analysis.png>)

### 图02 制度办理

步骤/材料/原文引用与缺项。

![制度办理](<D:/Program Files/AI/AIYYKF/artifacts/ui-concepts-v2/02-knowledge.png>)

### 图03 后台反馈与纠错

六入口后台、570→565隔离故障、回归/待发布。

![后台反馈与纠错](<D:/Program Files/AI/AIYYKF/artifacts/ui-concepts-v2/03-admin-feedback.png>)

### 图04 登录

账号登录、服务端授权，无角色提权开关。

![登录](<D:/Program Files/AI/AIYYKF/artifacts/ui-concepts-v2/04-login.png>)

### 图05 我的历史

历史快照与检查后恢复分开。

![我的历史](<D:/Program Files/AI/AIYYKF/artifacts/ui-concepts-v2/05-history.png>)

### 图06 我的反馈

本次纠正/共享候选待发布分开。

![我的反馈](<D:/Program Files/AI/AIYYKF/artifacts/ui-concepts-v2/06-my-feedback.png>)

### 图07 个人偏好

四项白名单偏好，非多套方案/全局记忆。

![个人偏好](<D:/Program Files/AI/AIYYKF/artifacts/ui-concepts-v2/07-preferences.png>)

### 图08 Agent配置

两场景档/五分组/能力探测/草案验证/沙盒。

![Agent配置](<D:/Program Files/AI/AIYYKF/artifacts/ui-concepts-v2/08-agent-config.png>)

### 图09 数据与场景

造数参数/十类场景/候选与当前库隔离。

![数据与场景](<D:/Program Files/AI/AIYYKF/artifacts/ui-concepts-v2/09-data-generator.png>)

### 图10 资料与口径

九类制度/版本/适用/阅读范围/关联指标。

![资料与口径](<D:/Program Files/AI/AIYYKF/artifacts/ui-concepts-v2/10-documents-metrics.png>)

### 图11 评测与发布

精确候选/相关回归/兼容/有权激活。

![评测与发布](<D:/Program Files/AI/AIYYKF/artifacts/ui-concepts-v2/11-evaluation-release.png>)

### 图12 运行与权限

可观察执行事件/计数/脱敏依据/授权边界。

![运行与权限](<D:/Program Files/AI/AIYYKF/artifacts/ui-concepts-v2/12-runtime-permissions.png>)

### 图13 知识Agent检索配置

两切块/E0–E3/实际上下文/兼容索引/只读权限。

![知识Agent检索配置](<D:/Program Files/AI/AIYYKF/artifacts/ui-concepts-v2/13-agent-retrieval.png>)

### 图14 生成任务详情

运行中且已请求取消；资格待检查不能激活。

![生成任务详情](<D:/Program Files/AI/AIYYKF/artifacts/ui-concepts-v2/14-generator-job.png>)

