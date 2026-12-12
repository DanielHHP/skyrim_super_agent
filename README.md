# SuperAgent Python

SuperAgent 的企业 AI 协作工作台，当前完成课程第 05 节初始化链路、第
06 节插件化 CLI Runtime、第 07 节 Chat、第 08 节任务调度与 Watchdog、
第 09 节 Automation，以及第 10 节平台 MCP、任务草案确认与 Skill 管理。
第 11 节增加外部 Streamable HTTP MCP Connector；第 12 节增加可管理的
普通 Agent、SuperAgent、多 Session、Skill 绑定、运行快照和成员草案；
第 13 节增加受控 Inbox、固定事件批次、结构化建议、人工确认建 Task、
真实状态跟踪和默认关闭的 Mock 澄清推进；第 14 节增加企业账号登录、
公司隔离、普通 Agent 两步共享、项目成员/资料、项目 Task、撤权和受控
协作工作区；第 15 节增加确定性模型规则路由、员工月度 Token 配额、
敏感输入拦截、统一用量归因、价格快照和脱敏操作审计：

```text
浏览器 -> React/Vite（开发）或 Nginx（Compose） -> FastAPI -> MySQL
Chat 控制面 -> RuntimeManager -> Agent CLI 适配器 -> Local / Docker
Task 控制面 -> Scheduler -> Worker/Watchdog -> RuntimeManager
Automation 控制面 -> Scheduler -> 同一事务创建 queued Task
Chat 讨论轮/继续轮 -> 短期 MCP 授权 -> Streamable HTTP MCP -> 草案/任务事务
Agent 控制面 -> Agent 行锁与配置快照 -> Chat / Task Runtime
SuperAgent -> prepare_agent -> 员工确认 -> create_agent -> Agent + 首个 Session
Inbox Mock 来源 -> 去重/过滤/等待窗口 -> 固定 Batch -> 独立 Mock Runtime
             -> Proposal -> 员工确认 -> 原 Task 调度与 Harness
Task 状态 -> Inbox Tracking -> 工作项；受控 Mock 澄清策略 -> 原 Task Run 续跑
准入 -> 敏感检查 -> 规则路由 -> Runtime 槽位 -> 短事务权限复核/配额预留
     -> Runtime -> 终态用量归一 -> 唯一结算 -> 路由/用量/审计查询
```

工作台已提供真实会话创建、消息保存、流式回复、停止和刷新历史。会话、消息、
Chat Run、CLI 会话关联和用量保存在 MySQL；每次运行由一个后台任务独占读取
Runtime，SSE 只消费单独的有界展示队列。Mock 输出是测试数据，不是真实模型
结果。

任务页已提供创建、持久化排队、停止、过程事件、交付文件、用量和人工审阅。
Task、唯一的 Task Run、事件、用量和文件清单保存在 MySQL；默认最大并发为 2，
Watchdog 检查无输出和总超时。任务和 Chat 都由单后端进程监管，账号、多机
Worker、自动重试、旧 CLI 资源跨重启恢复和跨任务成果目录仍不属于当前范围。

Automation 页提供一次性/五段 Cron、IANA 时区、服务端时间预览、创建编辑、
启停、触发历史和中断核查。到点后由独立 Automation Scheduler 在短事务中创建
普通 `queued` Task、写触发历史和推进下一次时间；它不直接启动 CLI，也不新增
Worker 或任务队列。

第 10 节新增平台自己的 MCP Server。聊天讨论轮可获得任务草案、任务列表和
任务详情工具；员工在页面明确确认草案后，才由一轮新的 Chat Run 获得只绑定
该草案的 `create_task` 权限。任务创建、草案消费和会话来源关联在同一 MySQL
事务提交。Skill 页面提供文本工作说明的创建、查看、编辑和软删除，本课不会
执行其中的命令。第 12 节开始把绑定 Skill 作为只读文本文件放入本次运行目录，
并向 CLI 提供索引；这只证明资料已准备，不证明真实模型遵循。

## 技术栈

- Python 3.12、FastAPI、Uvicorn
- MCP Python SDK `2.3.0`、Streamable HTTP
- SQLAlchemy 2、PyMySQL、Alembic、MySQL 8.0
- React 18、TypeScript、Vite
- pytest、Vitest、Testing Library
- Docker Compose、Nginx
- 后端使用 `uv` 和 `uv.lock`；前端使用 npm 和 `package-lock.json`

## Agent 与 SuperAgent（第 12 节）

迁移到 `0007` 后，旧的固定教学 Agent 保留原 ID 并迁移为 `standard` Agent；
已有 Session、消息、Chat Run、CLI Session 引用、Task 来源和工作区引用不重建。
每个服务端教学身份幂等获得一个不可删除的 `super` Agent。`materials/` 不被
迁移逻辑修改。

页面顶部“Agent”入口提供真实列表、创建、详情/编辑和普通 Agent 软删除。
“打开聊天”进入该 Agent 的当前 Session，也可查看或新建该 Agent 下的历史
Session。新 Session 明确不自动继承其他 Session 的对话或 CLI 上下文。

| 方法与路径 | 功能 |
| --- | --- |
| `GET/POST /api/v1/agents` | 列表与创建普通 Agent |
| `GET/PUT/DELETE /api/v1/agents/{id}` | 详情、更新与软删除 |
| `GET/POST /api/v1/agents/{id}/sessions` | 列出或创建平台 Session |
| `POST /api/v1/agents/{id}/sessions/{session_id}/select` | 切换当前 Session |
| `GET /api/v1/chat/sessions/{id}/agent-drafts` | SuperAgent 成员草案 |
| `POST .../agent-drafts/{draft_id}/confirm` | 员工确认，不创建 Agent |
| `POST .../agent-drafts/{draft_id}/continue` | 继续 Chat，经 MCP 创建 Agent |

普通 Agent 只能选择服务端已知的模型模式/执行配置、当前身份可见 Skill 和
允许的 Connector 工具范围。SuperAgent 的名称和协调职责固定，但可调整头像、
模型和 Skill。普通 Agent 有 Chat/Task 运行、排队或清理未确认时不能删除。

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `AGENT_DRAFT_TTL_SECONDS` | `1800` | 成员草案有效期 |
| `AGENT_MAX_NAME_CHARS` | `200` | Agent 名称上限 |
| `AGENT_MAX_ROLE_BYTES` | `8192` | 角色说明 UTF-8 上限 |
| `AGENT_MAX_PERSONALITY_BYTES` | `8192` | 性格说明 UTF-8 上限 |
| `AGENT_MAX_SKILLS` | `20` | 单个 Agent 的 Skill 上限 |
| `AGENT_MAX_PER_OWNER` | `50` | 单身份普通 Agent 上限 |
| `AGENT_ALLOWED_EXECUTION_CONFIGS` | 空 | 追加允许的 `adapter:environment[:model]` |
| `AGENT_MATERIAL_MAX_BYTES` | `2097152` | 单个生成文件上限 |

一次 Chat/Task 运行保存当时的角色、性格、Skill 内容、Connector 配置和执行
配置。任务草案展示拟分派 Agent；确认后该 Agent 或 Skill/Connector 发生变化
会返回 `409/DRAFT_STALE`，需要重新提案。Task 已创建后，后续编辑 Agent 不
改变快照；执行前仍复核当前 Skill/Connector 权限，撤权会阻止启动。

本次未实现账号与企业 SSO、自动长期记忆、复杂多 Agent 编排、模型判断路由、
多机调度、自动发布，也不声称真实模型一定遵循 Skill。Mock 只证明控制面和
MCP 协议。

## 企业身份、协作与项目（第 14 节）

迁移到 `0010` 后，浏览器必须先登录，所有 `/api/v1` 业务请求都从服务端
会话恢复公司、员工和当前角色。客户端提交的 `company_id`、`owner_id`、
`actor_id` 或管理员 Header 不参与身份判定。登录失败统一返回 401；
登录与写请求检查受控 Origin，写请求还检查 CSRF token。Cookie 为 HttpOnly、
`SameSite=Lax`，HTTPS 部署时设置 `AUTH_COOKIE_SECURE=true`。

旧资源保留原 ID 和历史关联。迁移按已有 `owner_identity` 建立明确公司用户；
它不会自动把所有历史资源交给某个管理员，也不会生成默认公开密码。首位管理员
必须由受控初始化命令建立：

```bash
cd backend
uv run alembic upgrade head
uv run python -m app.security.bootstrap \
  --company-slug demo-company \
  --company-name "示例公司" \
  --username admin \
  --display-name "公司管理员"
```

命令交互读取密码，也可在可信脚本中使用 `--password-stdin`。Compose 环境在
迁移后执行同一命令，例如
`docker compose run --rm backend python -m app.security.bootstrap ...`。
禁止把真实密码写入仓库、默认 `.env` 示例、日志或响应。

| 方法与路径 | 功能 |
| --- | --- |
| `POST /api/v1/auth/login` | 组织、账号、密码登录，生成不透明会话 |
| `GET /api/v1/auth/me` | 当前员工、公司、角色、CSRF token 与过期时间 |
| `POST /api/v1/auth/logout` | 只撤销当前浏览器会话 |
| `POST /api/v1/auth/password` | 校验当前密码、改密并撤销全部会话 |
| `GET/POST /api/v1/admin/users` | 管理员列出或创建本公司用户 |
| `PATCH /api/v1/admin/users/{id}` | 角色、显示名、状态、密码与版本更新 |
| `GET /api/v1/directory/users` | 同公司有效人员最小目录 |
| `POST /api/v1/agents/{id}/invites` | 普通 Agent 所有者创建共享提议 |
| `POST /api/v1/agent-invites/{id}/confirm|accept|decline|cancel` | 两步邀请状态流转 |
| `GET /api/v1/agents/{id}/members` | 查询有效直接成员 |
| `DELETE /api/v1/agents/{id}/members/{user_id}` | 所有者移除或成员退出 |
| `GET/POST /api/v1/projects` | 可见项目列表与创建项目 |
| `GET/PATCH /api/v1/projects/{id}` | 项目详情与负责人编辑 |
| `POST /api/v1/projects/{id}/invites` | 负责人邀请同公司员工 |
| `POST /api/v1/project-invites/{id}/accept|decline|cancel` | 项目邀请处理 |
| `GET/DELETE /api/v1/projects/{id}/members...` | 项目成员查询、移除或退出 |
| `POST/DELETE /api/v1/projects/{id}/agents/{agent}` | 普通 Agent 入项与移出 |
| `GET/PATCH /api/v1/projects/{id}/brief` | 项目目标、背景、规范和术语 |
| `GET/POST /api/v1/projects/{id}/memory` | 有来源和操作人的项目记忆 |
| `GET/POST /api/v1/projects/{id}/repos` | 受控远端仓库引用与用途 |
| `GET/POST /api/v1/projects/{id}/files` | 受控文本资料挂载 |
| `GET/POST /api/v1/projects/{id}/tasks` | 项目 Task，复用第 08 节调度与 Harness |
| `POST /api/v1/projects/{id}/sessions` | 项目成员创建项目可见 Chat Session |
| `POST /api/v1/projects/{id}/archive|reopen` | 负责人归档与恢复 |

普通 Agent 邀请先处于 `pending_owner_confirmation`，所有者确认共享范围后才
进入 `pending_invitee`；受邀员工接受前没有访问权。接受事务复查公司、Agent
所有者、员工状态和范围版本，并建立唯一成员关系。个人 SuperAgent 不可共享。
撤权后立即拒绝新请求和新 SSE 投递，撤销相关 MCP grant，并请求停止受影响
运行；清理未确认状态继续保留，不会伪称安全取消。

项目只接受同公司有效员工；负责人只能是创建者本人拥有的普通 Agent。受邀员工
接受后才加入。项目 Task 必须由当前项目成员发起，执行 Agent 必须属于项目；
服务端保存真实 actor、项目和上下文版本。默认要求 Docker 自检成功，Local
不会作为协作任务的回退。项目上下文每轮默认 6000 字符，只放 brief、文件/
仓库索引和记忆，超限保留引用。

相关配置：

```env
AUTH_SESSION_ABSOLUTE_SECONDS=28800
AUTH_SESSION_IDLE_SECONDS=1800
AUTH_COOKIE_SECURE=false
AUTH_REQUIRE_ORIGIN=true
AUTH_REQUIRE_CSRF=true
COLLABORATION_INVITE_TTL_SECONDS=86400
COLLABORATION_PROJECT_CONTEXT_CHARS=6000
COLLABORATION_REQUIRE_DOCKER=true
```

本课不包含 SSO、部门同步、microVM、分布式撤权总线或项目 SuperAgent 自主
管理。Docker 共享宿主机内核，不能描述为企业级强隔离；Compose 默认不挂载
Docker Socket，因此 Compose 内若要执行项目协作任务，需单独提供受控且经过
验证的 Docker 访问方式。未完成真实 Docker/CLI 与出网验证时，页面和文档
不得声称协作隔离已经通过。

执行 Docker 项目验收前先重建运行时镜像，使容器内 Mock CLI 与当前代码一致：

```bash
docker build -f backend/Dockerfile.runtime-mock \
  -t superagent-runtime-mock:06 backend
cd backend
RUN_DOCKER_TESTS=1 uv run pytest -q \
  tests/test_runtime_docker.py \
  tests/test_auth_collaboration_api.py::test_project_task_uses_verified_docker_environment
```

## 成本优化与审计（第 15 节）

迁移到 `0012` 后，`#/cost` 提供员工额度与个人用量、管理员候选模型/价格
版本、规则路由、员工额度、异常预留核对和脱敏审计。路由只使用确定性规则和
管理员排序，不调用模型判断任务难度；价格只用于带币种和版本快照的估算，
Token 才是本课月度额度单位。

每次 Chat、Task、Inbox 分析或需要 CLI 的 Inbox 推进在启动 Runtime 前，
先由同一准入服务完成敏感检查、候选筛选、规则快照、共享 Runtime 容量检查和
账期配额预留。Chat 额度不足时新消息和 Run 不落库；Task 保持 `queued` 且
不创建新的 Task Run；Inbox 不领取新 Batch。终态可信用量按
`(company_id, run_kind, platform_run_id)` 唯一结算，实际用量超过预留时照实
记账并阻止后续新运行。

默认公司策略为不限量，教学预留值分别是：

| 运行类型 | 默认预留 Token |
| --- | ---: |
| Chat | 4,000 |
| Task | 20,000 |
| Inbox 分析 | 4,000 |
| Inbox 推进 | 4,000 |

迁移会为公司建立一个启用的 `mock/mock-standard` 候选、一个停用的
`codex/codex-default` 候选和六类标准档路由规则。Mock 用量和零费用不会被
标记为真实厂商数据；未配置价格时费用保持未知，不用零代替。

| 方法与路径 | 功能 |
| --- | --- |
| `GET /api/v1/cost/quota` | 本人当前 Token 账期、预留、已结算和未知数量 |
| `GET /api/v1/cost/usage` | 按权限查询个人或公司用量汇总 |
| `GET/PUT /api/v1/admin/cost/settings` | 公司时区、默认额度与各运行预留 |
| `GET/POST /api/v1/admin/cost/models` | 候选模型列表与创建 |
| `PATCH /api/v1/admin/cost/models/{id}` | 启停、档位、顺序和兼容范围 |
| `POST /api/v1/admin/cost/models/{id}/prices` | 追加不可覆盖的价格版本 |
| `GET/PUT /api/v1/admin/cost/rules/{task_type}` | 查询和更新规则路由 |
| `GET/PUT /api/v1/admin/cost/sensitive-policy` | 查询和更新敏感规则版本 |
| `GET/PUT /api/v1/admin/cost/quotas/{user_id}` | 查询或设置员工月度额度 |
| `GET /api/v1/admin/cost/reservations` | 查询预留和异常记录 |
| `POST .../reservations/{id}/resolve` | 有依据地结算或释放预留 |
| `GET /api/v1/admin/cost/audit` | 分页查询脱敏审计摘要 |

敏感规则至少覆盖 password/token/api_key 赋值和 `sk-` 等固定前缀密钥。
Chat、Task、Automation、MCP 共用服务端检查；已保存的 Task/Inbox/Skill 资料
在组装 Runtime 输入前再次检查。SSE 输出按完整逻辑段缓冲并脱敏，没有可信
结束标记时等待最终回复，单个文本段超过 64 KiB 时隐藏整段。该检查不覆盖
CLI 私有文件、任意编码或未暴露的内部推理，也不能宣称全面防泄漏。

历史 Chat/Task/Inbox 数据保留原表和原 ID。新统一账本只记录有证据可归一的
新运行；无法可靠恢复的历史金额、模型和责任人保持未知。当前 Codex 协议
没有单独报告附带模型分量，数据表已预留分项结构，但不会伪造分项。

## Inbox 与事件队列（第 13 节）

迁移到 `0008` 后，`#/inbox` 提供真实消息、建议和需要行动的工作项页面；
Task 详情增加带版本的澄清答复。Inbox 只接收入口登记的本地 Mock fixture，
不打开匿名公网入口，也不连接真实飞书/钉钉/邮件。

| 方法与路径 | 功能 |
| --- | --- |
| `POST /api/v1/inbox/mock-events` | 受控 fixture 注入；重复返回原 Event |
| `GET /api/v1/inbox/events` | 分页查看原文、级别、原因、状态和批次 |
| `GET /api/v1/inbox/batches/{id}` | 固定成员、尝试、Run 用量、摘要与失败原因 |
| `POST /api/v1/inbox/batches/{id}/retry` | 清理已确认后的同 Batch 有限重试 |
| `GET /api/v1/inbox/proposals` | 六类建议与草案、Task 链接 |
| `GET /api/v1/inbox/proposals/{id}` | 恢复建议详情和来源消息 |
| `POST /api/v1/inbox/proposals/{id}/confirm` | 空 body；事务创建或返回同一 Task |
| `POST /api/v1/inbox/proposals/{id}/cancel` | 只取消未消费草案 |
| `GET /api/v1/inbox/work-items` | 摘要、提醒、人待办、任务等待和交付 |
| `POST /api/v1/inbox/todos/{id}/resolve` | 带版本和幂等键完成/忽略人待办 |
| `GET /api/v1/inbox/tasks/{id}/advancements` | 跟踪和受控推进历史 |
| `POST /api/v1/tasks/{id}/answer` | 使用原 Task 请求 ID 和版本提交澄清答复 |

每个到期批次会锁定当前员工的唯一 active SuperAgent，并以其角色、执行配置
和 revision 通过 06 Runtime 的独立 `inbox_analysis` 用途执行，不继承前台
MCP、Connector 或成员管理工具。迁移 `0013` 在 `inbox_runs` 保存 Agent ID、
revision、执行配置引用和安全快照；批次详情显示真实分析执行者。分析结果严格
白名单校验为 `ignore`、`summary`、`notify`、`human_todo`、`existing_task`、
`task_candidate`。确认前不创建 Task；`task_candidate` 的服务端快照仍选择
普通执行 Agent，确认时 Proposal 消费、唯一来源关联、queued Task 和 Tracking
在同一事务提交。Task 创建后仍由第 08 节 Scheduler、Worker、Watchdog、文件
和审阅链路执行。

任务草案统一存放在 `task_drafts`，通过 `source_kind=chat|inbox` 区分来源。
Chat 草案确认后必须进入绑定该草案的继续 Run，再由 MCP `create_task` 消费；
Inbox `task_candidate` 在分析事务内生成同一草案模型，员工确认后直接在同事务
创建 Task。两种来源共用有效期、状态、Agent 快照、取消、幂等和
`TaskService.create_queued_task_in_session()`，但不互相伪造 Chat Session 或
MCP Grant。迁移 `0009` 会把已有 Inbox 候选回填为统一草案，并为已建 Task
补齐 `source_draft_id`。

两类自动规则独立且默认关闭：

```env
INBOX_AUTO_CREATE_TASK_ENABLED=false
INBOX_ADVANCE_MOCK_CLARIFICATION_ENABLED=false
```

后者只处理本节创建 Mock Task 的登记问题“这次按哪份已确认清单检查？”，
只接受材料中的 `criteria_id=C1` 和确定答案“按已确认清单 C1 检查”。
不覆盖规格、验收、范围、预算、权限、补偿或最终审阅。策略关闭时任务停在
`waiting_confirmation`，由 Task 页面人工回答。

本地验收流程：

```bash
# 终端 1：启动并迁移
docker compose up -d --wait mysql
cd backend
uv run alembic upgrade head
INBOX_P1_WAIT_SECONDS=1 INBOX_P2_WAIT_SECONDS=1 \
  uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# 终端 2：注入并查询（external_event_id 由测试方保持稳定）
curl -s http://127.0.0.1:8000/api/v1/inbox/mock-events \
  -H 'Content-Type: application/json' \
  -d '{"fixture_id":"member-outage","external_event_id":"demo-e1"}'
curl -s http://127.0.0.1:8000/api/v1/inbox/proposals
```

P1/P2 默认分别等待 1 小时/24 小时；上面的低等待值是本地演示配置。自动化
测试使用服务注入时钟精确验证 10:04:59 与 10:05:00，不修改操作系统时间。
页面刷新只读取数据库，不伪造运行中批次或重放旧 Runtime 流。

真实渠道、真实 CLI 的后台只读能力、外部通知和多节点推进没有验证。当前
实现是单后端进程，不能声称分布式事件队列、租约接管、长期语义事件簇或
项目自主运行。

## 本地开发

### 1. 准备环境

需要 Python 3.12、[uv](https://docs.astral.sh/uv/)、Node.js 22、npm 和 Docker。

```bash
cp .env.example .env
```

示例凭据只用于本地开发。如需更换数据库名、账号、密码或宿主机端口，同时修改 `.env`；不能只改其中一处。

### 2. 启动 MySQL

```bash
docker compose up -d --wait mysql
docker compose ps mysql
```

MySQL 容器的 `3306` 映射到宿主机 `127.0.0.1:3307`，不向公网发布。首次创建数据卷时，初始化脚本会同时创建主库和测试库。

如果 `3307` 已由其他服务占用，请修改 `docker-compose.yml` 的端口映射和 `.env` 的 `DB_PORT`，不要停止其他服务。

### 3. 迁移并启动后端

```bash
cd backend
uv sync --frozen
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

无论从哪个目录启动，后端和 Alembic 都从仓库根目录读取 `.env`。容器环境变量优先于 `.env`。应用启动不会自动建表。

检查接口：

```bash
curl -i http://127.0.0.1:8000/api/v1/health/live
curl -i http://127.0.0.1:8000/api/v1/health/ready
```

### 4. 启动前端

另开终端：

```bash
cd frontend
npm ci
npm run dev
```

打开 <http://127.0.0.1:5173>。Vite 将相对路径 `/api` 代理到 `http://127.0.0.1:8000`。如需改代理目标，设置 `VITE_API_PROXY_TARGET`；前端源码不包含写死的开发机地址。

### 5. 测试与构建

后端测试默认使用独立数据库 `superagent_test`（可通过 `.env` 的 `TEST_DB_NAME` 修改），不会修改主库：

```bash
cd backend
uv run pytest -q
```

前端行为测试和生产构建：

```bash
cd frontend
npm test
npm run build
```

测试覆盖存活、就绪成功/数据库不可用、统一错误结构与请求标识、空库迁移、
Chat 并发占用、SSE 事件顺序、Local 续聊，以及 Task 的稳定排队、唯一领取、
并发上限、排队/运行取消、Watchdog、最终保存失败阻塞、重启中断、事件分页、
文件登记/下载和独立审阅。Runtime 测试继续覆盖协议分片、成功/失败、取消/超时、
有界输出、工作区校验和 Local/Docker 清理契约。Automation 测试覆盖版本与
启停、五段 Cron、日期/星期 OR、上海与 UTC、DST 跳时/回拨、一次性偏移、
漏触发合并、重叠跳过、中断核查、分页、身份隔离及 Task/历史/下一次时间三类
写入失败回滚。第 10 节测试使用官方 SDK 的真实 Streamable HTTP 客户端完成
现代协议和 legacy 初始化、工具发现与调用，并覆盖 Origin/鉴权、按轮工具过滤、
草案确认/继续、会话忙碌、跨会话/跨身份、并发幂等、事务回滚、授权撤销、
Chat 到真实 Task 链接、Skill CRUD/软删除和前端草案/Skill 页面。
第 11 节测试另使用本地只读 MCP Server 验证无认证/个人令牌、真实
`initialize` 与 `tools/list`、工具允许列表、Chat/Task 注入、调用事件、
凭据密文和配置/凭据版本失效。
第 12 节测试覆盖旧 Agent 映射与 SuperAgent 唯一约束、Agent CRUD/归属和
软删除、Agent 跨 Session 单轮锁、角色与 Skill 文件实际进入 Mock 请求并清理、
SuperAgent 成员草案确认前后差异、MCP 创建幂等、任务分派 Agent、草案变更返回
`DRAFT_STALE`、队列任务阻止删除，以及 Agent 管理页面。
第 13 节测试覆盖受控来源与唯一去重、简单应答过滤、非定向紧急词不升 P0、
P1 可控时钟、固定同线程批次、由 owner SuperAgent 执行分析且不继承工具、
六类建议、人待办幂等、确认前无 Task、重复确认返回原 Task、普通 Agent 执行
确认后的任务、同一 Task Run 等待后继续、默认关闭的推进策略、固定证据代答、
版本冲突、前端真实工作项与提案确认。当前全量结果为后端 135 passed、
2 个显式 Docker 集成项跳过；前端 23 passed。

## Docker Compose

Compose 包含 `mysql`、`backend`、`frontend` 三个服务。数据库使用命名卷；
前端 Nginx 将 `/api/` 和 `/mcp` 原路径转发给后端。

```bash
cp .env.example .env
docker compose build backend frontend
docker compose up -d --wait mysql
docker compose run --rm backend alembic upgrade head
docker compose up -d --no-build backend frontend
docker compose ps
docker compose logs -f backend
```

访问 <http://127.0.0.1:8080>。

容器内后端使用 `DB_HOST=mysql`、`DB_PORT=3306`，数据库名、账号、密码来自根目录 `.env`，迁移是独立步骤，不依赖应用启动自动执行。

项目正式默认使用 AWS Public ECR 官方基础镜像和阿里云 PyPI 镜像。特殊网络环境可通过构建参数覆盖 Python 依赖源：

```bash
docker compose build --build-arg PYPI_INDEX_URL=https://pypi.org/simple backend
```

当前仓库不拉取 GHCR 镜像；后续如引入，使用南京大学镜像入口
`https://ghcr.nju.edu.cn`，并继续保持固定版本标签。

停止服务但保留数据：

```bash
docker compose stop
# 或
docker compose down
```

删除数据库数据卷会不可恢复地删除本地数据库数据，不是普通重启步骤：

```bash
docker compose down -v
```

## Chat（第 07 节）

### 使用方式

迁移到最新版本并启动前后端后，在工作台点击“新建聊天”，输入目标并发送。
默认执行方式是服务端配置的 `mock` 适配器 + `local` 环境：

```bash
cd backend
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

接口位于 `/api/v1/chat/...`。发送接口使用 `fetch` POST，返回
`text/event-stream`；事件固定为 `accepted`、`started`、`output`、可选
`usage`、可选 `error` 和唯一的 `finished`。`accepted` 先于 Runtime
启动登记，`finished.saved=true` 后页面重新读取 MySQL 历史。

### 数据与运行边界

- Session 固定所属服务端开发身份和稳定 Agent 引用；浏览器不能提供身份、
  Adapter、环境、模型、程序、路径、挂载参数或环境变量。
- 每次 Session 在 Runtime 允许根目录下创建独立工作区。Local 使用已保存的
  CLI 会话引用续聊；Docker 临时容器不支持续聊，也不会回退 Local。
- 同一 Session 在短事务中通过行锁检查并设置 `current_run_id`。两个并发发送
  只有一组消息和 Chat Run 能提交，另一个返回 `409`。
- 用户消息、待填充 AI 消息和 `pending` Chat Run 先提交，再启动 Runtime。
  Runtime 句柄返回后才保存 `runtime_run_id`；CLI 引用单独保存，二者及 Chat
  Run ID 不混用，也不向前端返回后两者。
- 页面断开或切换会话只停止展示订阅，后台仍读取 Runtime、保存回复和用量。
  用户点击停止才调用 Runtime 取消；确认进程退出后才写取消终态。
- AI 回复默认最多保存 1 MiB。SSE 展示队列默认最多 256 条、256 KiB；
  队列满时只断开展示，后台继续读取到结束、会话和用量。Runtime 事件缓冲沿用
  第 06 节的 1 MiB 上限。
- 最终数据库写入失败时返回 `error.code=save_failed` 和
  `finished.saved=false`，Session 在内存中标记为 `save_failed` 并阻止新发送；
  默认再做 3 次写入重试，仍失败则保持阻塞。重启后内存标记丢失，遗留
  `pending/running` 会安全标记为 `service_interrupted`，不会重跑 CLI。

服务重启时无法确认旧 Local 进程或容器已退出，相关 Session 保持
`blocked`。受控恢复前应先按资源标识核对操作系统进程或 Docker 容器；本课
不提供“只改数据库状态”来绕过资源核对的接口。浏览器刷新只读取已持久化消息，
不会伪装实时接回旧 SSE。本课也没有发送幂等键；网络异常后应先查历史，页面
不会自动补发。

### Chat 配置

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `CHAT_IDENTITY` | `local-dev-user` | 单实例受信任教学身份，不可由浏览器指定 |
| `CHAT_AGENT_ID` | `superagent.default` | 稳定 Agent 引用 |
| `CHAT_MODEL_ID` | 空 | 可选服务端固定模型；空值不指定 |
| `CHAT_MAX_MESSAGE_BYTES` | `32768` | 用户消息 UTF-8 上限 |
| `CHAT_MAX_REPLY_BYTES` | `1048576` | AI 回复保存与展示上限 |
| `CHAT_EVENT_QUEUE_MAX_EVENTS` | `256` | 单个 SSE 展示队列事件上限 |
| `CHAT_EVENT_QUEUE_MAX_BYTES` | `262144` | 单个 SSE 展示队列字节上限 |
| `CHAT_SAVE_MAX_RETRIES` | `3` | 最终保存失败后的额外重试次数 |

Compose 的 Local 指后端容器内部：Mock 可直接使用；容器内的真实 CLI 及其
授权需要单独安装和配置。宿主机 Local 与 Compose Local 不是同一个执行环境。
Nginx 已关闭 `/api/` 响应缓冲并延长读取超时，以便逐段转发 SSE。

## Task（第 08 节）

### 使用方式

迁移到 `0003` 并启动前后端后，从“任务”页发起工作。Chat 的当前草稿也可点击
“转为任务”，任务页只预填目标和来源会话，员工仍需确认后才会创建。

创建接口先在 MySQL 保存 `queued` Task，提交后才唤醒调度器；不创建 Task Run，
也不启动 CLI。调度器按创建时间和 Task ID 稳定排序，在短事务中用条件更新领取
任务并创建唯一的 Task Run，提交成功后才准备独立工作区并调用 Runtime。

默认执行方式是服务端配置的 `mock` 适配器 + `local` 环境。Mock 会生成明确
标记为测试数据的研发或内容交付文件，让创建、事件、文件和审阅链路可以完整
演示；它不是真实模型输出。

### 使用边界

- 本课只支持**单后端实例、单进程**。不要给 Uvicorn 配置多个 worker，也不要
  水平扩容多个 backend 副本；当前“最大并发 2”只在本进程内有效。
- 每项 Task 最多执行一次。没有自动重试或原地重跑；要求修改时创建带
  `parent_task_id` 的新 Task 和新工作区。
- Task ID、Task Run ID、Runtime Run ID 和 CLI Session ID 分开保存。API 只向
  页面返回 Task Run ID，不返回 Runtime/CLI 引用。
- `succeeded` 只表示 Runtime 正常成功结束，不表示员工验收通过。
  `review_status` 独立保存，初始为 `pending`。
- Task 工作区位于 Runtime 允许根目录下的 `tasks/<task-id>/<run-id>`。
  Local 不提供隔离；Docker 提供容器资源边界，但不是企业级强隔离。
- Compose 默认把工作区放在 backend 容器内，重建容器会丢失文件实体；任务和
  事件记录仍在 MySQL，但旧交付文件下载会安全返回不可用。需要持久交付时，
  应由部署方先为受控工作区配置持久存储。
- Worker 是唯一 Runtime 事件读者。页面只轮询已保存的 Task Event，默认 3 秒；
  隐藏、卸载或终态后停止轮询，不新增任务 SSE。
- 浏览器不能提交身份、CLI、模型、环境、程序、绝对路径、环境变量或工作区。

### 输入模板、事件和交付物

服务端只注册以下模板，客户端只能选择 ID：

| ID | 内容 |
| --- | --- |
| `member-feature-code` | 会员权益样例代码、改动说明要求和验收提示 |
| `member-learning-content` | 带 `SRC-*` 稳定来源编号的课程内容资料 |

模板位于 `backend/templates/`，Compose 后端镜像会复制到 `/app/templates/`。
Worker 只复制普通文件，拒绝符号链接和特殊文件，排除 `.env`、凭据、`.git`、
依赖缓存等路径，并在复制前检查总大小。无模板时创建独立空工作区。

Task Event 类型为 `started`、`output`、`warning`、`error` 和 `finished`。
Worker 输出与 Watchdog 提醒共用 `(task_run_id, sequence)` 连续序号。输出事件
和最终结果文本默认各最多 1 MiB；达到上限后继续读取 Runtime，以取得终态和
用量。

Worker 只登记工作区 `results/` 中真实存在的普通文件，不根据模型文字伪造
文件。默认单文件最多 5 MiB、每任务最多 20 个。HTML 作为附件下载；页面预览
只在纯文本区域显示内容，不执行不可信 HTML 或脚本。

### 停止、超时与 Watchdog

- 排队任务取消是 `queued -> cancelled` 条件更新，不创建 Run，也不调用
  Runtime。运行中取消先进入 `stopping`，确认退出后才写 `cancelled`。
- Watchdog 默认每 30 秒扫描。超过 120 秒没有新的真实 Runtime 事件时只保存
  一条 `warning/no_recent_output`，不停止或重试；新的真实事件会重置提醒。
- Runtime 总时限沿用 `RUNTIME_DEFAULT_TIMEOUT_SECONDS`。达到时限只登记一次
  停止请求；确认退出后为 `failed/timed_out`，清理未确认则为 `interrupted`。
- 用户取消、Watchdog 超时和自然结束竞争时保留最先有效原因。Runtime 已正常
  结束后到达的取消不覆盖成功结果。
- 清理未确认时 Task 为 `interrupted`，页面提示可能存在残留资源或已完成的外部
  操作；调度器暂停领取新任务，不自动重跑。

最终状态写入失败时，本次 Task 的调度名额保持占用并暂停领取新任务。系统先做
有限次数、递增间隔的快速重写，随后由调度扫描在有限次数内重试；恢复后按保守
语义保存为 `interrupted/final_state_save_failed`。若仍未恢复，进程重启后遗留
`running` 会按下一节标记为中断，不会自动重跑。

### 服务重启与孤儿资源

启动时只恢复数据库状态，不找回旧进程、容器或 CLI Session：

- `queued` 且从未领取的任务继续排队。
- 已领取的 `running/stopping` Task 和 Run 标为
  `interrupted/service_interrupted`，保留事件、结果和文件记录。
- 本课不尝试终止未知进程。数据库的“中断”标记不代表资源已经清理。

Local 残留进程需要部署者按运行记录中的受控资源信息检查；进程列表只能用于
确认本实例和本用户启动的候选对象，不能按宽泛命令行匹配后批量终止。Docker
残留容器应使用 Runtime 返回的资源 ID 检查，不应删除未知容器。Task API 不
暴露宿主绝对路径、Runtime ID 或 CLI Session ID。

### Task 配置

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `TASK_IDENTITY` | `local-dev-user` | 服务端教学身份 |
| `TASK_AGENT_ID` | `superagent.default` | 稳定 Agent 引用 |
| `TASK_MODEL_ID` | 空 | 可选服务端固定模型 |
| `TASK_ALLOWED_TOOLS` | `Read,Write,Edit,Bash` | 传给 Runtime 的服务端授权 |
| `TASK_MAX_CONCURRENCY` | `2` | 本实例最大运行任务数 |
| `TASK_SCHEDULER_SCAN_SECONDS` | `5` | 排队扫描间隔；创建后会立即唤醒 |
| `TASK_WATCHDOG_SCAN_SECONDS` | `30` | Watchdog 扫描间隔 |
| `TASK_NO_OUTPUT_SECONDS` | `120` | 无真实事件提醒阈值 |
| `TASK_HANDLE_TIMEOUT_SECONDS` | `30` | 受控启动期限 |
| `TASK_MAX_GOAL_BYTES` | `32768` | 目标上限 |
| `TASK_MAX_ACCEPTANCE_BYTES` | `32768` | 验收要求上限 |
| `TASK_MAX_REVIEW_COMMENT_BYTES` | `8192` | 审阅说明上限 |
| `TASK_EVENT_MAX_BYTES` | `1048576` | 每次运行展示事件内容上限 |
| `TASK_RESULT_MAX_BYTES` | `1048576` | 每次运行结果文本上限 |
| `TASK_FILE_MAX_BYTES` | `5242880` | 单个交付文件上限 |
| `TASK_ARTIFACTS_LIMIT` | `20` | 每任务交付文件数量上限 |
| `TASK_TEMPLATE_MAX_TOTAL_BYTES` | `10485760` | 一次模板复制总大小上限 |
| `TASK_ARTIFACT_SUBDIR` | `results` | 受控相对交付目录 |
| `TASK_FINAL_SAVE_MAX_RETRIES` | `3` | 最终状态每阶段有限重试次数 |
| `TASK_FINAL_SAVE_RETRY_SECONDS` | `1` | 最终写入重试基准间隔 |
| `TASK_SHUTDOWN_TIMEOUT_SECONDS` | `10` | 正常关闭等待确认的期限 |

## MCP、任务草案与 Skill（第 10 节）

### 协议与地址

平台 MCP 使用官方 Python SDK `2.3.0` 的 Streamable HTTP 服务，不手写
JSON-RPC。SDK 客户端实测会自动协商 `2026-07-28` 现代协议；显式使用
`mode="legacy"` 时会执行初始化握手，当前协商版本为 `2025-11-25`。服务同时
支持工具发现、调用、通知、错误参数、未知工具和 Bearer 鉴权。MCP 响应保持
SDK 协议格式，不包进普通业务 JSON。

默认本机地址是：

```text
http://127.0.0.1:8000/mcp
```

FastAPI 挂载会先返回同源 `/mcp/` 的尾斜杠重定向，官方 SDK 与 Codex HTTP
MCP 客户端会正常跟随。Compose 中后端内部的 Local CLI 使用
`http://127.0.0.1:8000/mcp`；如果从容器外经 Nginx 访问，使用
`http://127.0.0.1:8080/mcp`。部署方必须按 CLI 所在网络命名空间配置
`MCP_SERVER_URL`，容器里的 `127.0.0.1` 不代表宿主机。

本机已验证 `codex-cli 0.164.0` 能读取相同的 HTTP MCP 配置：

```bash
codex mcp list \
  -c 'mcp_servers.superagent.url="http://127.0.0.1:8000/mcp"' \
  -c 'mcp_servers.superagent.bearer_token_env_var="SUPERAGENT_MCP_TOKEN"' \
  -c 'mcp_servers.superagent.default_tools_approval_mode="approve"'
```

Codex 适配器把 URL、`SuperAgent` server 名、`tool_timeout_sec=60` 和
`bearer_token_env_var` 作为非敏感 `-c` 参数传入，实际短期令牌只放在子进程
环境变量中。平台 MCP server 使用 `default_tools_approval_mode="approve"`，
只自动批准这个受短期授权约束的平台 server；Codex shell sandbox 仍保持只读，
没有使用全局审批/sandbox 绕过。

本课程的真实 Agent CLI 只支持 Codex，Mock 仅用于离线确定性测试。2026-12-02
已用本机 `codex-cli 0.164.0` 完成真实协议链路：Codex 在讨论轮调用
`prepare_task` 生成待确认草案，员工确认后在新 Run 中调用 `create_task`，
返回并持久化真实 Task ID。其他 Agent CLI 不属于当前实现范围。

### 按运行授权与工具

每次 Chat Run 启动前，服务端生成高熵短期令牌，只在内存中保留完整令牌，
MySQL 只保存 SHA-256 摘要、身份、Agent、Session、Chat Run、草案绑定、工具
白名单和到期时间：

- 讨论轮：`draft_id=null`，只允许 `prepare_task`、`list_tasks`、`get_task`。
- 确认后的继续轮：绑定一个具体草案，只允许 `create_task`。
- `tools/list` 按授权过滤；`tools/call` 再检查一次。模型猜中未授权工具、
  缺失/过期/撤销令牌、跨身份或跨会话访问都失败。
- Run 结束、失败、取消或超时后撤销。服务重启后旧内存授权不再有效，启动时
  尽力把数据库遗留授权标为撤销。

限制请求体默认 256 KiB，并开启 DNS rebinding 防护：只接受配置的 Host 和
Origin。当前默认只允许本机/Compose 受控地址，不是公开免认证入口，也不代表
已经完成企业 OAuth、SSO 或外部长期客户端认证。

### 草案确认与幂等创建

聊天 Agent 调用 `prepare_task` 只会写 `pending` 草案，默认 30 分钟有效，不会
创建 Task。页面加载草案列表后显示标题、目标、验收要求、输入模板和真实状态：

- `pending`：人工点击“确认创建任务”；确认与继续是两个服务端动作。
- `confirmed`：原 Chat Run 已结束且 Session 可执行时，才允许发起新的继续轮。
- `consumed`：直接显示持久化的 `task_id`，重复继续返回 `409/DRAFT_CONSUMED`。
- `cancelled`、`expired`：不能再消费。

确认后继续轮创建新的 Chat Run，并通过一个新 MCP 授权调用
`create_task(draft_id)`。Task 的标题、目标、验收要求和
`input_template_id` 全部从数据库中的确认草案读取，第二次工具调用不能替换。
草案行锁、`consumed` 状态、Task 创建、`source_session_id`、
`source_draft_id` 和消费 Run 在同一事务提交，提交后才唤醒 Task Scheduler。
同一草案重复或并发调用返回同一个 Task；模拟 Task 写入失败会整体回滚，草案
保持 `confirmed`。

默认 Mock CLI 使用 SDK 的真实 Streamable HTTP 客户端完成 `initialize`/
`discover`、`tools/list` 和 `tools/call`，没有直接调用 Python 服务函数。
Mock 输出仍明确标记测试数据；它证明协议、授权和事务链路，不代表真实模型
能力。

### Skill 管理

“Skill”页面提供真实 MySQL CRUD。名称最多 200 字符，描述
最多 1,000 字符，内容必填且最多 200 KiB；身份由服务端决定。删除为软删除，
列表和详情不再展示。内容按纯文本显示，不渲染或执行 HTML/脚本；保存不会执行
命令或安装依赖。第 12 节只在 Agent 显式绑定后，把 Skill 文本准备为单次运行的
受控工作资料；不保证真实模型读取或遵循。版本、审批、团队/公司分层和附件仍
属于后续课程。

### 配置

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `TASK_DRAFT_TTL_SECONDS` | `1800` | 草案有效期 |
| `MCP_SERVER_NAME` | `superagent-platform` | MCP server 名 |
| `MCP_SERVER_URL` | `http://127.0.0.1:8000/mcp` | 交给服务端 CLI 的地址 |
| `MCP_GRANT_TTL_SECONDS` | `900` | 单轮短期授权上限 |
| `MCP_MAX_REQUEST_BODY_BYTES` | `262144` | MCP 请求体上限 |
| `MCP_ALLOWED_HOSTS` | `127.0.0.1:*,localhost:*,backend:*,app:*` | Host 允许列表 |
| `MCP_ALLOWED_ORIGINS` | `http://127.0.0.1:*,http://localhost:*` | Origin 允许列表 |
| `SKILL_MAX_NAME_CHARS` | `200` | Skill 名称字符上限 |
| `SKILL_MAX_DESCRIPTION_CHARS` | `1000` | Skill 描述字符上限 |
| `SKILL_MAX_CONTENT_BYTES` | `204800` | Skill 内容 UTF-8 上限 |

第 12 节迁移到 `0007`。启动顺序仍是先 `alembic upgrade head`，再启动单实例
后端和前端。Compose 使用阿里云 PyPI 镜像构建后端；目前未拉取 GHCR 镜像，
后续如使用则遵循项目决策中的南京大学镜像入口
`https://ghcr.nju.edu.cn` 和固定版本标签要求。

## 外部 Connector（第 11 节）

### 使用方式

迁移到 `0006` 后，在“Connector”页面创建 Streamable HTTP MCP 配置。新配置
默认停用；个人令牌模式先通过授权接口保存令牌，再由服务端管理员明确启用并
运行“测试并发现工具”。测试只执行 MCP 初始化与 `tools/list`，不会调用
业务工具。空工具允许列表表示安全停用，即使发现成功也没有可执行工具。

本地只读测试 MCP 可在另一终端启动：

```bash
cd backend
uv run python -m app.connectors.test_server \
  --host 127.0.0.1 --port 8765 --token local-connector-test-token
```

本机测试配置需要在 `.env` 中显式放行精确地址：

```bash
CONNECTOR_ALLOW_LOOPBACK_HTTP=true
CONNECTOR_TEST_ALLOWED_HOSTS=127.0.0.1:8765
```

测试地址为 `http://127.0.0.1:8765/mcp`，个人令牌为
`local-connector-test-token`。服务提供固定样例工具 `search_documents` 和
`read_document`，返回内容明确标记为 Connector 样例资料。

运行时不会自动注入所有连接。部署方通过服务端配置选择：

```bash
CONNECTOR_CHAT_ALLOWLIST=<connector-id>
CONNECTOR_CHAT_REQUIRED=<connector-id>
CONNECTOR_TASK_ALLOWLIST=<connector-id>
CONNECTOR_TASK_REQUIRED=<connector-id>
```

空允许列表是默认安全状态。必需 Connector 不可用、授权缺失、测试过期或没有
可用工具时，Chat/Task 在启动 Agent 前明确失败，不回退匿名或其他身份令牌。

### 凭据与版本

生成专用 Fernet 密钥并只放入未提交的 `.env` 或部署密钥系统：

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

```bash
CONNECTOR_CREDENTIAL_KEY=<generated-key>
CONNECTOR_CREDENTIAL_KEY_VERSION=v1
```

密钥缺失或无效时授权和运行返回安全错误，不会降级为明文。令牌不进入浏览器
响应、数据库明文、argv、SSE、普通日志或 Task/Chat 配置快照。修改服务地址或
认证方式会让该 Connector 的所有旧凭据失效；修改名称、描述或工具列表只推进
配置版本并使测试过期。替换和本地撤销都会推进个人凭据版本。

Task 创建时保存 Connector ID、配置版本、认证方式、服务地址和工具上限，不保存
令牌。实际执行时重新解析当前配置、当前员工凭据和最新成功发现，并与任务快照
取交集。服务地址或认证方式变化时任务以 `CONNECTOR_CONFIG_CHANGED` 失败，要求
重新确认输入；权限增加不会扩大旧任务范围。

### 地址与运行边界

- 普通地址默认只允许 HTTPS，拒绝 URL 中的用户密码、查询参数、片段、
  loopback、私网、链路本地、云元数据和解析后非公网地址。
- 测试与运行共用同一地址策略；显式精确主机/端口允许列表只供部署方配置。
  loopback HTTP 还必须显式启用测试开关。
- 服务端发现客户端在连接时固定已验证的 IP，保持原主机名用于 TLS 校验，并
  禁止 HTTP 重定向。
- 工具描述、Schema 和返回内容均按不可信文本处理，不作为系统指令或 HTML
  执行。
- 当前单机教学身份可管理全部连接并持有自己的个人凭据。OAuth、stdio MCP、
  企业 SSO、多人凭据分发、飞书/Figma 专用适配器和 Git 凭据注入未实现。
- Local 不限制任意 CLI 命令出网；Docker Runtime 使用 `--network none`，因此
  当前不会声称可在 Docker 任务中连接外部 MCP。第 14 节需要补充受控网络或
  代理及等效隔离验证。

停用、软删除和本地撤销会阻止新运行，但已启动 CLI 可能仍持有当次配置与令牌；
本课不承诺立即撤销第三方已完成或正在进行的操作。需要立即终止时应停止对应
Chat/Task 运行，并另行按第三方权限处置。

### Connector 配置

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `CONNECTOR_IDENTITY` | `local-dev-user` | 当前教学身份，不接受浏览器 owner |
| `CONNECTOR_ADMIN_IDENTITY` | `local-dev-user` | 配置与测试管理身份 |
| `CONNECTOR_CREDENTIAL_KEY` | 空 | Fernet 凭据密钥；空值禁止保存令牌 |
| `CONNECTOR_CREDENTIAL_KEY_VERSION` | `v1` | 当前密钥版本 |
| `CONNECTOR_ALLOW_LOOPBACK_HTTP` | `false` | 显式放行精确测试 HTTP 主机 |
| `CONNECTOR_ALLOWED_HOSTS` | 空 | 企业内网精确主机/端口允许列表 |
| `CONNECTOR_TEST_ALLOWED_HOSTS` | 空 | 受控测试精确主机/端口允许列表 |
| `CONNECTOR_CONNECT_TIMEOUT_SECONDS` | `10` | 连接超时 |
| `CONNECTOR_READ_TIMEOUT_SECONDS` | `30` | 读取和工具发现超时 |
| `CONNECTOR_MAX_RESPONSE_BYTES` | `262144` | 单个 MCP SSE 事件上限 |
| `CONNECTOR_MAX_TOOLS` | `200` | 单次发现工具数上限 |
| `CONNECTOR_MAX_SCHEMA_BYTES` | `16384` | 单个输入 Schema 摘要上限 |
| `CONNECTOR_CHAT_ALLOWLIST` | 空 | 服务端 Chat 注入允许列表 |
| `CONNECTOR_TASK_ALLOWLIST` | 空 | 新 Task 快照允许列表 |
| `..._REQUIRED` | 空 | 不可用时阻止启动的必需 Connector |

## Automation（第 09 节）

### 使用方式

迁移到 `0004` 并启动前后端后，从“Automation”页创建计划。一次性计划提交带
UTC 偏移的 ISO 8601 时间；循环计划只接受五段 Cron，并按所选 IANA 时区解释。
保存前页面会调用服务端预览接口，展示最多 3 个当地时间和 UTC 计划点。

默认 Scheduler 每 30 秒扫描，启动后立即扫描一次。一次扫描固定当前 UTC 时刻；
每个到期项使用独立短事务锁定配置，检查该计划点是否已处理，再按最后一次
`created` 触发记录检查旧 Task。可触发时调用 TaskService 的调用方事务入口添加
普通 `queued` Task，并同时写触发历史和推进 `next_run_at`。提交后才唤醒 Task
Scheduler；Automation 不直接提交 Runtime。

### 时间与重叠

- `once` 创建或重新设时间时必须严格晚于当前时刻，并核对 UTC 偏移符合该时区；
  不存在的当地时间和错误偏移返回 `422`。
- `recurring` 支持数值、`*`、列表、范围和步长；周日为 `0` 或 `7`。日期和
  星期都受限时使用 OR。五年内没有下一次有效计划点则拒绝保存。
- 夏令时跳过的当地分钟不触发；回拨时同一当地分钟出现两次时，会形成两个
  不同 UTC 计划点并分别处理。
- 停机错过多个计划点时只处理保存的最早一次；下一次从扫描当前时刻严格向后
  计算，不逐一补齐。
- 重叠策略固定为 `skip`。最后实际创建的 Task 处于 `queued/running`，或
  `interrupted` 且对应 `created` 触发记录尚未核查解除时，本次只写 `skipped`
  历史，不创建 Task。
- 编辑、停用和历史 Task 解耦。已创建 Task 不会因后续编辑或停用被取消/修改。

### 中断核查

普通运行中的 Task 只能去 Task 页停止。`interrupted` 且旧 `created` 触发记录
未解除时，计划所有者可在 Automation 详情勾选确认并填写 1～2000 字说明。服务端
只记录责任确认，不会在事务里探测远程进程；若仍能看到活动 Task/Run 会返回
`409`。重复提交返回第一次确认人、时间和说明，不覆盖历史，也不修改 Task、
`next_run_at` 或补跑 `skipped`。

### Automation 配置

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `AUTOMATION_SCHEDULER_ENABLED` | `true` | 当前进程是否启动扫描器 |
| `AUTOMATION_SCHEDULER_SCAN_SECONDS` | `30` | 扫描间隔 |
| `AUTOMATION_SCHEDULER_BATCH_SIZE` | `100` | 单次扫描最多领取的到期配置数 |
| `AUTOMATION_MAX_NAME_CHARS` | `200` | 名称字符上限 |
| `AUTOMATION_MAX_GOAL_BYTES` | `32768` | 目标 UTF-8 上限 |
| `AUTOMATION_MAX_ACCEPTANCE_BYTES` | `32768` | 验收要求 UTF-8 上限 |
| `AUTOMATION_RUNS_PAGE_SIZE` | `20` | 详情页最近触发记录数 |

Automation 仍是单后端实例、单进程语义。数据库唯一约束保证同一
`(automation_id, scheduled_at)` 只处理一次，但不承诺多实例、跨机器接管、
外部通知或 API/Webhook 触发。定时规则不代表获得了真实企业数据权限。

## CLI Runtime（第 06 节）

运行层入口是 `app.runtime.RuntimeManager`，支持提交、单一消费者事件流、
幂等取消、重复等待结果和显式释放句柄。默认使用 `mock` 适配器与 `local`
插件，事件缓冲上限 1 MiB，单条展示输出上限 64 KiB，终态句柄保留 10 分钟。
Runtime 句柄和实时事件只在进程内；Chat 记录已持久化，但服务重启不会恢复旧
CLI 进程或重放 SSE。Task 复用同一 Runtime，并把任务、过程、用量和文件保存
到 MySQL；旧运行跨重启的边界见第 08 节。

产品交互联调和真实场景验证使用同一套代码，通过根目录 `.env` 切换：

```dotenv
# 保留 Mock，用于页面、MCP 和确定性执行链路联调。
MOCK_FEATURES_ENABLED=true
RUNTIME_DEFAULT_ADAPTER=mock
INBOX_MOCK_SOURCE_ENABLED=true
INBOX_ADVANCE_MOCK_CLARIFICATION_ENABLED=false
INBOX_MOCK_TASK_CLARIFICATION=true

# 关闭 Mock，使用真实 Codex 做受控场景验证。
MOCK_FEATURES_ENABLED=false
RUNTIME_DEFAULT_ADAPTER=codex
INBOX_MOCK_SOURCE_ENABLED=false
INBOX_ADVANCE_MOCK_CLARIFICATION_ENABLED=false
INBOX_MOCK_TASK_CLARIFICATION=false
```

`MOCK_FEATURES_ENABLED` 是所有 Mock 功能的功能级总开关，具体链路开关仍可在
总开关开启时独立调整。设为 `false` 后会从 Runtime 注册表移除 `mock`，因此
不会再出现
`mock:local` / `mock:docker` 可选执行配置，也不能通过已保存的引用启动 Mock。
若同时仍把 `RUNTIME_DEFAULT_ADAPTER` 留为 `mock`，后端会在启动时明确报错，
不会静默切换到 Codex。修改后需要重启后端。已经固定为 `mock:*` 的历史 Agent
或待执行 Task 不会自动改写，应先改为可用执行配置或按业务规则重新创建。

Inbox 当前没有真实渠道网关，所以关闭 Mock 后只能保留已有历史数据，新的
Inbox 分析和推进不可用；不要在真实验证配置中把 `INBOX_MOCK_SOURCE_ENABLED`
重新打开来伪造真实来源。Chat、Task 等已经支持 Codex 的链路可继续做真实
Codex 验证。

### 自检与 Mock 演示

```bash
cd backend
uv sync --frozen
uv run python -m app.runtime.demo self-check
uv run python -m app.runtime.demo --scenario success
```

演示会在第一个允许工作区根目录下创建独立测试目录，立即打印运行句柄，再依次
输出规范化事件、最终结果、Mock 原始记录与归一化 `output` 事件的对应字段。
`started` 只在 CLI 进程真实启动后出现，`finished` 恰好出现一次。

Local 插件在本机启动进程组，只使用白名单环境变量。它继承后端所在用户的
权限，**不提供安全隔离**。当后端运行在 Compose 容器中时，Local 指的是该
容器；Docker 插件也不会因 Docker Engine 不可用而回退到 Local。

### Docker Mock 契约检查

先构建项目固定的 Mock 运行镜像，再让宿主机上的后端连接 Docker Engine：

```bash
docker build \
  -f backend/Dockerfile.runtime-mock \
  -t superagent-runtime-mock:06 \
  backend

cd backend
uv run python -m app.runtime.demo --environment docker
RUN_DOCKER_TESTS=1 uv run pytest -q tests/test_runtime_docker.py
```

Docker 插件每次创建临时容器，使用 `--network none`、非 root 数字用户、只读
根文件系统、CPU/内存/PID 限制和临时工作区挂载，不传 Docker Socket、宿主网络
或特权选项。它提供容器资源边界，但不是企业级强隔离。Docker 环境不支持会话
恢复。

### Codex CLI（唯一真实 Agent CLI）

适配器按 `codex exec --json` 的线程、消息和 Token 字段实现，使用有来源的
脱敏夹具测试解析；本机已确认 `codex-cli 0.164.0` 及非交互参数。2026-11-28
在开启 `RUNTIME_CODEX_USE_USER_CONFIG=true` 后完成一次真实模型冒烟，结果
`succeeded`，并取得线程 UUID 与 Token 用量。真实使用前仍需由部署方确认
网络、登录/授权和费用范围：

```bash
cd backend
uv run python -m app.runtime.demo self-check
export RUNTIME_CODEX_USE_USER_CONFIG=true
uv run python -m app.runtime.demo --adapter codex --timeout 120
```

如通过环境变量提供 API 凭据，必须显式把变量名加入服务端
`RUNTIME_PASSTHROUGH_ENVIRONMENT`，例如 `CODEX_API_KEY` 或
`OPENAI_API_KEY`。凭据不会进入 argv、普通日志或事件正文；缺失、未登录和
协议不兼容都会失败，不会自动切换 Mock。Codex 新运行返回自己的线程 UUID，
Local 可将该 UUID 作为 `session_ref` 恢复；没有保存过线程或 Docker 环境
都会明确失败。

Codex 适配器默认使用只读沙箱；只有服务端允许的工具列表包含
`Bash`/`Edit`/`Write` 等写工具时才启用 `workspace-write`，并且不启用
`--dangerously-bypass-approvals-and-sandbox`。默认 Docker 镜像只包含 Mock；
真实 Codex 的 Docker 验证需要单独构建包含 `codex` 的受控镜像，并设置
`RUNTIME_CODEX_DOCKER_PROGRAM`。

默认设置 `RUNTIME_CODEX_USE_USER_CONFIG=false`，此时 Codex 会收到
`--ignore-user-config`，不读取 `~/.codex/config.toml`。如果本机 Codex 配置
是受信任的部署配置，并且其中包含公司后端模型的 provider、端点和认证设置，
可显式设为 `true`；Local 子进程会保留 `HOME`/`CODEX_HOME`，从而加载该配置。
不要把这个开关等同于在 Docker 中挂载宿主机配置。

## 接口行为

- `GET /api/v1/health/live`：进程可响应即返回 `200`，不检查数据库。
- `GET /api/v1/health/ready`：数据库可连接并执行 `SELECT 1` 时返回 `200`，否则返回 `503`，错误码为 `DEPENDENCY_UNAVAILABLE`。
- `POST /api/v1/chat/sessions`：创建服务端身份下的聊天和独立工作区。
- `GET /api/v1/chat/sessions`：按更新时间稳定列出当前身份的会话。
- `GET /api/v1/chat/sessions/{id}/messages`：读取按时间、ID 稳定排序的历史。
- `POST /api/v1/chat/sessions/{id}/messages`：保存消息与 Run 后返回本轮 SSE。
- `POST /api/v1/chat/sessions/{id}/stop`：登记停止并请求对应 Runtime 句柄取消。
- `GET /api/v1/chat/sessions/{id}/task-drafts`：读取当前会话全部任务草案。
- `POST /api/v1/chat/sessions/{id}/task-drafts/{draft_id}/confirm|cancel`：
  保存人工确认或取消，不直接创建 Task。
- `POST /api/v1/chat/sessions/{id}/task-drafts/{draft_id}/continue`：确认后的
  继续轮；成功时返回 Chat SSE，已消费/忙碌/阻塞/过期使用普通 JSON 错误。
- `POST /api/v1/tasks`：保存并按调度流程执行一个任务。
- `GET /api/v1/tasks`、`GET /api/v1/tasks/{id}`：列表和详情。
- `GET /api/v1/tasks/{id}/events`：按连续序号和游标读取事件，默认 50、最多 100 条。
- `POST /api/v1/tasks/{id}/cancel`：取消排队任务或请求停止运行。
- `GET /api/v1/input-templates`：列出服务端注册的模板。
- `GET /api/v1/tasks/{id}/artifacts`：列出真实交付文件元数据。
- `GET /api/v1/tasks/{id}/artifacts/{artifact_id}/content`：受控预览或下载。
- `POST /api/v1/tasks/{id}/review`：提交 `accepted` 或 `changes_requested`。
- `POST /api/v1/automations`、`GET /api/v1/automations`：创建和列出计划。
- `GET/PUT /api/v1/automations/{id}`：详情或完整编辑。
- `POST /api/v1/automations/preview`：只校验时间规则并返回最多 3 个计划点。
- `POST /api/v1/automations/{id}/enable|disable`：启停，重复操作保持现状。
- `GET /api/v1/automations/{id}/runs`：稳定游标分页读取触发历史。
- `POST /api/v1/automations/{id}/runs/{run_id}/resolve-overlap`：人工核查并
  解除特定中断触发记录的阻塞。
- `/mcp`：官方 SDK 的 Streamable HTTP MCP 入口，使用短期 Bearer 授权和
  SDK 协议响应，不使用普通业务响应包装。
- `POST/GET /api/v1/skills`、`GET/PUT/DELETE /api/v1/skills/{id}`：
  Skill 创建、列表、详情、修改和软删除。
- `POST/GET /api/v1/connectors`、`GET/PUT/DELETE /api/v1/connectors/{id}`：
  Streamable HTTP MCP 配置和软删除。
- `POST /api/v1/connectors/{id}/enable|disable|test`：显式启停和
  MCP 初始化/工具发现；测试不调用业务工具。
- `PUT/DELETE /api/v1/connectors/{id}/credential`：当前身份个人令牌的保存、
  替换与本地撤销，不接受客户端 owner。
- 每个请求由服务端生成 `request_id`，同时写入响应 JSON、`X-Request-ID` 响应头和 JSON 日志。
- 空白或超长消息为 `422`；会话不存在为安全的 `404`；运行占用或阻塞为
  `409`。Task 的非法参数/游标为 `422`，不存在或无权访问为安全 `404`，
  未结束或清理未确认的审阅为 `409`。未处理异常使用 `500`/`INTERNAL_ERROR`。

就绪检查只验证数据库连接和轻量查询，不验证迁移是否执行，因此部署时必须单独运行 `alembic upgrade head`。

## 排错

- `ready` 返回 `503`：检查 MySQL 监听地址、`.env` 中的 `DB_HOST`/`DB_PORT`/账号/密码，以及账号对数据库的权限。
- Alembic 连接失败：确认 MySQL 已健康、数据库已创建，且 `.env` 配置一致。
- 前端状态不可用：确认 FastAPI 已启动、Vite 代理或 Nginx `/api/` 转发正常。
- 任务一直排队：确认只运行一个 backend 进程、没有处于 `interrupted` 且清理
  未确认的资源阻塞项，并检查后端日志中的 scheduler/Watchdog 安全错误类型。
- Task 显示 `interrupted`：服务重启或清理未确认时不自动重跑；先按运行记录检查
  可能的旧 Local 进程或 Docker 容器，再决定人工处置。
- 测试库不存在：只在使用旧 MySQL 数据卷时需要手动创建，或按上文 `down -v` 的说明在明确同意删除旧数据后重建。
- 端口冲突：选一个空闲端口并同步修改 Compose 映射、`.env` 或启动命令，不要终止无关进程。
- Connector 报 `HTTPS_REQUIRED` / `ENDPOINT_NETWORK_DENIED`：为真实服务配置
  HTTPS；本地测试只能精确放行用过的 loopback 主机和端口，不能关闭全局检查。
- Connector 报 `CONNECTOR_CREDENTIAL_KEY_UNAVAILABLE`：补齐专用 Fernet 密钥；
  不要复用数据库密码或提交真实密钥。
- Connector 测试已成功但运行拒绝：检查配置/凭据版本是否已变化、工具允许列表
  是否为空、服务端 Chat/Task 允许列表是否包含该 ID，以及必需项是否可用。

项目设计、关键决策和本次验收结果见 [docs/README.md](docs/README.md)。
