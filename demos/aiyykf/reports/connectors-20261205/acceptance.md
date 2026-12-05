# MySQL / Doris 连接器真库验收记录

日期：2026-12-05（Asia/Shanghai）

范围：本地隔离 Docker 实例，仅用于连接器验收；未接触正式服务、正式数据卷或生产容器。

## 环境

| 项目 | 值 |
|---|---|
| MySQL | `mysql:8.4`，容器 `aiyykf-mysql-connector-acceptance`，宿主端口 `13306` |
| Doris | `apache/doris:all-in-one-4.1.5-full`，容器 `aiyykf-doris-connector-acceptance`，宿主端口 `19030/18030/18040` |
| 测试库 | `retail` |
| 表/视图 | `cash_events`、`inventory_events`、`dm_cash`、`dm_cash_daily`、`dm_inventory` |
| 账号 | 只读账号 `aiyykf_reader`；MySQL 写权限账号 `aiyykf_writer`；Doris 写权限账号 `aiyykf_writer` |

## 结果

| 检查 | MySQL | Doris |
|---|---|---|
| 连接测试 | 通过 | 通过 |
| 结构发现 | 通过 | 通过 |
| 表/字段原生注释 | 通过（表和字段） | 通过（字段；4.1.5 建表未接受表级 COMMENT） |
| 视图定义读取 | 通过 | 通过 |
| 只读查询 | 通过 | 通过 |
| 写操作阻断 | 通过（会话只读） | 通过（写权限账号被拒绝） |
| 视图结构指纹 | 通过 | 通过（连接器侧） |

命令：

```powershell
$env:AIYYKF_TEST_MYSQL_DSN='mysql://aiyykf_reader:<reader-password>@127.0.0.1:13306/retail'
$env:AIYYKF_TEST_MYSQL_SCHEMA='retail'
$env:AIYYKF_TEST_MYSQL_WRITER_DSN='mysql://aiyykf_writer:<writer-password>@127.0.0.1:13306/retail'
$env:AIYYKF_TEST_DORIS_DSN='doris://aiyykf_reader:<reader-password>@127.0.0.1:19030/retail'
$env:AIYYKF_TEST_DORIS_SCHEMA='retail'
$env:AIYYKF_TEST_DORIS_WRITER_DSN='doris://aiyykf_writer:<writer-password>@127.0.0.1:19030/retail'
python -m pytest tests/test_mysql_doris_connector_real.py -q
```

结果：`3 passed`。

## 边界

- 这是一次性本地实例验收，不等于客户生产数据库验收；正式库仍需确认网络、账号授权、TLS、连接池和轮换策略。
- Doris 4.1.5 的建表语句没有接受表级 `COMMENT`，所以表注释为空；字段注释读取已通过。产品侧需要为 Doris 提供人工表注释维护入口或确认目标版本的表注释语法。
- MySQL 与 Doris 的视图定义读取依赖账号拥有 `SHOW VIEW`/`SHOW_VIEW_PRIV`；缺少该权限时连接器不会伪造定义指纹。
- 本轮没有在正式服务里创建连接、切换数据集或发布语义版本。

## 收尾

验收后应删除两个临时容器，避免占用端口和磁盘：

```powershell
docker rm -f aiyykf-mysql-connector-acceptance aiyykf-doris-connector-acceptance
```
