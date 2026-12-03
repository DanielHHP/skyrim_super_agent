import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AgentsPage from "./AgentsPage";

const superAgent = {
  agent_id: "agent-super",
  kind: "super",
  name: "SuperAgent",
  role_description: "协调数字员工",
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

const standardAgent = {
  ...superAgent,
  agent_id: "agent-dev",
  kind: "standard",
  name: "研发助手",
  role_description: "负责研发",
  avatar: "AI",
  current_session_id: "session-dev",
};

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

describe("Agent management", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("loads real Agents, opens chat and keeps SuperAgent deletion unavailable", async () => {
    const open = vi.fn();
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const path = String(input);
        if (path.endsWith("/agents")) {
          return Promise.resolve(
            response({
              agents: [superAgent, standardAgent],
              execution_configs: [superAgent.execution],
            }),
          );
        }
        if (path.endsWith("/skills")) {
          return Promise.resolve(response({ skills: [] }));
        }
        if (path.endsWith("/connectors")) {
          return Promise.resolve(response({ connectors: [] }));
        }
        throw new Error(`unexpected request: ${path}`);
      }),
    );

    render(<AgentsPage onOpenAgent={open} />);
    expect(await screen.findByText("研发助手")).toBeVisible();
    expect(screen.getAllByText("SuperAgent").length).toBeGreaterThan(0);
    expect(screen.getAllByText("删除")).toHaveLength(1);

    fireEvent.click(
      screen.getAllByRole("button", { name: "打开聊天" })[1],
    );
    expect(open).toHaveBeenCalledWith("agent-dev");
  });

  it("creates an Agent with selected Skill and explicitly confirms delete", async () => {
    let agents = [superAgent, standardAgent] as Array<
      Record<string, unknown>
    >;
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const path = String(input);
        if (path.endsWith("/agents") && init?.method === "POST") {
          const payload = JSON.parse(String(init.body));
          const created = {
            ...standardAgent,
            agent_id: "agent-new",
            name: payload.name,
            role_description: payload.role_description,
            skills: [
              {
                skill_id: "skill-1",
                name: "研发规范",
                description: "测试",
                available: true,
                updated_at: "2026-12-03T00:00:00Z",
              },
            ],
          };
          agents = [...agents, created];
          return Promise.resolve(response(created));
        }
        if (
          path.endsWith("/agents/agent-dev") &&
          init?.method === "DELETE"
        ) {
          agents = agents.filter(
            (item) => item.agent_id !== "agent-dev",
          );
          return Promise.resolve(
            response({
              agent_id: "agent-dev",
              deleted: true,
              deleted_at: "2026-12-03T00:00:00Z",
            }),
          );
        }
        if (path.endsWith("/agents")) {
          return Promise.resolve(
            response({
              agents,
              execution_configs: [superAgent.execution],
            }),
          );
        }
        if (path.endsWith("/skills")) {
          return Promise.resolve(
            response({
              skills: [
                {
                  skill_id: "skill-1",
                  name: "研发规范",
                  description: "测试",
                  created_at: "2026-12-03T00:00:00Z",
                  updated_at: "2026-12-03T00:00:00Z",
                },
              ],
            }),
          );
        }
        if (path.endsWith("/connectors")) {
          return Promise.resolve(response({ connectors: [] }));
        }
        throw new Error(`unexpected request: ${path}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    vi.spyOn(window, "confirm").mockReturnValue(true);

    render(<AgentsPage onOpenAgent={() => undefined} />);
    await screen.findByText("研发助手");
    fireEvent.change(screen.getByLabelText("名称"), {
      target: { value: "测试 Agent" },
    });
    fireEvent.change(screen.getByLabelText("角色说明"), {
      target: { value: "负责测试" },
    });
    fireEvent.click(screen.getByLabelText(/研发规范/));
    fireEvent.click(
      screen.getByRole("button", { name: "创建 Agent" }),
    );

    await waitFor(() => {
      expect(screen.getByText("普通 Agent 和首个会话已创建。")).toBeVisible();
    });
    const createdCall = fetchMock.mock.calls.find(
      ([input, init]) =>
        String(input).endsWith("/agents") &&
        init?.method === "POST",
    );
    expect(createdCall).toBeDefined();
    expect(JSON.parse(String(createdCall?.[1]?.body))).toMatchObject({
      name: "测试 Agent",
      role_description: "负责测试",
      skill_ids: ["skill-1"],
    });

    const devCard = screen.getByText("研发助手").closest("article");
    expect(devCard).not.toBeNull();
    fireEvent.click(
      within(devCard as HTMLElement).getByRole("button", {
        name: "删除",
      }),
    );
    await waitFor(() => {
      expect(window.confirm).toHaveBeenCalled();
      expect(screen.getByText("Agent 已软删除，历史记录仍可查询。")).toBeVisible();
    });
  });
});
