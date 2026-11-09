# D0 前端与交付自检证据（evidence-frontend）

- 验证人：verify-qa（task-3）
- 日期：2026-11-09（Asia/Shanghai）
- Worktree：`.agents/worktrees/governed-dm-implementation`（分支 governed-dm-implementation）
- 范围声明：本次仅做验证与证据采集；未修改任何业务源码/测试、未 git 提交。唯一新写文件为本文件。前端 `node_modules/`、`dist/`、`node_modules/.tmp-esbuild/`（诊断用临时目录）为依赖/构建产物（git 忽略）。git status 中其余 M/?? 条目均为其他成员的既有改动，非本次验证产生。

---

## 1. node / npm 可用性

- 命令：`node --version; npm --version; Test-Path node_modules`
- 执行目录：`demos/aiyykf/frontend`
- 退出码：0
- 关键输出：
  ```
  v24.21.0
  11.19.0
  node_modules: MISSING
  ```
- 结论：**PASS**（工具链可用；node_modules 初始缺失）

## 1b. 安装前端依赖（node_modules 缺失，需先装）

- 命令：`npm ci --no-audit --no-fund`
- 执行目录：`demos/aiyykf/frontend`
- 退出码：0
- 关键输出：
  ```
  added 107 packages in 49s
  npm warn install-scripts 1 package has install scripts not yet covered by allowScripts:
  npm warn install-scripts   esbuild@0.21.5 (postinstall: node install.js)
  ```
- 结论：**PASS**（联网安装成功；npm 11 allowScripts 未放行 esbuild postinstall，仅警告，见"已知环境限制"）

## 2. 前端测试

- 命令：`npm test -- --run`
- 执行目录：`demos/aiyykf/frontend`
- 退出码：0
- 关键输出：
  ```
  RUN  v2.1.9 .../demos/aiyykf/frontend
  Test Files  17 passed (17)
       Tests  117 passed (117)
  Duration  2.22s
  ```
- 结论：**PASS**（17 个测试文件 / 117 用例全部通过，失败 0）

## 3. 前端构建（规范命令，默认环境）

- 命令：`npm run build`
- 执行目录：`demos/aiyykf/frontend`
- 退出码：1（两次运行结果一致，非偶发）
- 关键输出：
  ```
  > tsc -b && vite build
  vite v5.4.21 building for production...
  ✓ 632 modules transformed.
  x Build failed in 7.03s
  error during build:
  [vite:esbuild-transpile] remove C:\Users\admin\AppData\Local\Temp\esbuild-<hash>: Access is denied.
  ```
- 结论：**FAIL**（类型检查 `tsc -b` 通过、632 模块转换成功，失败点仅为 esbuild 删除宿主 Temp 临时文件被拒；属环境问题，非代码问题，见下方 3b/3c 佐证）

## 3b. 诊断：Temp 目录普通文件创建/删除探针

- 命令：`node -e "writeFileSync(tmp); unlinkSync(tmp)"`（os.tmpdir()）
- 执行目录：`demos/aiyykf/frontend`
- 退出码：0
- 关键输出：
  ```
  probe unlink: OK
  ```
- 结论：**PASS**（Temp 目录 ACL 对普通文件正常；失败特定于 esbuild 临时文件的删除，疑似句柄占用/杀软扫描）

## 3c. 诊断：TEMP 重定向后的构建

- 命令：`$env:TEMP=$env:TMP='node_modules\.tmp-esbuild'; npm run build`
- 执行目录：`demos/aiyykf/frontend`
- 退出码：0
- 关键输出：
  ```
  ✓ 632 modules transformed.
  dist/index.html                 0.40 kB │ gzip:   0.30 kB
  dist/assets/index-Dz61KpFN.css  18.65 kB │ gzip:   4.20 kB
  dist/assets/index-DJ0Rki9q.js 1,378.50 kB │ gzip: 453.70 kB
  ✓ built in 5.59s
  ```
- 结论：**PASS**（产物 dist/ 正常产出；同版本代码在 Docker Linux 构建内同样成功，见第 6 条 → 代码构建本身健康）

## 4. 交付自检脚本

- 命令：`powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify-delivery.ps1`
- 执行目录：`demos/aiyykf`
- 退出码：0
- 关键输出：
  ```
  == 交付自检汇总
    OK      : 13
    PENDING : 4   （本人才能做的事，脚本不代签）
    MISSING : 0
  VERIFY-DELIVERY OK
  ```
- 明细：OK 13（资产 7、lock sha256、tests:baseline 1578/1578、modelrun 真跑 3 份、trajectories 6 份）；MISSING 0；PENDING 4：
  1. owner:manual-ui —— 本人实操签核（manual-ui-*.md）
  2. owner:learning —— docs/learning/04 的 50 个单元本人记录
  3. owner:mock-interview —— 约 15 分钟模拟面试（本人参与）
  4. http:health —— API 未在跑（http://127.0.0.1:8765）（注：第 6 条演示栈现已起在 8765，复查该项可翻 OK）
- 结论：**PASS**（脚本自身判定 VERIFY-DELIVERY OK；PENDING 为需"本人"完成项，脚本不代签）

## 5. Docker 可用性

- 命令：`docker version`
- 执行目录：`demos/aiyykf`
- 退出码：0
- 关键输出：
  ```
  Client: Version 29.8.0 (windows/amd64, Context: desktop-linux)
  Server: Docker Desktop 4.91.0 (239619), Engine 29.8.0 (linux/amd64)
  containerd v2.3.4 / runc 1.4.3
  ```
- 结论：**PASS**（Client/Server 均可用）

## 6. 一键演示脚本

- 命令：`bash scripts/demo-one-command.sh`（经 Git Bash `C:\Program Files\Git\bin\bash.exe` 运行；PATH 上的 `bash` 是 WSL 拦截器且 WSL 内无 /bin/bash，见"已知环境限制"）
- 执行目录：`demos/aiyykf`
- 超时设置：900s（15 分钟）；实际用时约 2 分钟，未超时
- 退出码：0
- 关键输出：
  ```
  [OK] containers started  [OK] backend is live (after 1s)
  [OK] logged in as permission_admin  [OK] logged in as ops_east
  [OK] dataset generated  [OK] dataset activated (retail-demo-v1)
  [OK] the stack answered
  [stub-answer] 2月的支付成功金额是多少？
  [!] 本次回答来自脚本化 stub —— 未配置模型密钥，Agent 没有真的推理。
  failed    : 0
  DEMO READY
  ```
- 附注：docker build 中前端 `npm run build` 在 Linux 容器内一次成功（632 modules → dist 3 个文件），进一步佐证第 3 条为宿主 Temp 环境问题。演示栈保持运行：backend(8765, healthy) / frontend(5173, healthy) / qdrant(6333)；停止方式 `KEEP_UP=0 bash scripts/demo-one-command.sh` 或 `docker compose -f infra/compose.yaml down`。
- 结论：**PASS**（8 步全 OK、failed=0、DEMO READY；应答为脚本化 stub，因 worktree 无 .env/模型密钥，属脚本诚实声明的预期行为）

---

## 汇总

| # | 项 | 结论 |
|---|----|------|
| 1/1b | node/npm + 依赖安装 | PASS |
| 2 | npm test -- --run | PASS（17 文件 / 117 用例，失败 0） |
| 3 | npm run build（规范环境） | FAIL（环境性：esbuild 删 Temp 文件被拒） |
| 3b/3c | 构建诊断（Temp 探针 / TEMP 重定向 / Docker 内构建） | PASS（证明代码构建健康） |
| 4 | verify-delivery.ps1 | PASS（OK 13 / PENDING 4 / MISSING 0） |
| 5 | docker version | PASS |
| 6 | demo-one-command.sh | PASS（DEMO READY，failed=0） |

## 已知环境限制

1. **宿主 Temp 目录与 esbuild**：默认 `C:\Users\admin\AppData\Local\Temp` 下 esbuild 临时文件删除稳定报 `Access is denied`（两次复现）；同目录普通文件删除正常，TEMP 重定向后 `npm run build` 成功、Docker Linux 构建也成功 → 属宿主环境（疑似杀软扫描/文件句柄占用）问题，不代表项目代码缺陷。规避：构建时将 TEMP/TMP 指向可写目录，或在容器内构建。
2. **bash 环境**：PATH 中 `bash` 指向 WSL 拦截器，而 WSL 仅装 docker-desktop 发行版、无 `/bin/bash`，直接 `bash ...` 失败；本次改用 Git for Windows 的 `C:\Program Files\Git\bin\bash.exe` 原样运行脚本（脚本本身零改动）。
3. **无 .env / 模型密钥**：worktree 的 `demos/aiyykf/.env` 不存在，demo-one-command.sh 按设计降级为脚本化 stub 应答并明示"没有真的推理"；如需真模型问答，需补 .env（本次未创建，属配置不属于验证授权范围）。
4. **npm allowScripts**：npm 11 未放行 esbuild@0.21.5 的 postinstall（`node install.js`），`npm ci` 有警告但不影响 vitest 与构建。
5. **后端 pytest 未执行**：按任务指示留给 Lead 全量运行，避免互相干扰；`demos/aiyykf/backend` 下文件未做任何改动。
6. **演示栈遗留状态**：docker compose 三容器仍在运行（8765/5173/6333 端口被占）；这是脚本默认 KEEP_UP=1 行为，供人工 UI 签核使用，如需释放端口按上文停止。
7. **构建/依赖产物**：`frontend/node_modules`、`frontend/dist`、`frontend/node_modules/.tmp-esbuild` 为依赖与构建产物（已被 git 忽略），非源码改动。
