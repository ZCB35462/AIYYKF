# E2E 用例分档与运行说明（结构档 / 内容档）

背景：真模型 ask 观测延迟 6.6–13.2s 且偶发"直答不走工具"，把**锚定模型输出的断言**和**确定性的结构断言**混在同一等待预算里会造成时序 flake。因此分两档管理：

## 两档定义

| 档 | 断言对象 | 等待策略 | 跑在哪 |
|---|---|---|---|
| **结构档** | DOM 结构/路由守卫/按钮态/门禁文案/脚本化造数 —— 不锚定模型生成内容 | 元素出现即断言，显式短 timeout 即可 | **stub 栈**（空模型密钥）：确定、无时延 flake |
| **内容档** | 真模型产出（金额/归因/六段内容/收割/摘要一致性） | 条件等待：先挂 `/api/analysis/ask` 响应监听再点提问，等响应到达 + 结果卡渲染（显式 30–90s），禁止固定 sleep 门 | 规范栈（真模型） |

已按此原则把各 spec 的固定 `waitForTimeout(8000/3000/2500)` 与 5s 短 expect 改为条件等待（见各 spec 内注释）；断言一条未删。

## 归属清单

- **纯结构档**（npm run test:e2e:structure 即这些文件）：`shell.spec.ts`、`admin.spec.ts`、`datasets.spec.ts`（脚本化造数）、`eval-run.spec.ts`（本身就验证 stub 档门禁）、`capture-job-state.spec.ts`（用例内 skip，留档）。
- **纯内容档**：`probe-ask`（诊断/结果块）、`probe-askview`、`probe-attribution`、`probe-canvas`、`probe-dedoff`、`probe-dims`、`probe-drill`、`probe-fewshot`、`probe-nodrill`、`probe-period`、`probe-reconcile`、`probe-sixcard`、`probe-sqlarea`、`probe-knowledge-diagnostics`（第 1 条问答）、`human-journey`、`full-pass` F2/F2b/F3–F11/F14。
- **混合（结构断言但需提问驱动出卡）**：`wave2-structure` 01、`workspaces` 第 3 条、`probe-knowledge-diagnostics` 第 2 条（纯结构）/第 1 条（内容）。混合件的结构部分写成确定性断言（不锚定数字），但需要真模型栈把结果卡驱动出来。

## 如何以空 key 起 stub 栈

模型配置不烤进镜像（infra/compose.yaml）：shell 显式环境变量 > `demos/aiyykf/.env`（env_file，可缺省）。空 key 起 stub：

```bash
cd demos/aiyykf
# 1) 确认 shell 没有导出模型密钥（有则 unset）
env | grep AIYYKF_MODEL_API_KEY || echo "shell 未导出，OK"
# 2) 让 .env 不供给密钥：临时备份并置空（跑完恢复）
cp .env .env.stub.bak
#    编辑 .env：把 AIYYKF_MODEL_API_KEY=... 改为 AIYYKF_MODEL_API_KEY=
docker compose -f infra/compose.yaml up -d --force-recreate backend
# 3) 验证 stub 档：model_config 应为 false（真实档为 true）
curl -s http://127.0.0.1:8765/health/ready
# 恢复：mv .env.stub.bak .env && docker compose -f infra/compose.yaml up -d --force-recreate backend
```

stub 档下问答应答来自脚本化 stub，且响应会明示"本次回答来自脚本化 stub"（脚本/后端诚实声明，不冒充真模型）。
`bash scripts/demo-one-command.sh` 在无 .env 时也会以同样方式降级并打印 SKIP/说明。

## 常用命令

```bash
npm run test:e2e            # 全量（25 spec，规范栈）
npm run test:e2e:structure  # 结构档子集（建议 stub 栈）
npx playwright test tests/wave2-structure.spec.ts   # 单文件
```
