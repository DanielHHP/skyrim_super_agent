import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";

import {
  ApiError,
  cancelAgentDraft,
  cancelTaskDraft,
  confirmAgentDraft,
  confirmTaskDraft,
  continueAgentDraft,
  continueTaskDraft,
  createChatSession,
  createAgentSession,
  getChatHistory,
  listAgents,
  listAgentDrafts,
  listAgentSessions,
  listChatSessions,
  listTaskDrafts,
  selectAgentSession,
  sendChatMessage,
  stopChatRun,
  type Agent,
  type AgentDraft,
  type ChatMessage,
  type ChatSession,
  type ChatStreamEvent,
  type ChatUsage,
  type NormalizedUsage,
  type RoutingDetail,
  type TaskDraft,
} from "./api";
import ServiceStatus from "./ServiceStatus";
import { consumeChatStream } from "./sse";

const SESSION_STATUS: Record<string, string> = {
  idle: "空闲",
  running: "执行中",
  save_failed: "保存失败",
  blocked: "已阻塞",
  pending: "等待中",
  succeeded: "已完成",
  failed: "失败",
  cancelled: "已取消",
  timed_out: "已超时",
  stopping: "停止中",
  disconnected: "连接异常",
  unknown: "状态未知",
};

const DRAFT_STATUS: Record<string, string> = {
  pending: "待确认",
  confirmed: "已确认，尚未创建",
  consumed: "任务已创建",
  cancelled: "已取消",
  expired: "已过期",
};

const AGENT_DRAFT_STATUS: Record<string, string> = {
  pending: "待确认",
  confirmed: "已确认，尚未创建",
  consumed: "Agent 已创建",
  cancelled: "已取消",
  expired: "已过期",
};

function statusLabel(status: string | null | undefined): string {
  return status ? SESSION_STATUS[status] || status : "";
}

function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    return `${error.message}（${error.code}）`;
  }
  return error instanceof Error ? error.message : "请求失败";
}

function formatTime(value: string): string {
  const timestamp = new Date(value);
  if (Number.isNaN(timestamp.getTime())) {
    return "";
  }
  return new Intl.DateTimeFormat("zh-CN", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(timestamp);
}

function optimisticMessage(
  id: string,
  role: "user" | "assistant",
  content: string,
  runId: string,
): ChatMessage {
  return {
    message_id: id,
    run_id: runId,
    role,
    content,
    status: role === "assistant" ? "pending" : null,
    truncated: false,
    error: null,
    usage: null,
    created_at: new Date().toISOString(),
  };
}

function updateAssistant(
  messages: ChatMessage[],
  assistantId: string,
  update: (message: ChatMessage) => ChatMessage,
): ChatMessage[] {
  return messages.map((message) =>
    message.message_id === assistantId ? update(message) : message,
  );
}

function UsageSummary({
  usage,
  normalized,
  route,
}: {
  usage: ChatUsage | null;
  normalized?: NormalizedUsage | null;
  route?: RoutingDetail | null;
}) {
  if (!usage && !normalized && !route) {
    return null;
  }
  const parts: string[] = [];
  const input = normalized?.input_tokens ?? usage?.input_tokens;
  const output = normalized?.output_tokens ?? usage?.output_tokens;
  if (input !== null && input !== undefined) {
    parts.push(`输入 ${input}`);
  }
  if (output !== null && output !== undefined) {
    parts.push(`输出 ${output}`);
  }
  if (route) {
    parts.push(`${route.selected_cli}/${route.selected_model}`);
  }
  if (normalized?.cost_status === "estimated" && normalized.estimated_cost) {
    parts.push(
      `估算 ${normalized.estimated_currency || ""} ${normalized.estimated_cost}`,
    );
  } else if (normalized && !normalized.complete) {
    parts.push("用量未知");
  }
  if (normalized?.is_mock || usage?.source === "mock_test_data") {
    parts.push("Mock 测试用量");
  } else if (usage?.source) {
    parts.push(usage.source);
  }
  if (usage?.cost !== null && usage?.cost !== undefined) {
    parts.push(
      `${usage.currency || ""} ${usage.cost.toFixed(4)}`.trim(),
    );
  }
  if (route?.quota) {
    parts.push(
      route.quota.overage
        ? "额度超额"
        : route.quota.status === "settled"
          ? "额度已结算"
          : route.quota.status === "unknown"
            ? "额度待核查"
            : "已预留",
    );
  }
  if (!parts.length) {
    return null;
  }
  return <span className="message-usage">{parts.join(" · ")}</span>;
}

export default function ChatWorkbench({
  initialAgentId = null,
}: {
  initialAgentId?: string | null;
}) {
  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [activeAgent, setActiveAgent] = useState<Agent | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [drafts, setDrafts] = useState<TaskDraft[]>([]);
  const [agentDrafts, setAgentDrafts] = useState<AgentDraft[]>([]);
  const [selectedSession, setSelectedSession] =
    useState<ChatSession | null>(null);
  const [draft, setDraft] = useState("");
  const [loadingSessions, setLoadingSessions] = useState(true);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [sending, setSending] = useState(false);
  const [creating, setCreating] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [composerError, setComposerError] = useState<string | null>(
    null,
  );
  const [draftBusyId, setDraftBusyId] = useState<string | null>(null);
  const [draftLiveText, setDraftLiveText] = useState("");
  const streamAbortRef = useRef<AbortController | null>(null);
  const messageScrollRef = useRef<HTMLDivElement | null>(null);

  const refreshSessions = useCallback(async () => {
    let preferredSessionId: string | null = null;
    const next = activeAgent
      ? await listAgentSessions(activeAgent.agent_id).then((data) => {
          preferredSessionId = data.current_session_id;
          return data.sessions.map((session) => ({
          session_id: session.session_id,
          agent_id: session.agent_id,
          agent: {
            agent_id: activeAgent.agent_id,
            kind: activeAgent.kind,
            name: activeAgent.name,
            avatar: activeAgent.avatar,
            status: activeAgent.status,
          },
          title: session.title,
          status: session.status,
          updated_at: session.updated_at,
          error: null,
          }));
        })
      : await listChatSessions();
    setSessions(next);
    setSelectedId((current) => {
      if (current && next.some((item) => item.session_id === current)) {
        return current;
      }
      return preferredSessionId || next[0]?.session_id || null;
    });
    return next;
  }, [activeAgent]);

  const refreshMessages = useCallback(async (sessionId: string) => {
    const history = await getChatHistory(sessionId);
    setMessages(history.messages);
    setSessions((current) =>
      current.map((session) =>
        session.session_id === sessionId
          ? {
              ...session,
              title: history.title,
              status: history.status,
              error: history.error,
            }
          : session,
      ),
    );
    setSelectedSession((current) =>
      current?.session_id === sessionId
        ? {
            ...current,
            title: history.title,
            status: history.status,
            error: history.error,
          }
        : current,
    );
    return history;
  }, []);

  const refreshDrafts = useCallback(async (sessionId: string) => {
    const nextTasks = await listTaskDrafts(sessionId);
    setDrafts(nextTasks);
    let nextAgents: AgentDraft[] = [];
    if (activeAgent) {
      nextAgents = await listAgentDrafts(sessionId);
      setAgentDrafts(nextAgents);
    } else {
      setAgentDrafts([]);
    }
    return { tasks: nextTasks, agents: nextAgents };
  }, [activeAgent]);

  useEffect(() => {
    if (!initialAgentId) {
      setActiveAgent(null);
      setAgents([]);
      return;
    }
    let active = true;
    listAgents()
      .then(async (data) => {
        const match =
          data.agents.find(
            (item) => item.agent_id === initialAgentId,
          ) || null;
        if (!active) {
          return;
        }
        setAgents(data.agents);
        setActiveAgent(match);
        if (!match) {
          setNotice("指定的 Agent 不存在或不可用。");
        }
      })
      .catch((error) => {
        if (active) {
          setNotice(`Agent 加载失败：${errorText(error)}`);
        }
      });
    return () => {
      active = false;
    };
  }, [initialAgentId]);

  useEffect(() => {
    let active = true;
    setLoadingSessions(true);
    refreshSessions()
      .catch((error) => {
        if (active) {
          setNotice(`会话列表加载失败：${errorText(error)}`);
        }
      })
      .finally(() => {
        if (active) {
          setLoadingSessions(false);
        }
      });
    return () => {
      active = false;
      streamAbortRef.current?.abort();
    };
  }, [refreshSessions]);

  useEffect(() => {
    if (!selectedId) {
      setMessages([]);
      setDrafts([]);
      setAgentDrafts([]);
      setSelectedSession(null);
      return;
    }
    streamAbortRef.current?.abort();
    streamAbortRef.current = null;
    setSending(false);
    let active = true;
    setLoadingMessages(true);
    setComposerError(null);
    refreshMessages(selectedId)
      .then((history) => {
        if (active) {
          setSelectedSession((current) =>
            current?.session_id === selectedId
              ? current
              : sessions.find(
                  (item) => item.session_id === selectedId,
                ) || {
                  session_id: history.session_id,
                  title: history.title,
                  status: history.status,
                  updated_at: new Date().toISOString(),
                  error: history.error,
                },
          );
        }
      })
      .catch((error) => {
        if (active) {
          setNotice(`消息加载失败：${errorText(error)}`);
        }
      })
      .finally(() => {
        if (active) {
          setLoadingMessages(false);
        }
      });
    refreshDrafts(selectedId).catch((error) => {
      if (active) {
        setNotice(`任务草案加载失败：${errorText(error)}`);
      }
    });
    return () => {
      active = false;
    };
  }, [refreshMessages, selectedId]);

  useEffect(() => {
    const target = messageScrollRef.current;
    if (target) {
      target.scrollTop = target.scrollHeight;
    }
  }, [messages]);

  const chooseSession = async (session: ChatSession) => {
    if (session.session_id === selectedId) {
      return;
    }
    if (activeAgent) {
      try {
        await selectAgentSession(
          activeAgent.agent_id,
          session.session_id,
        );
      } catch (error) {
        setNotice(`切换当前会话失败：${errorText(error)}`);
        return;
      }
    }
    streamAbortRef.current?.abort();
    streamAbortRef.current = null;
    setSending(false);
    setSelectedSession(session);
    setSelectedId(session.session_id);
  };

  const newSession = async () => {
    setCreating(true);
    setNotice(null);
    setComposerError(null);
    try {
      streamAbortRef.current?.abort();
      streamAbortRef.current = null;
      setSending(false);
      const created = activeAgent
        ? await createAgentSession(activeAgent.agent_id)
        : await createChatSession();
      const nextSession: ChatSession = {
        session_id: created.session_id,
        agent_id: created.agent_id,
        title: created.title,
        status: created.status,
        updated_at: created.created_at,
        error: null,
      };
      setSessions((current) => [nextSession, ...current]);
      setSelectedSession(nextSession);
      setSelectedId(nextSession.session_id);
      setMessages([]);
    } catch (error) {
      setNotice(`新建会话失败：${errorText(error)}`);
    } finally {
      setCreating(false);
    }
  };

  const send = async (event?: FormEvent) => {
    event?.preventDefault();
    if (
      !selectedId ||
      !draft.trim() ||
      sending ||
      selectedSession?.status !== "idle"
    ) {
      return;
    }
    const content = draft.trim();
    const sessionId = selectedId;
    const abort = new AbortController();
    streamAbortRef.current = abort;
    setSending(true);
    setComposerError(null);
    setNotice(null);
    try {
      const response = await sendChatMessage(
        sessionId,
        content,
        abort.signal,
      );
      setDraft("");
      const temporaryRunId = `pending-${Date.now()}`;
      const temporaryAssistantId = `assistant-${Date.now()}`;
      setMessages((current) => [
        ...current,
        optimisticMessage(
          `user-${Date.now()}`,
          "user",
          content,
          temporaryRunId,
        ),
        optimisticMessage(
          temporaryAssistantId,
          "assistant",
          "",
          temporaryRunId,
        ),
      ]);
      setSessions((current) =>
        current.map((session) =>
          session.session_id === sessionId
            ? { ...session, status: "running", error: null }
            : session,
        ),
      );
      setSelectedSession((current) =>
        current?.session_id === sessionId
          ? { ...current, status: "running", error: null }
          : current,
      );

      let assistantId = temporaryAssistantId;
      let receivedFinished = false;
      let saved = false;
      let streamError: string | null = null;
      await consumeChatStream(response, (streamEvent: ChatStreamEvent) => {
        if (streamEvent.session_id !== sessionId) {
          return;
        }
        if (streamEvent.type === "accepted") {
          const nextAssistantId = String(
            streamEvent.data.assistant_message_id || temporaryAssistantId,
          );
          const nextUserId = String(
            streamEvent.data.user_message_id || "",
          );
          assistantId = nextAssistantId;
          setMessages((current) =>
            current.map((message) => {
              if (
                message.role === "assistant" &&
                message.message_id === temporaryAssistantId
              ) {
                return {
                  ...message,
                  message_id: nextAssistantId,
                  run_id: streamEvent.run_id,
                };
              }
              if (
                message.role === "user" &&
                message.run_id === temporaryRunId
              ) {
                return {
                  ...message,
                  message_id: nextUserId || message.message_id,
                  run_id: streamEvent.run_id,
                };
              }
              return message;
            }),
          );
        } else if (streamEvent.type === "started") {
          setMessages((current) =>
            updateAssistant(current, assistantId, (message) => ({
              ...message,
              status: "running",
            })),
          );
        } else if (streamEvent.type === "output") {
          const text = String(streamEvent.data.text || "");
          const truncated = Boolean(streamEvent.data.truncated);
          setMessages((current) =>
            updateAssistant(current, assistantId, (message) => ({
              ...message,
              content: message.content + text,
              truncated: message.truncated || truncated,
            })),
          );
        } else if (streamEvent.type === "usage") {
          const usage = streamEvent.data as unknown as ChatUsage;
          setMessages((current) =>
            updateAssistant(current, assistantId, (message) => ({
              ...message,
              usage,
            })),
          );
        } else if (streamEvent.type === "error") {
          streamError = String(
            streamEvent.data.message || "Agent 执行失败",
          );
          const code = String(streamEvent.data.code || "AGENT_ERROR");
          setMessages((current) =>
            updateAssistant(current, assistantId, (message) => ({
              ...message,
              status: code === "save_failed" ? "save_failed" : "error",
              error: { code, message: streamError || "Agent 执行失败" },
            })),
          );
        } else if (streamEvent.type === "finished") {
          receivedFinished = true;
          saved = Boolean(streamEvent.data.saved);
          const status = String(streamEvent.data.status || "unknown");
          const truncated = Boolean(streamEvent.data.truncated);
          setMessages((current) =>
            updateAssistant(current, assistantId, (message) => ({
              ...message,
              status: saved ? status : "save_failed",
              truncated: message.truncated || truncated,
            })),
          );
        }
      });
      if (!receivedFinished) {
        setNotice(
          "流式连接在完成事件前关闭。后台可能已保存结果，请刷新查看。",
        );
        await refreshMessages(sessionId).catch(() => undefined);
      } else if (saved) {
        await refreshMessages(sessionId);
      } else {
        setNotice("回复已生成，但保存失败；该会话暂时不能继续发送。");
      }
      await refreshSessions().catch(() => undefined);
      await refreshDrafts(sessionId).catch(() => undefined);
    } catch (error) {
      if (abort.signal.aborted) {
        return;
      }
      setComposerError(errorText(error));
      setDraft(content);
      const rejectedBeforeStream =
        error instanceof ApiError &&
        error.status >= 400 &&
        error.status < 500;
      if (!rejectedBeforeStream) {
        setNotice(
          "连接异常，消息可能已经保存。请先刷新历史确认后再决定是否重发。",
        );
        await refreshMessages(sessionId).catch(() => undefined);
        await refreshSessions().catch(() => undefined);
      }
    } finally {
      if (streamAbortRef.current === abort) {
        streamAbortRef.current = null;
        setSending(false);
      }
    }
  };

  const stop = async () => {
    if (!selectedId) {
      return;
    }
    setNotice("正在请求停止；确认退出前会话仍保持占用。");
    try {
      const result = await stopChatRun(selectedId);
      if (!result.accepted) {
        setNotice("当前没有可停止的运行，正在刷新状态。");
        await refreshMessages(selectedId).catch(() => undefined);
        await refreshSessions().catch(() => undefined);
        return;
      }
      for (let attempt = 0; attempt < 20; attempt += 1) {
        await new Promise((resolve) => window.setTimeout(resolve, 500));
        const history = await refreshMessages(selectedId);
        if (history.status !== "running") {
          await refreshSessions().catch(() => undefined);
          setNotice("运行已结束，保存结果已刷新。");
          return;
        }
      }
      setNotice("停止仍在确认资源退出。请稍后刷新查看结果。");
    } catch (error) {
      setNotice(`停止请求失败：${errorText(error)}`);
    }
  };

  const continueConfirmedDraft = async (taskDraft: TaskDraft) => {
    if (
      !selectedId ||
      sending ||
      selectedSession?.status !== "idle" ||
      taskDraft.status !== "confirmed"
    ) {
      return;
    }
    const sessionId = selectedId;
    const abort = new AbortController();
    streamAbortRef.current = abort;
    setSending(true);
    setDraftBusyId(taskDraft.draft_id);
    setDraftLiveText("");
    setNotice("已进入确认后的继续运行，正在通过 MCP 创建任务。");
    setSessions((current) =>
      current.map((session) =>
        session.session_id === sessionId
          ? { ...session, status: "running", error: null }
          : session,
      ),
    );
    setSelectedSession((current) =>
      current?.session_id === sessionId
        ? { ...current, status: "running", error: null }
        : current,
    );
    try {
      const response = await continueTaskDraft(
        sessionId,
        taskDraft.draft_id,
        abort.signal,
      );
      let finished = false;
      let saved = false;
      await consumeChatStream(response, (streamEvent) => {
        if (streamEvent.type === "output") {
          const text = String(streamEvent.data.text || "");
          setDraftLiveText((current) => current + text);
        } else if (streamEvent.type === "error") {
          setNotice(
            String(streamEvent.data.message || "继续运行失败"),
          );
        } else if (streamEvent.type === "finished") {
          finished = true;
          saved = Boolean(streamEvent.data.saved);
        }
      });
      await refreshMessages(sessionId).catch(() => undefined);
      const nextDrafts = await refreshDrafts(sessionId).catch(
        () => ({ tasks: [], agents: [] }),
      );
      await refreshSessions().catch(() => undefined);
      const currentDraft = nextDrafts.tasks.find(
        (item) => item.draft_id === taskDraft.draft_id,
      );
      if (currentDraft?.task_id) {
        setNotice(`任务已创建：${currentDraft.task_id}`);
      } else if (!finished) {
        setNotice(
          "继续运行连接在完成事件前关闭；请先刷新草案，确认是否已创建任务。",
        );
      } else if (!saved) {
        setNotice("继续运行已结束，但回复保存失败。");
      } else {
        setNotice("继续运行已结束，但尚未发现真实任务关联。");
      }
    } catch (error) {
      if (abort.signal.aborted) {
        return;
      }
      setNotice(`继续运行失败：${errorText(error)}`);
      await refreshMessages(sessionId).catch(() => undefined);
      await refreshDrafts(sessionId).catch(() => undefined);
      await refreshSessions().catch(() => undefined);
    } finally {
      if (streamAbortRef.current === abort) {
        streamAbortRef.current = null;
      }
      setDraftBusyId(null);
      setDraftLiveText("");
      setSending(false);
    }
  };

  const confirmAndContinue = async (taskDraft: TaskDraft) => {
    if (!selectedId || draftBusyId) {
      return;
    }
    setDraftBusyId(taskDraft.draft_id);
    setNotice("正在保存人工确认。");
    try {
      const confirmed = await confirmTaskDraft(
        selectedId,
        taskDraft.draft_id,
      );
      setDrafts((current) =>
        current.map((item) =>
          item.draft_id === confirmed.draft_id ? confirmed : item,
        ),
      );
      if (selectedSession?.status !== "idle" || sending) {
        setNotice(
          "草案已确认。当前聊天仍在运行，结束后再点击“重试创建任务”。",
        );
        return;
      }
      await continueConfirmedDraft(confirmed);
    } catch (error) {
      setNotice(`确认失败：${errorText(error)}`);
      await refreshDrafts(selectedId).catch(() => undefined);
    } finally {
      setDraftBusyId((current) =>
        current === taskDraft.draft_id ? null : current,
      );
    }
  };

  const cancelDraft = async (taskDraft: TaskDraft) => {
    if (!selectedId || draftBusyId) {
      return;
    }
    setDraftBusyId(taskDraft.draft_id);
    try {
      await cancelTaskDraft(selectedId, taskDraft.draft_id);
      await refreshDrafts(selectedId);
      setNotice("任务草案已取消。");
    } catch (error) {
      setNotice(`取消失败：${errorText(error)}`);
      await refreshDrafts(selectedId).catch(() => undefined);
    } finally {
      setDraftBusyId(null);
    }
  };

  const continueConfirmedAgentDraft = async (
    agentDraft: AgentDraft,
  ) => {
    if (
      !selectedId ||
      sending ||
      selectedSession?.status !== "idle" ||
      agentDraft.status !== "confirmed"
    ) {
      return;
    }
    const sessionId = selectedId;
    const abort = new AbortController();
    streamAbortRef.current = abort;
    setSending(true);
    setDraftBusyId(agentDraft.draft_id);
    setDraftLiveText("");
    setNotice("已进入确认后的继续运行，正在通过 MCP 创建数字员工。");
    setSelectedSession((current) =>
      current?.session_id === sessionId
        ? { ...current, status: "running", error: null }
        : current,
    );
    try {
      const response = await continueAgentDraft(
        sessionId,
        agentDraft.draft_id,
        abort.signal,
      );
      let finished = false;
      let saved = false;
      await consumeChatStream(response, (streamEvent) => {
        if (streamEvent.type === "output") {
          setDraftLiveText(
            (current) =>
              current + String(streamEvent.data.text || ""),
          );
        } else if (streamEvent.type === "finished") {
          finished = true;
          saved = Boolean(streamEvent.data.saved);
        }
      });
      await refreshMessages(sessionId).catch(() => undefined);
      const next = await refreshDrafts(sessionId).catch(() => ({
        tasks: [],
        agents: [],
      }));
      await refreshSessions().catch(() => undefined);
      const current = next.agents.find(
        (item) => item.draft_id === agentDraft.draft_id,
      );
      if (current?.created_agent_id) {
        setNotice(`数字员工已创建：${current.created_agent_id}`);
      } else if (!finished) {
        setNotice("连接提前关闭；请刷新草案确认是否已创建 Agent。");
      } else if (!saved) {
        setNotice("继续运行已结束，但回复保存失败。");
      } else {
        setNotice("继续运行已结束，但尚未发现真实 Agent ID。");
      }
    } catch (error) {
      if (!abort.signal.aborted) {
        setNotice(`继续运行失败：${errorText(error)}`);
      }
      await refreshDrafts(sessionId).catch(() => undefined);
    } finally {
      if (streamAbortRef.current === abort) {
        streamAbortRef.current = null;
      }
      setDraftBusyId(null);
      setDraftLiveText("");
      setSending(false);
    }
  };

  const confirmAndContinueAgent = async (agentDraft: AgentDraft) => {
    if (!selectedId || draftBusyId) {
      return;
    }
    setDraftBusyId(agentDraft.draft_id);
    setNotice("正在保存数字员工草案的人工确认。");
    try {
      const confirmed = await confirmAgentDraft(
        selectedId,
        agentDraft.draft_id,
      );
      setAgentDrafts((current) =>
        current.map((item) =>
          item.draft_id === confirmed.draft_id ? confirmed : item,
        ),
      );
      if (selectedSession?.status !== "idle" || sending) {
        setNotice(
          "草案已确认。当前聊天仍在运行，结束后再点击“重试创建”。",
        );
        return;
      }
      await continueConfirmedAgentDraft(confirmed);
    } catch (error) {
      setNotice(`确认失败：${errorText(error)}`);
      await refreshDrafts(selectedId).catch(() => undefined);
    } finally {
      setDraftBusyId((current) =>
        current === agentDraft.draft_id ? null : current,
      );
    }
  };

  const cancelAgent = async (agentDraft: AgentDraft) => {
    if (!selectedId || draftBusyId) {
      return;
    }
    setDraftBusyId(agentDraft.draft_id);
    try {
      await cancelAgentDraft(selectedId, agentDraft.draft_id);
      await refreshDrafts(selectedId);
      setNotice("数字员工草案已取消。");
    } catch (error) {
      setNotice(`取消失败：${errorText(error)}`);
      await refreshDrafts(selectedId).catch(() => undefined);
    } finally {
      setDraftBusyId(null);
    }
  };

  const onComposerKeyDown = (
    event: KeyboardEvent<HTMLTextAreaElement>,
  ) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      void send();
    }
  };

  const busy =
    sending ||
    selectedSession?.status === "running" ||
    selectedSession?.status === "save_failed";
  const blocked = selectedSession?.status === "blocked";
  const canStop =
    sending || selectedSession?.status === "running";

  return (
    <div className="workbench">
      <aside className="agent-rail" aria-label="聊天会话列表">
        <div className="rail-heading">
          <span>聊天会话</span>
          <span className="count-pill">{sessions.length}</span>
        </div>
        {agents.length > 0 && (
          <label className="agent-switcher">
            <span>当前 Agent</span>
            <select
              value={activeAgent?.agent_id || ""}
              onChange={(event) => {
                const next =
                  agents.find(
                    (item) => item.agent_id === event.target.value,
                  ) || null;
                setActiveAgent(next);
                if (next) {
                  window.history.replaceState(
                    null,
                    "",
                    `#/workbench?agent=${encodeURIComponent(
                      next.agent_id,
                    )}`,
                  );
                }
                setSelectedId(null);
                setSelectedSession(null);
                setMessages([]);
                setDrafts([]);
                setAgentDrafts([]);
              }}
            >
              {agents.map((agent) => (
                <option value={agent.agent_id} key={agent.agent_id}>
                  {agent.kind === "super" ? "✦ " : ""}
                  {agent.name}
                </option>
              ))}
            </select>
          </label>
        )}
        <button
          className="button button--wide"
          type="button"
          onClick={() => void newSession()}
          disabled={creating}
        >
          {creating
            ? "正在新建…"
            : activeAgent
              ? `＋ 新建 ${activeAgent.name} 会话`
              : "＋ 新建聊天"}
        </button>
        {activeAgent && (
          <p className="agent-context-note">
            新会话不会自动继承其他会话的对话或 CLI 上下文。
          </p>
        )}
        <div className="session-list">
          {loadingSessions && <p className="side-empty">正在读取会话…</p>}
          {!loadingSessions && !sessions.length && (
            <div className="rail-empty">
              <span className="rail-empty__icon" aria-hidden="true">
                ＋
              </span>
              <p>新建一个聊天，开始执行工作目标。</p>
            </div>
          )}
          {sessions.map((session) => (
            <button
              className={
                session.session_id === selectedId
                  ? "session-item is-active"
                  : "session-item"
              }
              key={session.session_id}
              type="button"
              onClick={() => void chooseSession(session)}
            >
              <strong>{session.title}</strong>
              <span>
                <span
                  className={`status-dot status-dot--${session.status}`}
                  aria-hidden="true"
                />
                {statusLabel(session.status)} ·{" "}
                {formatTime(session.updated_at)}
              </span>
            </button>
          ))}
        </div>
      </aside>

      <main className="conversation" aria-label="对话工作台">
        <div className="conversation__header">
          <div>
            <span className="eyebrow">CHAT / RUNTIME</span>
            <h1>{selectedSession?.title || "今天，想完成什么工作？"}</h1>
            <p>
              {selectedSession && (activeAgent || selectedSession.agent)
                ? `当前 Agent：${
                    activeAgent?.name ||
                    selectedSession.agent?.name ||
                    "数字员工"
                  }。消息和运行记录会保存到 MySQL。`
                : selectedSession
                  ? "消息和运行记录会保存到 MySQL；刷新页面后仍可查看。"
                : "新建或选择一个聊天，再描述你的工作目标。"}
            </p>
          </div>
          <span className="local-chip">
            {selectedSession
              ? statusLabel(selectedSession.status)
              : "本地演示身份"}
          </span>
        </div>

        <ServiceStatus />

        {notice && (
          <div className="chat-notice" role="status">
            <span>{notice}</span>
            <button type="button" onClick={() => setNotice(null)}>
              关闭
            </button>
          </div>
        )}
        {selectedSession?.error && (
          <div className="chat-notice chat-notice--error" role="alert">
            <strong>{selectedSession.error.code}</strong>
            <span>{selectedSession.error.message}</span>
          </div>
        )}

        <div
          className="message-scroll"
          aria-live="polite"
          ref={messageScrollRef}
        >
          {loadingMessages && (
            <p className="message-loading">正在读取历史消息…</p>
          )}
          {!loadingMessages && !messages.length && (
            <div className="welcome-card">
              <span className="welcome-card__symbol" aria-hidden="true">
                ✦
              </span>
              <div>
                <h2>{selectedId ? "从一个目标开始" : "尚未选择聊天"}</h2>
                <p>
                  {selectedId
                    ? "默认使用 Mock CLI 与 Local 环境，输出会明确标记为测试数据。"
                    : "左侧可以新建聊天；所有消息都来自真实后端记录。"}
                </p>
              </div>
            </div>
          )}
          {messages.map((message) => (
            <article
              className={`message message--${message.role}`}
              key={`${message.run_id}-${message.message_id}`}
            >
              <div className="message__meta">
                <strong>
                  {message.role === "user"
                    ? "你"
                    : activeAgent?.name ||
                      selectedSession?.agent?.name ||
                      "Agent"}
                </strong>
                <span>{formatTime(message.created_at)}</span>
                {message.status && (
                  <span className="message-status">
                    {statusLabel(message.status)}
                  </span>
                )}
              </div>
              <div
                className={
                  message.status === "error" ||
                  message.status === "failed" ||
                  message.status === "save_failed"
                    ? "message__bubble is-error"
                    : "message__bubble"
                }
              >
                {message.content ||
                  (message.role === "assistant" &&
                  (sending || message.status === "pending")
                    ? "正在等待 Agent 启动…"
                    : "（空回复）")}
              </div>
              {message.truncated && (
                <p className="message-hint">
                  回复超过保存上限，后续文本已截断。
                </p>
              )}
              {message.error && (
                <p className="message-error">
                  {message.error.code} · {message.error.message}
                </p>
              )}
              <UsageSummary
                usage={message.usage}
                normalized={message.normalized_usage}
                route={message.route}
              />
            </article>
          ))}
          {agentDrafts.length > 0 && (
            <section className="draft-stack" aria-label="数字员工草案">
              <div className="draft-stack__heading">
                <span>数字员工草案</span>
                <small>人工确认后才会创建普通 Agent</small>
              </div>
              {agentDrafts.map((agentDraft) => (
                <article
                  className="draft-card"
                  key={agentDraft.draft_id}
                >
                  <div className="draft-card__heading">
                    <strong>{agentDraft.name}</strong>
                    <span
                      className={`draft-status draft-status--${agentDraft.status}`}
                    >
                      {AGENT_DRAFT_STATUS[agentDraft.status] ||
                        agentDraft.status}
                    </span>
                  </div>
                  <p>{agentDraft.role_description || "未填写角色说明"}</p>
                  <dl>
                    <div>
                      <dt>性格与工作方式</dt>
                      <dd>{agentDraft.personality || "未填写"}</dd>
                    </div>
                    <div>
                      <dt>模型配置</dt>
                      <dd>
                        {agentDraft.model_mode}
                        {agentDraft.execution_config_ref
                          ? ` · ${agentDraft.execution_config_ref}`
                          : ""}
                      </dd>
                    </div>
                    <div>
                      <dt>Skill</dt>
                      <dd>
                        {agentDraft.skills.length
                          ? agentDraft.skills
                              .map((item) => item.name)
                              .join("、")
                          : "未绑定"}
                      </dd>
                    </div>
                    <div>
                      <dt>有效期至</dt>
                      <dd>{formatTime(agentDraft.expires_at)}</dd>
                    </div>
                  </dl>
                  {draftBusyId === agentDraft.draft_id &&
                    draftLiveText && (
                      <p className="draft-card__live">
                        {draftLiveText}
                      </p>
                    )}
                  {agentDraft.created_agent_id && (
                    <button
                      className="button button--small button--primary"
                      type="button"
                      onClick={() => {
                        window.location.hash =
                          `#/workbench?agent=${encodeURIComponent(
                            agentDraft.created_agent_id || "",
                          )}`;
                      }}
                    >
                      打开已创建 Agent
                    </button>
                  )}
                  {agentDraft.status === "pending" && (
                    <div className="draft-card__actions">
                      <button
                        className="button button--small button--primary"
                        type="button"
                        disabled={Boolean(draftBusyId) || busy}
                        onClick={() =>
                          void confirmAndContinueAgent(agentDraft)
                        }
                      >
                        确认创建 Agent
                      </button>
                      <button
                        className="button button--small"
                        type="button"
                        disabled={Boolean(draftBusyId)}
                        onClick={() => void cancelAgent(agentDraft)}
                      >
                        取消
                      </button>
                    </div>
                  )}
                  {agentDraft.status === "confirmed" && (
                    <div className="draft-card__actions">
                      <button
                        className="button button--small button--primary"
                        type="button"
                        disabled={Boolean(draftBusyId) || busy}
                        onClick={() =>
                          void continueConfirmedAgentDraft(agentDraft)
                        }
                      >
                        重试创建 Agent
                      </button>
                      <button
                        className="button button--small"
                        type="button"
                        disabled={Boolean(draftBusyId)}
                        onClick={() => void cancelAgent(agentDraft)}
                      >
                        取消
                      </button>
                    </div>
                  )}
                </article>
              ))}
            </section>
          )}
          {drafts.length > 0 && (
            <section className="draft-stack" aria-label="任务草案">
              <div className="draft-stack__heading">
                <span>任务草案</span>
                <small>只有人工确认后才会创建 Task</small>
              </div>
              {drafts.map((taskDraft) => (
                <article className="draft-card" key={taskDraft.draft_id}>
                  <div className="draft-card__heading">
                    <strong>{taskDraft.title}</strong>
                    <span
                      className={`draft-status draft-status--${taskDraft.status}`}
                    >
                      {DRAFT_STATUS[taskDraft.status] || taskDraft.status}
                    </span>
                  </div>
                  <p>{taskDraft.goal}</p>
                  <dl>
                    <div>
                      <dt>验收要求</dt>
                      <dd>
                        {taskDraft.acceptance_criteria || "未单独填写"}
                      </dd>
                    </div>
                    <div>
                      <dt>输入模板</dt>
                      <dd>{taskDraft.input_template_id || "空工作区"}</dd>
                    </div>
                    <div>
                      <dt>执行 Agent</dt>
                      <dd>
                        {taskDraft.assignee_name ||
                          taskDraft.assignee_agent_id ||
                          "服务端默认执行方式"}
                      </dd>
                    </div>
                    <div>
                      <dt>有效期至</dt>
                      <dd>{formatTime(taskDraft.expires_at)}</dd>
                    </div>
                  </dl>
                  {draftBusyId === taskDraft.draft_id &&
                    draftLiveText && (
                      <p className="draft-card__live">
                        {draftLiveText}
                      </p>
                    )}
                  {taskDraft.task_id && (
                    <button
                      className="button button--small button--primary"
                      type="button"
                      onClick={() => {
                        window.location.hash = `#/tasks/${taskDraft.task_id}`;
                      }}
                    >
                      查看任务 {taskDraft.task_id.slice(0, 8)} →
                    </button>
                  )}
                  {taskDraft.status === "pending" && (
                    <div className="draft-card__actions">
                      <button
                        className="button button--small button--primary"
                        type="button"
                        disabled={Boolean(draftBusyId) || busy}
                        onClick={() => void confirmAndContinue(taskDraft)}
                      >
                        确认创建任务
                      </button>
                      <button
                        className="button button--small"
                        type="button"
                        disabled={Boolean(draftBusyId)}
                        onClick={() => void cancelDraft(taskDraft)}
                      >
                        取消
                      </button>
                    </div>
                  )}
                  {taskDraft.status === "confirmed" && (
                    <div className="draft-card__actions">
                      <button
                        className="button button--small button--primary"
                        type="button"
                        disabled={Boolean(draftBusyId) || busy}
                        onClick={() =>
                          void continueConfirmedDraft(taskDraft)
                        }
                      >
                        重试创建任务
                      </button>
                      <button
                        className="button button--small"
                        type="button"
                        disabled={Boolean(draftBusyId)}
                        onClick={() => void cancelDraft(taskDraft)}
                      >
                        取消
                      </button>
                    </div>
                  )}
                </article>
              ))}
            </section>
          )}
        </div>

        {blocked && (
          <div className="composer-lock">
            此聊天已阻塞。为保留旧上下文和资源边界，请新建聊天继续。
          </div>
        )}

        <form className="composer" onSubmit={(event) => void send(event)}>
          <textarea
            rows={3}
            aria-label="工作目标"
            placeholder={
              selectedId
                ? "描述目标；Mock 输出是测试数据，不是真实模型结果"
                : "请先新建或选择聊天"
            }
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={onComposerKeyDown}
            disabled={!selectedId || busy || blocked}
          />
          {composerError && (
            <p className="composer-error" role="alert">
              {composerError}
            </p>
          )}
          <div className="composer__toolbar">
            <span className="composer-mode">
              执行方式由服务端配置 · Mock 标记测试数据
            </span>
            <button
              className="button button--small"
              type="button"
              disabled={!selectedId || !draft.trim()}
              onClick={() => {
                const params = new URLSearchParams({
                  goal: draft.trim(),
                });
                if (selectedId) {
                  params.set("source_session_id", selectedId);
                }
                window.location.hash = `#/tasks/new?${params.toString()}`;
              }}
            >
              转为任务
            </button>
            <span className="composer-shortcut">⌘ / Ctrl + Enter</span>
            {canStop ? (
              <button
                className="button button--danger"
                type="button"
                onClick={() => void stop()}
              >
                停止
              </button>
            ) : (
              <button
                className="button button--primary"
                type="submit"
                disabled={!selectedId || !draft.trim() || blocked}
              >
                发送
              </button>
            )}
          </div>
        </form>
      </main>

      <aside className="info-panel" aria-label="Agent 工作信息">
        <section className="info-panel__summary">
          <span className="agent-mark" aria-hidden="true">
            ✦
          </span>
          <div>
            <div className="agent-mark__title">
              <h2>
                {activeAgent?.name ||
                  selectedSession?.agent?.name ||
                  "SuperAgent"}
              </h2>
              <span className="mode-badge">
                {activeAgent?.kind === "super" ? "超级分身" : "数字员工"}
              </span>
            </div>
            <p>
              {activeAgent
                ? `角色与 Skill 会在新运行中生成受控快照。`
                : "固定 Agent · 服务端配置执行环境"}
            </p>
          </div>
        </section>

        <section className="side-card">
          <div className="side-card__heading">
            <h2>当前执行</h2>
          </div>
          <dl className="runtime-facts">
            <div>
              <dt>Adapter</dt>
              <dd>服务端配置</dd>
            </div>
            <div>
              <dt>环境</dt>
              <dd>默认 Local（无隔离）</dd>
            </div>
            <div>
              <dt>身份</dt>
              <dd>服务端本地身份</dd>
            </div>
          </dl>
        </section>

        <section className="side-card">
          <div className="side-card__heading">
            <h2>运行边界</h2>
          </div>
          <p className="runtime-note">
            页面断开不会取消后台任务；停止后需等待 Runtime
            确认进程退出。Docker 临时容器不支持跨容器续聊。
          </p>
        </section>

        <section className="side-card side-card--method">
          <div className="side-card__heading">
            <h2>当前阶段</h2>
          </div>
          <ol className="method-list">
            <li>服务端保存消息与运行</li>
            <li>后台独占读取 Runtime</li>
            <li>SSE 逐段展示并落库</li>
          </ol>
          <p>任务、成果与多实例恢复仍按后续课程接入。</p>
        </section>
      </aside>
    </div>
  );
}
