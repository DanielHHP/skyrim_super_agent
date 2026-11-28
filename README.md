# SuperAgent Python

SuperAgent 的企业 AI 协作工作台，当前完成课程第 05 节初始化链路和第
06 节插件化 CLI Runtime：

```text
浏览器 -> React/Vite（开发）或 Nginx（Compose） -> FastAPI -> MySQL
控制面（后续接入） -> RuntimeManager -> Agent CLI 适配器 -> Local / Docker
```

页面仍只提供第 05 节的真实存活/就绪状态。第 06 节新增的 Runtime 是进程内
Python API 和命令行演示，不新增 HTTP、Chat、SSE、任务持久化或浏览器提交
宿主机路径。Mock 输出是测试数据，不是真实模型结果。

## 技术栈

- Python 3.12、FastAPI、Uvicorn
- SQLAlchemy 2、PyMySQL、Alembic、MySQL 8.0
- React 18、TypeScript、Vite
- pytest、Vitest、Testing Library
- Docker Compose、Nginx
- 后端使用 `uv` 和 `uv.lock`；前端使用 npm 和 `package-lock.json`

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
页面行为，以及 Runtime 的协议分片、成功/失败、取消/超时、有界输出、会话、
工作区校验和 Local/Docker 清理契约。

## Docker Compose

Compose 包含 `mysql`、`backend`、`frontend` 三个服务。数据库使用命名卷；前端 Nginx 将 `/api/` 原路径转发给后端。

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

## CLI Runtime（第 06 节）

运行层入口是 `app.runtime.RuntimeManager`，支持提交、单一消费者事件流、
幂等取消、重复等待结果和显式释放句柄。默认使用 `mock` 适配器与 `local`
插件，事件缓冲上限 1 MiB，单条展示输出上限 64 KiB，终态句柄保留 10 分钟。
运行状态只在内存中；服务重启不会恢复，当前也没有 Chat/Task HTTP 接口。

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

### Codex CLI（可选）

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
- 每个请求由服务端生成 `request_id`，同时写入响应 JSON、`X-Request-ID` 响应头和 JSON 日志。
- `422` 使用 `VALIDATION_ERROR`，`404` 使用 `NOT_FOUND`，未处理异常使用 `500`/`INTERNAL_ERROR`。

就绪检查只验证数据库连接和轻量查询，不验证迁移是否执行，因此部署时必须单独运行 `alembic upgrade head`。

## 排错

- `ready` 返回 `503`：检查 MySQL 监听地址、`.env` 中的 `DB_HOST`/`DB_PORT`/账号/密码，以及账号对数据库的权限。
- Alembic 连接失败：确认 MySQL 已健康、数据库已创建，且 `.env` 配置一致。
- 前端状态不可用：确认 FastAPI 已启动、Vite 代理或 Nginx `/api/` 转发正常。
- 测试库不存在：只在使用旧 MySQL 数据卷时需要手动创建，或按上文 `down -v` 的说明在明确同意删除旧数据后重建。
- 端口冲突：选一个空闲端口并同步修改 Compose 映射、`.env` 或启动命令，不要终止无关进程。

项目设计、关键决策和本次验收结果见 [docs/README.md](docs/README.md)。
