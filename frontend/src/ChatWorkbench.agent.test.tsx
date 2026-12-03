import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import ChatWorkbench from "./ChatWorkbench";

function response(data: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => ({
      code: status < 300 ? "OK" : "ERROR",
      message: status < 300 ? "success" : "failed",
      data,
      request_id: "request-id",
    }),
  } as Response;
}

const agent = {
  agent_id: "agent-super",
  kind: "super",
  name: "SuperAgent",
  role_description: "协调工作",
  personality: "审慎",
  avatar: "✦",
  status: "active",
  model_mode: "default",
  execution_config_ref: null,
  execution: {
    ref: "mock:local",
    adapter: "mock",
    environment: "local",
    model_id: null,
    config_version: "mock:local:default",
  },
  agent_revision: 1,
  current_session_id: "session-super",
  skills: [],
  connector_bindings: [],
  created_at: "2026-12-03T00:00:00Z",
  updated_at: "2026-12-03T00:00:00Z",
  deleted_at: null,
};

const draft = {
  draft_id: "draft-agent",
  draft_type: "agent",
  initiator_agent_id: "agent-super",
  session_id: "session-super",
  name: "内容协作者",
  role_description: "整理并审阅内容",
  personality: "保留来源",
  avatar: null,
  model_mode: "default",
  execution_config_ref: null,
  skill_ids: [],
  skills: [],
  connector_bindings: [],
  status: "pending",
  expires_at: "2026-12-03T00:30:00Z",
  created_agent_id: null,
  created_session_id: null,
  confirmed_at: null,
  created_at: "2026-12-03T00:00:00Z",
};

describe("SuperAgent member draft", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("shows a persisted draft and submits explicit confirmation", async () => {
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const path = String(input);
        if (path.endsWith("/agents")) {
          return Promise.resolve(
            response({ agents: [agent], execution_configs: [agent.execution] }),
          );
        }
        if (path.endsWith("/chat/sessions")) {
          return Promise.resolve(response({ sessions: [] }));
        }
        if (path.endsWith("/agents/agent-super/sessions")) {
          return Promise.resolve(
            response({
              agent_id: "agent-super",
              current_session_id: "session-super",
              sessions: [
                {
                  session_id: "session-super",
                  agent_id: "agent-super",
                  title: "数字员工协调",
                  status: "idle",
                  created_at: "2026-12-03T00:00:00Z",
                  updated_at: "2026-12-03T00:00:00Z",
                },
              ],
            }),
          );
        }
        if (path.endsWith("/messages")) {
          return Promise.resolve(
            response({
              session_id: "session-super",
              agent_id: "agent-super",
              agent,
              title: "数字员工协调",
              status: "idle",
              error: null,
              messages: [],
            }),
          );
        }
        if (path.endsWith("/task-drafts")) {
          return Promise.resolve(response({ drafts: [] }));
        }
        if (path.endsWith("/agent-drafts")) {
          return Promise.resolve(response({ drafts: [draft] }));
        }
        if (
          path.endsWith("/agent-drafts/draft-agent/confirm") &&
          init?.method === "POST"
        ) {
          return Promise.resolve(
            response({
              ...draft,
              status: "confirmed",
              confirmed_at: "2026-12-03T00:01:00Z",
            }),
          );
        }
        if (
          path.endsWith("/agent-drafts/draft-agent/continue") &&
          init?.method === "POST"
        ) {
          return Promise.resolve(
            response({}, 409),
          );
        }
        throw new Error(`unexpected request: ${path}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    render(<ChatWorkbench initialAgentId="agent-super" />);
    expect(await screen.findByText("内容协作者")).toBeVisible();
    expect(screen.getByText("待确认")).toBeVisible();
    fireEvent.click(
      screen.getByRole("button", { name: "确认创建 Agent" }),
    );

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/v1/chat/sessions/session-super/agent-drafts/draft-agent/confirm",
        expect.objectContaining({ method: "POST", body: "{}" }),
      );
    });
  });
});
