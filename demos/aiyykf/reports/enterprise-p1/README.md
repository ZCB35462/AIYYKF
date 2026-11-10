# P1-A 企业知识库构建报告（README）

- 日期：2026-11-10｜构建器：scripts/build_enterprise_kb.py（可复现：只读 zsk 源 + P0-A 冻结清单 + 词典/裁决，一次重跑即重建全部产物）
- 产物：assets/enterprise-demo/{vocabulary.yaml, adjudications.yaml, manifest.json, docs/*.md（100 篇）}
- 红线核查：zsk 源零改动（只读）；assets/reviewed-corpus/ 未触碰；产物不 commit；未改任何产品代码；文末溯源只写相对路径（绝对路径泄漏扫描 = 0）

## 验证结果（corpus.build_document / parse_frontmatter 全量）

| 项 | 结果 |
|---|---|
| 生成篇数 | **100**（与 P0 doc-manifest 100 条一一对应） |
| 解析失败数 | **0**（parse_frontmatter + build_document 全过，含必需字段/effective_range/read_scopes 校验） |
| 12 类计数 | 人力资源12/财务报销10/信息安全12/行政办公6/产品技术12/合规法务8/会议纪要与决策10/培训材料8/销售客户8/研发流程5/质量测试5/入职与赋能4 = 100 ✓ |
| read_scopes 无 * | ✓（100/100；tech/legal/security 为 P0-A 已论证的新 scope，corpus.READ_SCOPE_VOCABULARY 冻结未动——见「已知限制」） |
| 旧口径残留 | 0（OA 系统知识库/归口部门/归口管理部门/自生效之日起 全清；月结口径唯一「每月 10 日」×10 处） |
| 绝对路径泄漏 | 0（溯源行格式：zsk/<相对路径>｜源版本｜源 SHA256｜裁决引用） |

## 留候选区（status=candidate）：**10 篇**，原因

会议纪要与决策 ZSK-MTG-061..070 全部 10 篇留候选区：

1. **历史记录不改写正文**：会议纪要是决议的原始记录，改写正文等于伪造历史；
   构建器对其零正文替换（含术语/日期绑定也不动），仅加「裁决注记」与溯源。
2. 其中 **ZSK-MTG-062/063/070 三篇携带与唯一口径直接冲突的表述**：
   063「非核心模块不低于 70%」vs ADJ-F07（≥80%）；062「账龄超过 90 天」与
   070「账龄超过 180 天」互斥（ADJ-F08 裁定 90 天）。注记指向 adjudications.yaml。
3. 权限提示：纪要含具体人名与决议追溯，read_scopes=[manager(+主题 scope)]；
   如需全员可见，应先产出脱敏版（doc-permissions.md 风险提示）。

其余 90 篇为 active（正文已按 ADJ-F01..F-13 改写至唯一口径）。

## 裁决与改写摘要（adjudications.yaml 为唯一裁决源）

- ADJ-F01 责任部门 80 篇错配 → 分类归口映射改写（培训 072/074 例外=归口+供稿）
- ADJ-F02 月结日唯一口径「每月 10 日前完成上月单据归档与付款」——
  **P1 全文扫描补获 ZSK-FIN-017/018 的「每月 1 日」变体**（P0 单位词过滤未及），
  月结冲突实为 8 篇 6 变体（1/2/5/7/10/15 日），已全部归一
- ADJ-F03/F04 异常上报唯一口径：4 小时内上报信息技术部（安全归口）；
  确认为安全事件按 ZSK-SEC-026 于 1 小时内上报（异常≠事件，各有唯一时限）
- ADJ-F05 销售负责人报价审批上限唯一 800 元/5%（权限矩阵 ZSK-SAL-081 为真源）
- ADJ-F06 专项费用会签门槛唯一 1500 元，合规审核归法务合规部
- ADJ-F07 单元测试覆盖率唯一 ≥80%（A 类 90%）（ZSK-QA-094/096）
- ADJ-F08 长账龄应收唯一 90 天（分档沿用 ZSK-SAL-084 的 30/60/90）
- ADJ-F09 悬空机构引用（安全委员会/数据治理委员会/技术委员会）→「管理层（…待设立）」
- ADJ-F10 模板唯一真源=文档协作平台知识库（**扩为全局系统名映射**，含 ZSK-TRN-073）
- ADJ-F11 术语唯一「责任部门」；ADJ-F12 试用期以劳动合同约定为准（ZSK-HR-005）
- ADJ-F13 附则绑定生效日期（每篇写明自身 effective_date）

## frontmatter 约定（与 backend corpus.DocumentMeta 严格一致）

8 个必需字段：doc_id（源编号）/ version（源版本）/ title / category（12 类）/
status（active|candidate）/ effective_range（"{生效日期}/" 开端）/
applicability_event（分类事件词）/ read_scopes（P0-A 权限建议，无 *）。
不添加 DocumentMeta 之外的字段；owner/溯源等信息在正文与 manifest.json。

## 已知限制

1. **read_scopes 新词（tech/legal/security）仅在数据层声明**：corpus.READ_SCOPE_VOCABULARY
   是产品冻结词表（tests/test_m0_knowledge_scope.py 钉住），本任务红线「不改产品代码」
   故未登记 —— 给演示账号授权这三个 scope、或把它们并入产品词表，需要后续产品任务
   （建议连同 doc-permissions.md 的映射走一次 K01 词表变更评审）。
2. 会议纪要 10 篇留候选区不改写正文（历史真实性优先），其中 3 篇的冲突口径
   由裁决注记承载 —— 若后续要将其转 active，需人工决议记录补正后重跑构建器。
3. 责任部门替换为整词替换（错配部门名→归口），个别文档正文若把错配部门名用于
   第三方场景也会一并替换 —— P0 语料为虚拟测试语料，未发现此类第三方用例；
   正式语料入库前应抽查替换后的职责段落。
4. 全部 100 篇源文档标注「虚拟测试语料」（is_synthetic=true）——本库为 P1 联调
   演示库，正式文本替换后重跑构建器即可重建。
