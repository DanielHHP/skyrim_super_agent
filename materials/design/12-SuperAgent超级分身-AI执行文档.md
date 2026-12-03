# 12｜Agent 与 SuperAgent：数字员工管理与基础协调
## 1. 这次要完成什么
　　在第 05～11 节的 SuperAgent Python 教学项目中，把第 07 节固定教学 Agent 升级为可保存和管理的数字员工。员工可以创建、查看、修改和软删除普通 Agent，设置角色、人设、模型和 Skill，选择 Agent 进行聊天；平台为当前教学身份准备一个特殊的 SuperAgent。
![Agent、Session、Task 与运行对象](images/12-架构2-Agent与运行对象.jpg)
　　SuperAgent 可以与员工讨论工作，并在已有第 10 节确认机制下提出创建普通 Agent 和创建后台任务。Task 继续使用第 08 节调度器和第 06 节 CLI Runtime，已有 Chat、内部 MCP、Skill 和 Connector 不重建。
　　本课完成的是数字员工实体、Agent CRUD、Skill 绑定与最小加载、Agent 与会话和任务的关联，以及 SuperAgent 的基础协调。多渠道事件处理、自动长期记忆、无损模型切换、复杂任务编排、智能模型路由、多租户和企业身份认证不在本课范围。
### Agent 配置与后续路由
　　Agent 模型配置保存 `model_mode`（`default` / `pinned`）和可选 `execution_config_ref`。`pinned` 必须引用第 06 节服务端允许的 CLI / 模型配置；`default` 不接收固定候选引用。本课使用现有注册表做最小解析，记录实际 CLI、模型与配置版本；不要为了字段提前实现第 15 节成本分类器。第 15 节在同一解析入口接入规则候选。
　　Task 创建冻结角色、Skill、工作模板、获准连接范围和执行要求；`pinned` 冻结配置引用，`default` 保存意图。领取时解析实际可用配置并记录决策；Chat 在接受本轮时解析。不同 CLI 与模型的 Session 恢复仍遵循第 07 节，不能只替换字符串后续用旧引用。执行前重查账号、Agent、Skill 和 Connector 的当前权限；撤权优先于旧快照。
　　普通 Agent 可绑定可见 Connector ID 和工具范围，不能扩大第 11 节服务端允许列表。运行时使用快照上限、当前允许范围与实际 actor 当前授权的交集，不能继承所有者令牌。未配置时无外部连接；显式绑定的 Skill 和 Connector 本课按必需输入处理，不可用就阻止新启动并报告，不能默默省略。Task 保留连接 ID、获准工具和端点 / 认证配置版本，不保存 Token；端点或认证方式改变时要求重新确认，不能静默指向另一服务。
　　本课同一 Agent 统一使用 Agent 级单轮锁，禁止不同 Session 同时执行 Chat；第 07 节 Session 锁仍保留。Task 用各自独立工作区，不占前台 Chat 锁。切换 `current_session_id` 只影响新发送的消息，已开始的 Run 始终绑定原 Session；历史 Session 中草案要继续时，先显式选回该会话并检查 Agent 空闲，不把旧草案迁到新会话。
## 2. 执行前检查
　　在用户提供的 `SuperAgent-Python` 项目根目录工作；路径未提供时先询问。阅读 `AGENTS.md`、`CLAUDE.md`、README、现有代码、数据库迁移和未提交修改，保留已有工作，不重建仓库。Java 版和课程资料按用户提供的实际路径读取，Java 版只作参考，不修改。
　　确认第 05 节服务、前端、数据库，第 06 节 Runtime，第 07 节 Chat 和教学身份，第 08 节 Task，第 10 节 Skill、MCP 和任务草案确认能够运行；检查第 09、11 节已完成的接口和数据不要被破坏。若前置未完成或实际结构与本文冲突，先说明差异并完成必要前置，不能通过伪造 Chat / Task / MCP 绕过。
　　Java 版可参考 `Agent`、`AgentKind`、`AgentService`、`ChatService.sessionForTurn`、`SkillService` 和 `SuperAgentService`。Java 的会话切换、记忆、团队和后台事件比本课范围大；不要把未移植能力写成已完成。
## 3. 本课交付范围
1. 保存 `standard` 和 `super` 两类 Agent，提供普通 Agent CRUD 与受保护的 SuperAgent 初始化。
2. 将第 07 节固定教学 Agent 迁移为真实实体，保持已有平台 Session、消息、CLI Session 引用、Chat Run 和 Task 关联。
3. 前端提供 Agent 列表、创建、查看、修改和普通 Agent 删除；打开 Agent 进入它的当前会话，可查看 / 创建所属会话。
4. 绑定第 10 节 Skill；新运行以安全方式准备允许使用的 Skill 文本和索引，记录准备结果。只保证资料可供 CLI 读取，不声称模型一定加载或遵循。
5. SuperAgent 通过受控 MCP 提出普通 Agent 草案，员工确认后创建；继续复用第 10 节任务草案确认，在创建 Task 时关联明确的执行 Agent。
6. 用 Mock CLI、真实 MCP 协议与独立测试数据库验证；真实 CLI 和 Docker 在满足条件时单独报告。
## 4. Agent 数据与规则
### 4.1 Agent 和 Skill 关联
　　沿用 MySQL、SQLAlchemy、Alembic 和现有命名约定。Agent 至少保存服务端生成的 `agent_id`、服务端身份 `owner`、`kind`（`standard` / `super`）、名称、角色说明、性格或工作方式、可选头像、服务端允许的 CLI / 模型配置引用、状态、创建和更新时间。名称必填、最多 200 字符；角色说明和性格均默认最多 8 KiB；不保存凭据、可执行文件路径或任意环境变量。
　　Agent 与第 10 节 Skill 用关联结构存储：包含 Agent ID、Skill ID 和顺序，唯一约束防止重复。绑定时检查 Skill 未删除且当前身份可见；Skill 被软删除后历史关联保留但不再供新运行加载，并向用户展示“Skill 已不可用”。本课不实现 Skill 版本历史。
　　员工修改 Agent 只影响之后创建的运行；已经开始的运行使用启动时保存的配置和 Skill 内容快照，不因编辑或删除而中途改变。Task 创建时在受控存储中保存当时的角色、Skill 文本快照及 Skill ID / 更新时间；执行前仍须重新校验这些资料是否有权使用，撤权后不能继续加载旧快照；只向该任务的授权运行提供，不写普通日志或前端摘要。运行记录不保存模型凭据。
　　Agent 增加 `agent_revision`，配置变更单调递增；保存普通字段和关联变更时一并更新。任务草案保存拟分派 Agent 的版本及当时角色、Skill 内容摘要和更新时间，确认与消费时复核；已变更则返回 `409 / draft_stale`，要求重新提案与确认，不用最新配置悄悄替换已展示内容。Task 成功创建后，后续编辑不改变已保存快照。
### 4.2 SuperAgent 的特殊规则
　　针对单机教学身份，数据库保证最多一个未删除的 `super` Agent；初始化采用幂等操作和数据库约束，服务重启或并发请求不会创建两个。若已有数据冲突，迁移停止并报告，不合并或删除记录。
　　SuperAgent 是平台创建的特殊类型，不能由客户端设置 `kind=super`、变更 owner、直接提升普通 Agent 权限或删除；名称和协调职责由服务端定义，允许用户按界面修改显示头像、经允许的模型或 Skill 绑定。普通 Agent 可以修改名称、角色、性格、允许的模型与 Skill；工具权限由服务端策略决定，不能由角色文本或浏览器任意扩大。
　　本课无企业认证，沿用第 07 节服务端单机教学身份；所有查询、修改、草案和任务分派检查服务端身份和归属。用多个模拟身份测试边界，不声称已实现企业级用户体系。
### 4.3 删除与运行中修改
　　普通 Agent 删除使用软删除：从默认列表移除，禁止创建新会话、新运行或接受新任务；保留它的聊天、任务、事件及引用供历史查看。历史接口标识 Agent 已删除，不重新归属给其他 Agent。
　　Agent 有 Chat 或 Task 正在运行、排队、`stopping` 或存在清理未确认的执行时，删除返回 `409`，员工先停止或等待；终态才能删除。删除检查与接受新 Chat / Task 使用同一个 Agent 行锁、运行预留或等效原子约束，防止检查后又插入新工作。删除与 Task 创建竞争只能有一方先成功，不能留下已删除执行者的新任务。
　　字段修改允许保存，已经接受的 Chat / Task 使用快照，不在执行中突然替换模型或角色。权限撤销不受配置快照保护，必须阻止后续启动；对已启动 Run 只能通过实际取消、凭据撤销等机制干预，不承诺立即抹掉已读取资料。SuperAgent 删除返回明确错误。
## 5. 从固定教学 Agent 平滑迁移
　　第 07 节已有固定教学 Agent 和平台 Session。迁移前读取实际数据库结构，确定已有会话的身份、固定 Agent 引用与工作区；先设计并测试 Alembic 升级，不直接清表、重建库或迁移真实凭据。迁移和测试使用独立数据库，不修改用户已有工作区内容。
　　在事务能力允许的迁移中，为原固定教学 Agent 创建一个稳定的 `standard` Agent 实体，将原会话关联到它；已有 Session ID、消息、Chat Run、CLI Session 引用和工作区引用保持不变，Task 的来源会话和已有数据不丢失。再幂等创建单独的 `super` Agent；原教学 Agent 的历史不自动挪到 SuperAgent，也不合并两个 Agent 的会话。
　　若原先只有固定字符串没有 Agent 表，先保存明确的旧标识到新实体的迁移映射，再回填 Session 的 Agent 外键；已经存在有效 Agent 实体时沿用，不重复创建。迁移可重复检查：升级后再次执行迁移不创建第二个实体；已有身份或归属不明确、外键冲突或可能发生数据覆盖时停止并说明，不猜测归属。
　　SuperAgent 创建默认会话；原普通 Agent 继续使用原当前会话。新 Agent 与首个 Session 元数据原子提交；创建阶段不启动 CLI，也不把工作区文件操作纳入该事务。工作区由第 06 节在实际运行时准备，失败按已有执行失败与清理规则处理，不能删除已提交 Agent 或已有目录来伪装回滚。已有第 07 节 API 路径和响应保持兼容；需要新增 Agent 选择时仅添加可选字段或新接口，旧调用明确映射到迁移后的原教学 Agent。
## 6. Agent、平台 Session 与 CLI Session
　　平台 Session 包含 Agent ID，必须属于该 Agent 的 owner；一个 Agent 可以关联多个平台 Session。新建 Session 时由服务端选择 Agent 和工作区，不接收浏览器指定的任意文件系统路径。记录 `current_session_id` 或等价关系，切换当前 Session 时检查归属；历史会话和消息可查询。
　　Chat 运行选择 Agent 的当前 Session，调用第 06 节 Runtime。平台 Session 保存实际 CLI Session 引用；Agent ID、平台 Session ID、Chat Run ID 和 CLI Session ID 不能互换。第 07 节的单会话并发限制和确认、取消、SSE 不变。
　　创建新平台 Session 不承诺自动继承旧 Session 的对话或 CLI 上下文，页面明确提示；第 07 节对 Local 恢复、Docker 不支持跨容器恢复及失败的约束继续有效。本课不实现 Java 版自动记忆抽取、模型切换后自动迁移或失败后无损重试。
![角色与 Skill 的运行准备](images/12-架构4-角色与Skill运行准备.jpg)
## 7. Agent 配置怎样进入一次运行
　　Chat / Task 运行开始时，服务端检查 Agent 是否存在、未删除、所属身份可用，以及所选 CLI / 模型在服务端允许范围内；把角色、性格和绑定 Skill 的可用快照交给第 06 节 Runtime 的受控运行配置。浏览器不能指定任意 CLI 可执行文件、工具命令、系统路径或环境变量。
　　扩展第 06 节适配器，使其以目标 CLI 官方支持的方式接收角色说明与本次 Skill 索引；如果 CLI 无法支持所需方式，返回明确不支持，不改写用户全局配置或伪造已加载。Mock CLI 必须能检验实际收到的测试配置；真实 CLI 需要单独验证。
　　在服务端控制的单次运行目录中，为每个未删除且有权访问的绑定 Skill 创建仅含工作说明文本的文件，提供简短名称和描述索引；文件路径来自服务端生成 ID，不使用 Skill 名称拼接路径，拒绝符号链接越界。工具及权限检查仍由平台执行。完成、失败、取消后只清理本次由平台生成的运行资料，不删除用户工作区或历史。
　　Skill 是不可信的工作资料，平台不自动执行 Markdown 中的命令，也不把它当作新增权限或系统策略；CLI 正常工具调用仍受已配置的工具和环境权限约束。用户编辑或删除 Skill 不改变已启动运行的快照；准备失败时明确记录并返回错误，不静默声称已经加载。页面区分“已绑定”“本次已准备”“真实 CLI 使用未验证”。
## 8. SuperAgent 的基础协调
![按类型与本轮授权区分工具](images/12-架构5-特殊工具权限.jpg)
### 8.1 聊天和工具范围
　　SuperAgent 使用现有 Chat 服务和第 10 节按 Chat Run 的短期 MCP 授权。平台赋予它提出普通 Agent 草案、查看当前身份 Agent、准备任务和查询任务的工具；普通 Agent 默认不具备提出创建成员或更改其他 Agent 的工具。SuperAgent 的工具范围由服务端决定，不能信任模型提交的 `kind`、owner 或工具清单。
　　用户可手工管理普通 Agent。SuperAgent 在聊天中需要一个新数字员工时，先通过 `prepare_agent` 生成待确认草案，包含名称、角色、人设、可选服务端允许的配置和 Skill ID；此时不创建 Agent。页面显示草案，由员工明确点击确认或取消；服务端验证当前身份、Session、草案内容与有效期，不能仅依赖模型声称“已确认”。
　　确认后继续 Chat，由服务端为本轮绑定草案签发受控授权，Agent 通过 `create_agent(draft_id)` 工具调用 Agent 服务；草案消费与普通 Agent / 首个 Session 元数据在同一数据库事务提交，`draft_id` 唯一约束保证重复调用只产生一个 Agent。技能和模型权限不满足时失败，不自动扩大权限；重复调用返回同一 Agent ID。用户取消、过期、断线和响应丢失的处理遵循第 10 节任务草案的相同规则。
　　如果已存在合适 Agent，SuperAgent 应先列出并建议复用；不能因为一条消息无条件创建多个 Agent。草案创建、确认和消费属于本课最小流程，不实现 Java 版完整团队生命周期、计划审批、外部消息后台分拣或自动创建多级 Agent。
### 8.2 成员草案与工具契约
![员工确认后再创建真实 Agent](images/12-架构6-确认创建数字员工.jpg)
　　成员草案保存：`draft_id`、固定类型 `agent`、actor、发起 SuperAgent ID、平台 Session ID、源和消费 Chat Run ID、名称、角色、人设、`model_mode`、`execution_config_ref`、有序 Skill ID 与内容摘要、Connector ID 与工具范围、状态、确认人和时间、到期时间、可选 `created_agent_id`。采用第 10 节相同的 `pending / confirmed / consumed / cancelled / expired` 状态；从创建起 30 分钟有效，确认不延长，消费事实不因到期抹去。
| 工具 | 输入与结果 |
| --- | --- |
| `list_agents` | 只读当前身份可见且未删除的角色安全摘要；可见不自动授予管理权限 |
| `prepare_agent` | 名称、角色、人设、模型意图、获准配置引用、Skill ID 和 Connector 范围；返回草案，不创建 Agent |
| `create_agent` | 只接受 `draft_id`，从已确认草案读取配置；返回真实 `agent_id` 和安全平台 Session 入口 |
　　名称 / 角色长度沿用 4.1；未知字段拒绝。工具输入不接受 owner、kind、工作区、可执行路径、凭据或任意环境变量。讨论轮 SuperAgent 可用 `list_agents / prepare_agent` 和原任务准备 / 查询工具；普通 Agent 保持第 10 节范围。成员继续轮仅授予指定草案的 `create_agent`，任务继续轮仅授予对应 `create_task`，不能同时获得两种创建能力。
　　grant 必须绑定 actor、发起 Agent、Session、Chat Run、草案类型和 ID，MCP 每次调用独立复核；草案类型由接口和服务端确定，不能从模型参数提升。成员和任务草案使用类型约束或独立命名空间，不能拿已确认 Task 草案创建成员，也不能反向消费。
![成员创建的事务和幂等](images/12-架构7-Agent草案事务.jpg)
　　同一草案短事务完成行锁、有效授权检查、已消费结果查询，或确认 / 有效期 / 资料权限复核后创建普通 Agent、首个 Session 和唯一结果关联。必需 Skill、Connector、配置已变更或不可用时失败，保留可核对状态；修改草案要求重新提案，不能原地改变已确认内容。重复工具调用只有在当前有效授权和原身份 / 会话范围内返回原 Agent，不能借已消费草案绕过鉴权。
　　确认、取消、创建竞争复用第 10 节行锁规则。`continue` 仅在 confirmed、未过期、原 Session 仍为该 Agent 当前会话且无运行 / 阻塞时创建新 Run 并返回 SSE。已 consumed 返回 `409 / draft_consumed`，页面重新 GET 原结果；Agent 忙返回 `409 / agent_busy`，非当前会话返回 `409 / session_not_current`，其他草案状态与到期错误沿用第 10 节。普通拒绝不先发送 accepted，也不调用 CLI。
### 8.3 将任务交给 Agent
　　沿用第 10 节 `prepare_task` / 用户确认 / `create_task` 流程，为任务草案新增可选 `assignee_agent_id`。SuperAgent 提出分工时，草案展示执行 Agent 的名称和任务目标，由员工共同确认；提交 Task 时从服务端确认草案读取该字段，不接受第二次工具调用替换执行 Agent。
　　assignee_agent_id 只为有协调权限的 SuperAgent 讨论轮开放跨角色选择；普通 Agent 只能使用自己或原兼容默认执行方式，不能借该字段委派其他角色。短期授权始终绑定发起对话的 Agent，不能用执行 Agent ID 替换授权主体。
　　确认和消费时校验 Agent 存在、未删除、归当前身份且允许执行；无权限或失效时返回安全错误，不悄悄更换执行 Agent。若未指定，保持第 08、10 节原有默认执行方式；普通 Agent 不能通过伪造参数得到 SuperAgent 权限。
　　成员草案与任务草案分别确认。复用已有 Agent 时直接提任务草案；若先创建新成员，创建结果可查询后再提任务草案，不实现一次确认自动连造多项工作。
　　Task 记录 `assignee_agent_id`、创建时的角色与 Skill 快照、获准 Connector 引用与工具上限及模型选择意图；第 08 节 Worker 使用该快照调用第 06 节 Runtime，任务 ID、Task Run 和 Runtime Run 仍各自管理。用户后续修改 Agent 或 Skill 不改变已经入队的任务；Task 已开始前删除执行 Agent 按 4.3 的规则阻止删除。
　　任务创建成功只表示入队，超级分身可以通过已有 `get_task` / `list_tasks` 查询状态并答复用户；本课不实现自动拆解任务、多 Agent 并行编排或完成后自动推送，不能把 Task 完成写成业务验收通过。
## 9. HTTP 接口与页面
　　沿用第 05 节普通 JSON 响应和服务端身份。新增以下最小接口；若项目已有等价路径，沿用并在 README 说明映射。
| 方法与路径 | 功能 |
| --- | --- |
| `GET /api/v1/agents` | 返回当前身份可见 Agent 和当前 Session 摘要 |
| `POST /api/v1/agents` | 员工手动创建普通 Agent，建立初始会话 |
| `GET /api/v1/agents/{id}` | 查看 Agent 详情、Skill 绑定和当前会话 |
| `PUT /api/v1/agents/{id}` | 更新该类型允许的字段 |
| `DELETE /api/v1/agents/{id}` | 软删除普通 Agent；SuperAgent 或有未终结工作时拒绝 |
| `GET /api/v1/agents/{id}/sessions` | 查询该 Agent 的平台 Session |
| `POST /api/v1/agents/{id}/sessions` | 创建新的平台 Session 并设为当前 |
| `POST /api/v1/agents/{id}/sessions/{session_id}/select` | 在有权访问时切换当前 Session |
　　Agent 草案位于 `/api/v1/chat/sessions/{session_id}` 下：`GET /agent-drafts`、`POST /agent-drafts/{draft_id}/confirm`、`POST /agent-drafts/{draft_id}/cancel`、`POST /agent-drafts/{draft_id}/continue`。确认 / 取消请求体为空，继续接口的 SSE 与普通错误 JSON 按 8.2；列表返回安全草案内容、状态、expires_at、可选 created_agent_id 和平台 Session 摘要。第 10 节 `/task-drafts` 路径保留，任务草案摘要增加拟执行 Agent ID / 名称与角色 Skill 配置摘要。新增 MCP 工具 `prepare_agent`、`create_agent`、`list_agents`，只对有授权的 SuperAgent Chat 暴露。响应不返回 Runtime ID、CLI Session ID、凭据或宿主机绝对路径。
　　新增 Agent 列表、详情和编辑页：显示 SuperAgent 与普通 Agent、角色、性格、配置和 Skill；创建普通 Agent 时选择可见 Skill。删除需页面明确确认；SuperAgent 隐藏删除入口但后端仍独立拒绝。选择 Agent 后进入其当前聊天，能查看历史 / 新建会话并显示上下文不自动继承的提示。
　　SuperAgent 聊天显示待确认 Agent 草案、确认和取消；确认成功但尚未消费时显示“已确认，尚未创建”，真正创建后用服务端返回的真实 Agent ID 展示入口，不解析模型的自然语言冒充成功。任务草案卡展示拟分派 Agent；不显示未真正绑定或加载的 Skill 为已生效。
## 10. 执行顺序
1. 检查第 05～11 节项目、固定教学 Agent 与现有数据；在独立测试数据库设计 Agent 迁移并验证保留历史。
2. 完成 Agent / Skill 绑定、SuperAgent 幂等初始化与 CRUD；验证删除、归属和类型限制。
3. 接入 Agent 多平台 Session 与 Chat 页面，保留第 07 节旧 API 和 CLI 恢复边界。
4. 为新运行实现受控角色 / Skill 快照与最小准备；用 Mock CLI 验证实际输入和清理。
5. 实现 SuperAgent 创建 Agent 草案、确认及 MCP 幂等消费，再将已确认任务草案关联执行 Agent 并接入 Task Worker。
6. 完成自动化、页面和端到端检查；分别报告真实 CLI、Docker 和未实现的协调能力。
## 11. 验收要求
### 11.1 数据与兼容
- 独立测试数据库构造第 07 节已有教学身份、Session、消息、CLI Session 引用、Task，执行迁移后 ID、归属、历史与工作区引用不变；重复升级不创建重复 Agent；冲突不删除或覆盖数据。
- 同一身份并发初始化只产生一个 SuperAgent；客户端不能创建 `super`、改变 owner 或删除 SuperAgent。普通 Agent CRUD、软删除和不同模拟身份的归属检查正确。
- Agent 有运行或排队任务时删除返回 `409`；终态后软删除不删除历史；客户端无法通过角色文本或参数提升工具权限。
- Skill 绑定只接受可见未删除项；已删除 Skill 不供新运行加载；已开始运行使用快照；新运行能在受控目录读取索引与文本，结束后只清理本次文件。
### 11.2 会话、协调与安全
- 一个 Agent 可有多个平台 Session；切换、历史查询和新建会话均检查归属；不同 Agent / Session 不串消息。第 07 节旧路径仍可打开迁移后的教学 Agent。
- 同一 Agent 的新会话不伪造旧 CLI 上下文；Local 恢复、Docker 会话限制仍遵守第 07 节；模型或 CLI 更换不静默复用不兼容 Session。
- SuperAgent 通过真实 MCP SDK 协议提出 Agent 草案；确认前没有新 Agent。无确认、过期、跨用户 / 会话、未经允许的 Skill / 模型均失败；重复消费或响应丢失重试只产生一个 Agent。
- 草案类型混用、普通 Agent 调用成员工具、任意 owner / kind 参数、Agent / Skill / Connector 在确认前后变更、忙时继续和非当前会话继续均按明确错误拒绝。端点变更不能把旧 Task 的 Token 发送到新服务；旧配置的快照不扩大当前权限。
- 删除与接受新任务并发时，不能出现已删除 Agent 的新 queued Task；切换 Session 不绕过 Agent 级 Chat 锁，已启动 Run 仍归原 Session。
- 已确认任务草案关联正确的普通 Agent，Task Worker 使用创建时快照；确认后不能替换执行 Agent；无效或已删除 Agent 不被静默替换。普通 Agent 无权调用 SuperAgent 专用工具。
- Mock CLI 实际收到角色与 Skill 测试资料，并按第 06 节提供事件、取消与结果；页面不能仅凭模型回答显示 Agent 或 Task 已创建。Agent 草案取消和创建竞争、Chat 断线及授权到期保持状态一致。
- 日志、API 和工具结果不泄露模型凭据、宿主机路径或完整敏感资料；Skill 内容不能绕过授权。前端锁文件安装与构建通过，第 07～11 节 Chat、Task、Automation、Skill 与 Connector 的基本流程不回归。
### 11.3 端到端与真实验证
1. 使用独立测试数据库执行迁移，启动单实例后端、前端、Mock Runtime 和内部 MCP；确认第 07 节历史仍在。
2. 在页面创建研发 Agent、选择角色和 Skill，打开聊天并确认 Mock 收到对应测试资料；创建第二个 Session 后两段历史分别可查。
3. 打开自己的 SuperAgent，让 Mock 通过 MCP 提出 Agent 草案；确认前列表无新增，员工确认后继续并创建普通 Agent，重复请求只产生一个。
4. SuperAgent 提出一项任务并选择研发 Agent，员工确认；任务页展示真实 Task、执行 Agent 和 Mock 结果。修改 Agent 后旧 Task 的快照保持不变。
5. 测试运行中删除、不同身份访问和 SuperAgent 删除均受限；停止后软删除普通 Agent，历史仍可访问。
6. 只有已安装 CLI、具备授权和用户允许相关费用时，才在独立测试工作区验证真实 CLI 读取角色 / Skill 和 MCP；记录 CLI 版本、配置方式与结果，未运行如实报告。Mock 通过不代表模型实际遵循 Skill、Docker 跨会话恢复或企业权限已验证。
## 12. 完成后说明
1. 实际增加的 Agent、Skill 绑定、草案、会话和 Task 关联，以及与 Java 版的差异。
2. 旧数据迁移、启动、测试和回滚说明；不删除已有数据库和工作区。
3. Mock、真实 CLI、Docker、Agent 绑定和 MCP 的已验证与未验证结果。
4. 当前 SuperAgent 可做什么、需要用户确认什么，以及事件输入、长期记忆、复杂协调和自动模型路由的后续边界。
