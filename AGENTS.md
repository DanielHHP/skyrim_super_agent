# SuperAgent Python

## 项目概况

SuperAgent 是面向企业员工的 AI 协作工作系统，不是个人聊天助手。产品把员工提出的目标、Agent 的执行过程、交付物和人工审阅组织为可追踪、可复用的企业工作资产。

当前仓库完成课程第 05 节“控制面初始化”、第 06 节“插件化运行时”、第
07 节“Chat”、第 08 节“任务调度与 Watchdog”、第 09 节
“Automation”、第 10 节“MCP 与 Skill”、第 11 节“外部 Connector”、
第 12 节“超级分身”、第 13 节“事件队列与任务 AI 执行”和第 14 节
“多租户、共享 Agent、项目协作与安全隔离”，落地以下链路：

```text
浏览器 -> React/Vite 或 Nginx -> FastAPI -> MySQL
登录会话 -> 公司/员工身份 -> CSRF/Origin -> 公共授权
Chat 控制面 -> RuntimeManager -> Agent CLI 适配器 -> Local / Docker
Task 控制面 -> Scheduler -> Worker/Watchdog -> RuntimeManager
Automation 控制面 -> Scheduler -> 同事务创建 queued Task -> Task Scheduler
Chat 讨论/继续轮 -> 短期 MCP 授权 -> Streamable HTTP MCP -> 草案/任务事务
Agent 控制面 -> Agent 行锁/快照 -> Chat/Task -> Runtime 角色与 Skill 资料
SuperAgent 讨论 -> 成员草案确认 -> create_agent -> Agent + 首个 Session 事务
Inbox Mock 来源 -> 去重/过滤/等待窗口 -> 固定 Batch -> 独立 Runtime
              -> 六类 Proposal -> 员工确认 -> 原 Task 调度与 Harness
Task 版本变化 -> Inbox Tracking -> 工作项
登记澄清 + 默认关闭策略 -> inbox_advancement -> 原 Task Run 原子答复续跑
普通 Agent 共享 -> 所有者确认范围 -> 受邀员工接受 -> 成员关系
项目 -> 负责人/成员/普通 Agent -> 项目 Task -> 独立工作区与上下文快照
撤权 -> 拒绝新请求/SSE/grant -> 停止受影响运行 -> 保留清理未确认
```

已完成 FastAPI 应用入口、统一配置、结构化日志、请求标识、统一响应与错误结构、MySQL 连接、Alembic 首条迁移、存活/就绪检查，以及可切换的页面外壳和真实服务状态展示。
第 06 节另已实现内存运行句柄、事件/取消/结果契约、Mock/Codex CLI 适配器、Local/Docker 执行环境、有界输出、自检和命令行演示。
第 07 节实现 MySQL 会话/消息/Chat Run/CLI 关联/用量、行锁并发占用、后台
Runtime 监管、POST SSE、停止、Local 续聊、保存失败重试、重启中断恢复和
真实聊天页面。
第 08 节实现 MySQL Task/Task Run/Event/Usage/Artifact、稳定排队与唯一领取、
单进程 Scheduler、Worker、Watchdog、取消/超时、受控模板、文件登记和人工
审阅，以及真实任务列表、创建和详情页面。
第 09 节实现 MySQL Automation/Automation Run、一次性与五段 Cron、IANA
时区与 DST、服务端时间预览、创建编辑启停、触发历史、重叠跳过和中断核查，
以及真实 Automation 列表、创建/编辑和详情页面。
第 10 节实现官方 MCP Python SDK Streamable HTTP Server、按 Chat Run 短期授权、
任务草案确认与幂等消费、真实 Task 关联，以及 MySQL Skill CRUD、软删除和页面。
第 11 节实现外部 Connector 管理、凭据、发现、按 Chat/Task 注入和调用记录。
第 12 节把固定教学 Agent 迁移为 MySQL 实体，实现普通/超级 Agent CRUD、
Skill 绑定、多平台 Session、运行角色与 Skill 快照、SuperAgent 成员草案和
任务执行 Agent 分派。Skill 只作为不可信工作资料提供给 CLI 读取，不自动执行。
第 13 节实现受控 Mock Inbox、Event 业务唯一键、P0/P1/P2/IGNORE 规则、
固定 Batch、由员工 SuperAgent 执行的独立分析 Run、独立推进 Run、六类
Proposal、人工确认建 Task、真实状态
Tracking、Task 版本化澄清答复，以及默认关闭的固定 Mock 代答。当前仍只支持
本地 Mock 来源，不连接真实渠道。
第 14 节实现公司与员工登录、Argon2id/bcrypt 凭据校验、不透明会话、
管理员用户管理、普通 Agent 两步邀请、项目邀请/成员/资料/记忆/仓库索引、
项目 Task、真实 actor/actor 上下文、SSE/grant 撤权和项目文件受控读取。
首位管理员只通过受控初始化命令建立，不提供默认公开密码。

当前明确不包含：SSO、部门同步、企业 OAuth、跨任务工作成果目录、模型 API 适配器、持久
任务队列、自动重试、多机 Worker、旧 CLI 资源跨重启恢复、企业 OAuth/长期
MCP 客户端、自动长期记忆、复杂多 Agent 编排、智能模型路由和模型切换后的
上下文迁移；第 13 节也不包含真实渠道网关、统一出站队列、长期语义 EventCluster
和分布式 Inbox 推进；第 14 节也不包含 microVM/gVisor、分布式撤权总线、
项目 SuperAgent 自主管理和企业级强隔离。
相关入口必须保持禁用或标注“后续实现”，不得伪造成功结果。Chat 和 Task 的
“后台”都是单进程内监管任务，不承诺多实例、任务式持久恢复或跨机器接管。
真实 Agent CLI 当前只支持 Codex；Mock 是离线协议测试替身，不连接真实模型。
不要把其他未实现 CLI 列为当前能力或验收前置。

## 技术栈

| 层次 | 技术 |
| --- | --- |
| 后端 | Python 3.12、FastAPI、Uvicorn、MCP Python SDK 2.3.0 |
| 数据访问 | SQLAlchemy 2、PyMySQL、Alembic |
| 数据库 | MySQL 8.0 |
| 配置 | 环境变量、根目录 `.env`、`pydantic-settings` |
| 前端 | React 18、TypeScript、Vite |
| 前端测试 | Vitest、Testing Library、jsdom |
| 依赖锁定 | 后端 `uv.lock`；前端 `package-lock.json` |
| 部署 | Docker、Docker Compose、Nginx |
| 后端测试 | pytest、FastAPI TestClient、httpx |

## 目录

```text
backend/
  app/security/     登录、密码、会话、CSRF 与可信身份上下文
  app/collaboration/普通 Agent 共享、项目成员、资料与项目任务
  app/api/          HTTP 路由、响应与错误处理
  app/agents/       Agent CRUD、Skill/Connector 绑定、成员草案和运行资料
  app/chat/         Chat 事务、后台监管、展示队列与 SSE 契约
  app/mcp/          MCP Server、短期授权、任务草案和幂等创建
  app/inbox/        受控消息、固定批次、分析建议、Tracking 与推进
  app/skills/       Skill CRUD 与软删除
  app/automation/   Automation 时间规则、扫描、事务入队、历史与重叠核查
  app/core/         配置、日志、请求上下文
  app/db/           SQLAlchemy 引擎、会话与模型
  app/runtime/      运行契约、适配器、Local/Docker 环境、Mock 与演示
  app/tasks/        Task 事务、调度、Worker、Watchdog、模板与文件
  templates/        服务端注册的只读输入模板
  migrations/       Alembic 迁移
  tests/            后端自动化测试
frontend/
  src/              React 页面、API 请求与样式
docker/             本地容器辅助配置
docs/               设计、决策、任务与验收记录
materials/          用户提供的外部只读输入
```

## 开发约束

- 不修改 `materials/` 中的任何内容；产品、架构和课程要求以这些材料为准。
- 保持 Python 3.12、FastAPI、MySQL、React、TypeScript、Vite 的技术选型，不自行替换框架或增加 Redis、消息队列、向量库、Agent 编排框架。
- 使用同步 SQLAlchemy/PyMySQL。数据库阻塞操作只放在同步路由或线程池中，不在异步事件循环中直接执行。
- 每个请求的数据库会话独立创建、异常回滚、结束时释放；不得全局共享可变会话。
- 应用启动不隐式建表，也不依赖数据库可用。迁移必须单独执行。
- 数据库连接、读取、写入超时保持 3 秒，避免健康检查长时间阻塞。
- 业务 API 使用 `/api/v1/...`。浏览器源码只请求相对路径 `/api`，不得写死开发机地址。
- 每个业务响应包含服务端生成且在响应头、JSON、访问日志中一致的 `request_id`。不信任客户端传入的 `X-Request-ID`。
- 日志写 stdout 且为 JSON；不得输出数据库密码、令牌、请求正文或异常堆栈。
- 页面只允许展示真实后端数据。未实现入口显示空状态或“后续实现”，不能使用静态 Demo 数据冒充后台结果。
- Runtime 默认只允许 Mock 与 Local；Mock 会话、用量和结果必须明确标记为测试数据，不能描述成真实模型输出。
- Runtime 本身不新增 HTTP 接口；Chat 和 Task 通过各自领域服务调用 Runtime。
- Chat 必须先在短事务中保存消息与 pending Run，再启动 Runtime；只有后台任务读取 Runtime 事件，SSE 只读有界展示队列。
- 浏览器只能从当前身份可见 Agent 中选择或管理允许字段；不能指定身份、
  owner、kind、任意 Adapter、环境、模型、工作区、程序或环境变量。
- 同一 Session 同时只允许一轮；空消息和超限消息拒绝；回复、展示队列与 Runtime 缓冲都必须有界。
- 页面断开不取消后台，只有显式停止才请求 Runtime 取消；刷新只查询持久化历史，不伪装重放或重接旧流。
- 保存失败、清理未确认和重启遗留运行必须阻塞危险续跑；不得自动重发 CLI 或仅改状态绕过资源核对。
- Task 必须先提交 queued 记录再由调度器领取；每项 Task 只能有一个 Run，Worker 是唯一 Runtime 事件读者，Watchdog 不重复消费事件流。
- Task 最大并发只适用于本实例单进程；不得用多副本或多个服务进程共享同一调度语义。
- 输入模板、工作区、CLI、模型、环境和工具授权均由服务端配置；只登记 `results/` 下真实普通文件，模板和产物路径必须防越界、符号链接与特殊文件。
- 运行中的 Task 取消、超时和重启必须保留最先有效原因；清理未确认时标记 interrupted 并阻止新任务领取，不得宣称安全取消或自动重跑。
- Local 不提供隔离；Docker 提供容器资源边界但不能宣称企业级强隔离。未知适配器/插件、能力不匹配或依赖不可用时必须失败，不能回退。
- 用户目标默认经 stdin 传递；不得把凭据写入 argv、普通日志或事件正文，也不得从请求动态加载模块、程序或任意环境变量。
- 平台 MCP 必须使用官方 SDK Streamable HTTP；每个 Chat Run 使用独立短期授权，
  `tools/list` 和 `tools/call` 都按本轮工具白名单校验。令牌只可在运行所需的
  内存/子进程环境中出现，不得进入浏览器、数据库明文、argv、工具响应或普通日志。
- 讨论轮不得获得 `create_task` 或 `create_agent`；确认后的继续轮只绑定一个
  类型明确的草案。创建工具必须读取已确认草案，并把消费事实、实体与首个
  Session/Task 关联放在同一事务提交。
- AI 文本、工具参数或 `confirmed=true` 不能替代员工确认；页面必须基于数据库
  中的草案状态展示确认、取消、过期和真实 Task ID。
- Skill 内容是不可信文本；CRUD 不执行也不安装。第 12 节只把显式绑定 Skill
  作为受控工作资料提供给该次运行，页面必须区分“已绑定”“本次已准备”和真实
  模型行为未验证，不得把保存成功描述为 Agent 已遵循。
- Inbox 只接收入口登记的本地 Mock fixture。浏览器不能指定 owner、来源、
  会话、定向、紧急属性或执行程序；Event 重复必须返回原记录，不覆盖正文。
- Inbox 分析、推进与 Task 必须复用 Runtime/Task 领域服务。分析必须在领取
  事务中锁定 owner 的 SuperAgent，保存 Agent revision/配置快照并以
  `inbox_analysis` 运行；确认后的 Task 仍由普通执行 Agent 处理。分析和推进
  使用独立后台 Session、工作区、用途与最小工具集；无法限制真实 CLI 时必须
  失败，不能只用提示词冒充只读。
- Inbox 批次成员固定，结果严格校验六类 Schema。Proposal 不是授权；
  `task_candidate` 只在员工确认后创建唯一 queued Task，并与草案消费、来源和
  Tracking 同事务提交。旧 Chat MCP 两轮确认链路保持不变。
- Task 澄清答复必须检查 request、Task 版本和内容版本；同一 Session/Task
  不新建第二个执行循环。终态 Task 不原地重启，交付接受仍只走原审阅接口。
- 两类自动规则独立且默认关闭。`advance_mock_clarification` 只处理登记的
  Mock 问题和确定答案/证据，不得自动确认规格、验收、范围、预算、权限、
  补偿、额外返工或最终审阅。
- Agent 配置、Skill 绑定和 Connector 范围必须由服务端校验；浏览器不能指定
  owner、kind、任意 CLI/程序路径或环境变量。同一 Agent 的 Chat 运行在
  所有平台 Session 间共用单轮锁，Task 使用独立工作区。
- 所有业务身份从服务端登录会话恢复；不得信任 Header/正文里的公司、actor、
  owner 或管理员声明。Cookie 不存明文会话，写请求校验 Origin 与 CSRF；无权限
  不可见资源返回 404，可见但动作不足返回 403。
- 普通 Agent 共享必须先所有者确认范围、再受邀员工接受；个人 SuperAgent 不
  可共享。项目只接受同公司有效成员，负责人只能使用创建者拥有的普通 Agent；
  项目 Task 的 project/actor 必须由服务端推导，禁止省略 project_id 绕过。
- 协作任务默认要求 Docker 自检成功，不得回退 Local。项目文件读取必须从可信
  根按相对引用校验普通文件和符号链接；Compose 没有 Docker Socket 时明确拒绝
  协作启动，不伪称容器内隔离已验证。
- 撤权后立即拒绝新请求、SSE 与 MCP grant，撤销排队任务领取并请求停止受影响
  运行；清理未确认继续阻塞。后台 Scheduler/Worker 必须按任务恢复可信 actor
  与 company，不得继承线程池上一身份。
- 旧固定教学 Agent 必须通过迁移映射为普通 Agent；SuperAgent 每身份至多一个，
  不能由客户端创建、提升或删除。成员草案和任务草案使用独立类型，只有员工
  确认并由对应继续轮消费后才能创建实体。
- 新增迁移必须可从空数据库执行，并可在已有版本上重复运行到 `head`。
- 保留已有工作；涉及破坏性数据操作、技术栈变更或公开部署时先与用户确认。

## 镜像源决策

2026-11-28 已确认以下镜像源作为项目正式默认配置：

- 容器基础镜像使用 AWS Public ECR 的官方镜像，并固定到明确的版本标签，包括 Python、Node、Nginx 和 MySQL。
- Python 构建依赖的默认包索引使用阿里云 PyPI 镜像 `https://mirrors.aliyun.com/pypi/simple/`；`pip` 安装构建工具和 `uv sync` 安装项目依赖都使用该默认源。
- 后端 `Dockerfile` 保留 `PYPI_INDEX_URL` 构建参数，供公司内部源或特殊网络环境覆盖；覆盖源不改变 `uv.lock` 中的依赖版本。
- 前端继续使用 npm 和已提交的 `package-lock.json`；后端继续使用 `uv` 和已提交的 `uv.lock`。
- 后续新增或更新容器镜像时沿用 AWS Public ECR 默认源和精确版本标签，不使用浮动的 `latest` 标签。
- 如后续引入 GHCR 镜像，使用南京大学镜像入口 `https://ghcr.nju.edu.cn` 加速拉取；不得因此改写锁定版本或使用浮动标签。
- 如需把镜像源改为 Docker Hub、GHCR、公司内部仓库或其他 PyPI 源，应先更新本决策和相关部署文档，再修改配置。

## 常用命令

```bash
# 后端依赖与迁移
cd backend
uv sync --frozen
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# Runtime 自检与 Mock 演示
uv run python -m app.runtime.demo self-check
uv run python -m app.runtime.demo --scenario success

# 后端测试
cd backend
uv run pytest -q

# 前端
cd frontend
npm ci
npm run dev
npm test
npm run build

# 本地 MySQL
docker compose up -d --wait mysql

# Compose 迁移与启动
docker compose build backend frontend
docker compose run --rm backend alembic upgrade head
docker compose up -d --no-build backend frontend

# 可选 Docker Runtime 契约检查
docker build -f backend/Dockerfile.runtime-mock -t superagent-runtime-mock:06 backend
cd backend && RUN_DOCKER_TESTS=1 uv run pytest -q tests/test_runtime_docker.py
```

完整环境准备、排错、停止与数据卷说明见 [README.md](README.md)，实现决策和验收证据见 [docs/](docs/README.md)。
