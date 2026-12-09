import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import App from "./App";

function readyResponse(ok: boolean) {
  return {
    ok,
    json: async () => ({
      code: ok ? "OK" : "DEPENDENCY_UNAVAILABLE",
      message: ok ? "success" : "dependency unavailable",
      data: ok
        ? { status: "ready", database: "up" }
        : { status: "not_ready", database: "down" },
      request_id: "server-request-id",
    }),
  } as Response;
}

function jsonResponse(data: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => ({
      code: status < 300 ? "OK" : "ERROR",
      message: status < 300 ? "success" : "request failed",
      data,
      request_id: "server-request-id",
    }),
  } as Response;
}

function identityResponse() {
  return jsonResponse({
    user: {
      user_id: "local-dev-user",
      company_id: "company-1",
      username: "local-dev-user",
      display_name: "本地管理员",
      company_role: "admin",
      status: "active",
      version: 1,
    },
    company: {
      company_id: "company-1",
      slug: "legacy-company",
      name: "测试公司",
      status: "active",
    },
    csrf_token: "test-csrf",
    session_expires_at: "2026-12-09T08:00:00Z",
  });
}

function defaultFetch(input: RequestInfo | URL): Promise<Response> {
  const path = String(input);
  if (path.endsWith("/auth/me")) {
    return Promise.resolve(identityResponse());
  }
  if (path.includes("/health/ready")) {
    return Promise.resolve(readyResponse(true));
  }
  if (path.endsWith("/chat/sessions")) {
    return Promise.resolve(jsonResponse({ sessions: [] }));
  }
  if (path.endsWith("/tasks")) {
    return Promise.resolve(jsonResponse({ tasks: [] }));
  }
  if (path.endsWith("/automations")) {
    return Promise.resolve(jsonResponse({ automations: [] }));
  }
  if (path.endsWith("/skills")) {
    return Promise.resolve(jsonResponse({ skills: [] }));
  }
  if (path.endsWith("/connectors")) {
    return Promise.resolve(jsonResponse({ connectors: [] }));
  }
  if (path.endsWith("/admin/users")) {
    return Promise.resolve(
      jsonResponse({
        users: [
          {
            user_id: "local-dev-user",
            company_id: "company-1",
            username: "local-dev-user",
            display_name: "本地管理员",
            company_role: "admin",
            status: "active",
            version: 1,
          },
        ],
      }),
    );
  }
  if (path.includes("/inbox/work-items")) {
    return Promise.resolve(jsonResponse({ work_items: [] }));
  }
  if (path.includes("/inbox/proposals")) {
    return Promise.resolve(jsonResponse({ proposals: [] }));
  }
  if (path.includes("/inbox/events")) {
    return Promise.resolve(jsonResponse({ events: [] }));
  }
  if (path.endsWith("/input-templates")) {
    return Promise.resolve(jsonResponse({ templates: [] }));
  }
  throw new Error(`unexpected request: ${path}`);
}

describe("application shell", () => {
  beforeEach(() => {
    window.history.replaceState(null, "", "#/workbench");
    vi.stubGlobal("fetch", vi.fn(defaultFetch));
  });

  it("navigates between all required page entries", async () => {
    render(<App />);
    await screen.findByText("后端与数据库均可访问");

    fireEvent.click(screen.getByRole("button", { name: "Agent" }));
    expect(
      screen.getByRole("heading", { name: "数字员工" }),
    ).toBeVisible();
    expect(await screen.findByText("Agent 列表")).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "收件箱" }));
    expect(
      screen.getByRole("heading", { name: "收件箱" }),
    ).toBeVisible();
    expect(await screen.findByText("暂无需要行动的工作")).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "任务" }));
    expect(screen.getByRole("heading", { name: "任务" })).toBeVisible();
    expect(await screen.findByText("暂无任务")).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "Automation" }));
    expect(
      screen.getByRole("heading", { name: "定时工作" }),
    ).toBeVisible();
    expect(await screen.findByText("暂无 Automation")).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "Skill" }));
    expect(
      screen.getByRole("heading", { name: "Skill 管理" }),
    ).toBeVisible();
    expect(await screen.findByText("暂无 Skill")).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "Connector" }));
    expect(
      screen.getByRole("heading", { name: "外部 Connector" }),
    ).toBeVisible();
    expect(await screen.findByText("连接列表")).toBeVisible();

    fireEvent.click(
      screen.getByRole("button", { name: "工作成果" }),
    );
    expect(
      screen.getByRole("heading", { name: "工作成果" }),
    ).toBeVisible();
    expect(screen.getByText("暂无工作成果")).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "管理" }));
    expect(
      screen.getByRole("heading", { name: "用户管理" }),
    ).toBeVisible();
    expect(await screen.findByText("本地管理员")).toBeVisible();

    fireEvent.click(
      screen.getByRole("button", { name: "工作台" }),
    );
    expect(
      screen.getByRole("heading", {
        name: "今天，想完成什么工作？",
      }),
    ).toBeVisible();
  });

  it("uses the relative API path and retries after a failed check", async () => {
    let readyCalls = 0;
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const path = String(input);
      if (path.endsWith("/auth/me")) {
        return Promise.resolve(identityResponse());
      }
      if (path.includes("/health/ready")) {
        readyCalls += 1;
        return Promise.resolve(readyResponse(readyCalls > 1));
      }
      if (path.endsWith("/chat/sessions")) {
        return Promise.resolve(jsonResponse({ sessions: [] }));
      }
      if (path.endsWith("/tasks")) {
        return Promise.resolve(jsonResponse({ tasks: [] }));
      }
      if (path.endsWith("/input-templates")) {
        return Promise.resolve(jsonResponse({ templates: [] }));
      }
      if (path.endsWith("/skills")) {
        return Promise.resolve(jsonResponse({ skills: [] }));
      }
      if (path.endsWith("/connectors")) {
        return Promise.resolve(jsonResponse({ connectors: [] }));
      }
      throw new Error(`unexpected request: ${path}`);
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<App />);
    await screen.findByText("后端未就绪或数据库不可用");

    fireEvent.click(screen.getByRole("button", { name: "重试" }));

    await waitFor(() => {
      expect(screen.getByText("后端与数据库均可访问")).toBeVisible();
    });
    const readyRequests = fetchMock.mock.calls.filter(([input]) =>
      String(input).includes("/health/ready"),
    );
    expect(readyRequests).toHaveLength(2);
    expect(readyRequests[0]).toEqual([
      "/api/v1/health/ready",
      { signal: expect.any(AbortSignal) },
    ]);
  });

  it("shows an empty chat state without fabricating messages", async () => {
    render(<App />);
    await screen.findByText("后端与数据库均可访问");
    await screen.findByText(
      "新建一个聊天，开始执行工作目标。",
    );

    expect(
      screen.getByRole("textbox", { name: "工作目标" }),
    ).toBeDisabled();
    expect(screen.getByRole("button", { name: "发送" })).toBeDisabled();
    expect(screen.getByText("尚未选择聊天")).toBeVisible();
    expect(screen.queryByText(/Mock 运行成功/)).not.toBeInTheDocument();
  });

  it("creates a real session and enables message input", async () => {
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input);
      if (path.endsWith("/auth/me")) {
        return Promise.resolve(identityResponse());
      }
      if (path.includes("/health/ready")) {
        return Promise.resolve(readyResponse(true));
      }
      if (path.endsWith("/chat/sessions") && init?.method === "POST") {
        return Promise.resolve(
          jsonResponse({
            session_id: "session-1",
            title: "新对话",
            status: "idle",
            created_at: "2026-11-28T10:00:00Z",
          }),
        );
      }
      if (path.endsWith("/chat/sessions")) {
        return Promise.resolve(jsonResponse({ sessions: [] }));
      }
      if (path.endsWith("/chat/sessions/session-1/messages")) {
        return Promise.resolve(
          jsonResponse({
            session_id: "session-1",
            title: "新对话",
            status: "idle",
            error: null,
            messages: [],
          }),
        );
      }
      throw new Error(`unexpected request: ${path}`);
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<App />);
    await screen.findByText(
      "新建一个聊天，开始执行工作目标。",
    );
    fireEvent.click(
      screen.getByRole("button", { name: "＋ 新建聊天" }),
    );

    expect(
      await screen.findByRole("heading", { name: "新对话" }),
    ).toBeVisible();
    await waitFor(() => {
      expect(
        screen.getByRole("textbox", { name: "工作目标" }),
      ).toBeEnabled();
    });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/chat/sessions",
      expect.objectContaining({ method: "POST", body: "{}" }),
    );
  });

  it("streams a reply and replaces it with the saved history", async () => {
    let historyReads = 0;
    let sent = false;
    const streamText = [
      'event: accepted\ndata: {"type":"accepted","session_id":"session-1","run_id":"run-1","sequence":1,"data":{"user_message_id":"u1","assistant_message_id":"a1"}}\n\n',
      'event: started\ndata: {"type":"started","session_id":"session-1","run_id":"run-1","sequence":2,"data":{"process_started":true}}\n\n',
      'event: output\ndata: {"type":"output","session_id":"session-1","run_id":"run-1","sequence":3,"data":{"text":"流式文本","truncated":false}}\n\n',
      'event: finished\ndata: {"type":"finished","session_id":"session-1","run_id":"run-1","sequence":4,"data":{"status":"succeeded","saved":true,"truncated":false}}\n\n',
    ].join("");
    const streamBytes = new TextEncoder().encode(streamText);
    const streamResponse = {
      ok: true,
      status: 200,
      body: {
        getReader: () => {
          let read = false;
          return {
            read: async () => {
              if (read) {
                return { done: true, value: undefined };
              }
              read = true;
              return { done: false, value: streamBytes };
            },
          };
        },
      },
    } as unknown as Response;
    const history = {
      session_id: "session-1",
      title: "真实目标",
      status: "idle",
      error: null,
      messages: [
        {
          message_id: "u1",
          run_id: "run-1",
          role: "user",
          content: "真实目标",
          status: null,
          truncated: false,
          error: null,
          usage: null,
          created_at: "2026-11-28T10:00:00Z",
        },
        {
          message_id: "a1",
          run_id: "run-1",
          role: "assistant",
          content: "Mock 已保存的测试回复",
          status: "succeeded",
          truncated: false,
          error: null,
          usage: {
            input_tokens: 12,
            output_tokens: 34,
            cache_read_tokens: 0,
            cache_write_tokens: 0,
            source: "mock_test_data",
            cost: null,
            currency: null,
            cost_source: null,
          },
          created_at: "2026-11-28T10:00:01Z",
        },
      ],
    };
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const path = String(input);
        if (path.endsWith("/auth/me")) {
          return Promise.resolve(identityResponse());
        }
        if (path.includes("/health/ready")) {
          return Promise.resolve(readyResponse(true));
        }
        if (path.endsWith("/chat/sessions")) {
          return Promise.resolve(
            jsonResponse({
              sessions: [
                {
                  session_id: "session-1",
                  title: sent ? "真实目标" : "新对话",
                  status: "idle",
                  updated_at: "2026-11-28T10:00:00Z",
                  error: null,
                },
              ],
            }),
          );
        }
        if (
          path.endsWith("/chat/sessions/session-1/messages") &&
          init?.method === "POST"
        ) {
          sent = true;
          return Promise.resolve(streamResponse);
        }
        if (path.endsWith("/chat/sessions/session-1/messages")) {
          historyReads += 1;
          return Promise.resolve(
            jsonResponse(
              historyReads === 1
                ? { ...history, messages: [] }
                : { ...history, title: "真实目标" },
            ),
          );
        }
        throw new Error(`unexpected request: ${path}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    render(<App />);
    const input = await screen.findByRole("textbox", {
      name: "工作目标",
    });
    fireEvent.change(input, { target: { value: "真实目标" } });
    fireEvent.click(screen.getByRole("button", { name: "发送" }));

    expect(
      await screen.findByText("Mock 已保存的测试回复"),
    ).toBeVisible();
    expect(screen.getByText(/Mock 测试用量/)).toBeVisible();
    expect(
      fetchMock.mock.calls.some(
        ([inputValue, init]) =>
          String(inputValue).endsWith(
            "/chat/sessions/session-1/messages",
          ) && init?.method === "POST",
      ),
    ).toBe(true);
  });

  it("confirms a MCP task draft and only links the persisted task id", async () => {
    let draftReads = 0;
    const pendingDraft = {
      draft_id: "draft-1",
      title: "开发会员权益页面",
      goal: "完成页面与测试",
      acceptance_criteria: "提供测试记录",
      input_template_id: "member-feature-code",
      status: "pending",
      expires_at: "2026-12-01T11:00:00Z",
      task_id: null,
      confirmed_at: null,
      created_at: "2026-12-01T10:00:00Z",
    };
    const confirmedDraft = {
      ...pendingDraft,
      status: "confirmed",
      confirmed_at: "2026-12-01T10:01:00Z",
    };
    const consumedDraft = {
      ...confirmedDraft,
      status: "consumed",
      task_id: "task-real-1",
    };
    const streamText = [
      'event: accepted\ndata: {"type":"accepted","session_id":"session-1","run_id":"run-2","sequence":1,"data":{}}\n\n',
      'event: output\ndata: {"type":"output","session_id":"session-1","run_id":"run-2","sequence":2,"data":{"text":"已通过 MCP 创建任务","truncated":false}}\n\n',
      'event: finished\ndata: {"type":"finished","session_id":"session-1","run_id":"run-2","sequence":3,"data":{"status":"succeeded","saved":true,"truncated":false}}\n\n',
    ].join("");
    const streamBytes = new TextEncoder().encode(streamText);
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const path = String(input);
        if (path.endsWith("/auth/me")) {
          return Promise.resolve(identityResponse());
        }
        if (path.includes("/health/ready")) {
          return Promise.resolve(readyResponse(true));
        }
        if (path.endsWith("/chat/sessions")) {
          return Promise.resolve(
            jsonResponse({
              sessions: [
                {
                  session_id: "session-1",
                  title: "会员任务",
                  status: "idle",
                  updated_at: "2026-12-01T10:00:00Z",
                  error: null,
                },
              ],
            }),
          );
        }
        if (path.endsWith("/chat/sessions/session-1/messages")) {
          return Promise.resolve(
            jsonResponse({
              session_id: "session-1",
              title: "会员任务",
              status: "idle",
              error: null,
              messages: [],
            }),
          );
        }
        if (
          path.endsWith("/task-drafts") &&
          init?.method !== "POST"
        ) {
          draftReads += 1;
          return Promise.resolve(
            jsonResponse({
              drafts: [
                draftReads === 1 ? pendingDraft : consumedDraft,
              ],
            }),
          );
        }
        if (path.endsWith("/task-drafts/draft-1/confirm")) {
          return Promise.resolve(jsonResponse(confirmedDraft));
        }
        if (path.endsWith("/task-drafts/draft-1/continue")) {
          return Promise.resolve({
            ok: true,
            status: 200,
            body: {
              getReader: () => {
                let read = false;
                return {
                  read: async () => {
                    if (read) {
                      return { done: true, value: undefined };
                    }
                    read = true;
                    return { done: false, value: streamBytes };
                  },
                };
              },
            },
          } as unknown as Response);
        }
        throw new Error(`unexpected request: ${path}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    render(<App />);
    expect(
      await screen.findByText("开发会员权益页面"),
    ).toBeVisible();
    fireEvent.click(
      screen.getByRole("button", { name: "确认创建任务" }),
    );
    const taskLink = await screen.findByRole("button", {
      name: /查看任务 task-rea/,
    });
    expect(taskLink).toBeVisible();
    expect(
      fetchMock.mock.calls.some(([input]) =>
        String(input).endsWith("/task-drafts/draft-1/continue"),
      ),
    ).toBe(true);
    expect(screen.queryByText(/演示任务已创建/)).not.toBeInTheDocument();
  });

  it("creates a task and renders persisted run, artifact and review data", async () => {
    let reviewed = false;
    const taskId = "task-1";
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const path = String(input);
        if (path.endsWith("/auth/me")) {
          return Promise.resolve(identityResponse());
        }
        if (path.includes("/health/ready")) {
          return Promise.resolve(readyResponse(true));
        }
        if (path.endsWith("/chat/sessions")) {
          return Promise.resolve(jsonResponse({ sessions: [] }));
        }
        if (path.endsWith("/input-templates")) {
          return Promise.resolve(
            jsonResponse({
              templates: [
                {
                  id: "member-feature-code",
                  name: "会员功能代码",
                  description: "测试模板",
                },
              ],
            }),
          );
        }
        if (path.endsWith("/tasks") && init?.method === "POST") {
          return Promise.resolve(
            jsonResponse({
              task_id: taskId,
              status: "queued",
              created_at: "2026-11-28T10:00:00Z",
            }),
          );
        }
        if (path.endsWith("/tasks")) {
          return Promise.resolve(jsonResponse({ tasks: [] }));
        }
        if (
          path.endsWith(`/tasks/${taskId}`) &&
          init?.method !== "POST"
        ) {
          return Promise.resolve(
            jsonResponse({
              task_id: taskId,
              title: "会员功能开发",
              goal: "完成会员功能开发",
              acceptance_criteria: "提供测试记录",
              source_session_id: null,
              status: "succeeded",
              stop_requested: false,
              created_at: "2026-11-28T10:00:00Z",
              updated_at: "2026-11-28T10:00:02Z",
              input_template_id: "member-feature-code",
              parent_task_id: null,
              review_status: reviewed ? "accepted" : "pending",
              reviewer: reviewed ? "local-dev-user" : null,
              reviewed_at: reviewed ? "2026-11-28T10:01:00Z" : null,
              review_comment: reviewed ? "通过" : null,
              run: {
                run_id: "run-1",
                status: "succeeded",
                cli: "mock",
                model: null,
                environment: "local",
                started_at: "2026-11-28T10:00:00Z",
                finished_at: "2026-11-28T10:00:02Z",
                result: "Mock 运行成功（测试数据）",
                truncated: false,
                error: null,
                usage: {
                  input_tokens: 12,
                  output_tokens: 34,
                  cache_read_tokens: 0,
                  cache_write_tokens: 0,
                  reasoning_tokens: null,
                  source: "mock_test_data",
                  cost: null,
                  currency: null,
                  cost_source: null,
                },
                warnings: [],
              },
            }),
          );
        }
        if (path.includes(`/tasks/${taskId}/events`)) {
          return Promise.resolve(
            jsonResponse({
              events: [
                {
                  sequence: 1,
                  type: "started",
                  content: "",
                  created_at: "2026-11-28T10:00:00Z",
                  truncated: false,
                },
                {
                  sequence: 2,
                  type: "output",
                  content: "Mock 输出",
                  created_at: "2026-11-28T10:00:01Z",
                  truncated: false,
                },
                {
                  sequence: 3,
                  type: "finished",
                  content: "succeeded",
                  created_at: "2026-11-28T10:00:02Z",
                  truncated: false,
                },
              ],
              next_cursor: null,
            }),
          );
        }
        if (path.includes(`/tasks/${taskId}/artifacts`)) {
          return Promise.resolve(
            jsonResponse({
              artifacts: [
                {
                  artifact_id: "artifact-1",
                  run_id: "run-1",
                  name: "CHANGES.md",
                  type: "markdown",
                  media_type: "text/markdown",
                  size: 128,
                  created_at: "2026-11-28T10:00:02Z",
                  download_url: `/api/v1/tasks/${taskId}/artifacts/artifact-1/content`,
                },
              ],
            }),
          );
        }
        if (
          path.endsWith(`/tasks/${taskId}/review`) &&
          init?.method === "POST"
        ) {
          reviewed = true;
          return Promise.resolve(
            jsonResponse({
              task_id: taskId,
              review_status: "accepted",
              reviewer: "local-dev-user",
              reviewed_at: "2026-11-28T10:01:00Z",
              review_comment: "通过",
            }),
          );
        }
        throw new Error(`unexpected request: ${path}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    window.history.replaceState(null, "", "#/tasks");

    render(<App />);
    await screen.findByText("暂无任务");
    fireEvent.click(
      screen.getByRole("button", { name: "＋ 发起工作" }),
    );
    fireEvent.change(
      await screen.findByPlaceholderText(
        "说明要完成的工作、范围和期望结果",
      ),
      { target: { value: "完成会员功能开发" } },
    );
    fireEvent.change(
      screen.getByPlaceholderText(
        "说明人工审阅时需要核对的内容",
      ),
      { target: { value: "提供测试记录" } },
    );
    fireEvent.click(
      screen.getByRole("button", { name: "确认创建并排队" }),
    );

    expect(
      await screen.findByRole("heading", { name: "会员功能开发" }),
    ).toBeVisible();
    expect(
      await screen.findByText("执行完成，待查看结果；这不表示业务验收已通过。"),
    ).toBeVisible();
    fireEvent.click(screen.getByRole("tab", { name: "交付物" }));
    expect(await screen.findByText("CHANGES.md")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "通过审阅" }));
    await waitFor(() => {
      expect(screen.getByText(/已通过 · local-dev-user/)).toBeVisible();
    });
  });
});
