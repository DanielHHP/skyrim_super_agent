# 验收报告

初次验收：2026-12-07（第 13 节）；2026-12-08 补充统一任务草案；
2026-12-09 补充第 14 节身份、协作与项目、第 15 节成本优化与审计；
2026-12-12 补正 Inbox 分析由员工 SuperAgent 执行；
历史记录保留原验收日期

## 第 15 节：成本优化与审计

### 自动化结果

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| Python 编译 | `uv run python -m compileall -q app migrations tests` | 通过 |
| Alembic 一致性 | `uv run alembic check` | `No new upgrade operations detected.` |
| 主库迁移 | `uv run alembic upgrade head` | 通过，`0013 (head)` |
| 空库升级/降级/再升级 | `uv run pytest -q tests/test_migration.py` | 通过 |
| 后端完整测试 | `uv run pytest -q` | `135 passed, 2 skipped`；跳过项为显式 Docker 集成 |
| 第 15 节专项测试 | `uv run pytest -q tests/test_cost_audit_api.py` | 7 passed |
| 前端测试 | `npm test` | 23 passed |
| 前端生产构建 | `npm run build` | TypeScript + Vite 通过 |
| Compose 配置 | `docker compose config --quiet` | 通过 |
| 代码格式检查 | `git diff --check` | 通过 |

### 已验证行为

- Chat、Task、Inbox Analysis/Advancement 在启动 Runtime 前使用同一路由与
  配额预留服务；Automation/MCP 创建的 Task 复用原 Task 领取入口；
- 默认 Mock 候选按标准档规则选择；管理员可创建经济/标准/高能力候选、追加
  CNY 等币种价格版本并修改规则，新运行保存选择快照和排除原因；
- `mock/mock-standard` 的 Chat 实际结算为 `input=12 + output=34 = 46` Token，
  来源保持 `mock_test_data`，费用没有价格时为 `null`；
- 经济档 Mock 使用 CNY 价格后，`12×2 + 34×3` 每百万 Token 的估算为
  `CNY 0.000126`，价格版本写入运行快照；
- 两个竞争预留共享同一不足余额时至多一个成功；同一运行键重复准入不重复
  预留；
- Chat 额度不足返回 `TOKEN_QUOTA_EXCEEDED`，消息和 Chat Run 均为零；Task
  保持 `queued` 且 `run=null`；恢复额度后通知调度器重新检查；
- 人工核对使用版本和幂等键只结算一次；未知预留不会自动释放为 0；人工总量
  以 `manual_reconciled` 来源进入统一用量；
- 虚构 `password = secret-test-value` 在 Chat 提交时返回 `SENSITIVE_INPUT`，
  Runtime 未启动，消息/运行未落库，响应和审计摘要均不含原文；
- 跨两个 Chunk 拆分的虚构 `sk-...` 被完整段缓冲识别并整体脱敏；
- 员工成本页只读取本人账期/有权用量；管理设置、候选、规则、员工额度、
  异常结算和脱敏审计均有后端管理员权限检查；
- 第 07～14 节 Chat、Task、Automation、MCP、Connector、Agent、Inbox、
  身份/协作/项目回归通过。

### 验证边界

- 全部新增端到端路径使用 Mock Runtime；本轮没有执行真实 Codex 付费调用，
  因此不声称真实模型、厂商价格或真实账单已核验。
- 当前 Codex JSON 协议没有单独返回附带模型分量；数据表支持分项，但不会
  把请求模型伪造为实际报告模型，单主模型记录为 `requested_only`。
- 敏感检查覆盖受控文本和跨分片输出，不覆盖 CLI 私有文件、任意编码、网络
  响应正文或模型内部推理，不宣称全面防泄漏。
- 未实现模型判断路由、自动升档重放、供应商账单对账、分布式额度租约和
  经期内修改时区后的重叠账期迁移。

## 第 14 节：身份、协作、项目与安全边界

### 自动化结果

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| Python 编译 | `python -m compileall -q app migrations` | 通过 |
| Alembic 一致性 | `uv run alembic check` | `No new upgrade operations detected.` |
| 主库迁移 | `uv run alembic upgrade head` | 通过，`0011` |
| 空库/历史库迁移 | `uv run pytest -q tests/test_migration.py` | 通过；含降级、再升级和 Inbox 历史草案回填 |
| 后端完整测试 | `uv run pytest -q` | `127 passed, 2 skipped`；跳过项均为需显式开关的 Docker 测试 |
| Docker Runtime 与项目 Task | `RUN_DOCKER_TESTS=1 uv run pytest -q tests/test_runtime_docker.py tests/test_auth_collaboration_api.py::test_project_task_uses_verified_docker_environment` | 2 passed；项目 Task 实际运行在 `mock:docker` |
| Runtime 自检 | `uv run python -m app.runtime.demo self-check` | Mock、Codex、Local、Docker 均注册；Docker Engine 和 Mock 镜像可用 |
| 前端测试 | `npm test` | 22 passed |
| 前端生产构建 | `npm run build` | TypeScript + Vite 通过 |
| 前端生产依赖审计 | `npm audit --omit=dev --registry=https://registry.npmjs.org` | 生产依赖 0 个已知漏洞；构建期 dev 工具链告警不属于运行镜像依赖 |
| Compose 配置 | `docker compose config --quiet` | 通过 |
| 后端镜像 | `docker compose build backend` | 通过；使用 AWS Public ECR 基础镜像和阿里云 PyPI |
| 前端镜像 | `docker compose build frontend` | 通过 |

### 已验证行为

- 登录会话使用随机不透明 Cookie，数据库只保存摘要；会话同时检查绝对期限、
  闲置期限、账号/公司状态和 `auth_version`；
- 登录和写请求校验受控 Origin，写请求校验 CSRF；未登录业务请求统一 401，
  无伪造 `company_id`、`owner_id` 或管理员 Header 的入口；
- 管理员创建/启停用户并保留至少一名有效管理员；停用后旧会话和后续登录失效；
- 普通 Agent 必须先由所有者确认共享范围，再由受邀员工接受；未接受前不可见，
  重复接受不重复建成员，移除后旧邀请重放不恢复访问；
- 个人 SuperAgent 不可共享；共享 Chat 保存真实用户 actor，CLI Session 绑定
  该 Session 的 actor、公司与范围版本；
- 项目负责人只能是创建者拥有的普通 Agent；受邀员工接受前看不到项目；
- 项目 Task 保存真实 actor、项目、独立工作区和项目上下文快照，执行 Agent
  必须已加入项目；
- 另以 `RUN_DOCKER_TESTS=1` 验证项目 Task 使用 `mock:docker` 执行并通过；
- 项目文件使用受控根、普通文件名和 `O_NOFOLLOW` 打开；拒绝目录逃逸、绝对
  路径、符号链接和特殊文件；
- 移除项目成员后拒绝新请求和新 SSE 投递，撤销相关 grant，阻止排队任务领取，
  并请求停止当前实例内受影响运行；
- 项目归档拒绝新写入和 Task，恢复由负责人完成；已经运行的任务不被改成取消；
- 后台 Task Scheduler 为每个领取任务恢复其可信 actor/company 上下文，
  Automation/Inbox 扫描按账号恢复上下文，不沿用线程池上一身份。

### 未验证或明确未实现

- 未接入 SSO、部门目录同步、企业 OAuth、microVM、gVisor 或分布式撤权总线；
- 没有验证真实 Codex 模型在协作项目中的出网、MCP 调用和 Docker 组合；
- Compose 后端默认不挂载宿主 Docker Socket，因此 Compose 内的项目 Task
  默认没有 Docker 执行能力；不能把本机 Runtime 契约测试说成 Compose 容器
  内协作隔离已通过；
- Docker 共享宿主内核，只提供容器资源与挂载边界，不宣称企业级强隔离；
- 没有真实外部 Inbox 渠道、项目 SuperAgent 自主建 Agent；公司默认额度和
  员工 Token 配额已在第 15 节实现，但第 14 节验收时尚未包含该能力；
- 当前仍是单后端进程内的 Task 调度/Watchdog，不支持多机撤权和接管。

## 第 13 节：Inbox、事件队列与任务 AI 执行

### 2026-12-12 SuperAgent 分析补正

- 每个到期固定 Batch 在领取事务内锁定当前 owner 唯一的 active SuperAgent；
  分析 Run 保存 Agent ID、revision、执行配置引用和安全快照。
- `inbox_analysis` 的 cost admission、CLI/model/environment 和 Runtime 角色资料
  均来自该 SuperAgent，不再使用 Runtime 默认值或普通 Task Agent。
- Runtime 仍使用独立工作区，`allowed_tools=()`，不继承 Chat Session、MCP grant
  或 Connector；`task_candidate` 确认后仍由普通执行 Agent 运行 Task。
- `0013` 可从空库升级、降级到 `0012` 并再次升级；历史 Run 的 Agent 字段保持
  为空，不伪造 SuperAgent 归属。
- 批次详情返回真实 `agent` 摘要；后端新增测试验证 owner SuperAgent、角色资料、
  零工具请求和普通 Task 执行 Agent 的职责分离。

### 自动化结果

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| Python 编译 | `python -m py_compile $(rg --files app migrations | tr '\n' ' ')` | 通过 |
| Alembic 一致性 | `uv run alembic check` | `No new upgrade operations detected.` |
| 空库升级/降级/再升级 | `uv run pytest -q tests/test_migration.py` | 通过，迁移到 `0013 (head)` |
| 后端完整测试 | `uv run pytest -q` | 135 passed，2 个显式 Docker 集成跳过 |
| 前端测试 | `npm test` | 23 passed |
| 前端生产构建 | `npm run build` | TypeScript + Vite 通过 |
| Compose 配置 | `docker compose config --quiet` | 通过 |
| 后端镜像 | `docker compose build backend` | 通过；默认阿里云 PyPI |
| 前端镜像 | `docker compose build frontend` | 通过 |

自动化覆盖：

- 同员工/来源/外部 ID 重投返回原 Event，`duplicate=true` 且正文不被覆盖；
- 登记简单应答直接 `IGNORE`，不进入批次；非定向紧急词保持 P2 并记录未升级
  原因；
- P1 在 3599 秒不领取、3601 秒才领取；固定成员按可信线程和优先级形成，
  来源、owner、定向和紧急属性不能由请求任意提交；
- 一个固定批次通过独立 Mock Runtime 产生 ignore、summary、notify、
  human_todo、existing_task、task_candidate 六类结果；分析 Run、实际用量、
  摘要、来源和清理确认真实落库；
- 人待办完成带版本和幂等键；确认任务建议前无 Task，确认后创建唯一 queued
  Task，重复确认返回同一 Task 且 `reused=true`；
- Chat 与 Inbox 的任务草案统一写入 `task_drafts`；Inbox 人工确认、自动规则
  和取消都会同步草案状态，Task 同时保存 `source_draft_id` 与唯一
  `source_proposal_id`；迁移测试覆盖空库升级、降级和再次升级；
- Mock Task 首次停在 `waiting_confirmation`；错误 Task 版本返回 409；正确
  答复后继续同一 Task Run，相同答复重放、不同答复冲突；
- 默认关闭代答时工作项明确要求员工处理；显式开启后只对登记问题、C1 材料和
  固定答案执行独立 `inbox_advancement` Run，并真实记录证据与 Action；
- 前后端回归覆盖 Chat、普通 Task、Automation、MCP 两轮确认、Agent/Skill/
  Connector 和新增 Inbox/Task 澄清页面。

### Compose 端到端冒烟

使用新构建的 backend/frontend 镜像经 Nginx `8080` 执行：

| 检查 | 结果 |
| --- | --- |
| 就绪检查 | `/api/v1/health/ready=200`，数据库 `up` |
| 受控注入 | Event `20f93dd0-65e2-4bc8-b057-c8d86dbf2f43`，P0、pending |
| 固定批次建议 | Proposal `1c1aa496-d9c9-406b-bb1e-1863b2020c82`，task_candidate、pending |
| 确认 | Task `feb85f39-bb79-4121-a210-031db34f79c7`，queued |
| 等待澄清 | Request `0e41a009-984f-4e2a-b9ec-683a2817fb67`，原问题为检查清单 |
| 人工答复 | Task 回到 queued，Task 版本从 2 增至 3 |
| 最终执行 | `succeeded`；唯一 Run `9f4065ee-6d97-43dc-8d00-1f906f1a412f`，无运行错误 |

### 验证边界

- 只验证受控 Mock 来源和 Mock Runtime；没有连接真实飞书、钉钉、邮件或
  Webhook，也不声称统一出站队列已实现。
- 真实 Codex 的后台只读用途未验证。非 Mock 默认适配器会以
  `unsupported_purpose` 失败，不回退到 Local 任意工具。
- 单进程调度、owner 互斥和 Runtime 总并发上限已验证；没有多节点租约、
  分布式领取、长期语义事件簇或跨机器接管。
- 固定代答仅证明资料、问题版本、策略、预算和原子答复链路，不代表一般业务
  问答可以由模型自由代答。
- Compose 构建已通过；本轮没有新增真实外部渠道或长时间集群运行验收。

## 第 12 节：Agent、SuperAgent、Skill 与任务分派

### 自动化结果

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| Python 编译 | `python -m compileall -q app migrations tests` | 通过 |
| Alembic 一致性 | `alembic check` | `No new upgrade operations detected.` |
| 空库升级/降级/再升级 | `pytest -q tests/test_migration.py` | 通过，迁移到 `0007 (head)` |
| 后端完整测试 | `pytest -q` | 118 passed，1 个可选 Docker Runtime 项跳过 |
| 前端测试 | `npm test` | 18 passed |
| 前端生产构建 | `npm run build` | TypeScript + Vite 通过 |
| Compose 配置 | `docker compose config --quiet` | 通过 |
| 后端镜像 | `docker compose build backend` | 通过；沿用阿里云 PyPI |
| 前端镜像 | `docker compose build frontend` | 通过 |

自动化覆盖：

- 已有固定教学 Agent 映射为普通 Agent，SuperAgent 按身份唯一并幂等；
- 客户端不能创建 `super`、修改 SuperAgent 名称/职责或删除 SuperAgent；
- 普通 Agent CRUD、软删除、不同 Agent 归属检查和运行中/排队时删除失败；
- Agent 跨平台 Session 的 Chat 单轮锁；新 Session 不伪造旧 CLI 上下文；
- 角色/性格与绑定 Skill 实际进入 Mock 请求，Skill 文件与索引位于工作区受控
  目录，运行结束后清理本次生成目录；
- SuperAgent 通过真实 MCP 协议 `prepare_agent` 提案，确认前 Agent 数量不变，
  继续轮只获得 `create_agent`，消费后生成真实 Agent 和首个 Session；
- 成员草案与任务草案类型不能混用，普通 Agent 不获得 SuperAgent 成员工具；
- Task 草案展示并绑定执行 Agent；确认后 Agent 修改返回 `409/DRAFT_STALE`；
- Task 创建保存执行 Agent、角色、Skill、Connector 配置快照；后续编辑 Agent
  不改变旧 Task，Task Worker 使用快照执行；
- Mock Task 完成后仍显示真实 Task、执行 Agent、结果与人工审阅边界；
- 任务草案消费、Task 和来源关联仍在同一事务；重复调用不产生第二个 Task；
- Agent 管理页展示真实数据，创建/编辑/删除需显式操作，SuperAgent 不显示删除；
- 第 07～11 节 Chat、Task、Automation、Skill、Connector 与 MCP 回归通过。

### Compose 现有主库升级与贯通

在已有主库执行 `alembic upgrade head`，由 `0006` 升级到 `0007`，随后用
新构建的 backend/frontend 镜像通过 Nginx `8080` 验证：

| 检查 | 结果 |
| --- | --- |
| 数据库版本 | `0007 (head)` |
| 就绪检查 | `/api/v1/health/ready=200`，数据库 `up` |
| 页面资源 | `/` 由 Nginx 返回 `200 text/html` |
| 旧教学 Agent | `superagent.default` 保留并显示为 `standard` |
| SuperAgent | `a017f000-c824-5b4c-b4b8-f44a9ff8c98c`，已有当前 Session |
| Skill 创建 | `cde806e0-091f-4f3e-ba47-d60894290a7a` |
| 普通 Agent 创建 | `8cb6f90c-57a5-4d3f-9508-7a37fa1b600b` |
| Task 草案分派 | 执行 Agent 为创建的研发助手 |
| Task 结果 | `480ad521-1649-444a-9f0e-b4188cc0f1a9`，`succeeded` |
| 成员草案 | 确认前后 Agent 数均为 3，继续后为 4 |
| MCP 创建 Agent | 草案 `consumed`，真实 Agent `65bd9cf6-d991-46fb-b422-efb7e3144d39` |

### 验证边界

- 本轮使用 Mock Runtime 和真实 MCP SDK 协议；未运行真实 Codex 费用调用。
- 可选 Docker Runtime 集成测试仍按 `RUN_DOCKER_TESTS=1` 显式开启，本轮跳过。
- Skill 被准备为工作区文本，不执行其中命令，也不证明真实模型遵循。
- Local 无隔离，Docker 仅提供容器边界；账号、企业 SSO、多机 Worker、
  自动长期记忆、复杂多 Agent 编排和模型判断路由仍未实现。

## 第 10 节：平台 MCP、任务草案与 Skill

### 环境与依赖

| 项 | 结果 |
| --- | --- |
| MCP Python SDK | `2.3.0`，已写入 `pyproject.toml` 和 `uv.lock` |
| 传输 | Streamable HTTP，FastAPI `/mcp`，Nginx `/mcp` 同源转发 |
| 协议 | SDK 现代客户端协商 `2026-07-28`；legacy 初始化协商 `2025-11-25` |
| Docker / Codex | Docker `29.10.1`；`codex-cli 0.164.0`；真实 Agent CLI 仅 Codex |

### 自动化结果

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| Python 编译 | `.venv/bin/python -m compileall -q app migrations tests` | 通过 |
| Alembic 一致性 | `.venv/bin/alembic check` | `No new upgrade operations detected.` |
| 后端完整测试 | `.venv/bin/python -m pytest -q` | 102 passed，1 个可选 Docker Runtime 项跳过 |
| 前端测试 | `npm test` | 14 passed |
| 前端生产构建 | `npm run build` | TypeScript + Vite 通过 |
| Compose 配置 | `docker compose config --quiet` | 通过 |
| 后端镜像 | `docker compose build backend` | 通过；从阿里云 PyPI 安装 MCP SDK 等 44 个包 |
| 前端镜像 | `docker compose build frontend` | 通过 |
| 主库迁移 | `docker compose run --rm backend alembic upgrade head` | 到 `0005 (head)` |

自动化覆盖：

- 官方 SDK 的真实 Streamable HTTP 客户端完成现代协商、legacy
  `initialize`、`tools/list`、`tools/call`、错误参数和未知工具；
- 缺失、撤销、跨身份、跨会话、忙碌 Session 和不可信 Origin 被拒绝；
- 讨论轮工具列表严格为 `prepare_task/list_tasks/get_task`，继续轮严格为
  `create_task`；猜测 `create_task` 和伪造 owner 参数失败；
- 草案提案不创建 Task；确认、重复确认、取消、过期和消费状态正确；
- 确认后继续产生新 Chat Run，MCP 从确认草案创建真实 Task，页面可读取
  `task_id`；重复继续返回 `409/DRAFT_CONSUMED`；
- 两线程并发创建同一草案只产生一个 Task；Task 写入与草案消费失败整笔回滚；
- 令牌只出现在子进程环境，不进入 Mock/Codex argv；
- Skill 创建、列表省略正文、详情、修改、软删除、缺失 404、超限 422、
  owner 字段拒绝和内容安全文本化；
- 前端草案确认、继续、真实 Task 链接、Skill CRUD/软删除和 XSS 文本显示。

### Compose 贯通

用新建 backend/frontend 镜像和 `0005` 迁移经 Nginx `8080` 完成：

| 检查 | 结果 |
| --- | --- |
| 健康检查 | `/api/v1/health/ready=200`，数据库 `up` |
| Chat 讨论轮 | SSE 成功；Mock 经真实 MCP 协议创建 `pending` 草案 |
| 草案 | `48254b8c-5d1a-4f43-996d-9c45e6b47b7f` |
| 员工确认 | `200/confirmed`，未在确认接口创建 Task |
| 继续轮 | SSE 成功；继续轮仅获 `create_task` |
| 消费结果 | `consumed`，Task `52d10c23-239f-4f35-a9cf-01ef1d286ae9` |
| Task 执行 | `succeeded`；`source_draft_id` 等于原草案 ID |
| Skill 贯通 | 创建 `1f9c9dfe-7fdb-4a48-99fb-32a356f2d60a`，列表可见，删除后详情 404 |
| 外部 MCP 无令牌 | Nginx `/mcp/` 返回 `401 invalid_token` |
| 服务日志 | stdout JSON；MCP 调用只见工具/状态/ID，不含令牌或草案正文 |

### 真实 Codex + MCP

使用项目现有 Codex 适配器、`RUNTIME_CODEX_USE_USER_CONFIG=true` 和本机受信任
Codex provider 配置完成真实模型调用。未使用全局
`--dangerously-bypass-approvals-and-sandbox`；MCP 只配置
`default_tools_approval_mode="approve"`，shell 仍为 `read-only`。

| 检查 | 结果 |
| --- | --- |
| Session | `f314ec9e-749d-4fa7-8b47-4e50c37117c3` |
| 讨论轮 | Codex 实际调用 `prepare_task`，Chat SSE `succeeded` |
| 草案 | `57b61c4f-3876-4b53-8d38-3d2b75392b81`，`pending`，无 Task |
| 人工确认 | `confirmed` |
| 继续轮 | Codex 实际调用 `create_task`，Chat SSE `succeeded` |
| 消费结果 | 草案 `consumed`，Task `2b8ac0fe-b3fb-43f5-a31a-f199bf2160f1` |
| Task | `queued`，`source_draft_id` 和 `member-feature-code` 与草案一致 |

为只验收 MCP 建任务链路，本次测试进程未领取该 Task，因此状态保持 `queued`；
Task 的真实执行链已由 Compose Mock 验收，未把“创建成功”写成“执行成功”。

### 验证边界

- MCP 协议、授权、Mock 端到端、Compose Local 和真实 Codex 工具调用已验证。
- 真实 Agent CLI 当前只支持 Codex；其他 CLI 不属于当前能力。
- Compose 内的 Mock 使用后端容器自己的 `127.0.0.1:8000`。Docker Runtime 的
  独立网络没有 MCP 可达性，本轮未放开网络绕过；可选 Docker Runtime 测试跳过。
- 当前授权是单实例内部短期 Bearer 能力，不是企业 OAuth/SSO、外部长期 Connector
  或公开免认证服务。
- 第 10 节当时 Skill 只是文本 CRUD；第 12 节已增加显式绑定和单次运行准备，
  但仍不执行 Skill，也不据此宣称真实模型已遵循。

## 第 09 节：Automation、时区与定时入队

### 自动化结果

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| 后端依赖锁 | `uv lock --check && uv sync --frozen` | 通过，新增 `tzdata 2026.6` |
| Python 编译 | `python -m compileall -q app tests migrations` | 通过 |
| 主库迁移 | `.venv/bin/alembic upgrade head` | 到 `0004 (head)` |
| Alembic 一致性 | `.venv/bin/alembic check` | `No new upgrade operations detected.` |
| 后端完整测试 | `.venv/bin/python -m pytest -q` | 90 passed，1 个可选 Docker Runtime 项跳过 |
| 前端测试 | `npm test` | 12 passed |
| 前端生产构建 | `npm run build` | TypeScript + Vite 通过 |
| Compose 配置 | `docker compose config --quiet` | 通过 |
| 后端镜像 | `docker compose build backend` | 通过；默认阿里云 PyPI，镜像含 `tzdata 2026.6` |
| 前端镜像 | `docker compose build frontend` | 通过 |

自动化覆盖：

- 五段 Cron 的数值、列表、范围、步长、周日 `0/7`、日期/星期 OR 和五年边界；
- 上海 09:00 转 UTC、纽约 DST 跳过 `02:30`、回拨时 `01:30` 形成两个 UTC
  计划点；
- 一次性时间必须严格未来，错误偏移、DST 不存在时间和无偏移输入返回 `422`；
- 创建默认启用、版本递增、重复启停不改版本/日程、仅改内容保留已到期计划点；
- 漏触发只处理一次；Task、触发历史或下一次时间三类写入分别失败时全部回滚；
- 成功触发只创建普通 `queued` Task，并继续由原 Task Scheduler 通过 Mock
  执行到 `succeeded`，用量保持 `mock_test_data`；
- 最近实际 Task 为 `queued/running` 或未核查 `interrupted` 时写 `skipped`，
  后续 `skipped` 空 Task 引用不覆盖旧任务；
- 中断核查拒绝普通运行、错误记录和缺少确认/说明；成功解除后不改旧 Task，
  重复请求不覆盖第一次确认人、时间或说明；
- 触发历史按计划时间和 ID 稳定分页，非法游标 `422`，其他服务端身份不可见；
- 模板触发时失效整笔回滚，恢复后同一计划点可重新入队。

前端覆盖真实列表、创建前服务端预览、创建请求字段、详情历史 Task 跳转，以及
中断核查必须勾选确认并填写说明。页面只使用相对 `/api`，所有业务文本按 React
纯文本渲染。

### Compose / Nginx 冒烟

使用 `superagent_test`、1 秒 Automation/Task 扫描间隔启动刚构建的
backend/frontend 镜像，通过 Nginx `http://127.0.0.1:8080` 创建一项约 6 秒后
到点的一次性计划：

| 检查 | 结果 |
| --- | --- |
| Automation ID | `827957fe-2f7c-48f6-86de-f9c71fd9462c` |
| 计划时间 | `2026-12-01T15:10:24.652002Z` |
| 响应标识 | JSON 与 `X-Request-ID` 一致 |
| 触发结果 | `created`，未直接调用 CLI |
| Task ID | `ea863ae1-6d40-4954-96cd-3ac582458cdd` |
| Task 最终状态 | `succeeded`；由原 Task Scheduler 和 Mock 执行 |
| 一次性收尾 | Automation 自动停用，`next_run_at=null` |

### 验证边界

- Automation 仍是单后端实例、单进程扫描；数据库唯一约束防止同一计划点重复，
  但不承诺多实例、跨机器接管、外部通知、立即执行、删除或 Webhook/API 触发。
- 时区使用 Python/IANA 固定数据；服务器时间依赖可注入服务时钟，本地页面测试
  不等同于等待真实未来时间。没有用调整系统时钟做人工演示。
- 本轮未用真实 Codex 或企业数据源验收 Automation。Mock Task 成功不代表真实
  模型、数据权限或业务验收。
- 中断核查是所有者责任确认，不是自动进程/容器清理证明。

## 第 08 节：任务调度、Watchdog 与人工审阅

### 自动化结果

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| Python 编译 | `.venv/bin/python -m compileall -q app tests migrations` | 通过 |
| Alembic 升级 | `.venv/bin/alembic upgrade head` | 主库到 `0003 (head)` |
| Alembic 一致性 | `.venv/bin/alembic check` | `No new upgrade operations detected.` |
| 空测试库迁移 | `pytest -q tests/test_migration.py` | 通过；降级/重新升级可用 |
| 后端测试 | `.venv/bin/python -m pytest -q` | 63 passed，1 个 Docker 集成项按标记跳过 |
| Docker Runtime 契约 | `RUN_DOCKER_TESTS=1 pytest -q tests/test_runtime_docker.py` | 1 passed |
| 前端测试 | `npm test` | 9 passed |
| 前端生产构建 | `npm run build` | TypeScript 与 Vite 通过 |
| Compose 配置 | `docker compose config --quiet` | 通过 |

Task 自动化覆盖：

- 创建先保存 `queued`；调度器领取后只有一个 Task Run；
- 最大并发 1 时 A 运行、B/C 排队，取消 C 不创建 Run 且不提交 Runtime；
- A 确认完成并保存后 B 才领取；
- 运行中停止等待 Runtime 清理，保留已有事件并写 `cancelled`；
- 事件序号跨 Worker 与 Watchdog 连续，游标不跨任务；
- Watchdog 无输出只提醒一次，随后在总时限登记 `timeout`；
- 最终保存失败保持调度名额并阻止 B 领取，恢复后 A 保守写
  `interrupted/final_state_save_failed`，随后 B 继续；
- 清理未确认写 `interrupted/cleanup_unconfirmed`，保留资源 ID 并阻止后续领取；
- 重启把已领取 Run 标为 `interrupted/service_interrupted`，不创建第二个 Run；
- Mock 研发交付登记 3 个真实文件；文件内容与下载使用同一 `request_id`；
- 模板复制拒绝符号链接并排除 `.env`；结果扫描跳过符号链接，下载路径复核拒绝
  符号链接和 `..` 越界；
- Mock 用量标为 `mock_test_data`，未知费用保持 `null`；
- 审阅只改 review 字段，执行仍为 `succeeded`；重复同结论不更新时间；改结论
  更新审阅人/时间/说明；返工创建带 `parent_task_id` 的新 Task。

前端自动化覆盖任务空状态、创建表单、详情、持久化事件、交付物和审阅更新。
页面请求全部使用相对 `/api` 路径。

### Compose 与浏览器烟测

重建 `backend/frontend` 镜像、在容器内执行 `alembic upgrade head` 并重启服务后，
通过 Nginx `http://127.0.0.1:8080` 完成以下真实链路：

| 检查 | 结果 |
| --- | --- |
| Task 创建 | `succeeded` 验收任务的 `task_id=d41f8b6a-71cf-45a6-a04e-af0839daabd4` |
| 执行结果 | `succeeded`；Mock 来源明确标记测试数据 |
| 持久化事件 | 5 条，序号 `1..5`，最后一条为 `finished` |
| 交付文件 | `member-learning-path.md`，254 bytes，包含 `SRC-001` |
| 人工审阅 | `accepted`，执行状态保持 `succeeded` |
| 请求标识 | JSON、`X-Request-ID` 和访问链路一致；下载响应也有服务端标识 |
| 桌面视口 | 1440×1000 任务详情正常，执行/要求/文件/用量标签与侧栏审阅可见 |
| 移动视口 | CDP `390×844`：`document.scrollWidth=390`、`clientWidth=390`，无横向溢出 |

该验收任务标题带“（Mock 测试数据）”，按正常产品数据保留在主库，便于在任务页
复核。浏览器截图位于被 Git 忽略的 `run/screenshots/`。

### 当前验证边界

- 本轮没有用真实 Codex 执行 Task；真实 CLI 的工具授权、费用、文件写入和长时
  运行仍需在隔离测试环境单独验收。
- 宿主机 Docker Runtime 契约通过；本轮未在 Compose 后端内执行 Docker Runtime
  Task，Compose 后端仍默认没有 Docker Engine 访问。
- 重启恢复验证的是数据库保守中断标记，不证明旧 Local/Docker 资源已经清理。
- 单进程并发上限已验证；多实例、多机 Worker、自动重试和跨机器恢复不在本课。
- Compose 工作区未挂载持久卷；重建 backend 容器后任务记录仍在，但旧文件实体
  会丢失，下载接口会安全返回不可用。

## 第 07 节：Chat、会话与流式回复

### 交付范围

- 新增 `chat_sessions`、`chat_messages`、`chat_runs`、`chat_cli_sessions`
  和 `chat_usage`；时间列使用 MySQL `DATETIME(6)`，应用写入 UTC，消息正文
  使用 `MEDIUMTEXT` 以覆盖 1 MiB 回复预算。
- 新增新建/列举 Session、查询历史、POST SSE 发送和停止接口；所有查询按服务端
  固定身份过滤。
- 同一 Session 使用行锁原子占用；先提交两条消息与 pending Run，再启动 Runtime。
  Runtime Run ID 在句柄返回后关联，CLI Session ID 单独保存，不向前端返回。
- 后台任务独占读取 Runtime；SSE 只读 256 条/256 KiB 展示队列。回复最多
  1 MiB，超限继续读取终态并标记截断。
- Local Mock 第二轮实际传入已保存 CLI Session 引用；Docker 不满足恢复能力时
  由 Runtime 明确失败，不回退 Local。
- 停止、保存失败、中断恢复、Local Runtime ID/CLI ID 分离、Mock 用量和页面
  安全文本渲染均有自动化或端到端证据。

### 自动化检查

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| Python 编译 | `python -m compileall -q app tests migrations` | 通过 |
| 后端测试 | `python -m pytest -q` | 51 passed，1 个 Docker 集成项按标记跳过 |
| 迁移一致性 | `python -m alembic check` | 无新升级操作 |
| 前端测试 | `npm test` | 8 passed |
| 前端构建 | `npm run build` | TypeScript + Vite 通过 |
| Compose 配置 | `docker compose config --quiet` | 通过 |
| 后端镜像 | `docker compose build backend` | 通过 |
| 前端镜像 | `docker compose build frontend` | 通过 |

后端测试覆盖：

- 空库执行 `0001 -> 0002`、重复升级、降级回 `0001` 再升级；
- 正常主链 `accepted -> started -> output -> usage -> finished(saved=true)`，
  sequence 连续；
- 刷新后消息顺序为 user/assistant，标题由首条消息更新，Runtime/CLI 内部 ID
  不出现在响应；
- Local 第二轮使用已保存 CLI 引用；Mock 最终用量不被中间事件重复相加；
- 同 Session 只允许一组消息/Run、另一个 409，不同 Session 可分别占用；
- 空白、超长消息 422，未知 Session 安全 404；
- 慢输出停止返回 accepted，确认退出后保存 `cancelled`；
- 最终保存失败返回 `save_failed/saved=false`、阻止新发送，恢复写入后解除；
- 遗留 pending Run 在服务重建后变为 `failed/service_interrupted`，Session
  `blocked`，不重跑 CLI；
- 累计用量覆盖 `1000/100 -> 1300/220 = 1300/220`，增量用量按字段求和。

前端测试覆盖：

- 会话空状态、新建真实会话、目标输入启用；
- 相对 `/api` 路径、健康检查失败重试；
- SSE 中文跨字节分片、CRLF、心跳注释、多行 `data`、拆包合包；
- POST 流式事件更新页面，`saved=true` 后用 MySQL 历史替换临时文本；
- Mock 测试用量标记和纯文本安全渲染。

### Compose 贯通与页面检查

通过 Nginx `8080` 实际执行：

| 检查 | 结果 |
| --- | --- |
| `/api/v1/health/ready` | `200`，数据库 up |
| 新建 Session | `200`，返回服务端 Session ID 和 UTC 时间 |
| POST 发送 | Nginx 逐段返回 accepted、started、3 个 output、usage、finished |
| 完成保存 | `finished.saved=true`，`status=succeeded` |
| 刷新历史 | 返回 user/assistant 两条消息，Mock 来源 `mock_test_data` |
| 服务与日志 | mysql、backend、frontend 健康；访问与 Runtime 日志为 JSON |
| 桌面视口 | 1440×1000 三栏 Chat 布局正常 |
| 移动视口 | CDP 390px 实测 `scrollWidth=390`，无横向溢出；页头保持可见 |

### 第 07 节边界

- 固定身份仅用于受信任教学环境；尚未接入企业登录、多租户或授权。
- 后台监管是单进程任务，不提供持久任务队列、历史 SSE 重放或刷新后接回旧流。
- 服务重启会把旧 Local/容器资源视为未确认并阻塞 Session，不尝试重跑。
- Compose 工作区位于后端容器内；重建容器后旧工作区不会持久保留，相关 Session
  应按阻塞边界处理并新建聊天。
- 本轮未重新执行真实 Codex CLI 或 Docker Runtime 集成测试；它们沿用第 06 节
  能力边界，不能把 Mock Chat 验收等同于真实模型或强隔离验收。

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

## 第 11 节：外部 Connector

### 自动化结果

| 项目 | 命令 | 结果 |
| --- | --- | --- |
| 后端全量测试 | `backend: ../.tools/uv run pytest -q` | 110 passed，1 个 Docker 集成项按环境跳过 |
| 前端测试 | `frontend: npm test` | 15 passed |
| 前端构建 | `frontend: npm run build` | TypeScript + Vite 通过 |
| 空库迁移 | `test_migration.py` | 到 `0006`、表结构/降级/再次升级通过 |
| 迁移一致性 | `backend: alembic upgrade head && alembic check` | head；无新升级操作 |
| Compose 配置 | `docker compose config --quiet` | 通过 |
| 后端镜像 | `docker compose build backend` | 通过；基础镜像 AWS Public ECR，PyPI 使用阿里云镜像 |
| 前端镜像 | `docker compose build frontend` | 通过 |
| Compose 迁移与启动 | `docker compose run --rm backend alembic upgrade head` 后启动 backend/frontend | MySQL/backend/frontend 健康 |
| Compose 页面链路 | Nginx `8080` 请求 ready 与 Connector 列表 | `200`，返回内置 Connector，服务日志无凭据 |

Connector 测试实际使用本地受控 MCP Server：

- 无认证与 Bearer 个人令牌两种配置；
- 官方 SDK 真实初始化与 `tools/list`，没有执行连接测试业务工具；
- 无效令牌归类为 `authorization_required/remote_unauthorized`；
- 空允许列表发现成功但 `usable_tool_count=0`；
- 配置与凭据版本变化使旧测试 `stale`；
- 令牌密文保存、响应/快照/SSE 不含明文，本地撤销不宣称远端撤销；
- loopback/私网/链路本地/元数据地址和 HTTP 默认拒绝；
- Codex 命令含 `enabled_tools`，令牌只进入命名环境变量，不进入 argv；
- Mock Chat 和 Task 经真实 MCP 协议调用 `search_documents`、
  `read_document`，页面收到真实样例结果并记录两次工具事件；
- Task 快照只保存 Connector ID/版本/地址/认证方式/工具上限，执行时重新解析
  当前凭据和成功发现。

### 端到端边界

本机 Local 已验证 Mock CLI → Runtime → Streamable HTTP MCP → 只读测试工具。
Compose 后端容器内 Local 的网络命名空间与宿主机不同；当前 Docker Runtime
固定 `--network none`，因此没有在 Compose/Docker 中执行外部 Connector。
真实 Codex 外部 Connector、GitHub 个人令牌、飞书和 Figma 未在本次执行，
不把本地 Mock 协议通过写成这些服务已接通。
