import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AutomationsPage from "./AutomationsPage";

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

const automation = {
  automation_id: "automation-1",
  name: "每日会员简报",
  goal: "汇总会员功能状态",
  acceptance_criteria: "写入 results/",
  input_template_id: "member-feature-code",
  revision: 2,
  type: "recurring" as const,
  timezone: "Asia/Shanghai",
  run_at: null,
  cron: "0 9 * * *",
  enabled: true,
  next_run_at: "2026-01-05T01:00:00Z",
  overlap_policy: "skip" as const,
  created_at: "2026-01-05T00:00:00Z",
  updated_at: "2026-01-05T00:00:00Z",
};

const interruptedRun = {
  run_id: "run-1",
  automation_id: "automation-1",
  scheduled_at: "2026-01-05T01:00:00Z",
  fired_at: "2026-01-05T01:01:00Z",
  result: "created" as const,
  task_id: "task-1",
  task: {
    task_id: "task-1",
    title: "每日会员简报",
    status: "interrupted" as const,
    stop_requested: false,
    review_status: "pending" as const,
  },
  reason: null,
  revision: 1,
  goal: "汇总会员功能状态",
  acceptance_criteria: "写入 results/",
  input_template_id: "member-feature-code",
  overlap_resolved_at: null,
  resolved_by: null,
  resolution_note: null,
  can_resolve_overlap: true,
};

function templatesResponse() {
  return jsonResponse({
    templates: [
      {
        id: "member-feature-code",
        name: "会员功能代码",
        description: "测试模板",
      },
    ],
  });
}

describe("AutomationsPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders real list data and opens the Task-backed history", async () => {
    window.history.replaceState(null, "", "#/automations");
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const path = String(input);
      if (path.endsWith("/input-templates")) {
        return Promise.resolve(templatesResponse());
      }
      if (path.endsWith("/automations") && !path.includes("/automations/")) {
        return Promise.resolve(jsonResponse({ automations: [automation] }));
      }
      throw new Error(`unexpected request: ${path}`);
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<AutomationsPage />);
    expect(await screen.findByText("每日会员简报")).toBeVisible();
    expect(screen.getByText(/Cron 0 9 \* \* \*/)).toBeVisible();
    expect(screen.getByText("已启用")).toBeVisible();

    fireEvent.click(screen.getByRole("button", { name: "每日会员简报" }));
    expect(window.location.hash).toBe("#/automations/automation-1");
  });

  it("previews and creates an Automation with server-shaped fields", async () => {
    window.history.replaceState(null, "", "#/automations/new");
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const path = String(input);
        if (path.endsWith("/input-templates")) {
          return Promise.resolve(templatesResponse());
        }
        if (path.endsWith("/automations/preview")) {
          return Promise.resolve(
            jsonResponse({
              timezone: "Asia/Shanghai",
              upcoming: [
                {
                  utc: "2026-01-05T01:00:00Z",
                  local: "2026-01-05T09:00:00+08:00",
                },
              ],
            }),
          );
        }
        if (path.endsWith("/automations") && init?.method === "POST") {
          return Promise.resolve(jsonResponse(automation));
        }
        throw new Error(`unexpected request: ${path}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    render(<AutomationsPage />);
    fireEvent.change(screen.getByLabelText("名称"), {
      target: { value: "每日会员简报" },
    });
    fireEvent.change(screen.getByLabelText("工作目标"), {
      target: { value: "汇总会员功能状态" },
    });
    fireEvent.click(screen.getByRole("button", { name: "创建并启用" }));

    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(([input]) =>
          String(input).endsWith("/automations"),
        ),
      ).toBe(true);
    });
    expect(window.location.hash).toBe("#/automations/automation-1");
    const createCall = fetchMock.mock.calls.find(
      ([input, init]) =>
        String(input).endsWith("/automations") &&
        (init as RequestInit | undefined)?.method === "POST",
    );
    const body = JSON.parse(
      String((createCall?.[1] as RequestInit).body),
    );
    expect(body).toMatchObject({
      name: "每日会员简报",
      goal: "汇总会员功能状态",
      type: "recurring",
      timezone: "Asia/Shanghai",
      cron: "0 9 * * *",
    });
  });

  it("requires a confirmed note before resolving an interrupted overlap", async () => {
    window.history.replaceState(null, "", "#/automations/automation-1");
    let resolveBody: Record<string, unknown> | null = null;
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const path = String(input);
        if (path.endsWith("/input-templates")) {
          return Promise.resolve(templatesResponse());
        }
        if (
          path.endsWith(
            "/automations/automation-1/runs/run-1/resolve-overlap",
          )
        ) {
          resolveBody = JSON.parse(String(init?.body));
          return Promise.resolve(
            jsonResponse({
              ...interruptedRun,
              overlap_resolved_at: "2026-01-05T02:00:00Z",
              resolved_by: "local-dev-user",
              resolution_note: "已核对",
              can_resolve_overlap: false,
            }),
          );
        }
        if (path.endsWith("/automations/automation-1")) {
          return Promise.resolve(
            jsonResponse({
              automation,
              upcoming: [],
              runs: [interruptedRun],
              next_cursor: null,
              blocking: {
                automation_run_id: "run-1",
                task_id: "task-1",
                task_status: "interrupted",
                task_title: "每日会员简报",
                reason: "上一次任务已中断但尚未核查",
              },
            }),
          );
        }
        throw new Error(`unexpected request: ${path}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    render(<AutomationsPage />);
    const resolveButton = await screen.findByRole("button", {
      name: "记录中断核查",
    });
    fireEvent.click(resolveButton);
    const submit = screen.getByRole("button", {
      name: "确认并解除阻塞",
    });
    expect(submit).toBeDisabled();
    fireEvent.click(
      screen.getByLabelText(/我已核对旧任务相关进程/),
    );
    fireEvent.change(screen.getByLabelText("中断核查说明"), {
      target: { value: "已核对" },
    });
    expect(submit).toBeEnabled();
    fireEvent.click(submit);

    await waitFor(() => {
      expect(resolveBody).toEqual({
        confirmed_stopped: true,
        resolution_note: "已核对",
      });
    });
  });
});
