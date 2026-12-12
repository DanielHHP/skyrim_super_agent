export type ReadyState = "ready" | "unavailable";

export type Envelope<T> = {
  code: string;
  message: string;
  data: T;
  request_id: string;
};

type ReadyEnvelope = {
  data?: {
    status?: string;
    database?: string;
  };
};

let csrfToken: string | null = null;

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

function requestHeaders(init: RequestInit): HeadersInit {
  const method = (init.method || "GET").toUpperCase();
  return {
    "Content-Type": "application/json",
    ...(method !== "GET" && method !== "HEAD" && csrfToken
      ? { "X-CSRF-Token": csrfToken }
      : {}),
    ...init.headers,
  };
}

// Relative path only: Vite proxies it in development and Nginx forwards it
// in Compose, so the backend always receives /api/v1/....
export async function fetchReady(
  signal?: AbortSignal,
): Promise<ReadyState> {
  const response = await fetch("/api/v1/health/ready", { signal });

  if (!response.ok) {
    return "unavailable";
  }

  const body = (await response.json()) as ReadyEnvelope;
  return body.data?.status === "ready" &&
    body.data.database === "up"
    ? "ready"
    : "unavailable";
}

export type ChatSessionStatus =
  | "idle"
  | "running"
  | "save_failed"
  | "blocked";

export type ChatSession = {
  session_id: string;
  agent_id?: string;
  agent?: AgentRef | null;
  title: string;
  status: ChatSessionStatus;
  updated_at: string;
  error: ChatError | null;
};

export type ChatError = {
  code: string;
  message: string;
};

export type AgentKind = "standard" | "super";

export type AgentRef = {
  agent_id: string;
  kind: AgentKind;
  name: string;
  avatar: string | null;
  status: "active" | "deleted";
};

export type AgentExecution = {
  ref: string;
  adapter: string;
  environment: string;
  model_id: string | null;
  config_version: string;
};

export type AgentSkill = {
  skill_id: string;
  name: string;
  description: string;
  available: boolean;
  updated_at: string;
};

export type AgentConnectorBinding = {
  connector_id: string;
  allowed_tools: string[];
};

export type Agent = {
  agent_id: string;
  owner_id?: string;
  access_role?: "owner" | "member" | "project";
  can_manage?: boolean;
  kind: AgentKind;
  name: string;
  role_description: string;
  personality: string;
  avatar: string | null;
  status: "active" | "deleted";
  model_mode: "default" | "pinned";
  execution_config_ref: string | null;
  execution: AgentExecution;
  agent_revision: number;
  current_session_id: string | null;
  skills: AgentSkill[];
  connector_bindings: AgentConnectorBinding[];
  created_at: string;
  updated_at: string;
  deleted_at: string | null;
};

export type AgentInput = {
  name?: string;
  role_description?: string;
  personality?: string;
  avatar?: string | null;
  model_mode?: "default" | "pinned";
  execution_config_ref?: string | null;
  skill_ids?: string[];
  connector_bindings?: AgentConnectorBinding[];
};

export type AgentSessionList = {
  agent_id: string;
  current_session_id: string | null;
  sessions: Array<{
    session_id: string;
    agent_id: string;
    title: string;
    status: ChatSessionStatus;
    updated_at: string;
    created_at: string;
  }>;
};

export type ChatUsage = {
  input_tokens: number | null;
  output_tokens: number | null;
  cache_read_tokens: number | null;
  cache_write_tokens: number | null;
  source: string | null;
  cost: number | null;
  currency: string | null;
  cost_source: string | null;
};

export type NormalizedUsage = {
  usage_id: string;
  run_kind: string;
  platform_run_id: string;
  cli_id: string;
  requested_model: string | null;
  selected_model: string;
  reported_model: string | null;
  usage_model: string | null;
  model_match_status: string;
  input_tokens: number | null;
  output_tokens: number | null;
  cache_read_tokens: number | null;
  cache_write_tokens: number | null;
  reasoning_tokens: number | null;
  total_tokens: number | null;
  complete: boolean;
  source: string | null;
  is_mock: boolean;
  estimated_cost: string | null;
  estimated_currency: string | null;
  cost_status: "estimated" | "partial" | "unknown";
  cost_unknown_reason: string | null;
  price_version: string | null;
};

export type RoutingDetail = {
  task_type: string;
  selected_cli: string;
  selected_model: string;
  selected_tier: "economy" | "standard" | "high";
  selection_source: string;
  rule_version: string | null;
  reason_code: string;
  reason_text: string;
  price_snapshot: Record<string, unknown> | null;
  quota: {
    reservation_id: string;
    reserved_tokens: number;
    final_tokens: number | null;
    status: "reserved" | "settled" | "unknown" | "released";
    overage: boolean;
    reservation_version: number;
  } | null;
};

export type ChatMessage = {
  message_id: string;
  run_id: string;
  role: "user" | "assistant";
  sender_id?: string | null;
  content: string;
  status: string | null;
  truncated: boolean;
  error: ChatError | null;
  usage: ChatUsage | null;
  normalized_usage?: NormalizedUsage | null;
  route?: RoutingDetail | null;
  created_at: string;
};

export type ChatHistory = {
  session_id: string;
  agent_id?: string;
  agent?: AgentRef | null;
  title: string;
  status: ChatSessionStatus;
  error: ChatError | null;
  messages: ChatMessage[];
};

export type StopResult = {
  session_id: string;
  run_id: string | null;
  accepted: boolean;
  status: string;
};

export type TaskDraftStatus =
  | "pending"
  | "confirmed"
  | "consumed"
  | "cancelled"
  | "expired";

export type TaskDraft = {
  draft_id: string;
  draft_kind?: "task";
  source_kind?: "chat" | "inbox";
  source_proposal_id?: string | null;
  title: string;
  goal: string;
  acceptance_criteria: string;
  input_template_id: string | null;
  assignee_agent_id?: string | null;
  assignee_name?: string | null;
  assignee_agent_revision: number | null;
  status: TaskDraftStatus;
  expires_at: string;
  task_id: string | null;
  confirmed_at: string | null;
  consumed_at?: string | null;
  created_at: string;
  next_action?: "confirm" | "continue_chat" | null;
};

export type AgentDraftStatus =
  | "pending"
  | "confirmed"
  | "consumed"
  | "cancelled"
  | "expired";

export type AgentDraft = {
  draft_id: string;
  draft_type: "agent";
  initiator_agent_id: string;
  session_id: string;
  name: string;
  role_description: string;
  personality: string;
  avatar: string | null;
  model_mode: "default" | "pinned";
  execution_config_ref: string | null;
  skill_ids: string[];
  skills: AgentSkill[];
  connector_bindings: AgentConnectorBinding[];
  status: AgentDraftStatus;
  expires_at: string;
  created_agent_id: string | null;
  created_session_id: string | null;
  confirmed_at: string | null;
  created_at: string;
};

export type ChatStreamEvent = {
  type:
    | "accepted"
    | "started"
    | "output"
    | "tool"
    | "usage"
    | "error"
    | "finished";
  session_id: string;
  run_id: string;
  sequence: number;
  data: Record<string, unknown>;
};

export class ApiError extends Error {
  code: string;
  status: number;

  constructor(message: string, code = "REQUEST_FAILED", status = 0) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
  }
}

async function jsonRequest<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: requestHeaders(init),
  });
  if (!response.ok) {
    let body: Partial<Envelope<unknown>> | null = null;
    try {
      body = (await response.json()) as Partial<Envelope<unknown>>;
    } catch {
      // The status code remains useful when a proxy returns non-JSON.
    }
    if (
      response.status === 401 &&
      !path.endsWith("/auth/login") &&
      typeof window !== "undefined"
    ) {
      window.dispatchEvent(new Event("superagent:unauthorized"));
    }
    throw new ApiError(
      body?.message || `请求失败（HTTP ${response.status}）`,
      body?.code || "REQUEST_FAILED",
      response.status,
    );
  }
  const body = (await response.json()) as Envelope<T>;
  return body.data;
}

export async function listChatSessions(): Promise<ChatSession[]> {
  const data = await jsonRequest<{ sessions: ChatSession[] }>(
    "/api/v1/chat/sessions",
  );
  return data.sessions;
}

export async function createChatSession(): Promise<
  Omit<ChatSession, "updated_at" | "error"> & {
    created_at: string;
    agent_id?: string;
  }
> {
  return jsonRequest("/api/v1/chat/sessions", {
    method: "POST",
    body: "{}",
  });
}

export async function getChatHistory(
  sessionId: string,
): Promise<ChatHistory> {
  return jsonRequest(
    `/api/v1/chat/sessions/${encodeURIComponent(sessionId)}/messages`,
  );
}

export async function sendChatMessage(
  sessionId: string,
  content: string,
  signal?: AbortSignal,
): Promise<Response> {
  const response = await fetch(
    `/api/v1/chat/sessions/${encodeURIComponent(sessionId)}/messages`,
    {
      method: "POST",
      headers: requestHeaders({ method: "POST" }),
      body: JSON.stringify({ content }),
      signal,
    },
  );
  if (response.ok) {
    return response;
  }
  let body: Partial<Envelope<unknown>> | null = null;
  try {
    body = (await response.json()) as Partial<Envelope<unknown>>;
  } catch {
    // Keep a stable local message for non-JSON proxy failures.
  }
  throw new ApiError(
    body?.message || `消息未发送（HTTP ${response.status}）`,
    body?.code || "REQUEST_FAILED",
    response.status,
  );
}

export async function stopChatRun(
  sessionId: string,
): Promise<StopResult> {
  return jsonRequest(
    `/api/v1/chat/sessions/${encodeURIComponent(sessionId)}/stop`,
    { method: "POST", body: "{}" },
  );
}

export async function listTaskDrafts(
  sessionId: string,
): Promise<TaskDraft[]> {
  const data = await jsonRequest<{ drafts: TaskDraft[] }>(
    `/api/v1/chat/sessions/${encodeURIComponent(
      sessionId,
    )}/task-drafts`,
  );
  return data.drafts;
}

export async function listAgentDrafts(
  sessionId: string,
): Promise<AgentDraft[]> {
  const data = await jsonRequest<{ drafts: AgentDraft[] }>(
    `/api/v1/chat/sessions/${encodeURIComponent(
      sessionId,
    )}/agent-drafts`,
  );
  return data.drafts;
}

export async function confirmAgentDraft(
  sessionId: string,
  draftId: string,
): Promise<AgentDraft> {
  return jsonRequest(
    `/api/v1/chat/sessions/${encodeURIComponent(
      sessionId,
    )}/agent-drafts/${encodeURIComponent(draftId)}/confirm`,
    { method: "POST", body: "{}" },
  );
}

export async function cancelAgentDraft(
  sessionId: string,
  draftId: string,
): Promise<AgentDraft> {
  return jsonRequest(
    `/api/v1/chat/sessions/${encodeURIComponent(
      sessionId,
    )}/agent-drafts/${encodeURIComponent(draftId)}/cancel`,
    { method: "POST", body: "{}" },
  );
}

export async function continueAgentDraft(
  sessionId: string,
  draftId: string,
  signal?: AbortSignal,
): Promise<Response> {
  const response = await fetch(
    `/api/v1/chat/sessions/${encodeURIComponent(
      sessionId,
    )}/agent-drafts/${encodeURIComponent(draftId)}/continue`,
    {
      method: "POST",
      headers: requestHeaders({ method: "POST" }),
      body: "{}",
      signal,
    },
  );
  if (response.ok) {
    return response;
  }
  let body: Partial<Envelope<unknown>> | null = null;
  try {
    body = (await response.json()) as Partial<Envelope<unknown>>;
  } catch {
    // Keep a stable message for proxy failures.
  }
  throw new ApiError(
    body?.message || `继续运行失败（HTTP ${response.status}）`,
    body?.code || "REQUEST_FAILED",
    response.status,
  );
}

export async function confirmTaskDraft(
  sessionId: string,
  draftId: string,
): Promise<TaskDraft> {
  return jsonRequest(
    `/api/v1/chat/sessions/${encodeURIComponent(
      sessionId,
    )}/task-drafts/${encodeURIComponent(draftId)}/confirm`,
    { method: "POST", body: "{}" },
  );
}

export async function cancelTaskDraft(
  sessionId: string,
  draftId: string,
): Promise<TaskDraft> {
  return jsonRequest(
    `/api/v1/chat/sessions/${encodeURIComponent(
      sessionId,
    )}/task-drafts/${encodeURIComponent(draftId)}/cancel`,
    { method: "POST", body: "{}" },
  );
}

export async function continueTaskDraft(
  sessionId: string,
  draftId: string,
  signal?: AbortSignal,
): Promise<Response> {
  const response = await fetch(
    `/api/v1/chat/sessions/${encodeURIComponent(
      sessionId,
    )}/task-drafts/${encodeURIComponent(draftId)}/continue`,
    {
      method: "POST",
      headers: requestHeaders({ method: "POST" }),
      body: "{}",
      signal,
    },
  );
  if (response.ok) {
    return response;
  }
  let body: Partial<Envelope<unknown>> | null = null;
  try {
    body = (await response.json()) as Partial<Envelope<unknown>>;
  } catch {
    // Keep a stable message for proxy failures.
  }
  throw new ApiError(
    body?.message || `继续运行失败（HTTP ${response.status}）`,
    body?.code || "REQUEST_FAILED",
    response.status,
  );
}

export type SkillSummary = {
  skill_id: string;
  name: string;
  description: string;
  created_at: string;
  updated_at: string;
};

export type SkillDetail = SkillSummary & {
  content: string;
};

export type SkillInput = {
  name: string;
  description: string;
  content: string;
};

export async function listSkills(): Promise<SkillSummary[]> {
  const data = await jsonRequest<{ skills: SkillSummary[] }>(
    "/api/v1/skills",
  );
  return data.skills;
}

export async function getSkill(skillId: string): Promise<SkillDetail> {
  return jsonRequest(`/api/v1/skills/${encodeURIComponent(skillId)}`);
}

export async function createSkill(
  input: SkillInput,
): Promise<SkillDetail> {
  return jsonRequest("/api/v1/skills", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export async function updateSkill(
  skillId: string,
  input: SkillInput,
): Promise<SkillDetail> {
  return jsonRequest(`/api/v1/skills/${encodeURIComponent(skillId)}`, {
    method: "PUT",
    body: JSON.stringify(input),
  });
}

export async function deleteSkill(
  skillId: string,
): Promise<{ skill_id: string; deleted: boolean; deleted_at: string }> {
  return jsonRequest(`/api/v1/skills/${encodeURIComponent(skillId)}`, {
    method: "DELETE",
  });
}

export async function listAgents(): Promise<{
  agents: Agent[];
  execution_configs: AgentExecution[];
}> {
  return jsonRequest("/api/v1/agents");
}

export async function createAgent(input: AgentInput): Promise<Agent> {
  return jsonRequest("/api/v1/agents", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export async function updateAgent(
  agentId: string,
  input: AgentInput,
): Promise<Agent> {
  return jsonRequest(`/api/v1/agents/${encodeURIComponent(agentId)}`, {
    method: "PUT",
    body: JSON.stringify(input),
  });
}

export async function deleteAgent(
  agentId: string,
): Promise<{ agent_id: string; deleted: boolean; deleted_at: string }> {
  return jsonRequest(`/api/v1/agents/${encodeURIComponent(agentId)}`, {
    method: "DELETE",
  });
}

export async function listAgentSessions(
  agentId: string,
): Promise<AgentSessionList> {
  return jsonRequest(
    `/api/v1/agents/${encodeURIComponent(agentId)}/sessions`,
  );
}

export async function createAgentSession(
  agentId: string,
): Promise<{
  session_id: string;
  agent_id: string;
  title: string;
  status: ChatSessionStatus;
  created_at: string;
  updated_at: string;
}> {
  return jsonRequest(
    `/api/v1/agents/${encodeURIComponent(agentId)}/sessions`,
    { method: "POST", body: "{}" },
  );
}

export async function selectAgentSession(
  agentId: string,
  sessionId: string,
): Promise<{
  session_id: string;
  agent_id: string;
  title: string;
  status: ChatSessionStatus;
  created_at: string;
  updated_at: string;
}> {
  return jsonRequest(
    `/api/v1/agents/${encodeURIComponent(
      agentId,
    )}/sessions/${encodeURIComponent(sessionId)}/select`,
    { method: "POST", body: "{}" },
  );
}

export type TaskStatus =
  | "queued"
  | "running"
  | "waiting_confirmation"
  | "succeeded"
  | "failed"
  | "cancelled"
  | "interrupted";

export type ReviewStatus =
  | "pending"
  | "accepted"
  | "changes_requested";

export type TaskSummary = {
  task_id: string;
  company_id?: string | null;
  actor_identity?: string;
  project_id?: string | null;
  title: string;
  status: TaskStatus;
  stop_requested: boolean;
  review_status: ReviewStatus;
  assignee_agent_id?: string | null;
  assignee_name?: string | null;
  created_at: string;
  updated_at: string;
};

export type TaskError = {
  category: string | null;
  code: string | null;
  message: string | null;
};

export type TaskUsage = {
  input_tokens: number | null;
  output_tokens: number | null;
  cache_read_tokens: number | null;
  cache_write_tokens: number | null;
  reasoning_tokens: number | null;
  source: string | null;
  cost: number | null;
  currency: string | null;
  cost_source: string | null;
};

export type TaskRun = {
  run_id: string;
  status: string;
  cli: string;
  model: string | null;
  environment: string;
  started_at: string | null;
  finished_at: string | null;
  result: string | null;
  truncated: boolean;
  error: TaskError | null;
  usage: TaskUsage;
  warnings: Array<{
    sequence: number;
    content: string;
    created_at: string;
  }>;
};

export type TaskDetail = TaskSummary & {
  version: number;
  current_request_id: string | null;
  source_proposal_id: string | null;
  pending_confirmation: {
    request_id: string;
    type: string;
    question: string;
    content_version: number;
    expected_task_version: number;
    allowed_actions: string[];
    created_at: string;
  } | null;
  goal: string;
  acceptance_criteria: string;
  source_session_id: string | null;
  source_draft_id: string | null;
  input_template_id: string | null;
  parent_task_id: string | null;
  reviewer: string | null;
  reviewed_at: string | null;
  review_comment: string | null;
  run: TaskRun | null;
  routing?: RoutingDetail | null;
  normalized_usage?: NormalizedUsage | null;
};

export type TaskEvent = {
  sequence: number;
  type:
    | "started"
    | "output"
    | "tool"
    | "waiting"
    | "answer"
    | "warning"
    | "error"
    | "finished";
  content: string;
  created_at: string;
  truncated: boolean;
};

export type TaskArtifact = {
  artifact_id: string;
  run_id: string;
  name: string;
  type: string;
  media_type: string;
  size: number;
  created_at: string;
  download_url: string;
};

export type InputTemplate = {
  id: string;
  name: string;
  description: string;
};

export async function listTasks(): Promise<TaskSummary[]> {
  const data = await jsonRequest<{ tasks: TaskSummary[] }>(
    "/api/v1/tasks",
  );
  return data.tasks;
}

export async function createTask(input: {
  title?: string;
  goal: string;
  acceptance_criteria?: string;
  source_session_id?: string | null;
  input_template_id?: string | null;
  parent_task_id?: string | null;
}): Promise<{ task_id: string; status: string; created_at: string }> {
  return jsonRequest("/api/v1/tasks", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export async function getTask(taskId: string): Promise<TaskDetail> {
  return jsonRequest(
    `/api/v1/tasks/${encodeURIComponent(taskId)}`,
  );
}

export async function getTaskEvents(
  taskId: string,
  cursor?: string | null,
): Promise<{ events: TaskEvent[]; next_cursor: string | null }> {
  const query = new URLSearchParams({ limit: "100" });
  if (cursor) {
    query.set("cursor", cursor);
  }
  return jsonRequest(
    `/api/v1/tasks/${encodeURIComponent(taskId)}/events?${query}`,
  );
}

export async function cancelTask(
  taskId: string,
): Promise<{
  task_id: string;
  accepted: boolean;
  status: string;
  stop_requested: boolean;
}> {
  return jsonRequest(
    `/api/v1/tasks/${encodeURIComponent(taskId)}/cancel`,
    { method: "POST", body: "{}" },
  );
}

export async function answerTask(
  taskId: string,
  input: {
    request_id: string;
    content: string;
    expected_task_version: number;
  },
): Promise<{
  task_id: string;
  request_id: string;
  status: string;
  task_version: number;
  reused: boolean;
  answered_at: string | null;
}> {
  return jsonRequest(
    `/api/v1/tasks/${encodeURIComponent(taskId)}/answer`,
    {
      method: "POST",
      body: JSON.stringify(input),
    },
  );
}

export async function reviewTask(
  taskId: string,
  input: {
    status: "accepted" | "changes_requested";
    comment?: string;
  },
): Promise<{
  task_id: string;
  review_status: ReviewStatus;
  reviewer: string | null;
  reviewed_at: string | null;
  review_comment: string | null;
}> {
  return jsonRequest(
    `/api/v1/tasks/${encodeURIComponent(taskId)}/review`,
    {
      method: "POST",
      body: JSON.stringify(input),
    },
  );
}

export async function listInputTemplates(): Promise<InputTemplate[]> {
  const data = await jsonRequest<{ templates: InputTemplate[] }>(
    "/api/v1/input-templates",
  );
  return data.templates;
}

export type InboxEvent = {
  event_id: string;
  duplicate: boolean;
  priority: "P0" | "P1" | "P2" | "IGNORE";
  triage_reason: string;
  status: "pending" | "processing" | "processed" | "ignored" | "failed";
  received_at: string;
  occurred_at?: string;
  chat_id?: string;
  thread_id?: string | null;
  sender_id?: string;
  text?: string;
  mentioned?: boolean;
  direct_message?: boolean;
  urgent_signal?: boolean;
  batch_id?: string | null;
  truncated?: boolean;
  source?: {
    source_key: string;
    source_type: string;
    fixture_version: string;
  } | null;
};

export type InboxProposal = {
  proposal_id: string;
  draft_id?: string | null;
  draft_kind?: "task" | null;
  source_kind?: "inbox" | null;
  draft?: TaskDraft | null;
  batch_id: string;
  disposition:
    | "ignore"
    | "summary"
    | "notify"
    | "human_todo"
    | "existing_task"
    | "task_candidate";
  proposal_key: string;
  explanation: string;
  payload: Record<string, unknown>;
  draft_status:
    | "none"
    | "pending"
    | "consumed"
    | "cancelled"
    | "expired";
  expires_at: string | null;
  task_id: string | null;
  created_at: string;
  source_events?: Array<{
    event_id: string;
    sender_id: string;
    text: string;
    priority: string;
    received_at: string;
  }>;
  config_summary?: {
    assignee_agent_id: string;
    assignee_name: string;
    input_template_id: string;
    config_version: string;
  } | null;
  available_actions?: Array<"confirm" | "cancel">;
  task_status?: string | null;
};

export type InboxWorkItem = {
  work_item_id: string;
  type:
    | "batch_summary"
    | "notification"
    | "human_todo"
    | "existing_task"
    | "task_state"
    | "task_waiting"
    | "task_delivery";
  title: string;
  detail: string;
  status: "open" | "done" | "dismissed";
  version: number;
  task_id: string | null;
  human_request_id: string | null;
  proposal: InboxProposal | null;
  resolved_at: string | null;
  created_at: string;
  updated_at: string;
};

export type InboxBatch = {
  batch_id: string;
  status: string;
  active_attempt: number;
  attempt_count: number;
  priority: string;
  thread_id: string | null;
  summary: string | null;
  event_ids: string[];
  events: Array<{
    event_id: string;
    sender_id: string;
    text: string;
    priority: string;
    status: string;
    truncated: boolean;
    received_at: string;
  }>;
  runs: Array<{
    run_id: string;
    purpose: string;
    attempt_no: number;
    status: string;
    cli: string;
    model: string | null;
    environment: string;
    agent: {
      agent_id: string;
      name: string | null;
      kind: string | null;
      revision: number | null;
      execution_config_ref: string | null;
    } | null;
    started_at: string | null;
    finished_at: string | null;
    cleanup_confirmed: boolean | null;
    usage: Record<string, unknown>;
    error: { code: string | null; message: string | null } | null;
  }>;
  next_retry_at: string | null;
  error: { code: string | null; message: string | null } | null;
  proposals: InboxProposal[];
};

export async function listInboxEvents(): Promise<InboxEvent[]> {
  const data = await jsonRequest<{ events: InboxEvent[] }>(
    "/api/v1/inbox/events?limit=100",
  );
  return data.events;
}

export interface InboxCapabilities {
  mock_features_enabled: boolean;
  mock_source_enabled: boolean;
}

export async function getInboxCapabilities(): Promise<InboxCapabilities> {
  return jsonRequest("/api/v1/inbox/capabilities");
}

export async function listInboxProposals(): Promise<InboxProposal[]> {
  const data = await jsonRequest<{ proposals: InboxProposal[] }>(
    "/api/v1/inbox/proposals?limit=100",
  );
  return data.proposals;
}

export async function getInboxProposal(
  proposalId: string,
): Promise<InboxProposal> {
  return jsonRequest(
    `/api/v1/inbox/proposals/${encodeURIComponent(proposalId)}`,
  );
}

export async function listInboxWorkItems(
  status: "open" | "done" | "dismissed" | "all" = "open",
): Promise<InboxWorkItem[]> {
  const data = await jsonRequest<{ work_items: InboxWorkItem[] }>(
    `/api/v1/inbox/work-items?status=${encodeURIComponent(status)}&limit=100`,
  );
  return data.work_items;
}

export async function injectInboxMockEvent(input: {
  fixture_id: string;
  text?: string;
  external_event_id: string;
}): Promise<InboxEvent> {
  return jsonRequest("/api/v1/inbox/mock-events", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export async function getInboxBatch(batchId: string): Promise<InboxBatch> {
  return jsonRequest(
    `/api/v1/inbox/batches/${encodeURIComponent(batchId)}`,
  );
}

export async function retryInboxBatch(
  batchId: string,
): Promise<InboxBatch> {
  return jsonRequest(
    `/api/v1/inbox/batches/${encodeURIComponent(batchId)}/retry`,
    { method: "POST", body: "{}" },
  );
}

export async function confirmInboxProposal(
  proposalId: string,
): Promise<{
  proposal_id: string;
  draft_id: string;
  task_id: string;
  task_status: string;
  consumed_at: string;
  reused: boolean;
}> {
  return jsonRequest(
    `/api/v1/inbox/proposals/${encodeURIComponent(proposalId)}/confirm`,
    { method: "POST", body: "{}" },
  );
}

export async function cancelInboxProposal(
  proposalId: string,
): Promise<{
  proposal_id: string;
  draft_id: string;
  draft_status: string;
  cancelled_at: string;
  reused: boolean;
}> {
  return jsonRequest(
    `/api/v1/inbox/proposals/${encodeURIComponent(proposalId)}/cancel`,
    { method: "POST", body: "{}" },
  );
}

export async function resolveInboxTodo(
  todoId: string,
  input: {
    status: "done" | "dismissed";
    expected_version: number;
    request_id: string;
  },
): Promise<{
  todo_id: string;
  status: string;
  version: number;
  resolved_at: string;
  reused: boolean;
}> {
  return jsonRequest(
    `/api/v1/inbox/todos/${encodeURIComponent(todoId)}/resolve`,
    {
      method: "POST",
      body: JSON.stringify(input),
    },
  );
}

export async function listTaskArtifacts(
  taskId: string,
): Promise<TaskArtifact[]> {
  const data = await jsonRequest<{ artifacts: TaskArtifact[] }>(
    `/api/v1/tasks/${encodeURIComponent(taskId)}/artifacts`,
  );
  return data.artifacts;
}

export async function fetchArtifactText(
  artifact: TaskArtifact,
  signal?: AbortSignal,
): Promise<string> {
  const response = await fetch(artifact.download_url, { signal });
  if (!response.ok) {
    throw new ApiError(
      `交付物读取失败（HTTP ${response.status}）`,
      "ARTIFACT_UNAVAILABLE",
      response.status,
    );
  }
  return response.text();
}

export type AutomationType = "once" | "recurring";

export type AutomationConfig = {
  automation_id: string;
  name: string;
  goal: string;
  acceptance_criteria: string;
  input_template_id: string | null;
  revision: number;
  type: AutomationType;
  timezone: string;
  run_at: string | null;
  cron: string | null;
  enabled: boolean;
  next_run_at: string | null;
  overlap_policy: "skip";
  created_at: string;
  updated_at: string;
};

export type AutomationUpcoming = {
  utc: string;
  local: string;
};

export type AutomationTaskRef = {
  task_id: string;
  title: string;
  status: TaskStatus;
  stop_requested: boolean;
  review_status: ReviewStatus;
};

export type AutomationRun = {
  run_id: string;
  automation_id: string;
  scheduled_at: string;
  fired_at: string;
  result: "created" | "skipped";
  task_id: string | null;
  task: AutomationTaskRef | null;
  reason: string | null;
  revision: number;
  goal: string;
  acceptance_criteria: string;
  input_template_id: string | null;
  overlap_resolved_at: string | null;
  resolved_by: string | null;
  resolution_note: string | null;
  can_resolve_overlap: boolean;
};

export type AutomationBlocking = {
  automation_run_id: string;
  task_id: string;
  task_status: TaskStatus;
  task_title: string;
  reason: string;
};

export type AutomationDetail = {
  automation: AutomationConfig;
  upcoming: AutomationUpcoming[];
  runs: AutomationRun[];
  next_cursor: string | null;
  blocking: AutomationBlocking | null;
};

export type AutomationDraftInput = {
  name: string;
  goal: string;
  acceptance_criteria?: string | null;
  input_template_id?: string | null;
  type: AutomationType;
  timezone: string;
  run_at?: string | null;
  cron?: string | null;
};

export async function listAutomations(): Promise<AutomationConfig[]> {
  const data = await jsonRequest<{ automations: AutomationConfig[] }>(
    "/api/v1/automations",
  );
  return data.automations;
}

export async function createAutomation(
  input: AutomationDraftInput,
): Promise<AutomationConfig> {
  return jsonRequest("/api/v1/automations", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export async function getAutomation(
  automationId: string,
): Promise<AutomationDetail> {
  return jsonRequest(
    `/api/v1/automations/${encodeURIComponent(automationId)}`,
  );
}

export async function updateAutomation(
  automationId: string,
  input: AutomationDraftInput,
): Promise<AutomationConfig> {
  return jsonRequest(
    `/api/v1/automations/${encodeURIComponent(automationId)}`,
    {
      method: "PUT",
      body: JSON.stringify(input),
    },
  );
}

export async function setAutomationEnabled(
  automationId: string,
  enabled: boolean,
): Promise<AutomationConfig> {
  return jsonRequest(
    `/api/v1/automations/${encodeURIComponent(automationId)}/${
      enabled ? "enable" : "disable"
    }`,
    { method: "POST", body: "{}" },
  );
}

export async function previewAutomation(input: {
  type: AutomationType;
  timezone: string;
  run_at?: string | null;
  cron?: string | null;
}): Promise<{ timezone: string; upcoming: AutomationUpcoming[] }> {
  return jsonRequest("/api/v1/automations/preview", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export async function listAutomationRuns(
  automationId: string,
  cursor?: string | null,
  limit = 20,
): Promise<{ runs: AutomationRun[]; next_cursor: string | null }> {
  const query = new URLSearchParams({ limit: String(limit) });
  if (cursor) {
    query.set("cursor", cursor);
  }
  return jsonRequest(
    `/api/v1/automations/${encodeURIComponent(
      automationId,
    )}/runs?${query}`,
  );
}

export async function resolveAutomationOverlap(
  automationId: string,
  runId: string,
  input: { confirmed_stopped: boolean; resolution_note: string },
): Promise<AutomationRun> {
  return jsonRequest(
    `/api/v1/automations/${encodeURIComponent(
      automationId,
    )}/runs/${encodeURIComponent(runId)}/resolve-overlap`,
    {
      method: "POST",
      body: JSON.stringify(input),
    },
  );
}

export type ConnectorTestStatus =
  | "untested"
  | "available"
  | "stale"
  | "disabled"
  | "authorization_required"
  | "unreachable"
  | "protocol_error";

export type ConnectorCredentialState =
  | "not_required"
  | "configured_unverified"
  | "missing"
  | "revoked";

export type ConnectorTool = {
  name: string;
  title: string | null;
  description: string | null;
  input_schema: Record<string, unknown>;
  read_only: boolean | null;
  destructive: boolean | null;
};

export type ConnectorInvocation = {
  tool_name: string;
  result_category: string;
  chat_run_id: string | null;
  task_run_id: string | null;
  called_at: string;
};

export type ConnectorSummary = {
  connector_id: string;
  name: string;
  description: string;
  protocol: "streamable_http";
  endpoint: string | null;
  auth_method: "none" | "personal_token";
  enabled: boolean;
  authorized: boolean;
  credential_state: ConnectorCredentialState;
  credential_version: number | null;
  config_revision: number;
  test_status: ConnectorTestStatus;
  tested_at: string | null;
  test_error_category: string | null;
  allowed_tools: string[];
  available_tools: ConnectorTool[];
  usable_tool_count: number;
  discovered_tools: ConnectorTool[];
  sdk_version: string | null;
  protocol_version: string | null;
  server_name: string | null;
  server_version: string | null;
  is_builtin: boolean;
  created_at: string | null;
  updated_at: string | null;
  recent_invocations?: ConnectorInvocation[];
};

export type ConnectorInput = {
  name: string;
  description: string;
  endpoint: string;
  auth_method: "none" | "personal_token";
  allowed_tools: string[];
};

export async function listConnectors(): Promise<ConnectorSummary[]> {
  const data = await jsonRequest<{ connectors: ConnectorSummary[] }>(
    "/api/v1/connectors",
  );
  return data.connectors;
}

export async function getConnector(
  connectorId: string,
): Promise<ConnectorSummary> {
  return jsonRequest(
    `/api/v1/connectors/${encodeURIComponent(connectorId)}`,
  );
}

export async function createConnector(
  input: ConnectorInput,
): Promise<ConnectorSummary> {
  return jsonRequest("/api/v1/connectors", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export async function updateConnector(
  connectorId: string,
  input: ConnectorInput,
): Promise<ConnectorSummary> {
  return jsonRequest(
    `/api/v1/connectors/${encodeURIComponent(connectorId)}`,
    {
      method: "PUT",
      body: JSON.stringify(input),
    },
  );
}

export async function setConnectorEnabled(
  connectorId: string,
  enabled: boolean,
): Promise<ConnectorSummary> {
  return jsonRequest(
    `/api/v1/connectors/${encodeURIComponent(connectorId)}/${
      enabled ? "enable" : "disable"
    }`,
    { method: "POST", body: "{}" },
  );
}

export async function saveConnectorCredential(
  connectorId: string,
  token: string,
): Promise<ConnectorSummary> {
  return jsonRequest(
    `/api/v1/connectors/${encodeURIComponent(connectorId)}/credential`,
    {
      method: "PUT",
      body: JSON.stringify({ token }),
    },
  );
}

export async function revokeConnectorCredential(
  connectorId: string,
): Promise<ConnectorSummary> {
  return jsonRequest(
    `/api/v1/connectors/${encodeURIComponent(connectorId)}/credential`,
    { method: "DELETE" },
  );
}

export async function testConnector(
  connectorId: string,
): Promise<ConnectorSummary> {
  return jsonRequest(
    `/api/v1/connectors/${encodeURIComponent(connectorId)}/test`,
    { method: "POST", body: "{}" },
  );
}

export async function deleteConnector(
  connectorId: string,
): Promise<{ connector_id: string; deleted: boolean; deleted_at: string }> {
  return jsonRequest(
    `/api/v1/connectors/${encodeURIComponent(connectorId)}`,
    { method: "DELETE" },
  );
}

export type CurrentUser = {
  user_id: string;
  company_id?: string;
  username: string;
  display_name: string;
  company_role: "admin" | "member";
  status?: "active" | "disabled";
  version?: number;
  created_at?: string;
  updated_at?: string;
};

export type CurrentIdentity = {
  user: CurrentUser;
  company: {
    company_id: string;
    slug: string;
    name: string;
    status?: string;
  };
  csrf_token: string;
  session_expires_at: string | null;
};

export async function login(input: {
  organization: string;
  username: string;
  password: string;
}): Promise<CurrentIdentity> {
  const identity = await jsonRequest<CurrentIdentity>("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify(input),
  });
  setCsrfToken(identity.csrf_token);
  return identity;
}

export async function getCurrentIdentity(): Promise<CurrentIdentity> {
  const identity = await jsonRequest<CurrentIdentity>("/api/v1/auth/me");
  setCsrfToken(identity.csrf_token);
  return identity;
}

export async function logout(): Promise<void> {
  try {
    await jsonRequest("/api/v1/auth/logout", {
      method: "POST",
      body: "{}",
    });
  } finally {
    setCsrfToken(null);
  }
}

export async function listAdminUsers(): Promise<CurrentUser[]> {
  const data = await jsonRequest<{ users: CurrentUser[] }>(
    "/api/v1/admin/users",
  );
  return data.users;
}

export async function createAdminUser(input: {
  username: string;
  display_name: string;
  password: string;
  company_role: "admin" | "member";
}): Promise<CurrentUser> {
  return jsonRequest("/api/v1/admin/users", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export async function updateAdminUser(
  userId: string,
  input: {
    expected_version: number;
    display_name?: string;
    company_role?: "admin" | "member";
    status?: "active" | "disabled";
    password?: string;
  },
): Promise<CurrentUser> {
  return jsonRequest(
    `/api/v1/admin/users/${encodeURIComponent(userId)}`,
    { method: "PATCH", body: JSON.stringify(input) },
  );
}

export type DirectoryUser = {
  user_id: string;
  username: string;
  display_name: string;
};

export async function listDirectoryUsers(): Promise<DirectoryUser[]> {
  const data = await jsonRequest<{ users: DirectoryUser[] }>(
    "/api/v1/directory/users",
  );
  return data.users;
}

export type AgentInvite = {
  invite_id: string;
  agent_id: string;
  agent_name?: string;
  owner_id: string;
  owner_name?: string;
  invitee_id: string;
  invitee_name: string;
  scope: Record<string, boolean>;
  scope_revision: number;
  status:
    | "pending_owner_confirmation"
    | "pending_invitee"
    | "accepted"
    | "declined"
    | "cancelled"
    | "expired";
  expires_at: string;
  owner_confirmed_at: string | null;
  accepted_at: string | null;
  member_active?: boolean;
  version: number;
  created_at: string;
};

export async function listMyAgentInvites(): Promise<AgentInvite[]> {
  const data = await jsonRequest<{ invites: AgentInvite[] }>(
    "/api/v1/agent-invites/mine",
  );
  return data.invites;
}

export async function listAgentInvites(
  agentId: string,
): Promise<AgentInvite[]> {
  const data = await jsonRequest<{ invites: AgentInvite[] }>(
    `/api/v1/agents/${encodeURIComponent(agentId)}/invites`,
  );
  return data.invites;
}

export async function createAgentInvite(
  agentId: string,
  inviteeId: string,
  scope: Record<string, boolean>,
): Promise<AgentInvite> {
  return jsonRequest(
    `/api/v1/agents/${encodeURIComponent(agentId)}/invites`,
    {
      method: "POST",
      body: JSON.stringify({ invitee_id: inviteeId, scope }),
    },
  );
}

export async function agentInviteAction(
  inviteId: string,
  action: "confirm" | "accept" | "decline" | "cancel",
): Promise<AgentInvite> {
  return jsonRequest(
    `/api/v1/agent-invites/${encodeURIComponent(inviteId)}/${action}`,
    { method: "POST", body: "{}" },
  );
}

export type Project = {
  project_id: string;
  company_id: string;
  owner_id: string;
  name: string;
  description: string;
  status: "creating" | "active" | "archived";
  lead_agent_id: string;
  agent_ids: string[];
  member_count: number;
  task_count: number;
  version: number;
  access_role: "owner" | "member" | null;
  can_manage: boolean;
  created_at: string;
  updated_at: string;
};

export type ProjectBrief = {
  project_id: string;
  goal: string;
  background: string;
  conventions: string;
  terminology: string;
  version: number;
  updated_by: string | null;
  updated_at: string | null;
};

export type ProjectMember = {
  user_id: string;
  display_name: string;
  username: string;
  role: "owner" | "member";
  version: number;
  created_at: string;
};

export type ProjectInvite = {
  invite_id: string;
  project_id: string;
  project_name: string;
  inviter_id: string;
  inviter_name?: string;
  invitee_id: string;
  invitee_name: string;
  scope: Record<string, boolean>;
  scope_revision: number;
  status: "pending" | "accepted" | "declined" | "cancelled" | "expired";
  expires_at: string;
  version: number;
  created_at: string;
};

export async function listProjects(): Promise<Project[]> {
  const data = await jsonRequest<{ projects: Project[] }>(
    "/api/v1/projects",
  );
  return data.projects;
}

export async function createProject(input: {
  name: string;
  description: string;
  lead_agent_id: string;
}): Promise<Project> {
  return jsonRequest("/api/v1/projects", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export async function getProject(projectId: string): Promise<Project> {
  return jsonRequest(`/api/v1/projects/${encodeURIComponent(projectId)}`);
}

export async function updateProject(
  projectId: string,
  input: {
    expected_version: number;
    name?: string;
    description?: string;
  },
): Promise<Project> {
  return jsonRequest(
    `/api/v1/projects/${encodeURIComponent(projectId)}`,
    { method: "PATCH", body: JSON.stringify(input) },
  );
}

export async function listProjectMembers(
  projectId: string,
): Promise<ProjectMember[]> {
  const data = await jsonRequest<{ members: ProjectMember[] }>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/members`,
  );
  return data.members;
}

export async function createProjectInvite(
  projectId: string,
  inviteeId: string,
  scope: Record<string, boolean>,
): Promise<ProjectInvite> {
  return jsonRequest(
    `/api/v1/projects/${encodeURIComponent(projectId)}/invites`,
    {
      method: "POST",
      body: JSON.stringify({ invitee_id: inviteeId, scope }),
    },
  );
}

export async function listMyProjectInvites(): Promise<ProjectInvite[]> {
  const data = await jsonRequest<{ invites: ProjectInvite[] }>(
    "/api/v1/project-invites/mine",
  );
  return data.invites;
}

export async function projectInviteAction(
  inviteId: string,
  action: "accept" | "decline" | "cancel",
): Promise<ProjectInvite> {
  return jsonRequest(
    `/api/v1/project-invites/${encodeURIComponent(inviteId)}/${action}`,
    { method: "POST", body: "{}" },
  );
}

export async function removeProjectMember(
  projectId: string,
  userId: string,
): Promise<void> {
  await jsonRequest(
    `/api/v1/projects/${encodeURIComponent(projectId)}/members/${encodeURIComponent(userId)}`,
    { method: "DELETE" },
  );
}

export async function addProjectAgent(
  projectId: string,
  agentId: string,
): Promise<{ project_id: string; agent_id: string; added: boolean }> {
  return jsonRequest(
    `/api/v1/projects/${encodeURIComponent(projectId)}/agents/${encodeURIComponent(agentId)}`,
    { method: "POST", body: "{}" },
  );
}

export async function removeProjectAgent(
  projectId: string,
  agentId: string,
): Promise<void> {
  await jsonRequest(
    `/api/v1/projects/${encodeURIComponent(projectId)}/agents/${encodeURIComponent(agentId)}`,
    { method: "DELETE" },
  );
}

export async function getProjectBrief(
  projectId: string,
): Promise<ProjectBrief> {
  return jsonRequest(
    `/api/v1/projects/${encodeURIComponent(projectId)}/brief`,
  );
}

export async function updateProjectBrief(
  projectId: string,
  input: {
    goal: string;
    background: string;
    conventions: string;
    terminology: string;
    expected_version?: number | null;
  },
): Promise<ProjectBrief> {
  return jsonRequest(
    `/api/v1/projects/${encodeURIComponent(projectId)}/brief`,
    { method: "PATCH", body: JSON.stringify(input) },
  );
}

export async function listProjectTasks(
  projectId: string,
): Promise<TaskSummary[]> {
  const data = await jsonRequest<{ tasks: TaskSummary[] }>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/tasks`,
  );
  return data.tasks;
}

export async function createProjectTask(
  projectId: string,
  input: {
    title?: string;
    goal: string;
    acceptance_criteria?: string;
    input_template_id?: string | null;
    assignee_agent_id?: string | null;
  },
): Promise<{ task_id: string; status: string; project_id: string }> {
  return jsonRequest(
    `/api/v1/projects/${encodeURIComponent(projectId)}/tasks`,
    { method: "POST", body: JSON.stringify(input) },
  );
}

export async function setProjectArchived(
  projectId: string,
  archived: boolean,
): Promise<Project> {
  return jsonRequest(
    `/api/v1/projects/${encodeURIComponent(projectId)}/${
      archived ? "archive" : "reopen"
    }`,
    { method: "POST", body: "{}" },
  );
}

export type ProjectFile = {
  file_id: string;
  name: string;
  media_type: string;
  size_bytes: number;
  sha256: string;
  mounted_at: string;
};

export async function listProjectFiles(
  projectId: string,
): Promise<ProjectFile[]> {
  const data = await jsonRequest<{ files: ProjectFile[] }>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/files`,
  );
  return data.files;
}

export async function addProjectFile(
  projectId: string,
  input: { name: string; content: string; media_type: string },
): Promise<ProjectFile> {
  return jsonRequest(
    `/api/v1/projects/${encodeURIComponent(projectId)}/files`,
    { method: "POST", body: JSON.stringify(input) },
  );
}

export type CostQuota = {
  period_id: string;
  user_id: string;
  period_start: string;
  period_end: string;
  timezone: string;
  unlimited: boolean;
  limit_tokens: number | null;
  settled_tokens: number;
  reserved_tokens: number;
  unknown_tokens: number;
  remaining_tokens: number | null;
  reservation_count: number;
  unsettled_count: number;
  unknown_count: number;
  over_limit: boolean;
  version: number;
};

export type CostUsageEntry = {
  group: string | null;
  record_count: number;
  known_token_subtotal: number;
  known_token_count: number;
  unknown_count: number;
  token_status: "complete" | "partial" | "unknown";
  estimated_cost_by_currency: Record<string, string>;
  cost_unknown_count: number;
  cost_status: "complete" | "partial" | "unknown";
  is_mock: boolean;
  mock_count?: number;
  non_mock_count?: number;
};

export type CostUsageSummary = {
  group_by: string;
  range: { start: string; end: string };
  entries: CostUsageEntry[];
  record_count: number;
  unknown_count: number;
  cost_unknown_count: number;
  currency_note: string;
};

export async function getMyCostQuota(): Promise<CostQuota> {
  return jsonRequest("/api/v1/cost/quota");
}

export async function getCostUsage(params?: {
  group_by?: string;
  run_kind?: string;
  user_id?: string;
  project_id?: string;
  agent_id?: string;
  model_id?: string;
}): Promise<CostUsageSummary> {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params || {})) {
    if (value) query.set(key, value);
  }
  return jsonRequest(
    `/api/v1/cost/usage${query.size ? `?${query.toString()}` : ""}`,
  );
}

export type CostSettings = {
  timezone: string;
  unlimited_monthly_tokens: boolean;
  monthly_token_limit: number | null;
  reserve_tokens: Record<
    "chat" | "task" | "inbox_analysis" | "inbox_advancement",
    number
  >;
  version: number;
  sensitive_rule_version?: string;
};

export type CostPriceVersion = {
  price_version_id: string;
  currency: string;
  input_price: string;
  output_price: string;
  cache_read_price: string | null;
  cache_write_price: string | null;
  unit_tokens: number;
  effective_at: string;
  version: string;
  source: string;
  billing_semantics: Record<string, unknown>;
  created_at: string;
};

export type CostModel = {
  candidate_id: string;
  cli_id: string;
  model_id: string;
  tier: "economy" | "standard" | "high";
  admin_order: number;
  enabled: boolean;
  adapter_registered: boolean;
  adapter_supports_model: boolean;
  supported_task_types: string[];
  supported_data_scopes: string[];
  supported_environments: string[];
  supports_model_selection: boolean;
  revision: number;
  prices: CostPriceVersion[];
};

export type CostRule = {
  rule_id: string;
  task_type: string;
  default_tier: "economy" | "standard" | "high";
  allowed_tiers: Array<"economy" | "standard" | "high">;
  default_chat_candidate_id: string | null;
  allow_user_model_selection: boolean;
  rule_version: string;
};

export type CostReservation = {
  reservation_id: string;
  user_id: string;
  run_kind: string;
  platform_run_id: string;
  runtime_run_id: string | null;
  reserved_tokens: number;
  final_tokens: number | null;
  status: "reserved" | "settled" | "unknown" | "released";
  overage: boolean;
  reservation_version: number;
  settlement_source: string | null;
  evidence_summary: string | null;
  unknown_reason: string | null;
  created_at: string;
  settled_at: string | null;
};

export type CostAuditEvent = {
  audit_id: string;
  actor_id: string | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  result: string;
  request_id: string | null;
  details: Record<string, string | number | boolean>;
  created_at: string;
};

export async function getCostSettings(): Promise<CostSettings> {
  return jsonRequest("/api/v1/admin/cost/settings");
}

export async function updateCostSettings(
  input: Omit<CostSettings, "version" | "sensitive_rule_version"> & {
    expected_version: number;
  },
): Promise<CostSettings> {
  const { expected_version, ...body } = input;
  return jsonRequest("/api/v1/admin/cost/settings", {
    method: "PUT",
    body: JSON.stringify({ ...body, expected_version }),
  });
}

export async function listCostModels(): Promise<CostModel[]> {
  const data = await jsonRequest<{ models: CostModel[] }>(
    "/api/v1/admin/cost/models",
  );
  return data.models;
}

export async function createCostModel(input: {
  cli_id: string;
  model_id: string;
  tier: "economy" | "standard" | "high";
  supported_task_types: string[];
  supported_environments: string[];
  admin_order: number;
  enabled: boolean;
}): Promise<CostModel> {
  return jsonRequest("/api/v1/admin/cost/models", {
    method: "POST",
    body: JSON.stringify({
      ...input,
      supported_data_scopes: [],
      supports_model_selection: true,
    }),
  });
}

export async function updateCostModel(
  candidateId: string,
  input: {
    expected_revision: number;
    enabled?: boolean;
    tier?: "economy" | "standard" | "high";
    supported_task_types?: string[];
    supported_environments?: string[];
    admin_order?: number;
  },
): Promise<CostModel> {
  return jsonRequest(
    `/api/v1/admin/cost/models/${encodeURIComponent(candidateId)}`,
    { method: "PATCH", body: JSON.stringify(input) },
  );
}

export async function createCostPrice(
  candidateId: string,
  input: {
    currency: string;
    input_price: string;
    output_price: string;
    cache_read_price?: string | null;
    cache_write_price?: string | null;
    unit_tokens: number;
    effective_at: string;
    version: string;
    source: string;
    billing_semantics?: Record<string, string>;
  },
): Promise<CostPriceVersion> {
  return jsonRequest(
    `/api/v1/admin/cost/models/${encodeURIComponent(candidateId)}/prices`,
    { method: "POST", body: JSON.stringify(input) },
  );
}

export async function listCostRules(): Promise<CostRule[]> {
  const data = await jsonRequest<{ rules: CostRule[] }>(
    "/api/v1/admin/cost/rules",
  );
  return data.rules;
}

export async function updateCostRule(
  taskType: string,
  input: {
    default_tier: "economy" | "standard" | "high";
    allowed_tiers: Array<"economy" | "standard" | "high">;
    default_chat_candidate_id?: string | null;
    allow_user_model_selection: boolean;
    expected_version: number;
  },
): Promise<CostRule> {
  return jsonRequest(
    `/api/v1/admin/cost/rules/${encodeURIComponent(taskType)}`,
    { method: "PUT", body: JSON.stringify(input) },
  );
}

export async function listAdminQuotas(): Promise<CostQuota[]> {
  const data = await jsonRequest<{ quotas: CostQuota[] }>(
    "/api/v1/admin/cost/quotas",
  );
  return data.quotas;
}

export async function setAdminQuota(
  userId: string,
  input: {
    unlimited: boolean;
    limit_tokens: number | null;
    expected_version: number;
  },
): Promise<CostQuota> {
  return jsonRequest(
    `/api/v1/admin/cost/quotas/${encodeURIComponent(userId)}`,
    { method: "PUT", body: JSON.stringify(input) },
  );
}

export async function listCostReservations(
  status?: string,
): Promise<CostReservation[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  const data = await jsonRequest<{
    reservations: CostReservation[];
  }>(`/api/v1/admin/cost/reservations${query}`);
  return data.reservations;
}

export async function resolveCostReservation(
  reservationId: string,
  input: {
    action: "settle" | "release";
    final_tokens?: number | null;
    evidence: string;
    idempotency_key: string;
    expected_version: number;
  },
): Promise<CostReservation> {
  return jsonRequest(
    `/api/v1/admin/cost/reservations/${encodeURIComponent(reservationId)}/resolve`,
    { method: "POST", body: JSON.stringify(input) },
  );
}

export async function listCostAudit(): Promise<CostAuditEvent[]> {
  const data = await jsonRequest<{ events: CostAuditEvent[] }>(
    "/api/v1/admin/cost/audit?limit=50",
  );
  return data.events;
}
