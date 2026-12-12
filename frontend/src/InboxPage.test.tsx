import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import InboxPage from "./InboxPage";

function jsonResponse(data: unknown) {
  return {
    ok: true,
    status: 200,
    json: async () => ({
      code: "OK",
      message: "success",
      data,
      request_id: "request-id",
    }),
  } as Response;
}

const workItem = {
  work_item_id: "work-1",
  type: "task_waiting",
  title: "需要你澄清：这次按哪份已确认清单检查？",
  detail: "受控 Mock 代答策略默认关闭，需要员工回答。",
  status: "open",
  version: 1,
  task_id: "task-1",
  human_request_id: "request-1",
  proposal: {
    proposal_id: "proposal-1",
    batch_id: "batch-1",
    disposition: "task_candidate",
    proposal_key: "member-reminder-task",
    explanation: "同线程消息给出了复现和验收资料。",
    payload: {
      title: "修复会员提醒",
      goal: "修复会员到期提醒。",
      acceptance_criteria: "通过指定测试。",
    },
    draft_status: "consumed",
    expires_at: null,
    task_id: "task-1",
    created_at: "2026-02-03T02:05:01Z",
  },
  resolved_at: null,
  created_at: "2026-02-03T02:05:01Z",
  updated_at: "2026-02-03T02:05:01Z",
};

const proposal = {
  proposal_id: "proposal-2",
  batch_id: "batch-1",
  disposition: "task_candidate",
  proposal_key: "member-reminder-task-2",
  explanation: "资料完整，等待员工确认。",
  payload: {
    title: "修复会员提醒",
    goal: "修复会员到期提醒。",
    acceptance_criteria: "通过指定测试。",
  },
  draft_status: "pending",
  expires_at: "2026-02-03T02:35:01Z",
  task_id: null,
  created_at: "2026-02-03T02:05:01Z",
};

const event = {
  event_id: "event-1",
  duplicate: false,
  priority: "P1",
  triage_reason: "明确 @ 当前员工。",
  status: "processed",
  received_at: "2026-02-03T01:05:00Z",
  chat_id: "support-room",
  thread_id: "thread-1",
  sender_id: "employee-1",
  text: "<script>alert('x')</script> 会员提醒没有发送",
  mentioned: true,
  direct_message: false,
  urgent_signal: false,
  batch_id: "batch-1",
  truncated: false,
  source: {
    source_key: "mock-local",
    source_type: "mock",
    fixture_version: "mock-inbox-v1",
  },
};

describe("controlled inbox page", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const path = String(input);
        if (path.endsWith("/inbox/capabilities")) {
          return Promise.resolve(
            jsonResponse({
              mock_features_enabled: true,
              mock_source_enabled: true,
            }),
          );
        }
        if (path.endsWith("/inbox/work-items?status=open&limit=100")) {
          return Promise.resolve(jsonResponse({ work_items: [workItem] }));
        }
        if (path.endsWith("/inbox/proposals?limit=100")) {
          return Promise.resolve(jsonResponse({ proposals: [proposal] }));
        }
        if (path.endsWith("/inbox/events?limit=100")) {
          return Promise.resolve(jsonResponse({ events: [event] }));
        }
        if (
          path.endsWith("/inbox/proposals/proposal-2/confirm") &&
          init?.method === "POST"
        ) {
          return Promise.resolve(
            jsonResponse({
              proposal_id: "proposal-2",
              task_id: "task-2",
              task_status: "queued",
              consumed_at: "2026-02-03T02:06:00Z",
              reused: false,
            }),
          );
        }
        if (path.endsWith("/inbox/mock-events")) {
          return Promise.resolve(
            jsonResponse({
              event_id: "event-new",
              duplicate: false,
              priority: "P1",
              triage_reason: "明确 @ 当前员工。",
              status: "pending",
              received_at: "2026-02-03T02:05:01Z",
            }),
          );
        }
        throw new Error(`unexpected request: ${path}`);
      }),
    );
  });

  it("shows real action items and confirms a task proposal", async () => {
    render(<InboxPage />);
    expect(
      await screen.findByText("需要你澄清：这次按哪份已确认清单检查？"),
    ).toBeVisible();
    expect(screen.getByText("打开真实 Task")).toBeVisible();

    fireEvent.click(
      screen.getByRole("tab", { name: "建议 1" }),
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "确认创建任务" }),
    );
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        "/api/v1/inbox/proposals/proposal-2/confirm",
        expect.objectContaining({ method: "POST", body: "{}" }),
      );
    });
  });

  it("renders external message text as text and injects with a stable id", async () => {
    render(<InboxPage />);
    fireEvent.click(
      await screen.findByRole("tab", { name: "原消息 1" }),
    );
    expect(
      await screen.findByText("<script>alert('x')</script> 会员提醒没有发送"),
    ).toBeVisible();
    expect(document.querySelector("script")).toBeNull();

    const external = screen.getByLabelText("稳定外部 ID");
    fireEvent.change(external, { target: { value: "stable-event-1" } });
    fireEvent.click(screen.getByRole("button", { name: "保存消息" }));
    await waitFor(() => {
      expect(fetch).toHaveBeenCalledWith(
        "/api/v1/inbox/mock-events",
        expect.objectContaining({
          method: "POST",
          body: JSON.stringify({
            fixture_id: "urgent-direct",
            external_event_id: "stable-event-1",
          }),
        }),
      );
    });
  });

  it("hides the mock injection entry when the master switch is off", async () => {
    const baseFetch = vi.mocked(fetch).getMockImplementation();
    vi.mocked(fetch).mockImplementation(
      (input: RequestInfo | URL, init?: RequestInit) => {
        if (String(input).endsWith("/inbox/capabilities")) {
          return Promise.resolve(
            jsonResponse({
              mock_features_enabled: false,
              mock_source_enabled: false,
            }),
          );
        }
        if (!baseFetch) {
          throw new Error("missing fetch test implementation");
        }
        return baseFetch(input, init);
      },
    );

    render(<InboxPage />);
    expect(await screen.findByText("Mock 已关闭")).toBeVisible();
    expect(screen.queryByText("登记一条 Mock 消息")).toBeNull();
    expect(screen.queryByLabelText("稳定外部 ID")).toBeNull();
  });
});
