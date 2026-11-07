已达本次代理的最大步骤上限，工具已停用，以下为纯文本评审意见（第3轮：文档切块与上下文工程），并附工作小结。

## 一、三层"上下文"的拆分立场

接受 Codex 第3轮的三层拆法，并落成三个独立目标与三份证据：

1. **文档切块（导入期）**：目标是"边界不破坏语义单元＋可定位回原文"，证据是分块配置＋原文 offset 对照表；
2. **检索后上下文组装（单次请求期）**：目标是"预算内提供完整证据并可引用"，证据是 ContextManifest；
3. **对话记忆（会话期）**：目标是"保留已澄清条件与业务状态、裁剪不失真"，证据是会话状态与裁剪记录。三者预算、失败状态分开定义，不能用"chunk_size=1200、overlap=200"一句回答覆盖全部。

## 二、必须回应的六个问题（逐条表态）

1. **ID 冲突**：接受。`doc_id@version#section_id` 在同章节多窗口下会互相覆盖。修正为业务 `chunk_id = doc_id@version#section_id#splitter_profile#ordinal#start-end`（同一输入＋同一配置稳定），point UUID5 映射加入 splitter_profile 与 index_generation；payload 保留 parent_id、source_hash、start/end 行号与索引代。
2. **切块变了不能直接比旧金标准**：接受。required_chunk_ids 只能锚在策略无关的稳定单位——原文行号区间或事实断言（如"R05 归属二月退款"），各策略 Recall 一律先映射到"锚点被其块覆盖"再计算；禁止拿 A 策略的 chunk_id 集合去评 B 策略。
3. **字符 ≠ token**：接受并要求记录三件事：长度函数（len 按字符计是默认近似，若用 tokenizer 计数须记名字与版本）、embedding 模型最大输入与截断标记、生成模型窗口上限。向量维度是第四件事，与前三者不混谈。
4. **不能改写真实制度适配块大小**：同意且加一条硬约束——源文档只读；超过块上限的长条文只能拆成带独立编号的子块并保留父标题，**拆分动作本身要记入 manifest**（哪条规则被拆、子块编号），且不得删减条件/公式/例外。若一份真实制度没法拆干净，宁可出"块超限"告警，也不动原文。
5. **引用只能来自实际提供的证据**：接受。最终 citation 的 chunk_id 必须属于 `packed_block_ids`（实际传给模型的块），只在候选集里没进上下文的 ID 一律拒绝；候选合法≠依据成立。Agent 跨轮同理：不在当前允许集的旧引用必须重新 read_source/组装后才能用。
6. **overlap 不是万能药**：明确写进文档：overlap 只缓解边界截断，会增加重复噪声、提高去重压力与成本；对"条件分散在两处"的跨段问题无效，那要靠邻段扩展/父子结构或多路召回解决。

对 Qdrant/Chroma/FAISS 的表述按 Codex 修正收窄：Chroma 是否可配 HNSW 按版本核实再写；FAISS 部分索引支持删除/选择器，准确说法是"索引库不带完整数据库生命周期服务"；Qdrant 单向量 profile 是本项目一致性策略，不否认 named vectors 存在。

## 三、两种分块策略与父子/邻段实验

- **策略 A（基线）**：固定 token 窗口＋overlap，机械可复现，故意暴露边界切断问题；
- **策略 B（主推）**：按标题/条文/段落结构切块，超限长段再按句子拆可追溯子块，保留标题链、公式、表头、条件与行号。
- **实验 C（可开关）**：child 命中后扩父段/邻段（仅同版本同 scope），观察覆盖率↑与噪声↑的权衡。不做"所有问题塞整篇"；只报实测对比，不说"递归切块更好"这种背诵结论。

## 四、ContextManifest（字段级）与预算不足状态

```
ContextManifest = {manifest_version, splitter_profile, index_generation,
  candidate_ids, expanded_ids, packed_block_ids,
  blocks: [{chunk_id, source_hash, start_line, end_line, tokens}],
  dropped_ids: [{chunk_id, reason: budget|duplicate|irrelevant|stale_history|version_mismatch}],
  budget: {window, system, tool_schema, history, question, evidence, output_reserve, safety_margin},
  actual_total, reserve_left, approx_tokens: true|false}
```

预算不足的明确状态机：去重 → 裁过旧历史 → 去无关片段 → 按完整句段缩减；若缩减会丢失关键条件（如退款归属条件被砍），终态置 `needs_clarification` 或 `insufficient_evidence` 并在 manifest 标 `reason=critical_condition_lost`，**禁止截断后装完整回答**。输出 quote/URL 永远由后端按 packed 块切片生成。

## 五、对话记忆层

保留用户问题、已澄清条件、业务状态（如待确认 preview）；旧回答与旧检索片段不作为事实来源。裁剪规则：优先删旧检索片段与旧回答，保留系统约束与工具调用/结果配对（不孤立删 tool message）；模型/索引/指标版本变更后旧引用标记 stale 并重查。只记可观察事件。

## 六、本人操作 / 故障注入 / 面试追问

- **操作**：同一原文跑 A/B 两种分块看边界；开关父段扩展看覆盖与噪声；把预算调小看 manifest 里 dropped 原因；删旧历史留澄清条件；换索引代看引用重查。
- **故障注入**：故意把"退款归属条件"切开成两块（A 策略下必失败）；塞入超长条文触发"块超限"；让模型引用候选但未 packed 的 ID 应被拒。
- **面试追问**："chunk_id 为什么这么设计？切块变了 Recall 怎么比？字符和 token 差在哪？overlap 什么时候没用？上下文超预算砍哪条、凭什么？引用合法就等于结论对吗？"证据=原文锚点表、分块配置、ContextManifest、同题对照结果。

**明确推荐**：三层分开设计与留证；ID 含 splitter_profile/ordinal/index_generation；金标准锚定原文区间；策略 A/B 对照＋父子扩展可开关；ContextManifest 落地为产物文件；预算不足走显式状态不装完整；Qdrant/Chroma/FAISS 表述按修正版收窄。

---

**工作小结**：本轮已完成"上下文工程"三层拆分（导入切块/检索后组装/对话记忆），给出两种分块策略＋父子扩展实验、含 splitter_profile 与 index_generation 的 ID 修正、策略无关金标准锚点方案、字段级 ContextManifest 与预算不足状态机、引用仅限实际提供证据的硬约束、对话裁剪规则，以及每层的本人操作/故障注入/面试追问清单，并逐条回应了六个必答问题与向量库表述收窄。
**未完成事项**：retrieval/rerank 对照设计、Agent 归属与循环契约、评测口径、修改建议汇总等后续轮次未展开；未落到实施计划任务文本（本轮禁开发/改文件）。
**建议下一步**：第4轮做检索/RRF 融合/rerank 对照实验设计，第5轮定 Agent 放知识还是取数并给循环契约，第6轮评测与"目标 vs 实测"口径，第7轮汇总成对三份计划的逐任务修订清单。