import {
  useEffect,
  useState,
  type FormEvent,
} from "react";

import {
  ApiError,
  createAutomation,
  getAutomation,
  listAutomationRuns,
  listAutomations,
  listInputTemplates,
  previewAutomation,
  resolveAutomationOverlap,
  setAutomationEnabled,
  updateAutomation,
  type AutomationConfig,
  type AutomationDetail,
  type AutomationDraftInput,
  type AutomationRun,
  type AutomationType,
  type AutomationUpcoming,
  type InputTemplate,
} from "./api";

type Route =
  | { mode: "list" }
  | { mode: "new" }
  | { mode: "detail"; automationId: string }
  | { mode: "edit"; automationId: string };

const RESULT_LABELS = {
  created: "已创建任务",
  skipped: "已跳过",
};

function routeFromHash(): Route {
  const raw = window.location.hash.replace(/^#\/?/, "");
  const parts = raw.split("?")[0].split("/").filter(Boolean);
  if (parts[1] === "new") {
    return { mode: "new" };
  }
  if (parts[1] && parts[2] === "edit") {
    return { mode: "edit", automationId: parts[1] };
  }
  if (parts[1]) {
    return { mode: "detail", automationId: parts[1] };
  }
  return { mode: "list" };
}

function go(path: string) {
  window.location.hash = path;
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
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).format(date);
}

function formatZoned(
  value: string | null,
  timezone: string,
): string {
  if (!value) {
    return "—";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "—";
  }
  try {
    return new Intl.DateTimeFormat("zh-CN", {
      timeZone: timezone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    }).format(date);
  } catch {
    return formatTime(value);
  }
}

function formatUtc(value: string | null): string {
  if (!value) {
    return "—";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "—";
  }
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "UTC",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).format(date);
}

function scheduleText(automation: AutomationConfig): string {
  if (automation.type === "once") {
    return `一次性 · ${formatZoned(automation.run_at, automation.timezone)}`;
  }
  return `Cron ${automation.cron} · ${automation.timezone}`;
}

function partsInZone(value: Date, timezone: string) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: timezone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
  }).formatToParts(value);
  return Object.fromEntries(
    parts
      .filter((part) => part.type !== "literal")
      .map((part) => [part.type, Number(part.value)]),
  ) as Record<string, number>;
}

function toLocalInput(value: string | null, timezone: string): string {
  if (!value) {
    return "";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  try {
    const parts = partsInZone(date, timezone);
    return `${String(parts.year).padStart(4, "0")}-${String(
      parts.month,
    ).padStart(2, "0")}-${String(parts.day).padStart(2, "0")}T${String(
      parts.hour,
    ).padStart(2, "0")}:${String(parts.minute).padStart(2, "0")}`;
  } catch {
    return "";
  }
}

function offsetText(offsetMinutes: number): string {
  const sign = offsetMinutes >= 0 ? "+" : "-";
  const absolute = Math.abs(offsetMinutes);
  return `${sign}${String(Math.floor(absolute / 60)).padStart(2, "0")}:${String(
    absolute % 60,
  ).padStart(2, "0")}`;
}

function localInputToIso(value: string, timezone: string): string {
  const match = value.match(
    /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/,
  );
  if (!match) {
    return value;
  }
  const [, year, month, day, hour, minute] = match.map(Number);
  const targetWall = Date.UTC(year, month - 1, day, hour, minute, 0);
  let candidate = targetWall;
  for (let attempt = 0; attempt < 4; attempt += 1) {
    const zoneParts = partsInZone(new Date(candidate), timezone);
    const zoneWall = Date.UTC(
      zoneParts.year,
      zoneParts.month - 1,
      zoneParts.day,
      zoneParts.hour,
      zoneParts.minute,
      zoneParts.second,
    );
    const delta = targetWall - zoneWall;
    candidate += delta;
    if (delta === 0) {
      break;
    }
  }
  const zoneParts = partsInZone(new Date(candidate), timezone);
  const zoneWall = Date.UTC(
    zoneParts.year,
    zoneParts.month - 1,
    zoneParts.day,
    zoneParts.hour,
    zoneParts.minute,
    zoneParts.second,
  );
  const offsetMinutes = Math.round((zoneWall - candidate) / 60_000);
  return `${value}:00${offsetText(offsetMinutes)}`;
}

function instantToZonedIso(value: string, timezone: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  const parts = partsInZone(date, timezone);
  const zoneWall = Date.UTC(
    parts.year,
    parts.month - 1,
    parts.day,
    parts.hour,
    parts.minute,
    parts.second,
  );
  const offsetMinutes = Math.round(
    (zoneWall - date.getTime()) / 60_000,
  );
  return `${String(parts.year).padStart(4, "0")}-${String(
    parts.month,
  ).padStart(2, "0")}-${String(parts.day).padStart(2, "0")}T${String(
    parts.hour,
  ).padStart(2, "0")}:${String(parts.minute).padStart(
    2,
    "0",
  )}:${String(parts.second).padStart(2, "0")}${offsetText(
    offsetMinutes,
  )}`;
}

export default function AutomationsPage() {
  const [route, setRoute] = useState<Route>(routeFromHash);
  const [automations, setAutomations] = useState<AutomationConfig[]>([]);
  const [detail, setDetail] = useState<AutomationDetail | null>(null);
  const [templates, setTemplates] = useState<InputTemplate[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [changing, setChanging] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);

  useEffect(() => {
    const sync = () => setRoute(routeFromHash());
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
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
    if (route.mode !== "list") {
      setDetail(null);
      return;
    }
    let active = true;
    let timer = 0;
    const load = async () => {
      if (!active || document.visibilityState === "hidden") {
        return;
      }
      try {
        const items = await listAutomations();
        if (active) {
          setAutomations(items);
          setError(null);
          setLoading(false);
        }
      } catch (caught) {
        if (active) {
          setError(`Automation 列表加载失败：${errorText(caught)}`);
          setLoading(false);
        }
      } finally {
        if (active) {
          timer = window.setTimeout(load, 4_000);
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
  }, [route.mode]);

  useEffect(() => {
    if (route.mode !== "detail" && route.mode !== "edit") {
      return;
    }
    let active = true;
    let timer = 0;
    const automationId = route.automationId;
    const load = async () => {
      if (!active || document.visibilityState === "hidden") {
        return;
      }
      try {
        const next = await getAutomation(automationId);
        if (active) {
          setDetail(next);
          setError(null);
          setLoading(false);
        }
      } catch (caught) {
        if (active) {
          setError(`Automation 详情加载失败：${errorText(caught)}`);
          setLoading(false);
        }
      } finally {
        if (active && route.mode === "detail") {
          timer = window.setTimeout(load, 4_000);
        }
      }
    };
    setLoading(true);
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
  }, [route]);

  useEffect(() => {
    if (route.mode === "new") {
      setLoading(false);
      setDetail(null);
    }
  }, [route.mode]);

  const toggleEnabled = async (automation: AutomationConfig) => {
    setChanging(true);
    setNotice(null);
    setError(null);
    try {
      const next = await setAutomationEnabled(
        automation.automation_id,
        !automation.enabled,
      );
      setDetail((current) =>
        current ? { ...current, automation: next } : current,
      );
      setAutomations((current) =>
        current.map((item) =>
          item.automation_id === next.automation_id ? next : item,
        ),
      );
      setNotice(
        next.enabled
          ? "计划已启用，下一次时间从当前时刻重新计算。"
          : "计划已停用；已创建的 Task 不会被取消或修改。",
      );
    } catch (caught) {
      setError(`启停失败：${errorText(caught)}`);
    } finally {
      setChanging(false);
    }
  };

  const loadMore = async () => {
    if (!detail?.next_cursor) {
      return;
    }
    setLoadingMore(true);
    try {
      const page = await listAutomationRuns(
        detail.automation.automation_id,
        detail.next_cursor,
      );
      setDetail((current) =>
        current
          ? {
              ...current,
              runs: [...current.runs, ...page.runs],
              next_cursor: page.next_cursor,
            }
          : current,
      );
    } catch (caught) {
      setError(`触发历史加载失败：${errorText(caught)}`);
    } finally {
      setLoadingMore(false);
    }
  };

  const resolved = async () => {
    if (route.mode !== "detail") {
      return;
    }
    const next = await getAutomation(route.automationId);
    setDetail(next);
    setNotice(
      "已记录人工核查说明。系统未自动证明资源已清理，旧 Task 状态不会被修改。",
    );
  };

  if (route.mode === "new") {
    return (
      <AutomationEditor
        templates={templates}
        onCancel={() => go("#/automations")}
        onSaved={(item) => go(`#/automations/${item.automation_id}`)}
      />
    );
  }

  if (route.mode === "edit") {
    if (loading || !detail) {
      return <AutomationLoading error={error} />;
    }
    return (
      <AutomationEditor
        key={detail.automation.updated_at}
        automation={detail.automation}
        templates={templates}
        onCancel={() => go(`#/automations/${detail.automation.automation_id}`)}
        onSaved={(item) => go(`#/automations/${item.automation_id}`)}
      />
    );
  }

  if (route.mode === "detail") {
    if (loading && !detail) {
      return <AutomationLoading error={error} />;
    }
    if (!detail) {
      return (
        <AutomationErrorPage
          message={error || "Automation 不存在或不可访问。"}
        />
      );
    }
    const automation = detail.automation;
    return (
      <div className="automation-page">
        <button
          className="button button--ghost task-back"
          type="button"
          onClick={() => go("#/automations")}
        >
          ← 返回 Automation
        </button>
        <header className="page-heading automation-detail-heading">
          <div>
            <span className="eyebrow">SCHEDULED WORK · REV {automation.revision}</span>
            <h1>{automation.name}</h1>
            <p>
              {scheduleText(automation)}
              {" · "}
              错过最多补一次，上次未结束则跳过。
            </p>
          </div>
          <div className="automation-heading-actions">
            <span
              className={
                automation.enabled
                  ? "task-status is-active"
                  : "task-status"
              }
            >
              {automation.enabled ? "已启用" : "已停用"}
            </span>
            <button
              className="button"
              type="button"
              onClick={() => go(`#/automations/${automation.automation_id}/edit`)}
            >
              编辑
            </button>
            <button
              className={
                automation.enabled
                  ? "button button--danger"
                  : "button button--primary"
              }
              type="button"
              disabled={changing}
              onClick={() => void toggleEnabled(automation)}
            >
              {changing
                ? "正在提交…"
                : automation.enabled
                  ? "停用"
                  : "启用"}
            </button>
          </div>
        </header>

        {error && <div className="task-alert is-error">{error}</div>}
        {notice && <div className="task-alert">{notice}</div>}
        {detail.blocking && (
          <div className="automation-blocker" role="status">
            <div>
              <strong>下一次触发将被跳过</strong>
              <p>{detail.blocking.reason}</p>
            </div>
            <button
              className="button"
              type="button"
              onClick={() =>
                go(`#/tasks/${detail.blocking?.task_id}`)
              }
            >
              查看旧任务
            </button>
          </div>
        )}

        <div className="automation-detail-grid">
          <main className="automation-history">
            <div className="automation-section-heading">
              <div>
                <span className="eyebrow">TRIGGER HISTORY</span>
                <h2>触发历史</h2>
                <p>created 只表示已创建 queued Task，不代表执行或验收成功。</p>
              </div>
            </div>
            {detail.runs.length ? (
              <div className="automation-run-list">
                {detail.runs.map((run) => (
                  <AutomationRunCard
                    key={run.run_id}
                    automationId={automation.automation_id}
                    timezone={automation.timezone}
                    run={run}
                    onResolved={() => void resolved()}
                  />
                ))}
              </div>
            ) : (
              <div className="empty-state automation-history-empty">
                <span className="empty-state__mark" aria-hidden="true">
                  <span />
                </span>
                <h2>暂无触发记录</h2>
                <p>
                  Scheduler 到达下一次时间后，会在这里保存处理决定。
                </p>
              </div>
            )}
            {detail.next_cursor && (
              <button
                className="button automation-load-more"
                type="button"
                disabled={loadingMore}
                onClick={() => void loadMore()}
              >
                {loadingMore ? "正在加载…" : "加载更多历史"}
              </button>
            )}
          </main>

          <aside className="automation-detail-side">
            <section>
              <h2>时间计划</h2>
              <dl>
                <div>
                  <dt>下一次</dt>
                  <dd>
                    {formatZoned(
                      automation.next_run_at,
                      automation.timezone,
                    )}
                  </dd>
                </div>
                <div>
                  <dt>UTC</dt>
                  <dd>{formatUtc(automation.next_run_at)}</dd>
                </div>
                <div>
                  <dt>时区</dt>
                  <dd>{automation.timezone}</dd>
                </div>
                <div>
                  <dt>重叠规则</dt>
                  <dd>skip：上次未结束则跳过</dd>
                </div>
              </dl>
              {detail.upcoming.length > 0 && (
                <div className="automation-upcoming">
                  <span>接下来的有效计划点</span>
                  {detail.upcoming.map((item) => (
                    <div key={item.utc}>
                      <strong>
                        {formatZoned(item.utc, automation.timezone)}
                      </strong>
                      <small>
                        {item.local} · UTC {item.utc}
                      </small>
                    </div>
                  ))}
                </div>
              )}
              <p className="automation-hint">
                夏令时跳过的当地分钟不触发；回拨重复的当地分钟会形成两个
                UTC 计划点。
              </p>
            </section>
            <section>
              <h2>工作定义</h2>
              <h3>目标</h3>
              <p className="automation-preline">{automation.goal}</p>
              <h3>验收要求</h3>
              <p className="automation-preline">
                {automation.acceptance_criteria || "未填写"}
              </p>
              <h3>输入模板</h3>
              <p>{automation.input_template_id || "空工作区"}</p>
            </section>
            <section className="automation-warning">
              <strong>编辑或停用不会影响旧 Task</strong>
              <p>
                已创建的任务继续按自己的快照执行。停止执行请进入 Task 详情，
                不使用 Automation 启停按钮。
              </p>
            </section>
          </aside>
        </div>
      </div>
    );
  }

  return (
    <div className="automation-page">
      <header className="page-heading">
        <div>
          <span className="eyebrow">AUTOMATION</span>
          <h1>定时工作</h1>
          <p>
            保存目标、输入与时间规则；到点后只创建普通 Task，继续排队执行。
          </p>
        </div>
        <button
          className="button button--primary"
          type="button"
          onClick={() => go("#/automations/new")}
        >
          ＋ 新建 Automation
        </button>
      </header>
      {error && (
        <div className="task-alert is-error">
          <span>{error}</span>
          <button type="button" onClick={() => window.location.reload()}>
            重试
          </button>
        </div>
      )}
      <section className="automation-list-card">
        {loading && !automations.length ? (
          <p className="task-loading">正在读取 Automation…</p>
        ) : automations.length ? (
          <div className="task-table-wrap">
            <table className="task-table automation-table">
              <thead>
                <tr>
                  <th>工作安排</th>
                  <th>时间规则</th>
                  <th>状态</th>
                  <th>下一次运行</th>
                  <th>版本</th>
                </tr>
              </thead>
              <tbody>
                {automations.map((item) => (
                  <tr key={item.automation_id}>
                    <td>
                      <button
                        type="button"
                        onClick={() =>
                          go(`#/automations/${item.automation_id}`)
                        }
                      >
                        {item.name}
                      </button>
                      <small>{item.automation_id}</small>
                    </td>
                    <td>
                      <span>{scheduleText(item)}</span>
                    </td>
                    <td>
                      <span
                        className={
                          item.enabled
                            ? "task-status is-active"
                            : "task-status"
                        }
                      >
                        {item.enabled ? "已启用" : "已停用"}
                      </span>
                    </td>
                    <td>
                      {formatZoned(item.next_run_at, item.timezone)}
                    </td>
                    <td>rev {item.revision}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty-state automation-list-empty">
            <span className="empty-state__mark" aria-hidden="true">
              <span />
            </span>
            <h2>暂无 Automation</h2>
            <p>
              创建后，计划配置和每次触发决定都会保存在 MySQL 中。
            </p>
            <button
              className="button button--primary"
              type="button"
              onClick={() => go("#/automations/new")}
            >
              新建第一个计划
            </button>
          </div>
        )}
      </section>
    </div>
  );
}

function AutomationLoading({ error }: { error: string | null }) {
  return (
    <div className="automation-page">
      {error ? (
        <AutomationErrorPage message={error} />
      ) : (
        <p className="task-loading">正在读取 Automation 详情…</p>
      )}
    </div>
  );
}

function AutomationErrorPage({ message }: { message: string }) {
  return (
    <div className="automation-page">
      <button
        className="button button--ghost task-back"
        type="button"
        onClick={() => go("#/automations")}
      >
        ← 返回 Automation
      </button>
      <div className="task-alert is-error">{message}</div>
    </div>
  );
}

function AutomationEditor({
  automation,
  templates,
  onCancel,
  onSaved,
}: {
  automation?: AutomationConfig;
  templates: InputTemplate[];
  onCancel: () => void;
  onSaved: (automation: AutomationConfig) => void;
}) {
  const [name, setName] = useState(automation?.name || "");
  const [goal, setGoal] = useState(automation?.goal || "");
  const [acceptance, setAcceptance] = useState(
    automation?.acceptance_criteria || "",
  );
  const [templateId, setTemplateId] = useState(
    automation?.input_template_id || "",
  );
  const [type, setType] = useState<AutomationType>(
    automation?.type || "recurring",
  );
  const [timezone, setTimezone] = useState(
    automation?.timezone || "Asia/Shanghai",
  );
  const [cron, setCron] = useState(automation?.cron || "0 9 * * *");
  const [runAt, setRunAt] = useState(
    toLocalInput(
      automation?.run_at || null,
      automation?.timezone || "Asia/Shanghai",
    ),
  );
  const [upcoming, setUpcoming] = useState<AutomationUpcoming[]>([]);
  const [previewing, setPreviewing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);

  const originalRunAt = automation
    ? toLocalInput(automation.run_at, automation.timezone)
    : "";
  const normalizedCron = cron.trim().split(/\s+/).join(" ");
  const onceTimeUnchanged = Boolean(
    automation &&
      automation.type === "once" &&
      type === "once" &&
      timezone === automation.timezone &&
      runAt === originalRunAt &&
      automation.run_at,
  );

  const onceRequestValue = (): string | null => {
    if (type !== "once" || !runAt) {
      return null;
    }
    if (onceTimeUnchanged && automation?.run_at) {
      return instantToZonedIso(automation.run_at, timezone);
    }
    return localInputToIso(runAt, timezone);
  };

  const payload = (): AutomationDraftInput => ({
    name,
    goal,
    acceptance_criteria: acceptance,
    input_template_id: templateId || null,
    type,
    timezone,
    run_at: onceRequestValue(),
    cron: type === "recurring" ? normalizedCron : null,
  });

  const timeRuleChanged = (): boolean => {
    if (!automation) {
      return true;
    }
    if (
      automation.type !== type ||
      automation.timezone !== timezone
    ) {
      return true;
    }
    if (type === "once") {
      return runAt !== originalRunAt;
    }
    return normalizedCron !== automation.cron;
  };

  const preview = async () => {
    setPreviewing(true);
    setPreviewError(null);
    try {
      const result = await previewAutomation({
        type: payload().type,
        timezone: payload().timezone,
        run_at: payload().run_at,
        cron: payload().cron,
      });
      setUpcoming(result.upcoming);
      return result.upcoming;
    } catch (caught) {
      setUpcoming([]);
      setPreviewError(errorText(caught));
      throw caught;
    } finally {
      setPreviewing(false);
    }
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (saving || !name.trim() || !goal.trim()) {
      return;
    }
    setSaving(true);
    setError(null);
    try {
      if (timeRuleChanged()) {
        await preview();
      }
      const result = automation
        ? await updateAutomation(automation.automation_id, payload())
        : await createAutomation(payload());
      onSaved(result);
    } catch (caught) {
      setError(`保存失败：${errorText(caught)}`);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="automation-page automation-editor-page">
      <button
        className="button button--ghost task-back"
        type="button"
        onClick={onCancel}
      >
        ← 返回 Automation
      </button>
      <header className="page-heading">
        <div>
          <span className="eyebrow">
            {automation ? "EDIT SCHEDULE" : "NEW SCHEDULE"}
          </span>
          <h1>{automation ? "编辑 Automation" : "新建 Automation"}</h1>
          <p>
            保存前会校验时间与偏移；编辑成功会递增版本，但不会修改历史 Task。
          </p>
        </div>
      </header>
      <form
        className="automation-editor-card"
        onSubmit={(event) => void submit(event)}
      >
        <div className="automation-form-grid">
          <label className="automation-field automation-field--wide">
            <span>名称</span>
            <input
              required
              maxLength={200}
              value={name}
              placeholder="例如：每周会员反馈摘要"
              onChange={(event) => setName(event.target.value)}
            />
          </label>
          <label className="automation-field automation-field--wide">
            <span>工作目标</span>
            <textarea
              required
              rows={7}
              value={goal}
              placeholder="每次触发时交给 Task 的完整目标"
              onChange={(event) => setGoal(event.target.value)}
            />
          </label>
          <label className="automation-field automation-field--wide">
            <span>验收要求（可空）</span>
            <textarea
              rows={4}
              value={acceptance}
              placeholder="人工审阅时需要核对的内容"
              onChange={(event) => setAcceptance(event.target.value)}
            />
          </label>
          <label className="automation-field automation-field--wide">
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
                "触发时模板失效会让整笔事务回滚，不会改为空工作区继续。"}
            </small>
          </label>
          <label className="automation-field">
            <span>时间类型</span>
            <select
              value={type}
              onChange={(event) => {
                setType(event.target.value as AutomationType);
                setUpcoming([]);
              }}
            >
              <option value="recurring">循环计划</option>
              <option value="once">指定时间一次</option>
            </select>
          </label>
          <label className="automation-field">
            <span>IANA 时区</span>
            <input
              required
              value={timezone}
              placeholder="Asia/Shanghai"
              onChange={(event) => setTimezone(event.target.value)}
            />
          </label>
          {type === "recurring" ? (
            <label className="automation-field automation-field--wide">
              <span>五段 Cron（分 时 日 月 周）</span>
              <input
                required
                value={cron}
                placeholder="0 9 * * 1-5"
                onChange={(event) => setCron(event.target.value)}
              />
              <small>
                支持数值、列表、范围和步长；周日为 0 或 7。日期与星期都受限时
                使用 OR。
              </small>
            </label>
          ) : (
            <label className="automation-field automation-field--wide">
              <span>当地执行时间</span>
              <input
                required
                type="datetime-local"
                value={runAt}
                onChange={(event) => setRunAt(event.target.value)}
              />
              <small>
                按上方 IANA 时区解释；服务端会核对 UTC 偏移并拒绝不存在的
                当地时间和已过去的时间。
              </small>
            </label>
          )}
        </div>

        <div className="automation-preview-panel">
          <div>
            <strong>计划预览</strong>
            <p>
              最多显示 3 个有效计划点，同时给出当地时间和 UTC。
            </p>
          </div>
          <button
            className="button"
            type="button"
            disabled={previewing}
            onClick={() => void preview().catch(() => undefined)}
          >
            {previewing ? "正在计算…" : "预览接下来 3 次"}
          </button>
          {previewError && (
            <p className="task-form-error" role="alert">
              {previewError}
            </p>
          )}
          {upcoming.length > 0 && (
            <ol className="automation-preview-list">
              {upcoming.map((item) => (
                <li key={item.utc}>
                  <strong>{item.local}</strong>
                  <span>UTC {item.utc}</span>
                </li>
              ))}
            </ol>
          )}
        </div>

        <div className="automation-form-note">
          停用或编辑不会取消已创建 Task。计划使用单后端实例、单进程
          Scheduler；重叠固定为跳过。
        </div>
        {error && (
          <p className="task-form-error" role="alert">
            {error}
          </p>
        )}
        <div className="task-form-actions">
          <button className="button" type="button" onClick={onCancel}>
            取消
          </button>
          <button
            className="button button--primary"
            type="submit"
            disabled={
              saving || !name.trim() || !goal.trim() || !timezone.trim()
            }
          >
            {saving
              ? "正在保存…"
              : automation
                ? "保存并递增版本"
                : "创建并启用"}
          </button>
        </div>
      </form>
    </div>
  );
}

function AutomationRunCard({
  automationId,
  timezone,
  run,
  onResolved,
}: {
  automationId: string;
  timezone: string;
  run: AutomationRun;
  onResolved: () => void;
}) {
  const [resolving, setResolving] = useState(false);
  const [note, setNote] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const resolve = async () => {
    if (!confirmed || !note.trim()) {
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      await resolveAutomationOverlap(automationId, run.run_id, {
        confirmed_stopped: true,
        resolution_note: note,
      });
      setResolving(false);
      onResolved();
    } catch (caught) {
      setError(errorText(caught));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <article className="automation-run-card">
      <div className="automation-run-card__top">
        <div>
          <span
            className={
              run.result === "created"
                ? "automation-result is-created"
                : "automation-result is-skipped"
            }
          >
            {RESULT_LABELS[run.result]}
          </span>
          <strong>
            计划 {formatZoned(run.scheduled_at, timezone)}
          </strong>
          <span>
            实际处理 {formatZoned(run.fired_at, timezone)}
          </span>
        </div>
        <small>rev {run.revision}</small>
      </div>
      {run.reason && <p className="automation-run-reason">{run.reason}</p>}
      {run.task_id && (
        <div className="automation-run-task">
          <span>关联 Task</span>
          <button
            type="button"
            onClick={() => go(`#/tasks/${run.task_id}`)}
          >
            {run.task?.title || "未知任务"}
          </button>
          <code>{run.task?.status || "未知状态"}</code>
        </div>
      )}
      <details className="automation-snapshot">
        <summary>查看本次目标、验收与模板快照</summary>
        <dl>
          <div>
            <dt>目标</dt>
            <dd className="automation-preline">{run.goal}</dd>
          </div>
          <div>
            <dt>验收</dt>
            <dd className="automation-preline">
              {run.acceptance_criteria || "未填写"}
            </dd>
          </div>
          <div>
            <dt>输入模板</dt>
            <dd>{run.input_template_id || "空工作区"}</dd>
          </div>
        </dl>
      </details>

      {run.overlap_resolved_at ? (
        <div className="automation-resolution">
          <strong>已人工核查解除</strong>
          <span>
            {run.resolved_by} ·{" "}
            {formatZoned(run.overlap_resolved_at, timezone)}
          </span>
          <p>{run.resolution_note}</p>
        </div>
      ) : run.can_resolve_overlap ? (
        <div className="automation-resolve">
          {!resolving ? (
            <button
              className="button"
              type="button"
              onClick={() => setResolving(true)}
            >
              记录中断核查
            </button>
          ) : (
            <div>
              <strong>人工确认资源已停止</strong>
              <p>
                这只是责任确认，系统不会在事务内探测远程进程。
                解除后旧 Task 状态保持不变。
              </p>
              <label>
                <input
                  type="checkbox"
                  checked={confirmed}
                  onChange={(event) => setConfirmed(event.target.checked)}
                />
                我已核对旧任务相关进程、容器或外部资源
              </label>
              <textarea
                rows={3}
                value={note}
                maxLength={2000}
                aria-label="中断核查说明"
                placeholder="说明核查范围、结果和仍需人工关注的事项"
                onChange={(event) => setNote(event.target.value)}
              />
              {error && <p className="task-form-error">{error}</p>}
              <div className="task-form-actions">
                <button
                  className="button"
                  type="button"
                  onClick={() => setResolving(false)}
                >
                  取消
                </button>
                <button
                  className="button button--primary"
                  type="button"
                  disabled={!confirmed || !note.trim() || submitting}
                  onClick={() => void resolve()}
                >
                  {submitting ? "正在提交…" : "确认并解除阻塞"}
                </button>
              </div>
            </div>
          )}
        </div>
      ) : null}
    </article>
  );
}
