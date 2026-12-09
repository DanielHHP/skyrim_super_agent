import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from "react";

import {
  ApiError,
  answerTask,
  cancelTask,
  createTask,
  fetchArtifactText,
  getTask,
  getTaskEvents,
  listInputTemplates,
  listTaskArtifacts,
  listTasks,
  reviewTask,
  type InputTemplate,
  type ReviewStatus,
  type TaskArtifact,
  type TaskDetail,
  type TaskEvent,
  type TaskSummary,
} from "./api";

type TaskFilter = "all" | "running" | "review" | "done";
type DetailTab = "run" | "requirements" | "artifacts" | "usage";

const STATUS_LABELS: Record<string, string> = {
  queued: "排队中",
  running: "执行中",
  waiting_confirmation: "等待澄清",
  succeeded: "执行完成",
  failed: "失败",
  cancelled: "已取消",
  interrupted: "已中断",
  stopping: "停止中",
};

const REVIEW_LABELS: Record<ReviewStatus, string> = {
  pending: "待审阅",
  accepted: "已通过",
  changes_requested: "需修改",
};

const EVENT_LABELS: Record<string, string> = {
  started: "开始执行",
  output: "运行输出",
  tool: "Connector 工具调用",
  waiting: "等待澄清",
  answer: "已提交澄清答复",
  warning: "提醒",
  error: "错误",
  finished: "执行结束",
};

const TERMINAL = new Set([
  "succeeded",
  "failed",
  "cancelled",
  "interrupted",
]);

function routeFromHash() {
  const raw = window.location.hash.replace(/^#\/?/, "");
  const [path, query = ""] = raw.split("?");
  const parts = path.split("/").filter(Boolean);
  return {
    mode: parts[1] === "new" ? ("new" as const) : parts[1] ? ("detail" as const) : ("list" as const),
    taskId: parts[1] && parts[1] !== "new" ? parts[1] : null,
    params: new URLSearchParams(query),
  };
}

function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    return `${error.message}（${error.code}）`;
  }
  return error instanceof Error ? error.message : "请求失败";
}

function formatTime(value: string | null): string {
  if (!value) {
    return "—";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "—";
  }
  return new Intl.DateTimeFormat("zh-CN", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).format(date);
}

function formatBytes(size: number): string {
  if (size < 1024) {
    return `${size} B`;
  }
  if (size < 1024 * 1024) {
    return `${(size / 1024).toFixed(1)} KiB`;
  }
  return `${(size / 1024 / 1024).toFixed(1)} MiB`;
}

function statusClass(status: string): string {
  if (status === "succeeded") {
    return "is-success";
  }
  if (status === "failed" || status === "interrupted") {
    return "is-error";
  }
  if (status === "running" || status === "queued") {
    return "is-active";
  }
  return "";
}

function StatusBadge({
  status,
  stopRequested = false,
}: {
  status: string;
  stopRequested?: boolean;
}) {
  const label =
    status === "running" && stopRequested
      ? "停止中"
      : STATUS_LABELS[status] || status;
  return (
    <span className={`task-status ${statusClass(status)}`}>{label}</span>
  );
}

function matchesFilter(task: TaskSummary, filter: TaskFilter): boolean {
  if (filter === "all") {
    return true;
  }
  if (filter === "running") {
    return task.status === "queued" || task.status === "running";
  }
  if (filter === "review") {
    return (
      TERMINAL.has(task.status) &&
      task.review_status === "pending"
    );
  }
  return task.review_status === "accepted";
}

function go(path: string) {
  window.location.hash = path;
}

export default function TasksPage() {
  const [route, setRoute] = useState(routeFromHash);
  const [tasks, setTasks] = useState<TaskSummary[]>([]);
  const [templates, setTemplates] = useState<InputTemplate[]>([]);
  const [filter, setFilter] = useState<TaskFilter>("all");
  const [search, setSearch] = useState("");
  const [loadingList, setLoadingList] = useState(true);
  const [detail, setDetail] = useState<TaskDetail | null>(null);
  const [events, setEvents] = useState<TaskEvent[]>([]);
  const [artifacts, setArtifacts] = useState<TaskArtifact[]>([]);
  const [detailTab, setDetailTab] = useState<DetailTab>("run");
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [stopping, setStopping] = useState(false);
  const [answering, setAnswering] = useState(false);
  const [answerText, setAnswerText] = useState("");
  const [reviewComment, setReviewComment] = useState("");
  const [reviewing, setReviewing] = useState(false);
  const [preview, setPreview] = useState<{
    name: string;
    content: string;
  } | null>(null);
  const cursorRef = useRef<string | null>(null);
  const terminalRef = useRef(false);

  useEffect(() => {
    const sync = () => setRoute(routeFromHash());
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, []);

  useEffect(() => {
    let active = true;
    let timer = 0;
    const load = async () => {
      if (document.visibilityState === "hidden") {
        return;
      }
      try {
        const next = await listTasks();
        if (active) {
          setTasks(next);
          setError(null);
        }
      } catch (caught) {
        if (active) {
          setError(`任务列表加载失败：${errorText(caught)}`);
        }
      } finally {
        if (active) {
          setLoadingList(false);
          timer = window.setTimeout(load, 3000);
        }
      }
    };
    void load();
    const onVisibility = () => {
      if (document.visibilityState === "visible" && active) {
        window.clearTimeout(timer);
        void load();
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      active = false;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);

  useEffect(() => {
    let active = true;
    void listInputTemplates()
      .then((items) => {
        if (active) {
          setTemplates(items);
        }
      })
      .catch((caught) => {
        if (active) {
          setError(`输入模板加载失败：${errorText(caught)}`);
        }
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (route.mode !== "detail" || !route.taskId) {
      setDetail(null);
      setEvents([]);
      setArtifacts([]);
      terminalRef.current = false;
      cursorRef.current = null;
      return;
    }
    let active = true;
    let timer = 0;
    const taskId = route.taskId;
    setLoadingDetail(true);
    setDetail(null);
    setEvents([]);
    setArtifacts([]);
    setPreview(null);
    terminalRef.current = false;
    cursorRef.current = null;

    const load = async () => {
      if (
        !active ||
        document.visibilityState === "hidden" ||
        terminalRef.current
      ) {
        return;
      }
      try {
        const next = await getTask(taskId);
        if (!active) {
          return;
        }
        setDetail(next);
        setReviewComment(next.review_comment || "");
        let cursor = cursorRef.current;
        let nextCursor: string | null = null;
        const collected: TaskEvent[] = [];
        do {
          const page = await getTaskEvents(taskId, cursor);
          collected.push(...page.events);
          nextCursor = page.next_cursor;
          cursor = nextCursor;
        } while (nextCursor);
        cursorRef.current = cursor;
        if (collected.length) {
          setEvents((current) => [...current, ...collected]);
        }
        if (TERMINAL.has(next.status)) {
          setArtifacts(await listTaskArtifacts(taskId));
          terminalRef.current = true;
        }
        setError(null);
        setLoadingDetail(false);
        setTasks((current) => {
          const summary: TaskSummary = {
            task_id: next.task_id,
            title: next.title,
            status: next.status,
            stop_requested: next.stop_requested,
            review_status: next.review_status,
            created_at: next.created_at,
            updated_at: next.updated_at,
          };
          return current.some((item) => item.task_id === taskId)
            ? current.map((item) =>
                item.task_id === taskId ? summary : item,
              )
            : [summary, ...current];
        });
        if (!terminalRef.current) {
          timer = window.setTimeout(load, 3000);
        }
      } catch (caught) {
        if (active) {
          setError(`任务详情加载失败：${errorText(caught)}`);
          setLoadingDetail(false);
          timer = window.setTimeout(load, 3000);
        }
      }
    };
    const onVisibility = () => {
      if (document.visibilityState === "visible" && active) {
        window.clearTimeout(timer);
        void load();
      }
    };
    void load();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      active = false;
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [route.mode, route.taskId]);

  const filtered = tasks.filter((task) => {
    const query = search.trim().toLowerCase();
    return (
      matchesFilter(task, filter) &&
      (!query || task.title.toLowerCase().includes(query))
    );
  });

  const stop = async () => {
    if (!detail) {
      return;
    }
    setStopping(true);
    setError(null);
    try {
      const result = await cancelTask(detail.task_id);
      if (!result.accepted) {
        setNotice("停止请求未被受理，已保留当前实际状态。");
      } else {
        setNotice("停止已受理。确认 Runtime 退出后会显示取消或中断。");
        setDetail({ ...detail, stop_requested: true });
      }
      const refreshed = await getTask(detail.task_id);
      setDetail(refreshed);
    } catch (caught) {
      setError(`停止失败：${errorText(caught)}`);
    } finally {
      setStopping(false);
    }
  };

  const answerPending = async () => {
    if (!detail?.pending_confirmation || !answerText.trim()) {
      return;
    }
    setAnswering(true);
    setError(null);
    try {
      await answerTask(detail.task_id, {
        request_id: detail.pending_confirmation.request_id,
        content: answerText.trim(),
        expected_task_version:
          detail.pending_confirmation.expected_task_version,
      });
      setAnswerText("");
      setDetail(await getTask(detail.task_id));
      setNotice("澄清答复已提交；任务仍由原 Task 调度与执行链路继续。");
    } catch (caught) {
      setError(`提交澄清答复失败：${errorText(caught)}`);
    } finally {
      setAnswering(false);
    }
  };

  const review = async (status: "accepted" | "changes_requested") => {
    if (!detail) {
      return;
    }
    setReviewing(true);
    setError(null);
    try {
      await reviewTask(detail.task_id, {
        status,
        comment: reviewComment,
      });
      const refreshed = await getTask(detail.task_id);
      setDetail(refreshed);
      setNotice(
        status === "accepted"
          ? "已记录人工审阅通过；执行状态保持不变。"
          : "已要求修改。可据此创建关联的新任务。",
      );
    } catch (caught) {
      setError(`提交审阅失败：${errorText(caught)}`);
    } finally {
      setReviewing(false);
    }
  };

  const startRework = () => {
    if (!detail) {
      return;
    }
    const params = new URLSearchParams({
      goal: `根据任务「${detail.title}」的审阅意见继续修改。`,
      acceptance_criteria: detail.acceptance_criteria || "",
      parent_task_id: detail.task_id,
      goal_prefix: detail.goal,
    });
    if (detail.source_session_id) {
      params.set("source_session_id", detail.source_session_id);
    }
    go(`#/tasks/new?${params.toString()}`);
  };

  const openPreview = async (artifact: TaskArtifact) => {
    setError(null);
    try {
      const content = await fetchArtifactText(artifact);
      setPreview({ name: artifact.name, content });
    } catch (caught) {
      setError(`交付物预览失败：${errorText(caught)}`);
    }
  };

  if (route.mode === "new") {
    return (
      <CreateTaskView
        key={route.params.toString()}
        templates={templates}
        params={route.params}
        onCancel={() => go("#/tasks")}
      />
    );
  }

  if (route.mode === "detail") {
    return (
      <div className="task-page">
        <div className="task-detail-head">
          <button
            className="button button--ghost task-back"
            type="button"
            onClick={() => go("#/tasks")}
          >
            ← 返回任务
          </button>
          {detail && (
            <div className="task-detail-heading">
              <div>
                <span className="task-id">{detail.task_id}</span>
                <h1>{detail.title}</h1>
              </div>
              <StatusBadge
                status={detail.status}
                stopRequested={detail.stop_requested}
              />
            </div>
          )}
        </div>

        {error && (
          <div className="task-alert is-error" role="alert">
            <span>{error}</span>
            <button type="button" onClick={() => setError(null)}>
              关闭
            </button>
          </div>
        )}
        {notice && (
          <div className="task-alert" role="status">
            <span>{notice}</span>
            <button type="button" onClick={() => setNotice(null)}>
              关闭
            </button>
          </div>
        )}
        {loadingDetail && !detail && (
          <div className="task-loading">正在读取任务详情与持久化事件…</div>
        )}
        {detail && (
          <div className="task-detail-grid">
            <main className="task-detail-main">
              {detail.pending_confirmation && (
                <section className="task-pending">
                  <div>
                    <span>需要你的确认</span>
                    <h2>{detail.pending_confirmation.question}</h2>
                    <p>
                      问题版本{" "}
                      {detail.pending_confirmation.content_version}，任务版本{" "}
                      {detail.pending_confirmation.expected_task_version}。
                      答复只提交到原 Task，不会新建替代任务。
                    </p>
                  </div>
                  <label>
                    <span className="sr-only">澄清答复</span>
                    <textarea
                      rows={4}
                      value={answerText}
                      maxLength={32768}
                      placeholder="输入你的答复"
                      onChange={(event) =>
                        setAnswerText(event.target.value)
                      }
                    />
                  </label>
                  <button
                    className="button button--primary"
                    type="button"
                    disabled={answering || !answerText.trim()}
                    onClick={() => void answerPending()}
                  >
                    {answering ? "正在提交…" : "提交澄清答复"}
                  </button>
                </section>
              )}
              <div className="task-tabs" role="tablist" aria-label="任务详情">
                {(
                  [
                    ["run", "执行过程"],
                    ["requirements", "任务要求"],
                    ["artifacts", "交付物"],
                    ["usage", "用量"],
                  ] as Array<[DetailTab, string]>
                ).map(([id, label]) => (
                  <button
                    key={id}
                    type="button"
                    role="tab"
                    aria-selected={detailTab === id}
                    className={
                      detailTab === id ? "is-active" : undefined
                    }
                    onClick={() => setDetailTab(id)}
                  >
                    {label}
                  </button>
                ))}
              </div>

              <section className="task-detail-card">
                {detailTab === "run" && (
                  <RunPanel
                    detail={detail}
                    events={events}
                    onStop={() => void stop()}
                    stopping={stopping}
                  />
                )}
                {detailTab === "requirements" && (
                  <div className="task-prose">
                    <h2>工作目标</h2>
                    <p>{detail.goal}</p>
                    <h2>验收要求</h2>
                    <p>
                      {detail.acceptance_criteria ||
                        "未填写验收要求，请结合目标检查交付物。"}
                    </p>
                  </div>
                )}
                {detailTab === "artifacts" && (
                  <ArtifactPanel
                    artifacts={artifacts}
                    onPreview={(item) => void openPreview(item)}
                  />
                )}
                {detailTab === "usage" && (
                  <UsagePanel detail={detail} />
                )}
              </section>
              {preview && (
                <section className="artifact-preview">
                  <div>
                    <h2>{preview.name}</h2>
                    <button type="button" onClick={() => setPreview(null)}>
                      关闭预览
                    </button>
                  </div>
                  <pre>{preview.content}</pre>
                </section>
              )}
            </main>

            <aside className="task-detail-side">
              <section>
                <h2>任务信息</h2>
                <dl>
                  <div>
                    <dt>状态</dt>
                    <dd>{STATUS_LABELS[detail.status] || detail.status}</dd>
                  </div>
                  <div>
                    <dt>创建时间</dt>
                    <dd>{formatTime(detail.created_at)}</dd>
                  </div>
                  <div>
                    <dt>输入模板</dt>
                    <dd>{detail.input_template_id || "空工作区"}</dd>
                  </div>
                  <div>
                    <dt>执行 Agent</dt>
                    <dd>
                      {detail.assignee_name ||
                        detail.assignee_agent_id ||
                        "服务端默认执行方式"}
                    </dd>
                  </div>
                  <div>
                    <dt>来源聊天</dt>
                    <dd>{detail.source_session_id || "—"}</dd>
                  </div>
                  <div>
                    <dt>任务草案</dt>
                    <dd>{detail.source_draft_id || "—"}</dd>
                  </div>
                  <div>
                    <dt>Inbox 建议</dt>
                    <dd>{detail.source_proposal_id || "—"}</dd>
                  </div>
                  <div>
                    <dt>关联任务</dt>
                    <dd>{detail.parent_task_id || "—"}</dd>
                  </div>
                  {detail.run && (
                    <>
                      <div>
                        <dt>CLI / 环境</dt>
                        <dd>
                          {detail.run.cli} / {detail.run.environment}
                        </dd>
                      </div>
                      <div>
                        <dt>模型</dt>
                        <dd>{detail.run.model || "服务端默认"}</dd>
                      </div>
                    </>
                  )}
                </dl>
              </section>
              <ReviewPanel
                detail={detail}
                comment={reviewComment}
                reviewing={reviewing}
                onComment={setReviewComment}
                onReview={(status) => void review(status)}
                onRework={startRework}
              />
            </aside>
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="task-page">
      <header className="page-heading task-page-heading">
        <div>
          <span className="eyebrow">WORK</span>
          <h1>任务</h1>
          <p>确认目标后创建任务；执行、过程和交付由后台持续保存。</p>
        </div>
        <button
          className="button button--primary"
          type="button"
          onClick={() => go("#/tasks/new")}
        >
          ＋ 发起工作
        </button>
      </header>

      {error && (
        <div className="task-alert is-error" role="alert">
          <span>{error}</span>
          <button type="button" onClick={() => window.location.reload()}>
            重试
          </button>
        </div>
      )}

      <div className="task-toolbar">
        <div className="task-filters" role="tablist" aria-label="任务筛选">
          {(
            [
              ["all", "全部"],
              ["running", "执行中"],
              ["review", "待审阅"],
              ["done", "已通过"],
            ] as Array<[TaskFilter, string]>
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={filter === id}
              className={filter === id ? "is-active" : undefined}
              onClick={() => setFilter(id)}
            >
              {label}
            </button>
          ))}
        </div>
        <input
          className="task-search"
          aria-label="搜索任务"
          placeholder="搜索任务…"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
      </div>

      <section className="task-list-card">
        {loadingList ? (
          <p className="task-loading">正在读取任务…</p>
        ) : filtered.length ? (
          <div className="task-table-wrap">
            <table className="task-table">
              <thead>
                <tr>
                  <th>任务</th>
                  <th>执行 Agent</th>
                  <th>创建时间</th>
                  <th>执行状态</th>
                  <th>审阅状态</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((task) => (
                  <tr key={task.task_id}>
                    <td>
                      <button
                        type="button"
                        onClick={() => go(`#/tasks/${task.task_id}`)}
                      >
                        {task.title}
                      </button>
                      <small>{task.task_id}</small>
                    </td>
                    <td>
                      {task.assignee_name ||
                        task.assignee_agent_id ||
                        "服务端默认"}
                    </td>
                    <td>{formatTime(task.created_at)}</td>
                    <td>
                      <StatusBadge
                        status={task.status}
                        stopRequested={task.stop_requested}
                      />
                    </td>
                    <td>{REVIEW_LABELS[task.review_status]}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty-state task-empty">
            <span className="empty-state__mark" aria-hidden="true">
              <span />
            </span>
            <h2>{tasks.length ? "没有符合条件的任务" : "暂无任务"}</h2>
            <p>
              {tasks.length
                ? "调整筛选条件或搜索关键词。"
                : "发起一个工作目标后，平台会在服务端保存、排队并执行。"}
            </p>
          </div>
        )}
      </section>
    </div>
  );
}

function CreateTaskView({
  templates,
  params,
  onCancel,
}: {
  templates: InputTemplate[];
  params: URLSearchParams;
  onCancel: () => void;
}) {
  const [title, setTitle] = useState("");
  const initialGoal = params.get("goal") || "";
  const parentId = params.get("parent_task_id") || "";
  const sourceSessionId = params.get("source_session_id") || "";
  const goalPrefix = params.get("goal_prefix");
  const [goal, setGoal] = useState(
    goalPrefix
      ? `${initialGoal}\n\n原任务目标：\n${goalPrefix}`
      : initialGoal,
  );
  const [acceptance, setAcceptance] = useState(
    params.get("acceptance_criteria") || "",
  );
  const [templateId, setTemplateId] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!goal.trim() || submitting) {
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const created = await createTask({
        title: title.trim() || undefined,
        goal,
        acceptance_criteria: acceptance,
        source_session_id: sourceSessionId || undefined,
        input_template_id: templateId || undefined,
        parent_task_id: parentId || undefined,
      });
      go(`#/tasks/${created.task_id}`);
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="task-page task-create-page">
      <button
        className="button button--ghost task-back"
        type="button"
        onClick={onCancel}
      >
        ← 返回任务
      </button>
      <header className="page-heading">
        <div>
          <span className="eyebrow">NEW WORK</span>
          <h1>{parentId ? "发起返工" : "发起工作"}</h1>
          <p>
            创建后会先保存到 MySQL，再进入排队和执行；
            不会因关闭页面而取消。
          </p>
        </div>
      </header>
      <form className="task-create-card" onSubmit={(event) => void submit(event)}>
        {parentId && (
          <div className="task-context">
            关联原任务 <code>{parentId}</code>。返工会创建新任务和新工作区。
          </div>
        )}
        {sourceSessionId && (
          <div className="task-context">
            已关联来源聊天。聊天历史不会自动注入目标。
          </div>
        )}
        <label>
          <span>标题（可选）</span>
          <input
            value={title}
            maxLength={200}
            placeholder="留空时根据目标生成"
            onChange={(event) => setTitle(event.target.value)}
          />
        </label>
        <label>
          <span>工作目标</span>
          <textarea
            required
            rows={7}
            value={goal}
            placeholder="说明要完成的工作、范围和期望结果"
            onChange={(event) => setGoal(event.target.value)}
          />
        </label>
        <label>
          <span>验收要求（可空）</span>
          <textarea
            rows={4}
            value={acceptance}
            placeholder="说明人工审阅时需要核对的内容"
            onChange={(event) => setAcceptance(event.target.value)}
          />
        </label>
        <label>
          <span>输入模板（可选）</span>
          <select
            value={templateId}
            onChange={(event) => setTemplateId(event.target.value)}
          >
            <option value="">空工作区</option>
            {templates.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
          <small>
            {templates.find((item) => item.id === templateId)
              ?.description ||
              "不选择模板时创建独立空工作区；Agent 交付文件写入 results/。"}
          </small>
        </label>
        {error && (
          <p className="task-form-error" role="alert">
            {error}
          </p>
        )}
        <div className="task-form-actions">
          <button
            className="button"
            type="button"
            onClick={onCancel}
          >
            取消
          </button>
          <button
            className="button button--primary"
            type="submit"
            disabled={!goal.trim() || submitting}
          >
            {submitting ? "正在创建…" : "确认创建并排队"}
          </button>
        </div>
      </form>
    </div>
  );
}

function RunPanel({
  detail,
  events,
  onStop,
  stopping,
}: {
  detail: TaskDetail;
  events: TaskEvent[];
  onStop: () => void;
  stopping: boolean;
}) {
  return (
    <div>
      <div className="task-panel-heading">
        <div>
          <h2>执行过程</h2>
          <p>事件来自 Runtime 后台消费者保存的记录。</p>
        </div>
        {["queued", "running", "waiting_confirmation"].includes(
          detail.status,
        ) && (
          <button
            className="button button--danger"
            type="button"
            disabled={stopping || detail.stop_requested}
            onClick={onStop}
          >
            {detail.stop_requested ? "停止中" : stopping ? "正在请求…" : "停止任务"}
          </button>
        )}
      </div>
      {!detail.run && (
        <div className="task-inline-empty">
          任务已保存，等待调度器领取。此时不会启动 CLI。
        </div>
      )}
      {detail.run?.error && (
        <div className="task-run-error">
          <strong>{detail.run.error.code}</strong>
          <span>{detail.run.error.message}</span>
        </div>
      )}
      {detail.status === "succeeded" && (
        <div className="task-run-note is-success">
          执行完成，待查看结果；这不表示业务验收已通过。
        </div>
      )}
      {detail.status === "interrupted" && (
        <div className="task-run-note is-error">
          执行已中断。请检查可能残留的进程或容器，以及已完成的外部操作；
          系统不会自动重跑。
        </div>
      )}
      <ol className="task-event-list">
        {events.map((event) => (
          <li
            key={event.sequence}
            className={`task-event is-${event.type}`}
          >
            <span className="task-event__index">{event.sequence}</span>
            <div>
              <div className="task-event__meta">
                <strong>{EVENT_LABELS[event.type] || event.type}</strong>
                <time>{formatTime(event.created_at)}</time>
                {event.truncated && <span>已截断</span>}
              </div>
              {event.content ? <pre>{event.content}</pre> : null}
            </div>
          </li>
        ))}
      </ol>
      {!events.length && detail.run && (
        <p className="task-inline-empty">还没有保存的事件。</p>
      )}
      {detail.run?.result && (
        <section className="task-result">
          <div>
            <h2>运行结果</h2>
            {detail.run.truncated && <span>结果已截断</span>}
          </div>
          <pre>{detail.run.result}</pre>
        </section>
      )}
    </div>
  );
}

function ArtifactPanel({
  artifacts,
  onPreview,
}: {
  artifacts: TaskArtifact[];
  onPreview: (artifact: TaskArtifact) => void;
}) {
  if (!artifacts.length) {
    return (
      <div className="task-inline-empty">
        本次任务没有登记交付文件。系统不会根据模型文字伪造文件。
      </div>
    );
  }
  return (
    <div>
      <div className="task-panel-heading">
        <div>
          <h2>交付物</h2>
          <p>仅登记 results/ 中真实存在的普通文件。</p>
        </div>
      </div>
      <div className="artifact-list">
        {artifacts.map((artifact) => (
          <article key={artifact.artifact_id}>
            <div>
              <strong>{artifact.name}</strong>
              <span>
                {artifact.type} · {formatBytes(artifact.size)} ·{" "}
                {formatTime(artifact.created_at)}
              </span>
            </div>
            <div>
              {artifact.media_type.startsWith("text/") && (
                <button
                  className="button button--small"
                  type="button"
                  onClick={() => onPreview(artifact)}
                >
                  预览
                </button>
              )}
              <a
                className="button button--small"
                href={artifact.download_url}
                download={artifact.name}
              >
                下载
              </a>
            </div>
          </article>
        ))}
      </div>
    </div>
  );
}

function UsagePanel({ detail }: { detail: TaskDetail }) {
  const usage = detail.run?.usage;
  const normalized = detail.normalized_usage;
  const routing = detail.routing;
  return (
    <div className="task-prose">
      <h2>模型用量</h2>
      <dl className="usage-grid">
        <div>
          <dt>输入 Token</dt>
          <dd>{normalized?.input_tokens ?? usage?.input_tokens ?? "—"}</dd>
        </div>
        <div>
          <dt>输出 Token</dt>
          <dd>{normalized?.output_tokens ?? usage?.output_tokens ?? "—"}</dd>
        </div>
        <div>
          <dt>缓存读取</dt>
          <dd>{usage?.cache_read_tokens ?? "—"}</dd>
        </div>
        <div>
          <dt>缓存写入</dt>
          <dd>{usage?.cache_write_tokens ?? "—"}</dd>
        </div>
        <div>
          <dt>估算费用</dt>
          <dd>
            {normalized?.estimated_cost
              ? `${normalized.estimated_currency || ""} ${normalized.estimated_cost}`
              : "未知"}
          </dd>
        </div>
        <div>
          <dt>来源</dt>
          <dd>
            {normalized?.is_mock || usage?.source === "mock_test_data"
              ? "Mock 测试数据"
              : usage?.source || "未知"}
          </dd>
        </div>
      </dl>
      {routing && (
        <dl className="usage-grid">
          <div>
            <dt>路由模型</dt>
            <dd>
              {routing.selected_cli} / {routing.selected_model}
            </dd>
          </div>
          <div>
            <dt>档位 / 来源</dt>
            <dd>
              {routing.selected_tier} · {routing.selection_source}
            </dd>
          </div>
          <div>
            <dt>规则版本</dt>
            <dd>{routing.rule_version || "未知"}</dd>
          </div>
          <div>
            <dt>额度状态</dt>
            <dd>
              {routing.quota?.status || "未知"}
              {routing.quota?.overage ? " · 已超额" : ""}
            </dd>
          </div>
        </dl>
      )}
      <p className="task-muted">
        {routing?.reason_text ||
          "未知用量保留为“—”，不按零用量或零费用统计。"}
      </p>
    </div>
  );
}

function ReviewPanel({
  detail,
  comment,
  reviewing,
  onComment,
  onReview,
  onRework,
}: {
  detail: TaskDetail;
  comment: string;
  reviewing: boolean;
  onComment: (value: string) => void;
  onReview: (status: "accepted" | "changes_requested") => void;
  onRework: () => void;
}) {
  const finished = TERMINAL.has(detail.status);
  return (
    <section className="task-review">
      <h2>人工审阅</h2>
      <p>
        {REVIEW_LABELS[detail.review_status]}
        {detail.reviewer ? ` · ${detail.reviewer}` : ""}
      </p>
      {!finished ? (
        <div className="task-inline-empty">
          运行结束并确认清理后才能提交审阅。
        </div>
      ) : (
        <>
          <label>
            <span className="sr-only">审阅意见</span>
            <textarea
              rows={4}
              maxLength={8192}
              value={comment}
              placeholder="说明通过原因，或需要修改的内容"
              onChange={(event) => onComment(event.target.value)}
            />
          </label>
          <div className="task-review-actions">
            <button
              className="button button--primary"
              type="button"
              disabled={reviewing}
              onClick={() => onReview("accepted")}
            >
              通过审阅
            </button>
            <button
              className="button"
              type="button"
              disabled={reviewing}
              onClick={() => onReview("changes_requested")}
            >
              要求修改
            </button>
          </div>
          {detail.review_status === "changes_requested" && (
            <button
              className="button task-rework-button"
              type="button"
              onClick={onRework}
            >
              根据意见发起返工
            </button>
          )}
        </>
      )}
    </section>
  );
}
