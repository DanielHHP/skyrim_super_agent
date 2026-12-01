# 09｜实现 Automation：定时创建任务

## 1. 要完成什么

在 05～08 已有项目中增加 Automation。员工保存目标、验收要求、输入模板和时间规则；到点后创建普通 Task，继续由第 08 节排队执行。从 Automation 历史进入 Task 查看过程与结果。

![Automation 与任务](images/09-架构1-组件与任务.jpg)

本课支持一次性和五段 Cron、时间预览、创建编辑、启停、触发历史、重叠跳过和中断核查。使用单后端实例、单进程，默认 Mock CLI + Local。Automation 不直接启动 CLI，不新建 Worker 或任务队列。

不增加删除、立即执行、API/Webhook 触发、IM 通知、多实例、自动重试已执行 Task、真实企业认证和模型路由。不接真实企业数据源，定时规则不代表获得了数据权限。

执行前在用户提供的 `SuperAgent-Python` 根目录阅读 `AGENTS.md`、`CLAUDE.md`、README、代码和未提交修改。未提供路径先询问，保留已有工作。检查 05 的 Web、MySQL、Alembic，06 Runtime，07 开发身份，08 Task 创建、调度与查询，确认 Mock Task 能运行。缺失或冲突先解决，不用直接启动 CLI、伪造 Task 绕过。参考资料只读，路径由用户提供。

沿用服务端身份、Agent、模型、权限和工作区配置，不接收浏览器指定的 owner、程序、宿主路径、环境变量、模型凭据或挂载参数。后续第 12 节按所选 Agent 创建任务快照，第 14 节增加责任人与项目权限检查，第 15 节在任务领取时检查额度。

## 2. 数据与限制

使用已有 MySQL、SQLAlchemy、Alembic，新增迁移、索引和约束。时间点存 UTC，时区存 IANA 名称；ID 和身份由服务端产生。

| 数据 | 要求 |
| --- | --- |
| Automation | ID、身份、name、goal、acceptance_criteria、可选 input_template_id、revision、type、timezone、run_at 或 cron、enabled、next_run_at、overlap_policy、创建和更新时间 |
| Automation Run | ID、Automation ID、scheduled_at、fired_at、result、可选 task_id、reason、本次 revision 及目标/验收/模板快照；另留 overlap_resolved_at、resolved_by、resolution_note |
| 唯一约束 | `(automation_id, scheduled_at)`，同一计划点只处理一次 |

`Automation Run` 记录触发决定，`Task Run` 记录任务执行，ID 不混用。触发结果只用 `created/skipped`：前者关联新 Task，后者没有新 Task，并说明原因。原结果、Task 关联和快照不覆盖；仅核查字段允许按第 6 节补写。

配置限制：name 非空，最多 200 字符；goal 必填，goal 和 acceptance_criteria 各最多 32 KiB，验收可空。模板只能来自 08 的允许列表；触发时模板失效则整笔事务回滚，不换空目录继续执行。

创建默认启用，`revision` 从 1 开始。成功的人工编辑、启停状态实际变化时递增；预览不递增。重复 enable/disable 返回现状，不再次改版本或推进时间。调度器正常更新下一次时间不算人工编辑。

固定 `overlap_policy=skip`，漏触发最多补处理一次。计划修改不改旧 Task 和历史；编辑或停用也不取消已创建任务。

## 3. 时间规则与预览

### 一次性

`type=once`，请求传带 UTC 偏移的 ISO 8601 `run_at` 和 IANA `timezone`。创建或重新设时间时必须在未来；核对偏移确实符合该时区在该时刻的偏移，拒绝错误或不存在的本地时间。存 UTC，页面按所选时区展示。

### 循环

`type=recurring`，只收五段：分钟、小时、日期、月份、星期。支持标准数值、`*`、列表、范围和步长；周日为 0 或 7。日期与星期都受限时采用 OR，任一为 `*` 则由另一字段决定。不接收秒、年份或非标准扩展。固定库版本，五年内找不到下次时间就拒绝保存。

循环按 UTC 分钟时间线匹配当地 Cron 字段：夏令时跳过的当地分钟不触发；回拨出现两次的当地分钟，对应两个不同 UTC 计划点，分别处理，仍受重叠规则限制。不要假设库默认行为符合这条规则，必须测试或补齐。

预览最多返回 3 个有效计划点，每项有 `utc/local`，同时带时区。页面说明夏令时规则。计算使用可注入的服务端时钟，不依赖服务器本地时区或修改系统时间。

| 操作 | 怎样处理 next_run_at |
| --- | --- |
| 创建、改时间规则、启用循环计划 | 从当前时刻严格向后计算，不补编辑前或停用期间的时间 |
| 停用 | 置 null，保留配置和历史 |
| 只改名称、目标、验收或模板 | 保留已有值，不跳过已到期计划点 |
| 重新启用一次性计划 | 已过期或已处理就拒绝，先设置新的未来时间 |

## 4. 到点怎样创建 Task

Automation 扫描器与 Task 调度器分开：前者创建 Task，后者领取执行。默认每 30 秒扫描一次，可配置；启动后立即扫一次，关闭时停止。只查启用且 `next_run_at <= now` 的计划，按时间和 ID 排序，限制每批数量。一项失败不阻塞其他项，下轮继续。

![触发事务](images/09-架构5-触发事务.jpg)

一次扫描固定当前 UTC `now`。每个到期项按以下短事务处理：

1. 重新读取并锁定 Automation，检查仍启用、仍到期。原 `next_run_at` 作为本次 `scheduled_at`。
2. 检查这个唯一计划点是否已处理，数据库唯一约束防止重复写入。
3. 查最后一次实际创建的 Task，按第 5 节决定创建还是跳过。不能拿最近 skipped 的空 task_id 代替旧任务。
4. 创建时调用 08 TaskService，在当前事务内写普通 `queued` Task；复制当前目标、验收、模板和配置版本，保存 `created` 及 task_id。跳过则写 `skipped` 与原因，不创建 Task。
5. 一次性处理后停用并清空 next_run_at；循环计算扫描 `now` 之后的第一个有效时间。一起提交。
6. 提交成功后唤醒 Task 调度器；通知丢失由 08 的周期扫描补上。

**触发记录、Task 和 next_run_at 必须同事务提交或回滚。** TaskService 接受调用方数据库事务，保留 08 的校验规则，只写入队记录，不自行提交、不启动 Runtime。若当前 TaskService 不支持，先调整事务边界并测试，不能分别提交。

任一步失败：不留 Task、不留半条触发记录、不推进时间，记脱敏错误，下次重试原计划点。事务里不调用模型、CLI 或其他耗时外部操作。这里保证数据库同一计划点不重复入队，不承诺外部操作恰好执行一次。

### 停机错过多次

每次仍取保存的最早未处理 next_run_at 为 scheduled_at，只创建或跳过一次。下一次从扫描 now 严格向后计算，不逐一补齐旧日程。

例：周一 09:00 未处理，周三 10:00 恢复。scheduled_at 为周一 09:00，fired_at 为周三实际处理时间，下次为周四 09:00。这不表示三天数据均已处理。

## 5. 上次没结束，以及编辑和停用

![重叠与核查](images/09-架构6-重叠与解除.jpg)

| 最后实际创建的 Task | 本次到期处理 |
| --- | --- |
| queued / running，含停止中 | skipped，保留原因，不新建 Task |
| interrupted 且该次未核查解除 | skipped，显示旧 Task 和阻塞原因 |
| interrupted 且该次已按第 6 节解除 | 不再因这条旧运行阻塞，仍核对当前实际任务 |
| succeeded / failed / cancelled | 可创建新 Task |

跳过记录不覆盖上次实际创建的 Task 引用，不复用旧工作区。编辑、启停、触发和核查解除锁定同一配置，明确提交顺序：

- 停用先提交：扫描重查后不创建。
- 触发先提交：保留已入队 Task，停用只影响未来；停止任务去 Task 页面。
- 编辑与触发：本次按事务读取的配置生成快照，历史和 Task 保持一致。

进程内锁不能代替上述数据库事务，也不能据此声称支持多实例。

## 6. 中断后怎样解除阻塞

接口：`POST /api/v1/automations/{id}/runs/{run_id}/resolve-overlap`。run_id 是关联旧 Task 的 **created AutomationRun ID**，不是 TaskRun，也不是后来的 skipped 记录。

请求必须有 `confirmed_stopped=true`、非空 `resolution_note`，说明去空白后为 1～2000 字符。仅计划所有者操作，身份来自服务端。配置或记录不存在、不可访问返回 `404`；参数无效为 `422`；记录不属此计划、无 Task、Task 非 interrupted 为安全 `409`。服务端仍明确看到资源运行或停止中，也拒绝。

无法自动确认资源状态时，允许所有者提交人工核查说明，页面明确这是责任确认，不是系统自动证明清理完成。普通 running/stopping 必须走 Task 停止流程，不能用此接口放行。

在锁定配置和原 created 记录的短事务里，重新检查所有权、关联状态与是否已解除，写 `overlap_resolved_at/resolved_by/resolution_note`。不在事务里做远程进程探测。重复请求返回第一次结果，不覆盖确认人、时间或说明；状态有变化则重新校验。

解除只影响这条中断记录的重叠判断：不改旧 Task 状态或结果、不创建 Task、不补跑 skipped、不改 next_run_at。下个到期点仍按正常规则检查，不能因存在一条解除记录而忽略其他运行。

## 7. HTTP 接口与字段

沿用 05 的 JSON 包装、request ID、状态码和相对 `/api`。只操作当前身份可访问的数据。已有等价接口可用，但说明映射并保持前后端一致。

| 方法与路径 | 作用 |
| --- | --- |
| `POST /api/v1/automations` | 创建，默认启用 |
| `GET /api/v1/automations` | 配置列表 |
| `GET /api/v1/automations/{id}` | 配置、最多 3 次预览、最近触发记录 |
| `PUT /api/v1/automations/{id}` | 完整编辑名称、工作模板或时间规则 |
| `POST /api/v1/automations/{id}/enable` | 启用，按时间规则计算下一次 |
| `POST /api/v1/automations/{id}/disable` | 停用，next_run_at 置 null |
| `POST /api/v1/automations/preview` | 仅校验和预览，不保存 |
| `GET /api/v1/automations/{id}/runs` | 稳定分页查询触发历史 |
| `POST /api/v1/automations/{id}/runs/{run_id}/resolve-overlap` | 核查特定中断记录后解除阻塞 |

创建与完整编辑接收 `name/goal/acceptance_criteria/input_template_id/type/timezone`，模板可选；once 带 run_at，recurring 带 cron。enabled 由启停操作处理，不能从编辑请求接收 owner、next_run_at、状态或 Task ID。预览只接收规则字段。

普通响应 data：

| 内容 | 字段 |
| --- | --- |
| 配置 | automation_id、name、goal、acceptance_criteria、input_template_id、revision、type、timezone、run_at、cron、enabled、next_run_at、overlap_policy、created_at、updated_at |
| 列表 | automations 数组；分页时保持稳定游标 |
| 预览 | timezone、upcoming；每项含 utc、local |
| 历史 | runs、next_cursor；每条含 run_id、scheduled_at、fired_at、result、task_id、reason、revision、当时目标/验收/模板快照，以及 overlap_resolved_at、resolved_by、resolution_note |
| 解除 | 更新后的该条触发记录 |

时间为 UTC ISO 8601 或 null，未解除字段为空。分页默认 20 条、最多 100，按列表既定顺序和触发计划时间、ID 稳定排序；非法游标 `422`。不存在、越权、来源不可见为 `404`；Cron、时区、一次性时间和格式错误为 `422`。数据库不可用返回既有服务错误，不返回目标正文、环境变量、凭据或连接信息。关联 Task 不存在就显示未知，不伪造状态。

## 8. 页面与实施顺序

提供列表、创建/编辑、详情，保存前可预览。页面显示时区、UTC 对应时刻、启用状态、下一次时间，以及“错过最多补一次，上次未结束则跳过”。停用或编辑时提示：已创建 Task 不会取消或修改。

历史显示计划与实际处理时间、created/skipped、原因、关联 Task 及其当前状态，跳转复用 08 Task 详情。created 只表示入队，不等于执行成功或验收通过。

中断时显示旧 Task 与核查说明入口，必须确认停止并填写说明；解除后展示处理人、时间和说明。普通运行中不显示可解除操作，后端仍独立校验。不把人工确认画成自动清理。

处理加载、空状态、输入错误、保存失败和重试；安全渲染文本或 Markdown，沿用 Vite、Nginx。

顺序：检查 TaskService 事务能力 → 数据迁移和配置接口 → 时间计算与预览 → 扫描和同事务入队 → 重叠、核查与竞争处理 → 页面及测试。每步验证后再继续。

## 9. 验收

使用独立测试 MySQL、工作区、Mock 和可控时钟，不依赖真实等待或调整系统时间。

| 测试 | 必须检查 |
| --- | --- |
| 数据与接口 | 迁移、分页、身份范围和错误正确；版本递增，重复启停不改版本或日程；模板引用及快照正确 |
| 时间 | 一次性过去/未来、偏移校验、每日/每周 Cron、日期星期 OR、五年无结果、上海与 UTC；至少一个夏令时地区的跳过与回拨 |
| 编辑启停 | 停用不触发，重新启用不补停用期；过期或已处理 once 先改时间；只改名称或模板不跳过已到期点 |
| 入队 | 到点只建普通 queued Task，目标、验收、模板复制准确，经 08 调度执行，不直调 CLI |
| 重复与回滚 | 同一计划点多次扫描只处理一次；分别注入 Task、触发记录、下一次时间写入失败，全部回滚，下轮可重试 |
| 漏触发与重叠 | 错过多次只补处理一次；检查最后实际 Task，queued/running、停止中、未解除 interrupted 均跳过；不被 skipped 空引用误导 |
| 中断核查 | 越权、错误记录、普通运行、缺确认或说明均拒绝；可解除 interrupted，重复不覆盖第一次；旧状态、skipped 和 next_run_at 不变，下次才可触发 |
| 竞争 | 用屏障安排编辑、停用、触发、解除的提交顺序，结果符合规则；Task 与历史快照一致 |
| 页面 | 按锁文件构建；创建、编辑、预览、启停、历史、跳转、核查和安全展示正确 |

手动演示未来一次性到点创建 Task 并查看 Mock 结果；再用测试时钟演示循环、错过多天、重叠跳过与中断解除。编辑停用后检查旧任务和历史仍在，反复扫描不增加任务。没有 MySQL、浏览器、Compose 等条件时报告未验证；Mock 不代表企业数据源或外部通知已接通。

完成后说明改动、TaskService 事务调整、迁移、配置、本机和 Compose 的启停与测试方法，列出已验证与未验证结果，以及单实例、时区、权限、真实数据和通知的限制。
