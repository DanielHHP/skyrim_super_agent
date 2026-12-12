import { useEffect, useMemo, useState, type FormEvent } from "react";

import {
  ApiError,
  cancelInboxProposal,
  confirmInboxProposal,
  getInboxBatch,
  getInboxCapabilities,
  injectInboxMockEvent,
  listInboxEvents,
  listInboxProposals,
  listInboxWorkItems,
  resolveInboxTodo,
  type InboxBatch,
  type InboxEvent,
  type InboxProposal,
  type InboxWorkItem,
} from "./api";

type View = "work" | "proposals" | "events";

const FIXTURES = [
  {
    id: "urgent-direct",
    label: "P0 私聊紧急会员异常",
    hint: "立即触发分析，并形成待确认任务建议。",
  },
  {
    id: "member-outage",
    label: "P1 同线程会员异常",
    hint: "等待一小时窗口，固定线程消息可合并。",
  },
  {
    id: "member-followup",
    label: "P1 同线程复现资料",
    hint: "与会员异常进入同一固定批次。",
  },
  {
    id: "compensation-question",
    label: "P1 补偿决策",
    hint: "形成人待办，不自动决定补偿。",
  },
  {
    id: "simple-ack",
    label: "忽略简单应答",
    hint: "规则直接 ignored，不启动模型。",
  },
  {
    id: "group-urgent",
    label: "P2 非定向紧急词",
    hint: "展示紧急词不会把普通群消息升级为 P0。",
  },
];

const WORK_LABELS: Record<string, string> = {
  batch_summary: "批次摘要",
  notification: "站内提醒",
  human_todo: "人待办",
  existing_task: "已有任务",
  task_state: "任务推进",
  task_waiting: "等待员工",
  task_delivery: "交付审阅",
};

const DISPOSITION_LABELS: Record<string, string> = {
  ignore: "忽略",
  summary: "摘要",
  notify: "站内提醒",
  human_todo: "人待办",
  existing_task: "关联已有任务",
  task_candidate: "任务建议",
};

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

function goTask(taskId: string) {
  window.location.hash = `#/tasks/${encodeURIComponent(taskId)}`;
}

export default function InboxPage() {
  const [view, setView] = useState<View>("work");
  const [events, setEvents] = useState<InboxEvent[]>([]);
  const [proposals, setProposals] = useState<InboxProposal[]>([]);
  const [workItems, setWorkItems] = useState<InboxWorkItem[]>([]);
  const [fixtureId, setFixtureId] = useState(FIXTURES[0].id);
  const [externalId, setExternalId] = useState(
    () => `mock-event-${Date.now()}`,
  );
  const [text, setText] = useState("");
  const [batch, setBatch] = useState<InboxBatch | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [mockSourceEnabled, setMockSourceEnabled] = useState<
    boolean | null
  >(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const selectedFixture = useMemo(
    () => FIXTURES.find((item) => item.id === fixtureId) || FIXTURES[0],
    [fixtureId],
  );

  const refresh = async () => {
    try {
      const [nextEvents, nextProposals, nextWorkItems, capabilities] =
        await Promise.all([
          listInboxEvents(),
          listInboxProposals(),
          listInboxWorkItems("open"),
          getInboxCapabilities(),
        ]);
      setEvents(nextEvents);
      setProposals(nextProposals);
      setWorkItems(nextWorkItems);
      setMockSourceEnabled(capabilities.mock_source_enabled);
      setError(null);
    } catch (caught) {
      setError(`Inbox 数据加载失败：${errorText(caught)}`);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    let active = true;
    let timer = 0;
    const load = async () => {
      if (document.visibilityState === "hidden") {
        return;
      }
      await refresh();
      if (active) {
        timer = window.setTimeout(load, 4000);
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

  const inject = async (event: FormEvent) => {
    event.preventDefault();
    setBusy("inject");
    setError(null);
    try {
      const result = await injectInboxMockEvent({
        fixture_id: fixtureId,
        external_event_id: externalId.trim(),
        text: text.trim() || undefined,
      });
      setNotice(
        `${result.duplicate ? "重复消息已返回原记录" : "消息已保存"}：${
          result.priority
        } · ${result.triage_reason}`,
      );
      setExternalId(`mock-event-${Date.now()}`);
      setText("");
      window.setTimeout(() => void refresh(), 800);
    } catch (caught) {
      setError(`注入 Mock 消息失败：${errorText(caught)}`);
    } finally {
      setBusy(null);
    }
  };

  const openBatch = async (batchId: string) => {
    setBusy(`batch:${batchId}`);
    try {
      setBatch(await getInboxBatch(batchId));
    } catch (caught) {
      setError(`批次读取失败：${errorText(caught)}`);
    } finally {
      setBusy(null);
    }
  };

  const decideProposal = async (
    proposal: InboxProposal,
    action: "confirm" | "cancel",
  ) => {
    setBusy(`proposal:${proposal.proposal_id}`);
    setError(null);
    try {
      if (action === "confirm") {
        const result = await confirmInboxProposal(proposal.proposal_id);
        setNotice(
          result.reused
            ? `已恢复原确认结果：Task ${result.task_id}`
            : `已创建 queued Task ${result.task_id}`,
        );
      } else {
        await cancelInboxProposal(proposal.proposal_id);
        setNotice("已取消未消费的任务建议，不会创建 Task。");
      }
      await refresh();
    } catch (caught) {
      setError(`处理任务建议失败：${errorText(caught)}`);
    } finally {
      setBusy(null);
    }
  };

  const resolveTodo = async (
    item: InboxWorkItem,
    status: "done" | "dismissed",
  ) => {
    setBusy(`todo:${item.work_item_id}`);
    setError(null);
    try {
      await resolveInboxTodo(item.work_item_id, {
        status,
        expected_version: item.version,
        request_id: `resolve-${item.work_item_id}-${Date.now()}`,
      });
      setNotice(status === "done" ? "人待办已标记完成。" : "人待办已忽略。");
      await refresh();
    } catch (caught) {
      setError(`处理人待办失败：${errorText(caught)}`);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="inbox-page">
      <header className="page-heading inbox-heading">
        <div>
          <span className="eyebrow">INBOX</span>
          <h1>收件箱</h1>
          <p>
            {mockSourceEnabled === null
              ? "正在读取当前部署的 Inbox 能力配置。"
              : mockSourceEnabled
                ? "受控 Mock 消息先保存、过滤和固定批次，再由 SuperAgent 独立后台分析形成可检查建议。"
                : "Mock 功能已关闭；当前版本尚未接入真实渠道，已有历史记录和任务跟踪仍可查看。"}
          </p>
        </div>
        <span className="inbox-mode-chip">
          {mockSourceEnabled === null
            ? "配置加载中"
            : mockSourceEnabled
              ? "Mock 教学来源"
              : "Mock 已关闭"}
        </span>
      </header>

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

      {mockSourceEnabled && (
        <section className="inbox-inject">
          <div>
            <span>受控注入</span>
            <h2>登记一条 Mock 消息</h2>
            <p>
              员工、来源、私聊/@ 与紧急属性均由服务端 fixture
              决定，浏览器不能自报 owner。
            </p>
          </div>
          <form onSubmit={(event) => void inject(event)}>
            <label>
              <span>Fixture</span>
              <select
                value={fixtureId}
                onChange={(event) => setFixtureId(event.target.value)}
              >
                {FIXTURES.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span>稳定外部 ID</span>
              <input
                required
                value={externalId}
                maxLength={255}
                onChange={(event) => setExternalId(event.target.value)}
              />
            </label>
            <label className="inbox-inject__text">
              <span>受限文本（可选）</span>
              <input
                value={text}
                placeholder="留空使用 fixture 默认文本"
                onChange={(event) => setText(event.target.value)}
              />
            </label>
            <p>{selectedFixture.hint}</p>
            <button
              className="button button--primary"
              type="submit"
              disabled={busy === "inject" || !externalId.trim()}
            >
              {busy === "inject" ? "正在保存…" : "保存消息"}
            </button>
          </form>
        </section>
      )}

      <div className="inbox-tabs" role="tablist" aria-label="Inbox 视图">
        {(
          [
            ["work", `需要行动 ${workItems.length}`],
            ["proposals", `建议 ${proposals.length}`],
            ["events", `原消息 ${events.length}`],
          ] as Array<[View, string]>
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={view === id}
            className={view === id ? "is-active" : undefined}
            onClick={() => setView(id)}
          >
            {label}
          </button>
        ))}
      </div>

      {loading && <p className="task-loading">正在读取 Inbox…</p>}

      {view === "work" && (
        <section className="inbox-work-list">
          {!workItems.length && !loading ? (
            <div className="empty-state task-empty">
              <h2>暂无需要行动的工作</h2>
              <p>
                摘要、提醒、待办、草案和任务等待会以真实数据库状态显示。
              </p>
            </div>
          ) : (
            workItems.map((item) => (
              <article className="inbox-work-card" key={item.work_item_id}>
                <header>
                  <span>{WORK_LABELS[item.type] || item.type}</span>
                  <time>{formatTime(item.created_at)}</time>
                </header>
                <h2>{item.title}</h2>
                <p>{item.detail}</p>
                <div className="inbox-work-actions">
                  {item.task_id && (
                    <button
                      className="button button--small"
                      type="button"
                      onClick={() => goTask(item.task_id!)}
                    >
                      打开真实 Task
                    </button>
                  )}
                  {item.proposal?.batch_id && (
                    <button
                      className="button button--small"
                      type="button"
                      onClick={() => void openBatch(item.proposal!.batch_id)}
                    >
                      查看固定批次
                    </button>
                  )}
                  {item.type === "human_todo" && (
                    <>
                      <button
                        className="button button--small"
                        type="button"
                        disabled={busy === `todo:${item.work_item_id}`}
                        onClick={() => void resolveTodo(item, "done")}
                      >
                        标记完成
                      </button>
                      <button
                        className="button button--small"
                        type="button"
                        disabled={busy === `todo:${item.work_item_id}`}
                        onClick={() => void resolveTodo(item, "dismissed")}
                      >
                        忽略
                      </button>
                    </>
                  )}
                </div>
              </article>
            ))
          )}
        </section>
      )}

      {view === "proposals" && (
        <section className="inbox-proposal-list">
          {!proposals.length && !loading ? (
            <div className="empty-state task-empty">
              <h2>暂无建议</h2>
              <p>分析批次完成后，六类结构化结果会保存在这里。</p>
            </div>
          ) : (
            proposals.map((proposal) => (
              <article
                className="inbox-proposal-card"
                key={proposal.proposal_id}
              >
                <header>
                  <span>
                    {DISPOSITION_LABELS[proposal.disposition] ||
                      proposal.disposition}
                  </span>
                  <small>{proposal.draft_status}</small>
                </header>
                <h2>
                  {String(
                    proposal.payload.title ||
                      proposal.proposal_key,
                  )}
                </h2>
                <p>{proposal.explanation}</p>
                {proposal.disposition === "task_candidate" && (
                  <dl>
                    <div>
                      <dt>目标</dt>
                      <dd>{String(proposal.payload.goal || "—")}</dd>
                    </div>
                    <div>
                      <dt>验收</dt>
                      <dd>
                        {String(
                          proposal.payload.acceptance_criteria || "—",
                        )}
                      </dd>
                    </div>
                  </dl>
                )}
                <div className="inbox-work-actions">
                  <button
                    className="button button--small"
                    type="button"
                    onClick={() => void openBatch(proposal.batch_id)}
                  >
                    固定批次
                  </button>
                  {proposal.task_id && (
                    <button
                      className="button button--small"
                      type="button"
                      onClick={() => goTask(proposal.task_id!)}
                    >
                      打开 Task
                    </button>
                  )}
                  {proposal.disposition === "task_candidate" &&
                    proposal.draft_status === "pending" && (
                      <>
                        <button
                          className="button button--primary button--small"
                          type="button"
                          disabled={
                            busy ===
                            `proposal:${proposal.proposal_id}`
                          }
                          onClick={() =>
                            void decideProposal(proposal, "confirm")
                          }
                        >
                          确认创建任务
                        </button>
                        <button
                          className="button button--small"
                          type="button"
                          disabled={
                            busy ===
                            `proposal:${proposal.proposal_id}`
                          }
                          onClick={() =>
                            void decideProposal(proposal, "cancel")
                          }
                        >
                          取消建议
                        </button>
                      </>
                    )}
                </div>
              </article>
            ))
          )}
        </section>
      )}

      {view === "events" && (
        <section className="inbox-event-card">
          {!events.length && !loading ? (
            <div className="empty-state task-empty">
              <h2>暂无原始消息</h2>
              <p>使用上方受控注入创建第一条 Mock 消息。</p>
            </div>
          ) : (
            <div className="inbox-event-list">
              {events.map((event) => (
                <article key={event.event_id}>
                  <header>
                    <span
                      className={`inbox-priority is-${event.priority.toLowerCase()}`}
                    >
                      {event.priority}
                    </span>
                    <strong>{event.sender_id || "未知发送人"}</strong>
                    <small>{event.status}</small>
                    <time>{formatTime(event.received_at)}</time>
                  </header>
                  <pre>{event.text || "—"}</pre>
                  <footer>
                    <span>{event.triage_reason}</span>
                    {event.truncated && <strong>内容已截断</strong>}
                    {event.batch_id && (
                      <button
                        type="button"
                        onClick={() => void openBatch(event.batch_id!)}
                      >
                        固定批次 {event.batch_id}
                      </button>
                    )}
                  </footer>
                </article>
              ))}
            </div>
          )}
        </section>
      )}

      {batch && (
        <section className="inbox-batch-drawer">
          <header>
            <div>
              <span>FIXED BATCH</span>
              <h2>{batch.batch_id}</h2>
            </div>
            <button type="button" onClick={() => setBatch(null)}>
              关闭
            </button>
          </header>
          <div className="inbox-batch-meta">
            <span>{batch.status}</span>
            <span>{batch.priority}</span>
            <span>
              尝试 {batch.active_attempt} / {batch.attempt_count}
            </span>
            <span>{batch.events.length} 条固定消息</span>
          </div>
          {batch.summary && <p>{batch.summary}</p>}
          <div className="inbox-batch-events">
            {batch.events.map((event) => (
              <article key={event.event_id}>
                <strong>{event.sender_id}</strong>
                <pre>{event.text}</pre>
              </article>
            ))}
          </div>
          {batch.runs.map((run) => (
            <div className="inbox-batch-run" key={run.run_id}>
              <strong>
                {run.purpose} · {run.status}
              </strong>
              {run.agent && (
                <span>
                  {run.agent.name || "SuperAgent"} ·{" "}
                  {run.agent.kind || "agent"} rev{" "}
                  {run.agent.revision ?? "—"}
                </span>
              )}
              <span>
                Mock / {run.environment} · 清理{" "}
                {run.cleanup_confirmed === null
                  ? "未确认"
                  : run.cleanup_confirmed
                    ? "已确认"
                    : "未确认"}
              </span>
            </div>
          ))}
          {batch.error && (
            <div className="task-run-error">
              <strong>{batch.error.code}</strong>
              <span>{batch.error.message}</span>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
