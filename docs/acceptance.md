# 验收报告

验收日期：2026-11-28

## 第 06 节：插件化 CLI Runtime

### 交付与接口

- `RuntimeManager.submit()` 返回内存 `RunHandle`，提供单消费者事件流、
  `cancel()`、可重复 `wait()`、`release()` 和清理重试。
- 状态覆盖 `created`、`starting`、`running`、`stopping` 和
  `succeeded`/`failed`/`cancelled`/`timed_out`。
- 事件覆盖 `started`、`output`、`usage`、`error`、`finished`，序号从 1
  连续分配，终态恰好一次。
- 默认事件缓冲 1 MiB、单条展示输出 64 KiB、单条协议记录 4 MiB；控制事件
  不会因慢消费者阻塞 CLI。
- 适配器 `mock`、`codex` 与执行环境 `local`、`docker` 均通过显式注册表
  选择；未知项、能力不匹配和越界工作区在创建句柄前失败。
- 本节没有新增 HTTP、Chat、SSE、Task、数据库表或前端业务数据入口。

### 自动化检查

实际环境：

| 项 | 实际值 |
| --- | --- |
| Python | 3.12.16，使用已锁定的 `backend/.venv` |
| Docker Engine | 29.5.2，宿主机 Docker CLI 可用 |
| Docker Mock 镜像 | `superagent-runtime-mock:06`，构建成功 |
| Codex CLI | `codex-cli 0.164.0`，`codex exec --json` 帮助已检查 |
| 前端 | Node 24 宿主机测试；Node 22 镜像构建 |

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| Python 编译 | `python -m compileall -q app tests migrations` | 通过 |
| 后端默认测试 | `python -m pytest -q` | 39 passed，1 个 Docker 集成项按标记跳过 |
| Docker 集成测试 | `RUN_DOCKER_TESTS=1 python -m pytest -q tests/test_runtime_docker.py` | 1 passed |
| 协议/Local 契约 | `python -m pytest -q tests/test_runtime_protocol.py tests/test_runtime_local.py` | 29 passed |
| 迁移 | `python -m alembic upgrade head && python -m alembic check` | head；无新迁移 |
| 前端测试 | `npm test` | 3 passed |
| 前端构建 | `npm run build` | 通过 |
| Compose 配置 | `docker compose config --quiet` | 通过 |
| 后端镜像 | `docker compose build backend` | 通过 |
| 前端镜像 | `docker compose build frontend` | 通过 |
| Mock Runtime 镜像 | `docker build -f Dockerfile.runtime-mock -t superagent-runtime-mock:06 .` | 通过 |

自动化测试覆盖：

- 提交立即返回、单消费者限制、离开消费者不取消、重复 `wait()` 返回同一结果；
- 成功、stderr、非零退出、显式错误结果、启动失败和非法协议；
- 中文 UTF-8/JSON 字节分片、Codex 0.154 脱敏夹具、0.164 命令装配、线程 UUID、未知类型、失败和用量拆分；
- 取消、超时、重复取消、另一运行不受影响、启动阶段取消和自然结束后的取消；
- 清理未确认结果、资源标识、禁止普通保留期回收和显式清理重试；
- 大输出且无人消费时两条管道继续排空，缓冲不超过限制，终态仍可等待；
- Local Mock 会话引用往返、Docker 会话恢复预校验失败；
- 工作区不存在、越界、越界符号链接、未知插件、未知适配器、非法选项和非法超时；
- 运行日志包含 `runtime_run_id` 与入口 `request_id`，不包含目标或测试密钥输出。
- Codex 用户配置开关：默认忽略配置，开启后命令不再包含
  `--ignore-user-config`，并有一个离线命令装配测试。

### 贯通演示

| 场景 | 结果 |
| --- | --- |
| 宿主机 Local Mock | 提交后立即取得句柄；1 条 `started`、多条 `output`、`usage`、唯一 `finished`；结果 succeeded |
| Compose 容器内 Local Mock | 工作区位于 `/app/run/runtime-workspaces/...`；同一事件/结果链路通过 |
| 宿主机 Docker Mock | 临时容器启动、流式输出、结果 succeeded、容器 ID 可定位且已删除 |
| Docker 成功/取消/超时/非零退出 | 全部得到预期终态，`cleanup_confirmed=true`，对应容器均不存在 |
| Local 清理未确认夹具 | 返回 `failed / cleanup_unconfirmed`，资源标记可能仍在运行，句柄超过保留期仍可定位 |

### 真实 Codex 冒烟

第一次按默认配置执行时，命令包含 `--ignore-user-config`，Codex CLI 在
120 秒内持续报告 `Reconnecting... request timed out`，Runtime 返回
`timed_out`，没有最终回答或用量；进程退出确认 `true`。这验证了超时和清理
路径，不构成真实 Agent 成功验收。

第二次仅执行一次，在任务进程环境中设置
`RUNTIME_CODEX_USE_USER_CONFIG=true`，实际命令不再包含
`--ignore-user-config`：

| 项目 | 结果 |
| --- | --- |
| Run ID | `e4fb9e78-b8a2-4817-8908-d6c2e54a0a18` |
| 目标 | `分析会员提醒规则` |
| CLI | `/usr/local/bin/codex`，`codex-cli 0.164.0` |
| 命令 | `codex exec --json --skip-git-repo-check --color never -s read-only -` |
| 工作区 | 隔离的 `run/runtime-workspaces/...` |
| 最终状态 | `succeeded` |
| 退出码 | `0` |
| 线程 UUID | `01a221a2-48c3-7593-b001-51bd5978061c` |
| 输入 Token | `43787`（缓存读取另计） |
| 输出 Token | `8604` |
| 缓存读取 Token | `225280` |
| 缓存写入 Token | `0` |
| Reasoning Token | `1769` |
| 费用 | `null`；Codex 未提供可用费用 |
| 清理确认 | `true`，资源为本次 `pid:29982` |

最终结果明确说明仓库里没有真实的会员提醒业务规则，只找到第 06 节的测试目标
和 Mock 数据，并列出待补充的提醒对象、触发时点、渠道、频控、文案、退订和
效果指标。结果是测试环境中的真实 Agent 回答，不是 Mock 输出。

本次 Local Codex 进程在 `-s read-only` 下能读取宿主机项目目录及
`materials/`，但没有写入权限；这再次说明 Local 不是安全隔离环境。

自检结果清晰区分：

- 宿主机：Mock 可用；Codex 已注册且 `codex-cli 0.164.0` 可用；Local 可用且无隔离；
  Docker Engine 与 Mock 镜像可用。
- Compose 后端：Local 可用且无隔离；Docker CLI 不可用，未静默回退；Codex
  可执行文件不可用。

### 当前支持边界

- Mock 会话、Token 和结果均为测试数据；`usage.source=mock_test_data`，费用为
  `null`，没有根据未知价格推断。
- Local Mock 支持测试会话引用；Docker 明确返回不支持会话恢复。
- Codex 解析目标为 0.154 脱敏夹具；本机 0.164 在开启用户配置后完成一次真实
  调用并返回结果、线程和用量。费用、其他模型、Docker 内 Codex 和更多权限
  组合仍未验证。
- Local 继承后端用户权限，不提供安全隔离。Docker 提供无网络、非 root、
  只读根文件系统和资源限制，但不是企业级强隔离。
- 运行状态只在进程内，服务重启不恢复；本节没有 Chat/SSE、任务持久化、
  调度、Watchdog、多实例或远程 Worker。

## 环境

| 项 | 实际环境 |
| --- | --- |
| Python | 3.12.16，由 `uv` 管理 |
| uv | 0.13.10 |
| Node / npm（宿主机） | 24.19.0 / 12.2.1 |
| Docker | 29.10.1；Docker Compose v5.8.0 |
| MySQL | Compose 内 `mysql:8.0.42` |
| 浏览器 | Google Chrome headless 1440px/390px CSS 视口检查 |

文档要求 Node.js 22。宿主机测试使用 Node 24；Compose 构建使用 `node:22.16.0-alpine`，并已完成 `npm ci`、测试和 Vite 构建。

## 自动化检查

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 后端锁文件同步 | `cd backend && uv sync --frozen` | 通过，38 个包锁定一致 |
| Python 编译 | `uv run python -m compileall -q app tests migrations` | 通过 |
| 后端测试 | `uv run pytest -q` | 10 passed |
| 迁移升级 | `uv run alembic upgrade head` | 到 `0001 (head)` |
| 迁移一致性 | `uv run alembic check` | `No new upgrade operations detected.` |
| 前端锁文件安装 | `cd frontend && npm ci` | 通过 |
| 前端测试 | `npm test` | 3 passed |
| 前端生产构建 | `npm run build` | TypeScript + Vite 通过 |
| Compose 配置 | `docker compose config --quiet` | 通过 |
| 后端镜像 | `docker compose build backend` | 通过 |
| 前端镜像 | `docker compose build frontend` | 通过 |

后端测试覆盖：

- live 接口不依赖数据库；
- ready 在数据库可用时返回 200；
- 数据库不可用时应用仍可启动，live 为 200、ready 为 503；
- 503 不暴露地址、异常或堆栈；
- 404、422、500 统一响应；
- 客户端伪造请求头不会覆盖服务端标识；
- 响应头、JSON 和 JSON 访问日志使用同一 `request_id`；
- 空测试库迁移、字段顺序和 `key` 唯一索引；
- 重复执行升级无额外迁移。

前端测试覆盖：

- 工作台、任务、工作成果、管理四个入口切换；
- 未实现区域有空状态和提示；
- 目标、资料、Agent 与发送控件不可提交；
- 请求使用相对路径 `/api/v1/health/ready`；
- 首次未就绪后点击“重试”可切换到可用。

## 手动端到端检查

| 检查 | 结果 |
| --- | --- |
| Vite `5173` 通过 `/api` 代理后端 | live/ready 均返回真实 200 |
| 客户端发送伪造 `X-Request-ID` | 后端生成不同标识；响应头与 JSON 一致 |
| 停止 MySQL 后访问 | 后端不退出；live=200，ready=503，错误码 `DEPENDENCY_UNAVAILABLE` |
| 数据库不可用页面 | 显示“后端未就绪或数据库不可用” |
| 启动 MySQL 后点击页面“重试” | 不删数据卷，页面恢复“后端与数据库均可访问” |
| Nginx Compose `8080` | `/api/` 原路径转发成功；live/ready 为 200 |
| Compose 服务状态 | mysql、backend、frontend 三个容器运行；MySQL/backend 健康 |
| 容器内迁移 | `docker compose run --rm backend alembic upgrade head` 成功 |
| 数据库结构 | `alembic_version=0001`；存在 `system_metadata`；`key` 唯一索引 `uq_system_metadata_key` |
| 结构化日志 | 启动和访问日志均为 JSON；访问日志含必需字段且 `request_id` 与响应一致 |
| 桌面响应式 | 1440px 工作台三栏布局正常 |
| 窄屏响应式 | 390px 下导航可横向浏览、内容重排，`scrollWidth == innerWidth`，无横向溢出 |

## 已知告警与限制

1. 后端测试出现 1 条 Starlette `TestClient` 弃用提示，建议后续安装 `httpx2`。当前不影响测试行为。
2. 宿主机 npm 12 对 `esbuild`/`fsevents` 安装脚本给出允许列表提示；`npm ci`、Vitest 和 Vite 构建均成功。Compose 的 Node 22 构建也成功。
3. 没有执行 `docker compose down -v`，以免删除测试数据；数据卷删除命令已在 README 与普通停止步骤分开说明。
4. 公网 TLS、企业 SSO、账号权限、多机部署和高可用不在第 05 节范围内，未实现也未验证。
5. Compose 初始化脚本只在新数据卷首次启动时运行；已有数据卷的测试库供给方式见待确认问题。

## 页面验证截图

验收期间生成的截图位于被 Git 忽略的 `run/` 目录：桌面工作台、390px 窄屏、数据库不可用和恢复状态。截图不作为源码交付物提交。
