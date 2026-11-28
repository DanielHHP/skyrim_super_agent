# 设计与实现说明

## 阶段目标

本阶段建立后续课程共同依赖的控制面基础，验证：

```text
浏览器 -> React（Vite 开发代理 / Nginx 生产代理） -> FastAPI -> MySQL
```

交付边界是服务状态与页面外壳。账号、Chat、任务、工作成果、Agent Runtime、模型调用和后台调度均不属于本阶段，不创建占位成功接口，不展示伪造数据。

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

SQLAlchemy 引擎惰性创建，应用启动不连接数据库。`/health/ready` 是同步路由，FastAPI 在线程池中执行阻塞查询。引擎统一设置 3 秒连接、读取和写入超时。

### 前端

- `frontend/src/App.tsx`：工作台、任务、工作成果、管理四个页面及壳层导航。
- `frontend/src/ServiceStatus.tsx`：首屏检查一次就绪状态，支持失败后手动重试。
- `frontend/src/api.ts`：仅使用相对路径 `/api/v1/health/ready`。
- `frontend/src/styles.css`：参考静态 Demo 的三栏工作台、顶部导航和窄屏重排。
- `frontend/src/App.test.tsx`：导航、未实现控件、相对 API 和重试行为。

页面状态由 hash 表示，例如 `#/tasks`。没有引入 Router 依赖；刷新时可以从 hash 恢复当前页面。

### 部署

- `backend/Dockerfile`：Python 3.12 镜像，使用 `uv sync --frozen` 安装锁定依赖。
- `frontend/Dockerfile`：Node 22 构建，Nginx 1.27 提供静态文件。
- `frontend/nginx.conf`：将 `/api/` 原路径代理至 `backend:8000`。
- `docker-compose.yml`：`mysql`、`backend`、`frontend` 三服务；MySQL 使用命名卷。
- `docker/mysql/init/`：首次数据卷初始化时创建主库、测试库并授权给应用账号。

Compose 中的应用不自动迁移。启动顺序是 MySQL 健康、单独运行 Alembic、再启动前后端。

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

- 工作台：Agent 列表空状态、真实服务状态、禁用的目标输入和资料入口、右侧工作信息空状态。
- 任务：空状态，创建与调度标注后续实现。
- 工作成果：空状态，不使用 Demo 文件填充。
- 管理：用户、Agent、模型、用量职责卡片，明确尚未登录且不读取企业数据。

## 可扩展点

后续功能应继续沿现有模块边界增加：

- Agent Runtime 以独立执行适配层接入后端，不把 CLI 执行塞入 HTTP 路由。
- Chat 与 Task 各自新增 API、业务模块和迁移。
- 后台执行状态、运行事件和取消能力由任务执行模块管理。
- 新业务数据表在对应领域设计；当前只保留用于验证迁移链路的 `system_metadata`。
