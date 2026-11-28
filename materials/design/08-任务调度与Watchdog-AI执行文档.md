# 08｜运行时怎样持续工作：任务调度、异步执行与 Watchdog

## 1. 要完成什么

在 05～07 已有项目中增加 Task：员工确认目标和验收要求后创建任务，平台保存、排队、执行，留下过程、文件和用量，再由员工审阅。直接调用 06 Runtime，不重写 Agent Loop。

![Task 组件](images/08-架构1-Task组件.jpg)

| 模块 | 负责什么 |
| --- | --- |
| Task Service | 检查输入，创建任务，处理取消和审阅 |
| Scheduler | 查找排队任务，领取并限制同时运行的数量 |
| Worker | 准备任务目录，调用 Runtime，读取事件并保存结果 |
| Watchdog | 检查无输出和超时，提醒或请求停止 |
| 任务页面 | 创建、查询、停止、查看文件和提交审阅 |

本课使用单后端实例、单进程，默认 Mock CLI + Local，沿用 07 的服务端开发身份和固定 Agent。每项 Task 最多执行一次，不提供重试入口。后续可增加 Automation、MCP 等入口，创建后仍使用本课任务流程。

本课不实现聊天 Agent 自动建任务、MCP、多机 Worker、语义 Watchdog、自动重试、跨机器恢复、外部通知、真实企业用户和模型自动路由。结果先在页面查询，不声称已发送邮件或飞书通知。

执行前在用户提供的 `SuperAgent-Python` 根目录阅读 `AGENTS.md`、`CLAUDE.md`、README、代码和未提交修改，保留已有工作；未提供路径先询问。核对 05 的 Web、MySQL、Alembic 和部署，06 的运行句柄、唯一事件读取、取消与结果，07 的 Chat 和开发身份。基础缺失或接口冲突时先说明并解决，不用静态结果假装执行。课程资料和参考项目路径由用户提供，参考项目只读。

## 2. 数据、状态和默认值

使用已有 MySQL、SQLAlchemy 和 Alembic，字段名可沿用项目，关系和约束须保留。通过迁移建表、索引和唯一约束，不靠启动自动建表。服务端生成 ID，时间使用 UTC。

| 数据 | 至少保存什么 |
| --- | --- |
| Task | ID、所属身份、标题、目标、验收要求、可选 source_session_id、input_template_id、parent_task_id、状态、review_status、reviewer、reviewed_at、review_comment、创建与更新时间 |
| Task Run | ID、Task ID、可选 Runtime Run ID 和实际 CLI 会话引用、CLI、模型、环境、工作区引用、状态、开始与结束时间、结果、错误类别、截断标记 |
| Task Event | Task Run ID、序号、类型、时间、脱敏内容及截断信息 |
| Usage | Task Run ID、CLI、模型、输入输出和缓存用量、来源、可选费用、币种及费用来源；估算时保留价格依据 |
| Artifact | artifact_id、Task Run、名称、类型、受控相对路径、大小、创建时间 |

Task、Task Run、Runtime Run 和 CLI Session 的 ID 分开。Runtime 句柄返回后再保存 Runtime Run ID；CLI 引用只存实际值，不表示支持恢复。`TaskRun.task_id` 唯一，保证一项任务最多一次执行。

Task 状态为 `queued/running/succeeded/failed/cancelled/interrupted`。Task Run 记录对应执行状态，停止中额外使用非终态 `stopping`；此时 Task 仍为 `running`，详情返回 `stop_requested=true`。`running` 表示已领取，CLI 是否启动要看 `started`。`succeeded` 表示运行成功，不表示业务验收通过。

| 配置 | 默认值或要求 |
| --- | --- |
| 最大并发 | 2，可配置，最小 1；README 明确单实例、单进程，不能开多副本或多个服务进程 |
| 调度扫描 | 每 5 秒；创建事务提交后可立即唤醒 |
| Watchdog | 每 30 秒检查；超过 120 秒无真实事件提醒 |
| 标题、目标、验收要求 | 标题最多 200 字符；目标和验收各 32 KiB；拒绝空白目标，验收可空并提示补充 |
| 输出保存 | 每次运行可展示事件与结果文本各最多 1 MiB，可配置 |
| 文件 | 默认单文件 5 MiB、每任务最多 20 个；模板总大小限制需配置并写明 |
| 审阅说明 | 最多 8 KiB |
| 页面查询 | 默认每 3 秒；页面隐藏、切换、卸载或任务结束后停止 |
| 事件分页 | 默认 50 条，最多 100 条 |

身份、CLI、模型、环境、授权和路径由服务端配置；客户端不能指定任意程序、工作目录、环境变量或凭据。响应、日志和页面不泄露密钥、绝对路径或异常堆栈。

## 3. 创建、排队和领取

创建接口检查目标、输入模板、来源会话和父任务是否允许访问，在短事务中保存 `queued` Task，提交后通知调度器。此时不创建 Task Run，也不启动 CLI。通知只用于减少等待，即使丢失，周期扫描仍能找到任务。

按创建时间、Task ID 稳定排序。先检查本实例有空闲运行名额，再在短事务中领取：

```text
BEGIN
  UPDATE Task SET status=running WHERE id=T AND status=queued
  更新 0 行：没领到，不创建 Run，不启动 CLI
  更新 1 行：创建唯一 TaskRun(task_id=T)
COMMIT
提交成功后，再准备工作区、调用 Runtime
```

也可用行锁实现相同效果。排队取消同样只更新 `queued`：取消先成功，领取就更新 0 行；领取先成功，取消按运行中停止处理。调度器还要串行保护本实例运行名额；条件 SQL 防重复领取，不负责限制不同任务的总并发。

![排队与领取](images/08-架构2-排队与领取.jpg)

并发为 2 时，A/B/C 创建后都无 Run；领取 A/B 后仅有 Run A/B，C 等待。确认 A 已结束或停止、最终状态也已保存，才能释放名额并领取 C。不在数据库事务中等待 CLI；同步 SQLAlchemy / PyMySQL 放在线程池或同步入口。

### 最终状态保存失败

确认或请求 Runtime 停止，保留“状态未确认”的任务标识，暂停领取新任务，并有限重试数据库写入。重试次数和间隔明确配置并写入 README，不无限缓存。

数据库恢复后把受影响任务记为 `interrupted`。确认资源已结束后才恢复调度；清理仍未确认时保留资源异常标记，暂停新领取，等待部署者处理。不能只释放运行名额、假设旧进程已结束就继续派发。重启按第 7 节处理。

## 4. Worker、输入文件与交付

### 工作区和执行配置

领取后创建服务端生成的独立目录，位于 06 允许根目录内，不与 Chat 或其他 Task 共用可写目录。无模板则为空目录；本课不自动克隆远程仓库、不覆盖用户文件、不执行额外 Git 操作。

提供两份无敏感数据样例：会员功能代码和带稳定来源编号的内容资料。部署者配置只读模板根目录，员工只选允许的 `input_template_id`。Worker 复制普通文件，拒绝符号链接和特殊文件，检查总大小，排除凭据、依赖缓存和其他任务文件。双场景演示使用这些模板。

创建时保存目标、验收与模板，后续聊天不覆盖。执行请求带目标、验收要求、工作区、指定 CLI、模型、工具授权、环境和超时，并保存本次配置。CLI 或环境不可用就记失败，不悄悄换模型、Mock 或 Local。Docker 沿用 06 限制，不要求跨容器恢复会话。

### 事件、输出与用量

只有 Worker 读取 Runtime 流。页面查询保存后的 Task Event，Watchdog 查看运行信息，不再读同一事件流。用户关页面不取消运行。

事件和结果有上限，超限后记录一次截断，仍继续读 Runtime，以取得结束信息和用量。完整最终文本按适配器规则替换片段，不重复追加。事件批量写入或逐次保存均用短事务；数据库故障时停止运行，按确认情况报告失败或中断，无法保存时记录安全错误，不能声称成功。

Task Event 至少包含 `started/output/warning/error/finished`。Worker 输出与 Watchdog 提醒共用序号，从 1 连续递增，用 `(task_run_id, sequence)` 唯一约束防止重复分配。`finished` 只在最终状态成功保存时记录一次，后到的事件不能改写最终状态。

用量只记实际返回值，未知为 `null`，Mock 标测试来源。累计与增量分开，不重复计数；缓存与输入重叠按适配器说明处理。用量保存到 Usage，不强制每次追加展示事件。费用来自实际返回或可靠价格估算，保留来源，缺依据则未知，不新增价格服务和自动路由。

### 交付文件与人工审阅

只登记允许结果目录中的真实普通文件，不根据模型文字伪造文件。数据库存受控相对路径；对外仅返回 `artifact_id/run_id/name/type/size/created_at` 和安全下载地址。读取时重新检查归属、路径、大小和符号链接，HTML 作为附件，不直接执行。没有产物就明确显示没有。

研发提供改动说明、代码及测试记录；内容提供 Markdown 草稿与来源。页面支持文本预览或下载。

`review_status` 独立于执行状态，初始 `pending`，可改为 `accepted/changes_requested`，保存审阅人、时间和说明。只有运行结束且清理确认后才可审阅，失败或取消的部分文件也可审阅。重复提交同一结论不产生额外变更，改结论则更新审阅人和时间。`succeeded` 不自动改为接受。

要求修改时创建新 Task，关联 `parent_task_id`；父任务须属于当前身份且运行与清理已结束。不原地重跑，不复用旧运行或工作区。

## 5. 取消、超时与最终状态

| 情况 | 处理 |
| --- | --- |
| 排队取消 | 条件更新 queued → cancelled，不创建 Run，不启动 Runtime |
| 运行取消 | 先登记原因，Task Run 为 stopping，Task 返回 stop_requested；确认退出后记 cancelled |
| 句柄未返回时取消 | 记下待取消；尚未提交就阻止启动，正在提交就拿到句柄后立即取消 |
| Runtime 超时或 Watchdog 超时 | 确认停止后，Task/Run 为 failed，错误 timed_out |
| Runtime 已正常结束 | 按结果保存，之后到达的取消不改结果 |
| 非零退出、解析或执行出错 | 记 failed，保留已有输出和错误 |
| cleanup_unconfirmed、丢失句柄或停止无法确认 | 记 interrupted，保留资源信息和原因，不称已安全取消，不自动重跑或复用目录 |

登记停止请求与发布运行句柄共用锁或等价同步，避免取消检查后又启动 CLI。用户取消、Runtime 超时、Watchdog 超时，以最先被有效登记的原因区分；重复停止安全。

例如 Watchdog 先因超时调用取消，底层即使返回 `cancelled`，平台仍记 `failed / timed_out`，不能误算成员工取消。执行是否结束按 06 Runtime 的确认结果，状态更新带条件，终态不能被迟到事件覆盖。只有 Runtime 成功且正常退出才记 `succeeded`。

## 6. Watchdog 怎样检查

![Watchdog 检查](images/08-架构3-Watchdog巡检.jpg)

独立于 Worker 定期扫描。检查数据库运行状态、Runtime 句柄、最近真实事件时间和运行开始时间。

| 规则 | 动作 |
| --- | --- |
| 超过 120 秒无真实事件 | 保存一条 warning，类别 no_recent_output；不停止、不重试、不判失败 |
| 同一段无输出期间再次扫描 | 不重复提醒；真实新事件到来后重置，后续再次超限可重新提醒 |
| 达到配置总时限 | 只发一次有效停止请求；确认退出后按超时保存 |
| Runtime 尚在启动 | 不因暂时没有句柄就判丢失；到时需停止时先记待取消 |
| 明确启动失败 | 按失败结果保存；受控启动期限过后仍拿不到句柄，或停止未确认，则记 interrupted 并说明原因 |

活动时间只由新 Runtime 事件更新，起点为运行开始；页面轮询、普通日志、Watchdog 提醒都不算进展。总时限与 Runtime 使用同一配置来源，停止和超时处理不相互覆盖。

用可控时钟检查：每 30 秒扫描，超过 120 秒无事件提醒，总时限设 600 秒。t=0 启动；t=150 提醒；t=180 不重复；t=200 新事件重置；t=600 请求停止，确认后为 `failed/timed_out`，未确认则 `interrupted`。600 秒只是测试配置，测试不依赖真实等待。

Watchdog 不调用模型、不改项目文件、不自动重试或升级权限。单次扫描出错记安全日志，下轮继续；一个任务检查失败不影响其他任务。服务正常关闭时停止扫描，取消本实例管理的运行并等待 06 清理；未确认的资源要记录，不承诺全部已停止。

## 7. 服务重启后怎样处理

本课不找回或恢复旧 CLI 进程与 Session。上次已领取、仍在 `running/stopping` 的任务或 Run，标 `interrupted / service_interrupted`，保留记录，提示可能有残留进程或已完成的外部操作。不自动重试，不复用工作区，也不擅自结束不属于本实例的未知进程。

仍是 `queued`、从未领取的任务继续调度。领取后、启动前崩溃也算中断，不能因为进程内句柄丢了就再跑一次。README 说明孤儿进程、容器的检查方法；数据库中断标记不代表资源已经清理。

## 8. 接口与页面

沿用 05 的统一 JSON 包装、HTTP 状态码与相对 `/api` 请求。已有等价接口可复用并说明映射。以下是最小接口：

| 方法与路径 | 请求或功能 |
| --- | --- |
| `POST /api/v1/tasks` | title、goal、acceptance_criteria、可选 source_session_id、input_template_id、parent_task_id |
| `GET /api/v1/tasks` | 按创建时间和 ID 稳定排序，列出当前身份的任务 |
| `GET /api/v1/tasks/{task_id}` | 详情、运行、结果、提醒和用量 |
| `GET /api/v1/tasks/{task_id}/events` | 按运行序号升序，用游标分页查询 |
| `POST /api/v1/tasks/{task_id}/cancel` | 取消排队任务或请求停止；返回受理与当前状态 |
| `GET /api/v1/input-templates` | 返回 templates 数组，元素为 id、name、description |
| `GET /api/v1/tasks/{task_id}/artifacts` | 文件清单，返回安全元数据与下载地址 |
| `GET /api/v1/tasks/{task_id}/artifacts/{artifact_id}/content` | 检查权限和路径后预览或下载 |
| `POST /api/v1/tasks/{task_id}/review` | status 为 accepted / changes_requested，另带 comment |

响应 `data` 字段：

| 接口 | 字段 |
| --- | --- |
| 创建 | task_id、status、created_at |
| 列表 | tasks 数组；每项含 task_id、title、status、stop_requested、created_at、updated_at |
| 详情 | task_id、title、goal、acceptance_criteria、source_session_id、status、stop_requested、created_at、updated_at、input_template_id、parent_task_id、review_status、reviewer、reviewed_at、review_comment、可选 run |
| 事件 | events、next_cursor；事件含 sequence、type、content、created_at、truncated；无下一页时游标 null |
| 取消 | task_id、accepted、status、stop_requested；终态重复取消返回 accepted=false 和实际状态 |
| 审阅 | task_id、review_status、reviewer、reviewed_at、review_comment |

`run` 含 `run_id/status/cli/model/environment/started_at/finished_at/result/truncated/error/usage/warnings`。此处 `run_id` 是 Task Run ID；没有 Run 则为 `null`。Usage 包含输入、输出、缓存读写、来源、费用、币种和费用来源，未知为 `null`。ID 为服务端生成的不透明字符串，时间为 UTC ISO 8601，不返回 Runtime ID、CLI Session ID、宿主路径和凭据。

其他约定：

- 标题为空由后端生成；goal 必填，验收可空；无模板仍为空工作区。来源 Session 只保存关联，需要的背景由用户写入目标或受控资料。
- 不存在或无权访问的任务、来源会话、模板、父任务、产物返回安全 `404`；参数或非法游标为 `422`；未结束或清理未确认的审阅为 `409`。
- 事件游标绑定该任务。取消重复调用安全，不影响其他任务；数据库不可用沿用已有服务错误。
- 网络在创建响应前断线时，先查列表再由用户决定是否重发；不承诺创建请求自动去重。

在现有任务入口提供列表、创建和详情。详情显示要求、来源、配置安全摘要、状态、stop_requested、事件、提醒、文件、结果、用量、错误和独立审阅。`succeeded` 显示“执行完成，待查看结果”，不直接说验收通过。

创建页选择可选模板；Chat 可跳转预填目标，由员工确认，不自动建任务或注入整段历史。运行中可停止，先显示停止中，确认后再显示取消；中断提示检查旧资源与外部操作。返工创建关联新 Task。

任务页使用轮询，不新增 SSE。按默认间隔查详情与增量事件，隐藏、切换、卸载、终态时停止；查询失败显示错误和重试入口，不把旧内容当作最新。沿用 Vite、Nginx 配置，文本或 Markdown 安全渲染，不执行不可信 HTML。

## 9. 实施与验收

顺序：核对 05～07 → 存储和接口 → Mock 调度执行 → 模板、文件和审阅 → 取消、故障和重启 → Watchdog 和页面。每步验证后继续。

| 测试 | 必须检查 |
| --- | --- |
| 迁移 | 独立空测试库执行 Alembic；Task、Run、Event、Usage、Artifact 关系正确，未知用量为 null |
| 创建与领取 | 先存任务；唤醒丢失仍能扫描；总并发不超限；每任务只领一次；取消与领取不能都成功 |
| Worker | Run 关联真实 Runtime ID；事件序号含提醒仍唯一递增；回复不重复，文件和工作区独立 |
| 取消与超时 | 启动前、句柄延迟、执行中、重复取消、超时和自然结束竞争；保留最先有效原因，清理未知不称安全取消 |
| 保存故障 | 输出超限仍读最终结果；数据库故障不无限缓存；最终保存失败暂停新领取，恢复后记中断，资源安全确认后才恢复调度 |
| Watchdog | 无输出只提醒且去重，新事件重置，提醒不更新活动时间；启动时不误判句柄丢失；超时调用取消仍保留 timed_out |
| 重启 | 未领取继续排队，已领取但未启动及运行中任务都记 interrupted，不重跑，不处置用户真实进程 |
| 文件与审阅 | 模板拒绝越界、符号链接和超限；无模板为空目录；文件真实存在、权限有效、HTML 不执行；未结束不能审阅，审阅不改运行状态 |
| 页面与用量 | 按锁文件构建；创建、队列、轮询、停止、失败、中断、安全展示正确；Mock 来源明确，累计不重复，凭据不泄露 |

组合测试把并发设为 1，用屏障控制 Mock，不依赖随机等待：

| 操作 | 预期 |
| --- | --- |
| 创建 A/B/C | A running，B/C queued；只有 Run A，Runtime 提交一次 |
| 取消 C | C cancelled，没有 Run C，也不调用 Runtime |
| 放行 A | 确认结束并保存后 B 才启动；A 文件存在，review 仍 pending |
| 停止 B | 确认清理后 B cancelled，保留过程 |
| 接受 A | 只改 review，执行仍 succeeded，不产生新运行 |

再让 A 最终保存失败，检查 B 不会提前启动；故障处理与资源确认完成后才恢复领取。Watchdog 使用可控时钟覆盖完整时间线。

手动演示关页面后再查看、排队取消、运行停止、无输出提醒、超时、重启，以及研发和内容两类文件交付与审阅。使用可丢弃测试库和工作区，不删除用户数据或操作真实未知进程。没有 MySQL、Docker 等依赖时明确未验证，不把静态检查当成端到端通过。

真实 CLI 仅在安装、授权、独立测试工作区及费用授权具备时执行无破坏性任务，记录版本、环境、事件、文件和实际用量。Mock 通过不代表真实 CLI、Docker 强隔离或自动恢复通过。

完成后说明改动、接口差异、迁移、配置、启动与测试方法，区分本机和 Compose，列出已验证、未验证、清理及恢复限制。后续再接 MCP 创建任务、多机 Worker、企业隔离、路由和外部通知。
