# AIYYKF 供应链与密钥扫描（2026-12-05）

范围：当前 `8d27ec9` 代码、后端 `requirements.lock`、前端 `package-lock.json`、Git 跟踪文件中的常见密钥模式。

结论：已执行的部分未发现已知 Python/JavaScript 依赖漏洞、依赖断链或常见云/代码托管密钥模式；这不是完整供应链认证，基础镜像、Semgrep、Trivy、Gitleaks 和 Schemathesis 仍未执行。

## 已执行

| 检查 | 命令 | 结果 |
|---|---|---|
| Python 依赖漏洞 | `pip-audit -r demos/aiyykf/backend/requirements.lock --format json` | 无已知漏洞，`fixes=[]` |
| Python 依赖一致性 | `python -m pip check` | `No broken requirements found.` |
| 前端依赖漏洞 | `npm audit --json` | 0 info / low / moderate / high / critical |
| 跟踪文件密钥模式 | 对 `git grep` 的私钥、OpenAI、GitHub、Slack、AWS、Google API key 常见模式扫描 | 6 类模式均为 0 命中 |

后端审计环境：干净临时虚拟环境，严格安装 `requirements.lock`；关键版本包括 FastAPI 0.165.0、Pydantic 2.14.4、LangGraph 1.2.25、psycopg 3.3.9。

前端审计环境：`package-lock.json` 对应 npm 11.19.0；审计统计 prod 17、dev 142、optional 53，共 158 个依赖。

## 未执行与边界

- 未执行 OS 包、Docker 基础镜像和完整 SBOM 扫描。
- 本机没有 Semgrep、Trivy、Gitleaks 和 Schemathesis，未用未安装工具冒充通过。
- 密钥模式扫描只覆盖常见格式和 Git 跟踪文件，不证明不存在业务数据、运行时配置或未跟踪文件中的秘密。
- `npm audit` 与 `pip-audit` 依赖公开漏洞数据库；结果只代表扫描时已知漏洞。
- 该报告不替代 R09 真实模型、R10 企业用户或权限反例验收。

## 后续

在可用 CI 或隔离机器上补：

1. Semgrep 规则扫描和 Trivy 镜像/文件系统扫描。
2. Gitleaks 全历史扫描。
3. Schemathesis 对只读 API 的契约测试。
4. SBOM 生成、基础镜像固定和依赖更新策略。
