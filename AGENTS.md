# SuperAgent Python

## 项目概况

SuperAgent 是面向企业员工的 AI 协作工作系统，不是个人聊天助手。产品把员工提出的目标、Agent 的执行过程、交付物和人工审阅组织为可追踪、可复用的企业工作资产。

当前仓库处于课程第 05 节“控制面初始化”阶段，只落地以下链路：

```text
浏览器 -> React/Vite 或 Nginx -> FastAPI -> MySQL
```

已完成 FastAPI 应用入口、统一配置、结构化日志、请求标识、统一响应与错误结构、MySQL 连接、Alembic 首条迁移、存活/就绪检查，以及可切换的页面外壳和真实服务状态展示。

当前明确不包含：账号与授权、Agent Runtime、Chat、任务创建与调度、工作成果、模型调用、SSE、后台任务、工具连接和管理数据。相关入口必须保持禁用或标注“后续实现”，不得伪造成功结果。

## 技术栈

| 层次 | 技术 |
| --- | --- |
| 后端 | Python 3.12、FastAPI、Uvicorn |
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
  app/api/          HTTP 路由、响应与错误处理
  app/core/         配置、日志、请求上下文
  app/db/           SQLAlchemy 引擎、会话与模型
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
- 当前页面只允许展示真实健康状态。其他数据入口显示空状态或“后续实现”，不能使用静态 Demo 数据冒充后台结果。
- 新增迁移必须可从空数据库执行，并可在已有版本上重复运行到 `head`。
- 容器基础镜像正式默认使用 AWS Public ECR 官方镜像；Python 构建依赖正式默认使用阿里云 PyPI 镜像，并提供 `PYPI_INDEX_URL` 构建参数供特殊环境覆盖。
- 保留已有工作；涉及破坏性数据操作、技术栈变更或公开部署时先与用户确认。

## 常用命令

```bash
# 后端依赖与迁移
cd backend
uv sync --frozen
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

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
```

完整环境准备、排错、停止与数据卷说明见 [README.md](README.md)，实现决策和验收证据见 [docs/](docs/README.md)。
