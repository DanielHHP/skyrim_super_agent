# SuperAgent Python

SuperAgent 的企业 AI 协作工作台，当前实现课程第 05 节的初始化链路：

```text
浏览器 -> React/Vite（开发）或 Nginx（Compose） -> FastAPI -> MySQL
```

现阶段只提供页面外壳、真实存活/就绪状态、统一配置和数据库迁移。Chat、任务、工作成果、Agent、账号与管理数据将在后续课程接入；页面中这些入口均明确标注尚未实现。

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

测试覆盖存活、就绪成功/数据库不可用、应用在数据库不可用时可启动、统一错误结构、请求标识一致性和日志字段、空库迁移与唯一约束，以及页面导航、未实现提示、相对 `/api` 请求和失败后手动重试。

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
