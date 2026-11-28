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

function defaultFetch(input: RequestInfo | URL): Promise<Response> {
  const path = String(input);
  if (path.includes("/health/ready")) {
    return Promise.resolve(readyResponse(true));
  }
  if (path.endsWith("/chat/sessions")) {
    return Promise.resolve(jsonResponse({ sessions: [] }));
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

    fireEvent.click(screen.getByRole("button", { name: "任务" }));
    expect(screen.getByRole("heading", { name: "任务" })).toBeVisible();
    expect(screen.getByText("暂无任务")).toBeVisible();
    expect(screen.getByText("后续实现")).toBeVisible();

    fireEvent.click(
      screen.getByRole("button", { name: "工作成果" }),
    );
    expect(
      screen.getByRole("heading", { name: "工作成果" }),
    ).toBeVisible();
    expect(screen.getByText("暂无工作成果")).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "管理" }));
    expect(screen.getByRole("heading", { name: "管理" })).toBeVisible();
    for (const title of ["用户", "Agent", "模型", "用量"]) {
      expect(
        screen.getByRole("heading", { name: title }),
      ).toBeVisible();
    }
    expect(screen.getByText("尚未登录")).toBeVisible();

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
      if (path.includes("/health/ready")) {
        readyCalls += 1;
        return Promise.resolve(readyResponse(readyCalls > 1));
      }
      if (path.endsWith("/chat/sessions")) {
        return Promise.resolve(jsonResponse({ sessions: [] }));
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
});
