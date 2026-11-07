# 本轮任务与当前已定方案

用户问：“要不要加入从RPA影刀获取数据的环节，有些公司可能有这个需求。还有我应该学习哪些内容，配合项目面试，以及项目要准备哪些环境软件。跟小米模型继续头脑风暴。”

背景以本人澄清为准：大专，前外包18K，实际主要网易数帆平台可视化建模/离线与SQL取数；无Python/Shell跑批与实时生产经验。面试卡Python/Shell/PySpark/组件/实时；现在做AI应用个人项目，AI可辅助实现，本人应能读改、排错和验证。不能因为新做RPA或Python个人实践，倒灌成既往企业生产经历。预算/工期/薪资底线未确认。

当前设计：家居日用品全渠道零售/分销，全链采购/收货/销售支付/履约/库存预留/售后退回质检退款/调拨盘点报损等合成数据；九类虚构公司制度（含请假考勤报销）；两业务工作台、后台Agent配置与数据场景等六入口。无业务实现，demos为空，只有三旧计划与v6—v9设计/效果图。

v9已关闭默认：LangGraph唯一Agent运行时；QuerySpec唯一业务查询路径，grounded_sql首版关闭；普通授权明确只读自动执行、业务不审SQL。生成核心同步函数，正式Web单本地任务子进程+持久job记录，非队列平台；比较卡附单条M03“净收变化提示”，通用异常系统/定时推送后置。真实向量库/embedding、两切块/上下文、BM25/dense/RRF/rerank E0–E3仍完整学习目标。RPA若加是来源适配，不重开这些结论、不默认新增Agent或自动执行审批/付款/退款。

官方资料核对（Codex读，未安装/实测）：影刀 https://www.yingdao.com/product/ 列网页/文件/Excel自动化、元素和异常处理；https://www.yingdao.com/buy 社区版免费面向个人等非商业使用，运行器部分支持，付费/企业功能不同。https://www.yingdao.com/yddoc/rpa/zh-CN 帮助入口存在，但静态抓取不能核验全部指令细节。不能据此保证个人账户有API/MCP/无人值守调度或企业适用许可，也不使用官网效率营销数字作成果。优先讨论本人开发、手动触发的最小文件交接链，而非购买企业版/远程调度。

本机只读核实（去标识）：Windows11 Home64位，约64GB内存；C盘余约14GB、D盘余约79GB。Python3.12.10/Git2.55/VSCode/Chrome/Edge/WPS已查安装或命令；Node24/npm11已命令验证（未必项目必需）。DockerDesktop4.91已装、client29.8可见，但LinuxEngine管道不存在，Server为空；WSL2的docker-desktop发行版是Stopped，未启动，不能说损坏。影刀在已查卸载注册表/常用命令中未确认，便携安装/登录许可未知。项目根无.venv/requirements等环境文件；全局Python有FastAPI/Uvicorn/Pydantic/HTTPX/pytest，未检出LangGraph、qdrant-client、embedding本地库、BM25、SQLGlot、pandas/openpyxl/Faker。全局包不等于项目依赖兼容或可运行，不需重装全部工具。

请独立推荐：是否加入RPA，放在哪个阶段/真实价值、最小来源→校验→候选数据→只读AI链；学习顺序与能现场做的证据；必须/可选/暂缓软件和已装待验的区别。不要把“有企业可能需要”说成所有公司都要RPA，不用岗位概率/薪资/天数假数据。
