import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import CostAuditPage from "./CostAuditPage";

function envelope(data: unknown) {
  return {
    ok: true,
    status: 200,
    json: async () => ({
      code: "OK",
      message: "success",
      data,
      request_id: "cost-request",
    }),
  } as Response;
}

const quota = {
  period_id: "period-1",
  company_id: "company-1",
  user_id: "user-1",
  period_start: "2026-11-30T16:00:00Z",
  period_end: "2026-12-31T16:00:00Z",
  timezone: "Asia/Shanghai",
  unlimited: false,
  limit_tokens: 100000,
  settled_tokens: 46,
  reserved_tokens: 4000,
  unknown_tokens: 0,
  remaining_tokens: 95954,
  reservation_count: 2,
  unsettled_count: 1,
  unknown_count: 1,
  over_limit: false,
  version: 2,
};

const model = {
  candidate_id: "candidate-1",
  cli_id: "mock",
  model_id: "mock-standard",
  tier: "standard" as const,
  admin_order: 100,
  enabled: true,
  adapter_registered: true,
  adapter_supports_model: true,
  supported_task_types: ["chat"],
  supported_data_scopes: [],
  supported_environments: [],
  supports_model_selection: true,
  revision: 1,
  prices: [],
};

describe("CostAuditPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("shows real quota, mock usage and administrator controls", async () => {
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const path = String(input);
        if (path.endsWith("/cost/quota")) return Promise.resolve(envelope(quota));
        if (path.includes("/cost/usage")) {
          return Promise.resolve(
            envelope({
              group_by: "run_kind",
              range: {
                start: "2026-11-01T00:00:00Z",
                end: "2026-12-01T00:00:00Z",
              },
              entries: [
                {
                  group: "chat",
                  record_count: 1,
                  known_token_subtotal: 46,
                  known_token_count: 1,
                  unknown_count: 0,
                  token_status: "complete",
                  estimated_cost_by_currency: {},
                  cost_unknown_count: 1,
                  cost_status: "unknown",
                  is_mock: true,
                },
              ],
              record_count: 1,
              unknown_count: 0,
              cost_unknown_count: 1,
              currency_note: "不跨币种合并",
            }),
          );
        }
        if (path.endsWith("/admin/cost/settings")) {
          return Promise.resolve(
            envelope({
              timezone: "Asia/Shanghai",
              unlimited_monthly_tokens: false,
              monthly_token_limit: 100000,
              reserve_tokens: {
                chat: 4000,
                task: 20000,
                inbox_analysis: 4000,
                inbox_advancement: 4000,
              },
              version: 1,
              sensitive_rule_version: "sensitive-v1",
            }),
          );
        }
        if (path.endsWith("/admin/cost/models")) {
          return Promise.resolve(envelope({ models: [model] }));
        }
        if (path.endsWith("/admin/cost/rules")) {
          return Promise.resolve(
            envelope({
              rules: [
                {
                  rule_id: "rule-1",
                  task_type: "chat",
                  default_tier: "standard",
                  allowed_tiers: ["standard", "high"],
                  default_chat_candidate_id: "candidate-1",
                  allow_user_model_selection: false,
                  rule_version: "chat-v1",
                },
              ],
            }),
          );
        }
        if (path.endsWith("/admin/cost/quotas")) {
          return Promise.resolve(envelope({ quotas: [quota] }));
        }
        if (path.endsWith("/admin/cost/reservations")) {
          return Promise.resolve(
            envelope({
              reservations: [
                {
                  reservation_id: "reservation-1",
                  user_id: "user-1",
                  run_kind: "chat",
                  platform_run_id: "run-1",
                  runtime_run_id: null,
                  reserved_tokens: 4000,
                  final_tokens: null,
                  status: "unknown",
                  overage: false,
                  reservation_version: 2,
                  settlement_source: null,
                  evidence_summary: null,
                  unknown_reason: "service_restart",
                  created_at: "2026-12-01T00:00:00Z",
                  settled_at: null,
                },
              ],
            }),
          );
        }
        if (path.endsWith("/admin/cost/audit?limit=50")) {
          return Promise.resolve(
            envelope({
              events: [
                {
                  audit_id: "audit-1",
                  actor_id: "user-1",
                  action: "cost.quota.update",
                  resource_type: "user_quota",
                  resource_id: "period-1",
                  result: "success",
                  request_id: "request-1",
                  details: { limit_tokens: 100000 },
                  created_at: "2026-12-01T00:00:00Z",
                },
              ],
            }),
          );
        }
        if (
          path.endsWith("/admin/cost/models/candidate-1") &&
          init?.method === "PATCH"
        ) {
          return Promise.resolve(envelope({ ...model, enabled: false }));
        }
        throw new Error(`unexpected request: ${path}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    render(<CostAuditPage isAdmin />);
    expect(await screen.findByText("成本与审计")).toBeVisible();
    expect(screen.getByText("Mock 测试数据")).toBeVisible();
    expect(screen.getByText("异常核对与结算")).toBeVisible();
    expect(screen.getByText("cost.quota.update")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "停用" }));
    await waitFor(() => {
      expect(
        fetchMock.mock.calls.some(
          ([input, init]) =>
            String(input).endsWith("/admin/cost/models/candidate-1") &&
            (init as RequestInit | undefined)?.method === "PATCH",
        ),
      ).toBe(true);
    });
  });
});
