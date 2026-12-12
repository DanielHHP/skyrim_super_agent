# 设计与实现说明

## 阶段目标

第 05 节建立后续课程共同依赖的控制面基础，验证：

```text
浏览器 -> React（Vite 开发代理 / Nginx 生产代理） -> FastAPI -> MySQL
```

第 06 节在同一工程内增加单机内存 CLI Runtime，验证：

```text
控制面调用 -> RuntimeManager -> Agent CLI 适配器 -> Local / Docker
```

交付边界是一次运行的提交、事件、取消、结果和资源清理。模型调用、Agent
Loop 和上下文处理由原生 CLI 负责。

第 07 节在 Runtime 之上增加 Chat 控制面：

```text
浏览器 fetch POST -> Chat API -> MySQL 原子保存 -> 后台独占读取 Runtime
                                      |                    |
                                      +-> SSE 有界展示队列 <-+
```

第 08 节增加 Task 调度与 Watchdog：

```text
Task 事务 -> queued -> Scheduler 领取 -> 唯一 Task Run
                                      -> Worker -> Runtime 事件 -> MySQL
                                      -> Watchdog（提醒 / 超时）
```

第 09 节增加 Automation 控制面：

```text
Automation CRUD -> MySQL 配置/历史
Automation Scheduler -> 到期短事务 -> 调用方事务内创建 queued Task
                                   -> 写 Automation Run + 推进 next_run_at -> 唤醒 Task Scheduler
```

第 10 节增加平台 MCP、草案确认和 Skill 管理：

```text
Chat Run -> 短期 MCP 授权 -> Streamable HTTP MCP tools/list / tools/call
讨论轮 -> prepare_task -> pending Task Draft -> 员工确认
继续轮 -> 单一 create_task 授权 -> 草案消费 + Task 创建同事务 -> Task Scheduler
Skill 页面 -> Skill CRUD -> 软删除文本资料（不加载到 Runtime）
```

第 12 节把 Agent 升级为实体并接入协调：

```text
旧教学 Agent -> Alembic 映射 -> standard Agent（保留 Session/Task 引用）
每个身份 -> 一个 super Agent
Agent 管理 -> 角色/性格/模型配置/Skill/Connector 绑定 -> agent_revision
Chat 接受 -> Agent 行锁 -> 角色与 Skill 快照 -> 受控运行资料 -> Runtime
SuperAgent 讨论 -> prepare_agent -> pending Draft -> 员工确认
继续轮 -> 单 create_agent 授权 -> Agent Draft 消费 + Agent + 首个 Session
普通 Agent Task 草案 -> 未指定时默认绑定自身 -> 员工确认 -> Task 快照 -> 原 Task Worker
SuperAgent Task 草案 -> 可指定其他普通 Agent 或保留默认执行方式
```

第 13 节增加受控 Inbox：

```text
Mock fixture -> Event 去重/过滤/P0/P1/P2 -> 固定 Batch 成员
            -> 独立 Mock Runtime(inbox_analysis) -> 六类 Proposal
            -> 员工确认 -> 同事务创建 queued Task + Tracking
            -> 原 Task Scheduler/Worker/Watchdog/Harness
Task 版本变化 -> Inbox Tracking 补扫 -> 工作项
登记澄清 + 默认关闭策略 -> 独立 Mock Runtime(inbox_advancement)
                        -> 原 Task Human Request 版本/幂等答复 -> 同一 Task Run 续跑
```

分析、推进与 Task 各自有独立数据库 Session；分析与推进不接收前台 MCP、
Connector、任意 Skill 或成员管理工具。当前只开放登记 Mock fixture，不能
由浏览器指定 owner、来源、定向、紧急属性、程序、路径或环境变量。

同一 Agent 的 Chat Session 共享单轮锁；Task 不占前台锁但使用独立工作区。
角色和 Skill 只进入该次运行，Task 已创建后的编辑不改变快照。Connector/Skill
当前权限在执行前重新校验，撤权优先于旧快照。

这里的后台仍是当前 FastAPI 单进程内任务，不是持久任务队列。服务重启只将遗留
运行安全标记为中断，不重新执行 CLI。账号、多机 Worker、自动重试和旧 CLI
资源跨重启恢复仍不属于当前实现，不创建占位成功接口，也不展示伪造数据。

## 目录与模块

### 后端

- `backend/app/main.py`：创建 FastAPI 应用，注册路由、错误处理和请求中间件。
- `backend/app/api/response.py`：统一响应信封。
- `backend/app/api/errors.py`：422、404、405 等 HTTP 错误映射。
- `backend/app/api/health.py`：存活和数据库就绪检查。
- `backend/app/core/config.py`：从根目录 `.env` 和环境变量读取同一套配置。
- `backend/app/core/logging.py`：stdout JSON 日志，覆盖应用和 Uvicorn 日志。
- `backend/app/core/middleware.py`：服务端生成请求标识，附加响应头和访问日志。
- `backend/app/db/`：SQLAlchemy 引擎、会话工厂、基础模型。
- `backend/migrations/`：Alembic 环境与 `system_metadata` 首条迁移。
- `backend/app/runtime/models.py`：请求、事件、结果、能力与错误契约。
- `backend/app/runtime/manager.py`：句柄、状态竞争、超时、取消、终态和回收。
- `backend/app/runtime/adapters.py`：Mock/Codex 启动描述与流式协议解析。
- `backend/app/runtime/environments.py`：Local 进程组与 Docker 临时容器。
- `backend/app/runtime/events.py`：单消费者、有界事件缓冲。
- `backend/app/runtime/mock_cli.py`：确定性的测试 CLI。
- `backend/app/runtime/demo.py`：无 Web 的自检与最小贯通演示。
- `backend/app/chat/service.py`：Chat 事务、后台监管、停止、保存重试和中断恢复。
- `backend/app/chat/stream.py`：单订阅者、有界 SSE 展示队列与事件编码。
- `backend/app/api/chat.py`：会话、历史、发送和停止接口。
- `backend/app/db/models.py`：Session、Message、Chat Run、CLI 关联与 Usage。
- `backend/app/tasks/service.py`：Task 事务、Scheduler、Worker、Watchdog、
  最终保存重试和重启恢复。
- `backend/app/tasks/artifacts.py`：受控模板复制、结果目录扫描、路径复核。
- `backend/app/tasks/templates.py`：服务端输入模板注册表。
- `backend/app/api/tasks.py`：创建、列表、详情、事件、取消、文件与审阅接口。
- `backend/app/automation/schedule.py`：五段 Cron、IANA 时区、DST 和一次性
  时间校验。
- `backend/app/automation/service.py`：Automation CRUD、扫描、同事务入队、
  重叠判断、分页历史和中断核查。
- `backend/app/api/automations.py`：Automation 配置、预览、启停、历史和核查接口。
- `backend/app/mcp/grants.py`：短期 MCP 授权、令牌摘要、撤销和工具审计。
- `backend/app/mcp/drafts.py`：任务草案、确认、过期、取消和幂等消费事务。
- `backend/app/mcp/server.py`：官方 SDK MCP Server、Bearer 鉴权、Host/Origin
  校验和按轮工具过滤。
- `backend/app/agents/service.py`：Agent CRUD、SuperAgent 初始化、Agent 锁、
  Skill/Connector 绑定、执行配置解析和运行快照。
- `backend/app/agents/drafts.py`：成员草案、确认、过期、幂等消费和首个 Session。
- `backend/app/agents/materials.py`：角色/Skill 文件、索引、路径校验和清理。
- `backend/app/inbox/fixtures.py`：服务端登记 Mock 来源、可信会话和简单过滤。
- `backend/app/inbox/schema.py`：六分支分析和受限推进结果白名单校验。
- `backend/app/inbox/service.py`：接收、时间窗口、固定批次、Runtime 分析、
  建议/工作项、确认、Tracking、有限重试和受控代答。
- `backend/app/api/inbox.py`：Inbox 业务 API。
- `backend/app/skills/service.py`：Skill CRUD、字符/字节限制和软删除。
- `backend/app/api/skills.py`：Skill 普通业务 API。
- `backend/templates/`：研发和内容两套无敏感数据输入样例。

SQLAlchemy 引擎惰性创建，应用启动不连接数据库。`/health/ready` 是同步路由，FastAPI 在线程池中执行阻塞查询。引擎统一设置 3 秒连接、读取和写入超时。

### 前端

- `frontend/src/App.tsx`：工作台、Agent、任务、Automation、Skill、Connector、
  工作成果、管理页面及壳层导航。
- `frontend/src/AgentsPage.tsx`：真实 Agent 列表、创建、编辑、软删除和打开聊天。
- `frontend/src/TasksPage.tsx`：真实任务列表、创建、详情、轮询、文件与审阅。
- `frontend/src/InboxPage.tsx`：Mock 注入、原始消息、固定批次、建议确认、
  工作项、Task 跳转和推进原因。
- `frontend/src/AutomationsPage.tsx`：计划列表、创建/编辑、服务端预览、启停、
  触发历史和中断核查。
- `frontend/src/SkillsPage.tsx`：Skill 列表、新建、查看、编辑和删除确认。
- `frontend/src/ServiceStatus.tsx`：首屏检查一次就绪状态，支持失败后手动重试。
- `frontend/src/api.ts`：使用相对 `/api` 路径的 Chat 与健康请求。
- `frontend/src/ChatWorkbench.tsx`：真实会话、消息、发送、停止、任务草案确认/
  取消/继续、成员草案确认/继续、Agent Session 切换和真实 Task/Agent 链接。
- `frontend/src/sse.ts`：UTF-8 流解码与 SSE 拆包解析。
- `frontend/src/styles.css`：参考静态 Demo 的三栏工作台、顶部导航和窄屏重排。
- `frontend/src/App.test.tsx`：导航、Chat 主链、相对 API 和重试行为。

页面状态由 hash 表示，例如 `#/tasks`。没有引入 Router 依赖；刷新时可以从 hash 恢复当前页面。

### 部署

- `backend/Dockerfile`：Python 3.12 镜像，使用 `uv sync --frozen` 安装锁定依赖。
- `backend/Dockerfile.runtime-mock`：固定的 Python 3.12 Mock CLI 运行镜像。
- `frontend/Dockerfile`：Node 22 构建，Nginx 1.27 提供静态文件。
- `frontend/nginx.conf`：将 `/api/` 和 `/mcp` 代理至 `backend:8000`。
- `docker-compose.yml`：`mysql`、`backend`、`frontend` 三服务；MySQL 使用命名卷。
- `docker/mysql/init/`：首次数据卷初始化时创建主库、测试库并授权给应用账号。

Compose 中的应用不自动迁移。启动顺序是 MySQL 健康、单独运行 Alembic、再启动前后端。

## Runtime 契约

`RuntimeManager.submit(RunRequest)` 在同步校验通过后立即返回 `RunHandle`；
进程启动失败发生在句柄创建之后，通过 `error` 和 `finished` 事件及最终结果
报告。未知适配器/插件、能力不匹配、非法超时、工作区越界或不存在的路径在
创建句柄前失败，不做隐式回退。

每个运行只有一个 `RunHandle` 和一个事件消费者。事件类型固定为 `started`、
`output`、`usage`、`error`、`finished`；序号从 1 连续分配，`finished`
恰好一次。事件消费者离开不会取消进程。未读取的展示输出最多占用 1 MiB，
达到上限后继续排空 stdout/stderr 并保留错误和终态；单条展示输出最多 64 KiB，
单条协议记录最多 4 MiB。

内部状态为 `created -> starting -> running -> stopping -> 终态`。取消和超时
先原子登记结束原因，再尝试正常停止 5 秒和强制停止/确认最多 5 秒；自然退出
确认后到达的取消不改变结果。清理无法确认时结果固定为
`failed / cleanup_unconfirmed`，保留资源标识，终态句柄不会按普通保留期回收，
可由调用方重试清理。

`wait()` 可以重复调用并取得同一不可变结果。终态句柄显式释放，或清理确认后
保留 10 分钟再回收。以上状态全部在单进程内存中，服务重启后不恢复。
运行日志始终带独立的 `runtime_run_id`；若上层传入服务端生成的
`request_id`，日志同时保留该入口标识，两者都不作为身份或授权凭据。

Chat 只有在 `RuntimeManager.submit()` 返回句柄后才保存 Runtime Run ID，在
收到 `started` 后才把 Chat Run 从 `pending` 更新为 `running`。Chat Run ID、
Runtime Run ID 和 CLI Session ID 分属不同字段。后台任务负责读取 Runtime
事件，SSE 生成器不读取 Runtime。

## Chat 数据与事务

MySQL 保存 `chat_sessions`、`chat_messages`、`chat_runs`、
`chat_cli_sessions` 和 `chat_usage`。会话固定所属身份、Agent、Adapter、环境、
模型快照和独立工作区。每次发送在 `SELECT ... FOR UPDATE` 短事务中检查占用，
一次创建用户消息、待填充 AI 消息和 pending Run，再设置
`current_run_id`。事务失败时 Runtime 不会启动。

最终保存使用独立短事务更新回复、Run、Session、CLI 引用和 Usage，并仅在
`current_run_id` 仍指向本轮时清除占用。默认回复上限 1 MiB；SSE 展示队列
默认 256 条/256 KiB。展示队列满只关闭浏览器展示，后台继续排空 Runtime。
最终保存失败时页面收到 `save_failed` 和 `saved=false`，该 Session 在进程内
阻止新发送并最多额外重试 3 次。

服务首次处理 Chat 请求时会恢复遗留 `pending/running`：Run 变为
`failed/service_interrupted`，Session 变为 `blocked`，不重新提交 CLI。
由于旧进程或容器退出无法确认，不提供仅修改数据库状态就解除阻塞的接口。

### 工作区与进程

请求工作区必须是绝对路径、路径存在且解析后的真实目录位于配置的允许根目录
内，因此越界符号链接会被拒绝。Local 使用参数数组启动进程，不经过 shell；
每个运行创建独立进程组，只停止该组。环境变量只来自最小值白名单、服务端配置
和适配器生成的受信任值。

Local 继承后端用户权限，不提供隔离。Compose 中的后端若未显式获得受控
Docker Engine 访问，Docker 插件自检会失败，Local 也只指后端的容器环境，
不会访问宿主机工具或静默改用宿主进程。

Docker 通过 Docker Engine 先 `create` 临时容器，再附加启动。配置固定镜像、
`/workspace` 挂载、非 root 数字用户、只读根文件系统、CPU/内存/PID 限制、
capability 丢弃和 `--network none`；不挂 Docker Socket、宿主网络或特权模式。
敏感环境值通过权限为 `0600` 的临时 env-file 传给 `docker create`，不进入
命令参数。容器成功、失败、取消或超时后均按本次容器 ID 删除并检查。Docker
不代表企业级强隔离，且不支持跨临时容器的会话恢复。

### CLI 适配

适配器注册表是显式 Python 字典，不从请求动态导入模块。适配器仅生成启动描述、
解析该 CLI 的 stdout，不创建进程；环境插件验证路径、准备环境、启动/停止进程
和排空两条输出管道。

Mock CLI 是项目内测试替身，覆盖成功、stderr、非零退出、显式错误结果、慢输出
和大输出。其会话、Token 用量和结果均标记 `mock_test_data` 或
“不是真实模型结果”，不能作为模型验收证据。

Codex 适配器使用 `codex exec --json`，目标协议参考 0.154 的脱敏录制字段，
并用本机 codex-cli 0.164 的非交互参数完成兼容性核对。`thread.started`
映射为会话/线程引用，`item.completed.agent_message` 映射为增量输出，
`turn.completed` 映射为结果和 Token 用量，`turn.failed`/顶层 `error`
映射为失败；未知类型跳过并只记录安全类型名。`session_ref` 必须是 UUID，
通过 `codex exec resume` 传入，不能被工作区中的不可信文本改写成命令行参数。

Codex 的输入 Token 包含缓存读取和缓存写入，适配器拆分未知/已知字段并保留
`reasoning_output_tokens`；原始结果没有费用时不推断费用。恢复的运行按上游
报告的线程累计用量标记 `is_cumulative=true`，不把中间累计值重复相加。
`RUNTIME_CODEX_USE_USER_CONFIG` 默认关闭；开启后 Local 子进程不再传
`--ignore-user-config`，并使用 `HOME`/`CODEX_HOME` 下受信任的 Codex 配置
（包括部署方配置的模型 provider、端点与认证方式），但 Docker 不会自动
获得宿主机配置。
2026-11-28 的真实冒烟先在未加载用户配置时超时；开启
`RUNTIME_CODEX_USE_USER_CONFIG=true` 后，Codex 使用本机 provider 配置完成
真实调用，取得最终回答、线程 UUID 和 Token 用量。真实模型链路已验证；
费用上限、更多模型和 Docker 内真实 Codex 仍需部署方按环境确认。

## 请求与响应

业务 API 统一返回：

```json
{
  "code": "OK",
  "message": "success",
  "data": {},
  "request_id": "<服务端生成>"
}
```

每个 HTTP 请求生成新的 UUID4 十六进制标识，忽略客户端传入的同名头。该标识同时出现在：

- JSON 的 `request_id`；
- `X-Request-ID` 响应头；
- 一条结构化访问日志。

`/health/live` 只表示进程可响应。`/health/ready` 执行 `SELECT 1`，能连接返回 200，否则返回脱敏的 503。就绪检查不验证迁移版本。

## 页面信息架构

- 工作台：真实会话列表、新建聊天、消息区、发送/停止、服务状态和运行边界。
- 历史消息只来自 MySQL；Mock 输出和用量明确标记为测试数据。
- 流式输出按纯文本安全渲染，不执行 HTML、脚本或不可信 Markdown HTML。
- 任务：真实创建、稳定队列、轮询详情、停止、事件、交付物、用量和人工审阅。
- Automation：真实计划配置、一次性/五段 Cron、时区与 DST 预览、历史 Task
  跳转、重叠跳过和人工中断核查；`created` 只表示入队。
- Skill：真实列表、新建、查看、编辑、删除确认和软删除；Agent 绑定后仅为
  新运行准备受控文本资料，不执行也不保证模型遵循。
- Agent：真实普通/SuperAgent 列表、创建、编辑、软删除、Skill/Connector 绑定，
  打开当前 Session；成员草案和任务草案分别人工确认。
- 工作成果：空状态，不使用 Demo 文件填充。
- 管理：用户、模型、用量职责卡片，明确尚未登录且不读取企业数据。

## 可扩展点

后续功能应继续沿现有模块边界增加：

- Chat HTTP 路由只能调用 Chat 领域服务，不得直接创建 Local/Docker 进程。
- Task 已持久化运行摘要和任务状态，通过 Watchdog 标记重启前未结束的运行；
  不尝试恢复旧 CLI 进程。
- 多实例和远程 Worker 需要把内存句柄替换为持久化任务与受控 Worker 协议，
  当前单进程语义不能直接外推为集群语义。
- 当前已有 `system_metadata`、Chat 五张业务表、Task 五张业务表、Automation
  两张业务表，以及 Task Draft、MCP Grant/Audit 和 Skill 等第 10 节数据表；
  新业务数据继续在对应领域设计。
- LiteLLM 类模型网关仅作为后续候选架构，需先以独立 PoC 验证 Codex 协议兼容、
  密钥边界、流式/取消、费用和故障切换；当前不引入该依赖。

## Task 调度与 Watchdog（第 08 节）

Task 身份、Agent、Adapter、环境、模型、工具授权、模板根目录和工作区都由
服务端配置生成。创建事务只保存 `queued` Task；Scheduler 在主线程外通过短事务
条件领取，成功后才创建唯一 Task Run。Task Run 的 `task_id` 唯一约束保证每项
任务最多执行一次。

内存 Scheduler 串行保护本实例运行名额，最大并发默认 2。Worker 创建独立
`tasks/<task-id>/<run-id>` 工作区，在受控根目录中复制模板普通文件，拒绝
符号链接和特殊文件，然后构造 Runtime 请求。Worker 是唯一 Runtime 事件读者；
页面和 Watchdog 都只查看已保存状态或 Worker 内存快照。

Task Event 的平台序号保存在 Task Run 行上，Worker 输出、模板提示和 Watchdog
提醒均在 Task Run 行锁内分配下一个序号，因此跨协程写入仍连续且唯一。
`finished` 与最终 Task/Run 状态、结果、用量和 Artifact 在同一个短事务中保存；
保存失败只重试有限次数，并持续占用调度名额。

Watchdog 每 30 秒检查 Worker 内存运行信息。活动时间只由新的 Runtime 事件
更新。无输出超过阈值时保存一次 warning，不修改活动时间；总时限到达时仅登记
一次停止原因。用户取消与 Watchdog 使用同一运行锁登记最先有效原因，句柄发布
后若已登记停止则立即取消。

服务启动先将遗留 `running/stopping` Task 和 Run 保守标记为
`interrupted/service_interrupted`，保留结果、用量和文件记录，不重新提交 CLI。
清理未确认、最终状态无法保存或句柄丢失都不会被展示为安全取消或成功。

## Automation 调度（第 09 节）

Automation 与 Task Scheduler 分离。Automation 只负责到点决定“创建或跳过”，
并调用 TaskService 的调用方事务入口写 `queued` Task；Task Scheduler 仍是唯一
领取执行者。扫描器启动后立即运行，默认每 30 秒运行，单次固定当前 UTC 时刻。

每个到期项在独立事务中锁定计划行，把旧 `next_run_at` 作为 `scheduled_at`。
计划点唯一约束防止重复；重叠判断只看最后一次 `result=created` 的历史任务，
不会被后续 `skipped` 空 Task 引用误导。`queued/running` 或未核查解除的
`interrupted` 会写 `skipped`。可创建时，Task、Automation Run 和下一次时间
同事务提交；任一步失败全部回滚，下一轮重试原计划点。

循环计划按 UTC 分钟时间线映射到当地 Cron 字段：不存在的 DST 当地时间跳过，
回拨重复的当地时间可映射为两个 UTC 计划点。停机期间只处理最早一次未处理
计划，随后从扫描当前时刻向后计算下一次。

交付文件只从工作区 `results/` 登记普通文件，数据库保存受控相对路径。下载时
重新验证任务归属、相对路径、普通文件类型、大小和可读性；HTML 使用附件
Content-Disposition，页面不执行不可信内容。审阅状态独立于执行状态，只允许在
运行结束且清理确认后修改。

## MCP、任务草案与 Skill（第 10 节）

平台 MCP 使用官方 Python SDK `2.3.0` 的 MCPServer 和 Streamable HTTP 传输，
挂载在 FastAPI `/mcp`。HTTP 层使用 SDK Bearer 鉴权；工具列表和工具调用又从
请求上下文解析同一短期授权，按本轮白名单做第二次检查。MCP 协议响应不套普通
业务响应信封。

每个 Chat Run 在提交消息/Run 的同时写入一条 `mcp_grants` 摘要记录。完整随机
令牌只在内存和子进程运行环境中存在，不写数据库、浏览器、工具响应、argv 或
普通日志。讨论轮只允许 `prepare_task`、`list_tasks`、`get_task`，且
`draft_id=null`；继续轮只允许 `create_task`，并绑定一个草案。Run 进入任何
终态后撤销，服务启动时尽力撤销上一进程遗留记录。

`task_drafts` 保存来源 Run、消费 Run、快照内容、输入模板、状态、确认人/时间、
任务关联和过期时间。确认与取消通过页面 API 完成，不信任模型文本或工具参数。
继续接口在同一短事务中锁定草案和 Session，只有 `confirmed`、未过期且 Session
可执行时才创建新 Chat Run。已消费草案先于过期判断处理，返回
`DRAFT_CONSUMED`，不因时间过去抹掉已有 Task 关联。

`create_task` 校验授权中的草案 ID 与服务端草案完全一致，再调用 TaskService
的调用方事务入口。草案 `consumed`、Task、来源 Session、来源草案和消费 Run
同事务提交；草案 ID/Task ID 的关联保证并发重复调用只产生一个 Task。工具只
返回真实 `task_id`、标题和状态，提交后才唤醒 Scheduler。HTTP 响应丢失后的重试
从已消费草案返回原 Task。

Skill 使用 `skills` 表保存服务端身份、名称、描述、Markdown 文本、创建/更新
人和软删除时间。API 只允许当前教学身份访问未删除记录；请求体不能指定 owner。
页面只按纯文本显示内容，不渲染 Markdown HTML，也不把保存解释为 Agent 已加载。

Mock CLI 子进程使用 SDK 的真实 HTTP MCP 客户端完成发现和调用，令牌来自环境
变量。Codex 适配器使用 `mcp_servers.superagent.*` 非敏感配置和
`bearer_token_env_var`，并用 server 级 `default_tools_approval_mode="approve"`
自动批准平台 MCP 工具；Codex shell sandbox 仍保持只读，不启用全局绕过。
真实 Agent CLI 当前只支持 Codex，Mock 是测试替身。本机 Codex 已完成真实
讨论轮 `prepare_task` 和确认后继续轮 `create_task` 全链路。

## 外部 Connector（第 11 节）

`app.connectors` 是外部 Streamable HTTP MCP 的领域边界：

- `ConnectorService` 管理配置、版本、软删除、当前身份凭据、测试结果和调用
  审计；配置/测试接口检查服务端管理身份，凭据接口只操作当前教学身份。
- `ConnectorAddressPolicy` 同时用于创建、测试和运行。普通配置只允许 HTTPS，
  拒绝 URL 凭据、查询、片段和非公网解析地址；受控测试/企业允许列表使用精确
  主机和端口。
- `ConnectorDiscoveryClient` 使用官方 SDK 的 Streamable HTTP 客户端完成
  初始化与 `tools/list`。HTTP 传输固定已验证 IP，TLS 仍使用原主机名，禁止
  重定向，并对工具名、描述、Schema 和数量做有界安全摘要。
- `ConnectorCredentialCipher` 使用部署方提供的 Fernet 密钥和独立密钥版本。
  数据库保存 `版本:密文`；令牌不进入响应、日志、Task/Chat 快照或 argv。

Connector 的 `config_revision` 每次配置或启停变化递增；个人凭据的
`credential_version` 每次保存/撤销/服务地址或认证方式变化递增。测试记录绑定
Connector、身份、配置版本和凭据版本，显示时四项不匹配即为 `stale`。

Chat 在 Reserve Run 的同一短事务中解析服务端 Chat 允许列表，保存配置/凭据
版本和工具上限快照，只把完整内存配置交给 Runtime。Task 创建保存 Connector
引用快照；执行前重新读取当前配置、任务身份凭据和最新成功发现，并与快照工具
范围取交集。地址或认证方式改变时任务明确失败并要求重新确认，不自动切换。

Mock CLI 通过 SDK 客户端读取环境中的受控外部 MCP 配置，按真实协议调用只读
样例工具并输出不含参数/正文/令牌的 `tool` 事件。Codex 使用
`mcp_servers.<name>.enabled_tools` 硬过滤工具，并通过独立环境变量提供 Bearer
令牌。Chat/Task 只把实际观察到的工具名和结果类别写入调用记录；平台内置 MCP
仍使用原有短期授权，外部 Connector 不能覆盖 `superagent`。

页面提供列表、创建/编辑、启停、授权/替换/撤销、测试、工具摘要、调用事件和
软删除。第三方 OAuth、stdio、飞书/Figma 专用适配器、Git 凭据和多实例凭据
分发继续显示为未实现。

## Inbox 与事件队列（第 13 节）

`app.inbox` 只接入本地教学模式登记来源。请求只能选择 fixture 和受限文本；
员工、来源实例、会话、发送人、私聊/@、紧急信号都由服务端 fixture 决定。
Event 的业务唯一键为 `(owner, source_instance_id, external_event_id)`，
重复投递返回原记录，不覆盖正文。正文按 UTF-8 截断到 32 KiB，截断状态和
原始长度保存在 MySQL，且截断文本不进入自动建 Task 规则。

接收规则先检查来源启用和身份，再处理简单应答/登记噪声，最后分级：

```text
定向 + 登记紧急信号 -> P0
私聊或明确 @ 当前员工 -> P1（等待 1 小时）
其他可见普通消息 -> P2（等待 24 小时）
登记简单应答/噪声 -> IGNORE，不启动 Runtime
```

非定向紧急词仍是 P2。Batch 从同 owner、来源、优先级和可信线程的 pending
事件固定成员；最多 50 条，完整分析输入最多 64 KiB。新消息不加入运行中
Batch。重试沿用原成员与新 attempt，不重新分组。

分析与推进只允许当前受控 Mock 适配器，作为独立后台 Run 保存 CLI、模型、
环境、attempt、Runtime 引用、实际用量、结束和清理确认。分析批次在领取事务
中锁定当前 owner 唯一的 active SuperAgent，以它的角色、执行配置和 revision
创建 `inbox_analysis` Run；`inbox_runs` 保存 Agent ID、revision、执行配置引用
和安全快照。该后台用途使用独立工作区，不继承 Chat Session、MCP grant、
Connector 或可执行工具。分析结果必须匹配固定 JSON Schema，未知字段、跨
Batch 来源、不可见 Task 或任意工具/路径全部拒绝，不产生工作对象。六类建议
和对应 Action 在同一事务落库。

`task_candidate` 保存 30 分钟草案、服务端选择的普通 Task 执行 Agent 快照和
输入模板。SuperAgent 只负责事件分析和建议，不取代 Task 执行者。确认接口不
经过 Chat 继续轮，而是锁 Proposal 并在同一事务创建唯一 queued Task、
`source_proposal_id` 关联和 Tracking；确认响应丢失后重放返回原 Task。

Tracking 每 10 秒按真实 Task 版本补扫。`waiting_confirmation` 生成可跳回原
Task 的等待项；`succeeded` 只表示已交付待审阅，只有原审阅接口 `accepted`
才显示已接受。受控代答默认关闭，只接受登记 Mock 问题、`criteria:C1` 证据和
固定答案；答复使用 Task/request/内容版本/策略版本条件消费，人与后台竞争时
最多一方成功。重启留下未知推进时阻止自动重跑。

## 成本优化与审计（第 15 节）

`app.cost_audit` 是 Chat、Task、Inbox 分析/推进共用的准入与记账边界。它不
替换第 06 节 RuntimeManager、第 08 节 Task 状态机或第 13 节固定 Batch，
而是在各入口启动 CLI 前完成同一套检查：

```text
可信身份/资源权限
  -> 敏感输入检查
  -> 公司候选筛选与确定性规则路由
  -> 原 Runtime 用途/Agent/容量检查
  -> 短事务保存路由快照、平台 Run、配额预留和原子领取
  -> 提交后启动 Runtime
  -> 唯一终态用量归一、价格快照估算和唯一结算
```

候选模型按公司、CLI、模型唯一，保存档位、任务类型、数据范围、环境和管理员
顺序。规则默认标准档，同档按顺序与稳定 ID 选择；没有规则匹配时仍使用标准档，
不会猜测为经济档。Agent `pinned` 配置只有在候选存在、CLI/环境兼容且未停用时
生效，否则明确拒绝。Chat 已存在 CLI Session 时优先沿用兼容组合；实际 CLI 或
模型需要变化时返回 `SESSION_REBIND_REQUIRED`。

价格版本只追加不覆盖。运行准入时保存模型、排除原因、规则版本和价格快照；
运行期间修改模型、价格或规则不影响旧快照。金额使用 MySQL `DECIMAL`，不同
币种不合并；只有价格、单位和所有必要 Token 分量均可知时才产生估算，否则
费用保留 `null` 并记录原因。

员工月度额度行由 `(company, user, period_start, period_end)` 唯一确定，保存
公司 IANA 时区和 UTC 账期边界快照。预留使用
`(company, run_kind, platform_run_id)` 唯一键；Chat 不足时不写新消息/Run，
Task 保持 `queued` 且不建新 Run，Inbox 不领取新 Batch。终态可信用量在同一
事务更新原 Usage、统一用量记录、价格估算、预留状态和员工账期。实际用量大于
预留时照实入账并阻止后续新运行；缺失/部分用量为 `unknown`，不会自动释放为
零。

统一 `run_usage` 与 `usage_components` 提供跨 Chat/Task/Inbox 的只读归因，
不删除或重写原 `chat_usage`、`task_usage` 和 `inbox_runs`。原始字段、归一
输入/输出、缓存读写、usage scope/mode、来源和价格版本分别保存。会话累计
以 `(company, actor, CLI, session_ref, metric_version)` 基线差分；缺基线、
负差值或重置均为未知。

敏感规则由公司级版本化正则集合驱动，内置覆盖凭据赋值和常见固定前缀密钥。
新输入在持久化前整体拒绝；历史 Task/Inbox/Skill 资料在组装 Runtime 输入前
复查。Chat 输出按完整逻辑段缓冲后投递，默认最多 64 KiB；无可信结束标记时
等待最终回复，超限隐藏整段。审计只保存动作、对象、结果、请求 ID、规则名、
长度和脱敏摘要，不复制完整提示词或命中值。

管理员页面提供候选、价格、规则、公司默认额度、员工额度、异常预留核对和
脱敏审计；员工页只读取自己的账期与有权用量。审计和用量权限不扩展为 Chat/
Task 内容权限，打开原文仍执行第 14 节资源检查。
