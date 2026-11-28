# 验收报告

验收日期：2026-11-28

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
