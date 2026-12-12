# 任务拆解与执行情况

## 总体状态

第 05 节初始化、第 06 节 CLI Runtime、第 07 节 Chat、第 08 节任务调度与
Watchdog、第 09 节 Automation、第 10 节 MCP/草案/Skill、第 11 节外部
Connector、第 12 节 Agent/SuperAgent，以及第 13 节受控 Inbox 已完成。Chat
已接入 MySQL 会话/消息/Run、有界 SSE、停止、Local
续聊、保存失败和重启中断恢复。Task 已接入持久化队列、唯一 Task Run、
Scheduler/Worker/Watchdog、受控模板、事件、用量、交付文件和独立审阅。
Automation 已接入一次性/五段 Cron、IANA 时区与 DST、服务端预览、启停、
同事务创建普通 Task、触发历史、重叠跳过和人工中断核查。
平台 MCP 已接入官方 SDK Streamable HTTP、按运行短期授权、工具白名单、真实
Task/Agent 草案确认/继续和幂等事务创建；Skill CRUD、绑定和运行资料准备已
接入，但 Skill 不会被执行，也不保证真实模型遵循。
外部 Connector 已接入 MySQL 配置/凭据/测试/调用记录、SDK 真实工具发现、
地址与重定向边界、Chat/Task 服务端允许列表注入、Codex `enabled_tools`、
Mock 只读工具调用和 React 管理页面。
Agent 已迁入 MySQL，支持普通/超级类型、多平台 Session、角色/Skill/Connector
快照、Agent 级 Chat 单轮锁、任务分派和 SuperAgent 成员草案。
Inbox 已支持 Mock Event 去重/过滤/等待窗口、固定 Batch、由当前员工
SuperAgent 执行的独立分析 Run、六类建议、人工确认建 Task、真实状态跟踪和
默认关闭的固定澄清推进。
第 15 节已完成规则路由、员工 Token 配额、统一用量归因、价格估算、
敏感输入拦截和脱敏审计，并接入 Chat、Task、Automation、MCP 与 Inbox。
Mock、Local 与 Docker 契约已验证；Codex CLI 已确认安装和命令协议，并在显式
加载受信任本机配置后完成真实 MCP 草案与确认后任务创建链路。
生产工作区供给、后端容器的 Docker Engine 访问和真实 Codex 授权记录在
[待确认问题](open-questions.md)。

## 执行清单

| 状态 | 任务 | 结果 |
| --- | --- | --- |
| 完成 | 检查仓库与输入资料 | 初始仓库只有 `materials/` 和空 `docs/`；无既有代码/AGENTS 冲突；`materials/` 未修改 |
| 完成 | 建立项目概况与约束 | 根目录新增 `AGENTS.md`，包含产品定位、技术栈、模块、测试与只读约束 |
| 完成 | 后端依赖锁定 | `pyproject.toml` + `uv.lock`，Python 3.12 |
| 完成 | 应用入口和路由 | FastAPI 工厂、`/api/v1` 路由、OpenAPI |
| 完成 | 配置与超时 | 根目录 `.env`、环境变量优先、3 秒数据库超时 |
| 完成 | 统一响应和错误 | 200/422/404/405/500/503 信封与稳定错误码 |
| 完成 | 请求标识和 JSON 日志 | 服务端 UUID、响应头、JSON、访问日志一致；Uvicorn 日志同样 JSON |
| 完成 | MySQL 与 Alembic | 惰性同步引擎、独立会话、`system_metadata` 首条迁移 |
| 完成 | 健康检查 | live 不查库；ready 查库并安全返回 200/503 |
| 完成 | 前端工作台外壳 | 接近 Demo 的顶部导航、Agent 列表、对话区、工作信息区 |
| 完成 | 页面与空状态 | 工作台、任务、工作成果、管理四页可切换；业务区域不伪造数据 |
| 完成 | 真实服务状态 | 首屏请求相对 `/api`；加载、可用、不可用三态；手动重试 |
| 完成 | 响应式页面 | 1440px 和 390px 视口检查；窄屏导航可滚动，页面无横向溢出 |
| 完成 | 自动化测试 | 后端 10 项、前端 3 项 |
| 完成 | Docker 构建 | Python/Node/Nginx/MySQL 固定版本镜像构建成功 |
| 完成 | Compose 部署 | 三服务健康、Nginx 同源代理、容器迁移和数据库结构验证 |
| 完成 | 文档 | README、AGENTS、设计、决策、执行、验收和问题清单 |
| 完成 | Runtime 契约 | 请求、句柄、事件、结果、错误、能力与显式注册表 |
| 完成 | 运行状态机 | 单消费者、取消/超时竞争、终态唯一、显式释放和 10 分钟回收 |
| 完成 | 有界输出 | stdout/stderr 并发排空、64 KiB 单条展示限制、1 MiB 事件缓冲 |
| 完成 | Mock CLI | 成功、stderr、非零退出、错误结果、慢输出、大输出和测试会话/用量 |
| 完成 | Local 环境 | POSIX 独立进程组、工作区/符号链接校验、白名单环境和受控停止 |
| 完成 | Docker 环境 | 临时容器、无网络、非 root、资源限制、env-file 和清理确认 |
| 完成 | Codex 适配 | `exec --json`、线程 ID、沙箱、脱敏协议夹具、错误/未知类型/用量映射 |
| 完成 | Runtime 自检与演示 | `python -m app.runtime.demo` 无 Web 贯通和自检输出 |
| 完成 | Runtime 测试 | Local 契约、协议夹具和可选 Docker 集成测试 |
| 完成 | Chat 数据迁移 | Session、Message、Chat Run、CLI 关联、Usage 从空库迁移 |
| 完成 | Chat API | 新建、列表、历史、发送 SSE、停止，404/409/422 契约 |
| 完成 | Chat 后台监管 | accepted 先入队、Runtime 句柄关联、唯一事件读取者、终态保存 |
| 完成 | Chat 故障处理 | 取消、断线、保存失败重试、重启 service_interrupted 阻塞 |
| 完成 | Chat 页面与代理 | 会话、消息、流式、停止、安全文本、Nginx 无缓冲 |
| 完成 | Chat 自动化测试 | 后端 51 passed（1 Docker 项跳过），前端 8 passed |
| 完成 | Task 数据迁移 | Task、唯一 Task Run、Event、Usage、Artifact 从空库迁移 |
| 完成 | Task 调度 | 先保存 queued、立即唤醒、周期兜底、条件领取和本实例并发上限 |
| 完成 | Task Worker | 独立工作区、受控模板、独占 Runtime 事件、结果/用量/文件保存 |
| 完成 | Task Watchdog | 无输出提醒去重、总时限停止、句柄期限和重启中断恢复 |
| 完成 | Task API | 创建、列表、详情、事件游标、取消、模板、文件、下载和审阅 |
| 完成 | Task 页面 | 创建预填、状态筛选、3 秒轮询、停止、过程、结果、文件、用量和审阅 |
| 完成 | Task 自动化测试 | 后端 63 passed（1 Docker 项跳过），前端 9 passed |
| 完成 | Automation 数据迁移 | Automation 配置、触发历史、计划点唯一约束和稳定索引 |
| 完成 | Automation 时间规则 | 五段 Cron、列表/范围/步长、日期星期 OR、上海/UTC、DST 和五年边界 |
| 完成 | Automation 触发事务 | TaskService 调用方事务入口；Task、历史、下一次时间同提交/回滚 |
| 完成 | Automation 重叠与核查 | 最后一次实际 Task 检查、跳过历史、中断核查和幂等确认 |
| 完成 | Automation API 与页面 | CRUD、预览、启停、分页历史、Task 跳转和真实页面 |
| 完成 | Automation 自动化测试 | 时间规则、接口事务、三类写入失败回滚和前端交互 |
| 完成 | MCP Server | 官方 SDK `2.3.0`、Bearer 鉴权、Host/Origin、工具过滤和协议测试 |
| 完成 | 任务草案与授权 | 讨论/继续轮授权、确认/取消/过期/撤销、跨会话与跨身份隔离 |
| 完成 | MCP 创建 Task | 草案行锁、同事务消费、真实 Task 关联、并发幂等和回滚 |
| 完成 | Chat 继续链路 | 确认后新 Run、MCP 调用、真实 Task 链接和页面状态 |
| 完成 | Skill 管理 | MySQL CRUD、软删除、纯文本安全页面和运行时加载边界 |
| 完成 | 第 10 节测试 | SDK 真实现代/legacy 协议、前端草案和 Skill 交互 |
| 完成 | Connector 数据与凭据 | 配置/凭据版本、Fernet 密文、身份作用域、软删除和测试状态 |
| 完成 | Connector 协议 | 官方 SDK 初始化/发现、无认证/令牌、超时/协议/授权错误、地址固定和禁止重定向 |
| 完成 | Connector 运行注入 | Chat/Task 服务端白名单、Task 快照交集、Codex 工具硬过滤和 Mock 真实调用 |
| 完成 | Connector 审计与页面 | 调用事件、工具摘要、CRUD/启停/授权/测试/撤销/删除和前端测试 |
| 完成 | Agent 数据与迁移 | 旧教学 Agent 映射、普通 Agent、SuperAgent 唯一约束、Skill/Connector 绑定与 `0007` |
| 完成 | Agent 与 Session | 多平台 Session、当前 Session、跨 Session Chat 锁和软删除竞争检查 |
| 完成 | Agent 运行资料 | 角色/性格、Skill 文件与索引、Chat/Task 快照、撤权和清理 |
| 完成 | SuperAgent 成员草案 | `list_agents`/`prepare_agent`、人工确认、`create_agent` 和幂等事务 |
| 完成 | Task Agent 分派 | 草案执行 Agent、版本/Skill/Connector 复核、Worker 运行快照 |
| 完成 | Agent 页面与测试 | 列表/创建/编辑/软删除、打开当前聊天、成员草案卡片和前端测试 |
| 完成 | Inbox 来源与 Event | 服务端 Mock fixture、可信属性、32 KiB 截断、业务唯一键和重复返回原记录 |
| 完成 | 过滤、时间与固定 Batch | P0/P1/P2/IGNORE、等待小时窗口、可信线程分组、50 条/64 KiB、同 Batch 有限重试 |
| 完成 | 独立 Inbox Runtime | 保存 Run 后启动、单一事件消费者、实际用量、清理确认、重启中断和不重跑 |
| 完成 | 六分支 Schema | 严格白名单、来源校验、可见 Task 校验、Proposal/Action/草案/工作项同事务 |
| 完成 | Inbox 确认建 Task | Proposal 行锁、人工确认、唯一来源、queued Task、Tracking 和重放 |
| 完成 | 统一任务草案 | `task_drafts.source_kind`、Inbox 草案回填、公共确认/取消/消费和来源适配 |
| 完成 | 原 Task 澄清能力 | Task 版本、request 历史、原子答复、同一 Task Run 续跑和版本冲突 |
| 完成 | Tracking | 10 秒补扫、真实状态工作项、等待原因、交付审阅和来源停用安全状态 |
| 完成 | 受控推进 | 默认关闭、固定 C1 问题/答案/证据、持久化预算、人和后台同行锁竞争 |
| 完成 | Inbox 页面 | Mock 注入、原文安全显示、固定批次、建议确认/取消、人待办和 Task 跳转 |
| 完成 | 第 13 节测试 | 后端 123 passed（1 Docker 项跳过）、前端 20 passed、迁移 `0009` 升降级及前端构建 |
| 完成 | Inbox SuperAgent 分析主体 | `0013` 保存分析 Run 的 SuperAgent ID/revision/配置/安全快照；Runtime 注入角色并保持零工具 |
| 完成 | SuperAgent 分析补正测试 | 后端 `135 passed, 2 skipped`、前端 `23 passed`；迁移 `0013` 空库升降级和生产构建通过 |
| 完成 | 成本数据与迁移 | `0012` 新增候选、价格版本、规则、路由决策、配额、预留、统一用量、基线和人工核对表 |
| 完成 | 统一准入 | Chat/Task/Inbox 启动前路由与配额预留；失败不保存 Chat、不建 Task Run、不领 Inbox Batch |
| 完成 | 用量与费用 | Chat/Task/Inbox 终态归一、唯一结算、会话基线、Decimal 价格快照、未知/部分/超额 |
| 完成 | 敏感与脱敏 | 凭据赋值和固定前缀规则、公司规则版本、完整段输出缓冲、跨分片测试 |
| 完成 | 成本页面 | 员工额度/用量页，管理员候选、价格、规则、额度、异常核对和审计页 |
| 完成 | 第 15 节测试 | 成本 API/路由/配额/核对/脱敏测试；现有 Chat、Task、Inbox、Automation、MCP 回归 |

## 主要交付

- 后端：`backend/app/`、`backend/migrations/`、`backend/tests/`。
- 前端：`frontend/src/`、`frontend/nginx.conf`、前端测试与锁文件。
- 部署：`docker-compose.yml`、前后端 Dockerfile、MySQL 初始化脚本。
- 项目说明：[README.md](../README.md)、[AGENTS.md](../AGENTS.md)。
- 质量证据：[acceptance.md](acceptance.md)。
