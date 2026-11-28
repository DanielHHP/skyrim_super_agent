# 07｜实现 Chat：聊天页面、会话与流式回复

## 1. 要完成什么，基于什么做

在 05、06 已有项目中接入 Chat：新建或选择聊天，发送消息，逐段显示回复，停止执行，刷新后查看历史。回复来自 06 Runtime，默认用 Mock CLI + Local 测试；有条件时另测真实 CLI。

![一次发送的处理顺序](images/07-架构3-聊天时序.jpg)

本课按单实例运行，使用服务端配置的本地开发身份和固定 Agent。已有认证就沿用；固定身份只用于受信任的教学环境。保留稳定的 Agent 引用，便于第 12 节接入 Agent 管理。真实用户由后续服务端认证确定；第 15 节路由、配额应在提交 Runtime 前检查。

先不实现企业登录、多租户、模型自动路由、长期记忆、任务调度、跨机器恢复、实时流重订阅和事件重放。已有页面和 05、06 功能保留，未实现部分继续标明。

执行前确认：

- 在用户提供的 `SuperAgent-Python` 根目录工作，未提供路径先询问。阅读 `AGENTS.md`、`CLAUDE.md`、README、代码和未提交修改，沿用现有约定，不重建仓库。
- 检查 FastAPI、React、MySQL、SQLAlchemy、PyMySQL、Alembic、本机与 Compose 启动方式，以及 06 的句柄、事件、取消、结果、Mock 和 Local。必要基础缺失或接口冲突时，说明影响，先解决前置问题。
- 课程资料与参考项目路径由用户提供，参考项目只读。页面参考缺失时，按本文完成最小聊天页，不用静态回复代替 Runtime。

## 2. 数据与配置

### 存储关系

使用 MySQL、SQLAlchemy 和 Alembic。字段名可按现有项目调整，关系与约束须保持；ID 由服务端生成，时间记录为 UTC。

![会话与运行记录](images/07-架构2-会话与运行.jpg)

| 数据 | 至少保存什么 |
| --- | --- |
| Session | ID、所属身份、稳定 Agent 引用、标题、工作区引用、当前 Chat Run、阻塞原因、创建与更新时间 |
| CLI 会话关联 | 平台 Session、CLI 类型、可选 CLI Session ID、恢复所需环境标识 |
| Message | ID、Session ID、Chat Run ID、角色、内容、创建时间；AI 回复还记录状态、截断与安全错误 |
| Chat Run | ID、Session ID、两条消息 ID、配置快照、可选 Runtime Run ID、状态、开始和结束时间、错误类别 |
| Usage | Chat Run ID、CLI、模型、输入、输出、缓存读写、来源、可选费用、币种及费用来源；估算时保存价格来源、版本和 estimated 标记 |

平台 Session 保存聊天；每次发送创建新 Chat Run。Runtime 返回句柄后，才把它的 ID 写入 Chat Run；CLI 返回会话引用后再保存。缺失引用为 `null`，不能混用这几种 ID。停止时由 Chat Run 找到对应 Runtime 句柄。固定 Agent 可保存在配置中，不强制增加管理表。

会话和消息按创建时间、ID 稳定排序。拒绝空白消息，默认消息上限 32 KiB，可配置。AI 待回复消息允许初始内容为空。所有查询检查服务端身份与 Session 的关系。

### 哪些配置由服务端决定

Agent、CLI、模型、环境和工作区从服务端配置及允许列表取得。每个 Session 使用服务端生成的独立工作区，不接受任意程序、路径、环境变量、挂载参数和凭据。身份也不能由浏览器自行指定。

真实 CLI 授权沿用 06，凭据不进入前端、数据库或日志；响应不暴露堆栈、密钥和宿主机绝对路径。

### 续聊规则

| 情况 | 处理 |
| --- | --- |
| 首次发送，或确认 CLI 启动前已失败且未建立会话 | 可开始新 CLI 会话 |
| CLI 已启动，但没有可恢复引用，或启动情况不明 | 保留历史，拒绝自动续聊，提示手动新建聊天 |
| 已有引用，但恢复失败、CLI 类型改变或环境不支持 | 返回明确错误，保留历史，不悄悄新开 CLI 会话 |
| CLI、环境、工作区、会话文件和授权等条件满足 | 把实际引用传给 Runtime 恢复 |

先实现 Local 连续聊天。06 的 Docker 临时容器未持久化 CLI 状态目录，不支持跨容器续聊；不自动回退 Local。手动新建聊天不继承旧上下文。页面能显示历史，不代表 CLI 已看过这些消息。

## 3. 一次发送怎样处理

### 先存记录，再启动 CLI

同一 Session 同时只运行一轮。可锁定 Session 行，也可复用等价方案，但检查占用与创建记录必须放在同一短事务：

```text
BEGIN
  检查身份、会话、消息与 current_run / 阻塞原因
  已有运行或被阻塞：回滚，返回 409
  创建用户消息、待填充的 AI 回复、pending Chat Run
  设置 Session.current_run
COMMIT
```

事务失败就全部回滚，不启动 Runtime，不留半组消息。提交成功后，先将 `accepted` 放入本轮 SSE 队列，再登记后台处理。它是否真正送达浏览器，不影响后台启动；后台登记失败要保存失败结果，不留永久 `pending`。

Runtime 返回句柄后只关联运行 ID；收到 `started` 才把 Chat Run 从 `pending` 改为 `running`。启动失败可直接从 `pending` 进入失败。最终状态沿用 06：`succeeded`、`failed`、`cancelled`、`timed_out`。失败、取消和超时均保留已有可展示回复及脱敏错误。

同步 SQLAlchemy / PyMySQL 操作放在线程池或同步入口，不阻塞异步事件循环。等待 CLI 时不持有数据库连接或事务。

### 后台读取与 SSE 展示分开

![后台处理与 SSE](images/07-架构6-后台与SSE.jpg)

由服务登记并持有 Chat 后台处理的引用，负责异常处理。**只有它读取 Runtime 事件。** SSE 响应生成器只读展示队列；断开、切换会话或关闭页面，只取消展示订阅，不取消后台，不增加第二个 Runtime 读取者。

后台把 Runtime 事件转成聊天事件，累计回复和用量，等待最终结果。回复默认最多保存 1 MiB，可配置。超限停止追加展示文本，保留截断标记，并在仍连接时提示一次；继续读取直到拿到结束、会话和用量。最终完整回复也受同一上限限制。

SSE 队列必须有明确的事件数或字节上限，默认值和满载处理写入 README。队列满时断开展示，后台继续，不无限堆积，也不因客户端慢而拖住 CLI。

CLI 同时返回片段和完整回复时，按适配器定义处理：完整回复替换累计文本，不重复追加；没有可靠完整结果，就使用已收片段并保留截断标记。

### 最终保存与失败处理

用短事务保存回复、最终状态、实际会话引用和用量。保存成功后发送 `finished / saved=true`；前端查历史，用数据库回复替换临时文本。最终保存成功且资源已确认结束，才能按当前 Chat Run ID 清除占用，避免旧收尾误清其他运行。

| 故障 | 处理 |
| --- | --- |
| 启动或执行失败 | 更新原 Run 和回复，保留用户消息与已收文本，返回错误和结束事件 |
| 最终保存失败 | 发送 `error.code=save_failed`、`finished.saved=false`；运行状态仍取 Runtime 结果，不伪称已保存 |
| 保存失败后的处理 | 单实例内记下失败标记，阻止该 Session 新发送；仅重试写数据库，默认最多 3 次，成功后解除，仍失败则保持阻止，不重跑 CLI |
| 数据库暂时可读 | 历史查询结合内存标记显示 `save_failed`；不可读时返回服务错误，不编造状态 |
| Runtime 返回 failed / cleanup_unconfirmed | Session 为 `blocked`，显示清理未确认的原因，不能继续发送 |
| 服务重启 | 遗留 `pending/running` 记为 `failed / service_interrupted`，保留已存内容，不重跑，不恢复未保存回复 |

数据库仍为 `running`，不一定代表进程仍在运行；它也可能是最终保存失败。内存失败标记重启即丢失，只适用于本课单实例。无法确认旧进程或容器已退出时，会话保持 `blocked`；README 说明资源核对及受控解除方法，不能仅改状态就绕过检查。

### 停止与网络重发

停止接口找到当前 Chat Run 的句柄，记录取消请求并调用 Runtime，先显示停止中，确认结束后再更新结果。句柄尚未返回时保留待取消标记：未提交就阻止启动，正在提交就等句柄返回后立即取消。登记取消和发布句柄要同步处理，重复停止不产生额外动作。

前端尚未收到 `accepted` 就断线，请求也可能已被保存。先查历史，再让用户决定是否重发，不自动补发。本课没有请求幂等键，不承诺重复发送自动去重。重新打开页面只查询已持久化消息和状态；生成中可手动刷新，不伪装实时接回旧流。

## 4. HTTP 接口

普通响应沿用 05 的 `code`、`message`、`data`、`request_id` 与 HTTP 状态码。下面列出 `data` 字段。已有等价接口可复用，说明映射，保持前后端一致。

| 方法与路径 | 请求 | 成功时的 data |
| --- | --- | --- |
| `POST /api/v1/chat/sessions` | 空 JSON | `session_id`、`title`、`status`、`created_at` |
| `GET /api/v1/chat/sessions` | 无 | `sessions` 数组，每项有 `session_id`、`title`、`status`、`updated_at`、可选 `error` |
| `GET /api/v1/chat/sessions/{session_id}/messages` | 无 | `session_id`、`status`、可选 `error`、`messages` |
| `POST /api/v1/chat/sessions/{session_id}/messages` | `content`，以及允许的请求标识 | 校验并保存后返回 SSE；前置失败返回普通 JSON 错误 |
| `POST /api/v1/chat/sessions/{session_id}/stop` | 空 JSON | `session_id`、`run_id`、`accepted`、`status` |

接口字段约定：

- `messages` 每项含 `message_id`、`run_id`、`role`、`content`、`status`、`truncated`、`error`、`usage`、`created_at`。`role` 为 `user/assistant`，用户消息的状态、错误和用量可为 `null`。
- Session 状态为 `idle/running/save_failed/blocked`；本轮 `pending` 也映射为 Session `running`，表示被占用。`blocked` 附安全错误原因，禁止发送。
- `usage` 包含 `input_tokens`、`output_tokens`、`cache_read_tokens`、`cache_write_tokens`、`source`、`cost`、`currency`、`cost_source`，缺失值为 `null`。
- ID 是服务端生成的不透明字符串，前端提供的 ID 不代表获得授权。时间为 UTC ISO 8601。不向前端返回 Runtime Run ID、CLI Session ID、路径或凭据。
- 无会话或无权访问返回安全的 `404`；空白或超长消息为 `422`；同会话运行或阻塞为 `409`。无运行可停止时 `run_id=null`、`accepted=false`；停止受理不表示已退出。
- 新建会话生成默认标题，可用第一条用户消息更新。

## 5. SSE 协议与页面

发送接口使用 `fetch` POST，响应为 `text/event-stream`，不再套普通 JSON 包装。校验、首次保存失败时返回 HTTP 错误；SSE 建立后用事件报告后续失败。

每条事件 JSON 包含 `type`、`session_id`、`run_id`、`sequence`、`data`。`run_id` 为 Chat Run ID，序号按本轮发送顺序递增，事件名与 JSON 的 `type` 一致。

| 事件 | data 与处理方式 |
| --- | --- |
| `accepted` | `user_message_id`、`assistant_message_id`；本轮第一条事件，确认消息已保存，不表示 CLI 启动 |
| `started` | CLI 已启动，页面显示生成中；启动失败不发送它 |
| `output` | `text`、`truncated`；追加文本，或显示截断提示 |
| `usage` | 可选，使用上一节用量字段；未知值不显示为 0 |
| `error` | `code`、`message`；展示脱敏错误，保留已有回复 |
| `finished` | `status`、`saved`、`truncated`；正常保存后为 `saved=true`，保存失败仍要返回 `saved=false` |

```text
event: output
data: {"type":"output","session_id":"s1","run_id":"c1","sequence":3,"data":{"text":"我先查看会员规则。","truncated":false}}

```

末尾空行是事件分隔，不能省略。前端先流式解码 UTF-8，暂存半条记录，再识别空行、合并多行 `data`、解析 JSON。覆盖 CRLF、注释心跳、多个事件合包、中文跨字节分片和取消。解析失败或未收到 `finished` 就关闭时，保留已有内容，提示连接异常或状态未知，查询后端，不自动重发。

页面在现有工作台内提供会话列表、新建、消息区、输入、发送和停止。显示空状态、发送中、生成中、结束、失败、取消、断线、阻塞与截断。收到 `accepted` 确认临时消息；HTTP 错误或 `409` 保留输入；`finished.saved=true` 后重查历史。刷新和切换会话从后端读取，不依赖浏览器内存。

模型输出按安全文本或安全 Markdown 渲染，不执行 HTML、脚本。请求使用相对 `/api`；沿用 05 的 Vite、Nginx 路径，配置 SSE 逐段转发，检查缓冲、超时和关闭行为。

Compose 中的 Local 指后端容器内部，不是宿主机。README 分别写清本机 Mock、Compose Mock、真实 CLI 的安装与授权条件，不暗示能直接调用宿主机 Claude。Docker 插件沿用 06 的镜像、网络、权限、工作区限制，不新增 Docker Socket 挂载或自动放开网络。

## 6. 用量与费用

按适配器说明区分累计与增量，不把中间累计值和最终累计值相加。缓存与输入是否重叠也按协议处理。没有明确口径时留来源、标未知，不按数字猜测。Mock 标为测试来源，不算真实费用。

累计测试：依次返回 `1000/100`、`1300/220`，最终再返回 `1300/220`，本轮应存 `1300/220`，不是 `3600/540`。另做明确声明为增量的样例，验证求和。

CLI 返回实际费用，就保存数值、来源和币种；按配置估算时，保存价格来源、版本、币种及 `estimated`。缺少必要用量、价格、模型或计费依据，`cost=null`。订阅套餐没有单次价格时不虚构费用。本课不增加价格抓取、预算和自动路由。

## 7. 实施与验收

按顺序完成：迁移与基础查询 → Mock 后台执行 → SSE 与故障处理 → 前端和代理 → 用量。每步先检查，再进入下一步，不伪造 Runtime 事件绕过接口问题。

| 检查项 | 必须证明什么 |
| --- | --- |
| 迁移与 API | 独立空测试库可迁移；关系、排序、未知值可查询；404/422/409 正确；首次保存失败不启动 CLI |
| 正常主链 | `accepted` 先入队，再启动；关联正确 Runtime ID；多段回复与最终结果不重复，刷新一致 |
| 续聊 | Local 使用实际引用；区分启动前失败、已启动但缺引用、恢复失败、类型变化；Docker 不回退、不悄悄新开 |
| 同会话并发 | 两个请求只创建一组消息和 Run，另一个 409；最多一次 Runtime 提交，不同会话可分别运行 |
| 断线与缓冲 | accepted 后断线，后台仍读取并保存，只有一个 Runtime 读取者；输出与 SSE 队列都有上限，截断后仍读结束和用量 |
| SSE | “学”按 `E5 AD / A6` 分片，空行拆分、多行 data、心跳、CRLF、拆包合包均正确；无乱码、无重复 |
| 失败与停止 | 覆盖启动失败、执行失败、超时、用户取消、清理未确认，以及句柄延迟返回时的取消；结束不重复 |
| 保存失败 | 仅让最终事务失败，检查 `save_failed/saved=false`、阻止续聊、最多 3 次保存重试；无第二次 Runtime 提交 |
| 重启 | 遗留 pending/running 转 failed/service_interrupted，保留记录、不重跑；旧资源不明时保持 blocked |
| 用量与页面 | 累计、增量、未知值和测试来源正确；前端按锁文件构建，覆盖停止、断线、错误、刷新及安全渲染 |

用 Mock、可控屏障和独立数据库制造故障，不破坏真实数据库或进程。沿 Session → Chat Run → Runtime Run 核对两条 Message 和 Usage，缺失 CLI 引用保持空值。

手动演示新建、发送、刷新、Local 第二轮、慢输出停止，以及关页面后再查结果。本机代理和 Compose 分别检查是否逐段返回；没有依赖时报告未验证，不把静态检查当成端到端通过。

真实 CLI 仅在安装、授权、独立工作区及费用授权都具备时执行无破坏性检查。记录版本、环境、续聊、实际会话及用量来源；Mock 通过不代表真实 CLI 或 Docker 隔离通过。

完成后说明实际改动、迁移与启动方法、测试结果、未执行项和已知限制，区分本机与 Compose，以及网页断线与服务重启。本课不承诺多实例运行、持久任务恢复或跨环境续聊。
