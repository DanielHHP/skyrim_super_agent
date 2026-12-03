import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import ConnectorsPage from "./ConnectorsPage";

function envelope(data: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => ({
      code: status < 300 ? "OK" : "ERROR",
      message: status < 300 ? "success" : "request failed",
      data,
      request_id: "request-1",
    }),
  } as Response;
}

const builtin = {
  connector_id: "superagent",
  name: "SuperAgent 平台 MCP",
  description: "内置任务工具",
  protocol: "streamable_http",
  endpoint: null,
  auth_method: "none",
  enabled: true,
  authorized: true,
  credential_state: "not_required",
  credential_version: null,
  config_revision: 1,
  test_status: "untested",
  tested_at: null,
  test_error_category: null,
  allowed_tools: ["prepare_task"],
  available_tools: [],
  usable_tool_count: 0,
  discovered_tools: [],
  sdk_version: null,
  protocol_version: null,
  server_name: "superagent-platform",
  server_version: null,
  is_builtin: true,
  created_at: null,
  updated_at: null,
  recent_invocations: [],
};

const discovered = [
  {
    name: "search_documents",
    title: "搜索样例文档",
    description: "只读搜索 Connector 样例资料",
    input_schema: { type: "object" },
    read_only: true,
    destructive: false,
  },
  {
    name: "read_document",
    title: "读取样例文档",
    description: "只读读取 Connector 样例资料",
    input_schema: { type: "object" },
    read_only: true,
    destructive: false,
  },
];

describe("external Connector management", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("creates, authorizes, tests, filters tools and shows real protocol status", async () => {
    let created = false;
    let enabled = false;
    let tested = false;
    let allowedTools: string[] = [];
    let tokenSaved = false;
    const connectorId = "connector-1";
    const summary = () => ({
      connector_id: connectorId,
      name: "课程资料",
      description: "只读样例 MCP",
      protocol: "streamable_http",
      endpoint: "http://127.0.0.1:8765/mcp",
      auth_method: "personal_token",
      enabled,
      authorized: tokenSaved,
      credential_state: tokenSaved
        ? "configured_unverified"
        : "missing",
      credential_version: tokenSaved ? 1 : null,
      config_revision: allowedTools.length ? 2 : 1,
      test_status: !enabled
        ? "disabled"
        : tested
        ? "available"
        : "untested",
      tested_at: "2026-12-03T10:00:00Z",
      test_error_category: null,
      allowed_tools: allowedTools,
      available_tools: tested
        ? discovered.filter((tool) => allowedTools.includes(tool.name))
        : [],
      usable_tool_count:
        tested && allowedTools.length ? allowedTools.length : 0,
      discovered_tools: tested ? discovered : [],
      sdk_version: "2.3.0",
      protocol_version: "2025-06-18",
      server_name: "superagent-connector-test",
      server_version: "11.0.0",
      is_builtin: false,
      created_at: "2026-12-03T09:00:00Z",
      updated_at: "2026-12-03T10:00:00Z",
      recent_invocations: [],
    });

    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const path = String(input);
        if (
          path.endsWith("/connectors") &&
          (!init?.method || init.method === "GET")
        ) {
          return Promise.resolve(
            envelope({ connectors: created ? [builtin, summary()] : [builtin] }),
          );
        }
        if (path.endsWith("/connectors") && init?.method === "POST") {
          created = true;
          return Promise.resolve(envelope(summary()));
        }
        if (path.endsWith("/credential") && init?.method === "PUT") {
          tokenSaved = true;
          return Promise.resolve(envelope(summary()));
        }
        if (path.endsWith("/enable") && init?.method === "POST") {
          enabled = true;
          return Promise.resolve(envelope(summary()));
        }
        if (
          path.endsWith(`/connectors/${connectorId}/test`) &&
          init?.method === "POST"
        ) {
          tested = true;
          return Promise.resolve(envelope(summary()));
        }
        if (
          path.endsWith(`/connectors/${connectorId}`) &&
          init?.method === "PUT"
        ) {
          allowedTools = ["search_documents", "read_document"];
          tested = false;
          return Promise.resolve(
            envelope({ ...summary(), test_status: "stale" }),
          );
        }
        throw new Error(`unexpected request: ${path}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    render(<ConnectorsPage />);
    await screen.findByText("SuperAgent 平台 MCP");
    fireEvent.click(
      screen.getByRole("button", { name: "＋ 新建 Connector" }),
    );
    fireEvent.change(screen.getByLabelText("名称"), {
      target: { value: "课程资料" },
    });
    fireEvent.change(screen.getByLabelText("描述"), {
      target: { value: "只读样例 MCP" },
    });
    fireEvent.change(screen.getByLabelText("Streamable HTTP 地址"), {
      target: { value: "http://127.0.0.1:8765/mcp" },
    });
    fireEvent.click(screen.getByRole("button", { name: "保存配置" }));

    await screen.findByText("Connector 已保存为停用状态；授权后需要明确启用并测试。");
    fireEvent.change(screen.getByLabelText("个人令牌"), {
      target: { value: "secret-token" },
    });
    fireEvent.click(screen.getByRole("button", { name: "保存令牌" }));
    await screen.findByText(/个人令牌已加密保存/);

    fireEvent.click(screen.getByRole("button", { name: "启用" }));
    await screen.findByText(/后续运行仍要求当前测试/);
    fireEvent.click(
      screen.getByRole("button", { name: "测试并发现工具" }),
    );
    await screen.findByText(/初始化与 tools\/list 成功/);

    fireEvent.click(screen.getByRole("button", { name: "编辑" }));
    fireEvent.click(
      screen.getByRole("checkbox", { name: /search_documents/ }),
    );
    fireEvent.click(
      screen.getByRole("checkbox", { name: /read_document/ }),
    );
    fireEvent.click(screen.getByRole("button", { name: "保存配置" }));
    await screen.findByText("配置已变更，需重测");

    fireEvent.click(
      screen.getByRole("button", { name: "测试并发现工具" }),
    );
    await waitFor(() => {
      expect(screen.getAllByText("search_documents").length).toBeGreaterThan(0);
      expect(screen.getAllByText("read_document").length).toBeGreaterThan(0);
    });
    expect(screen.queryByText("secret-token")).not.toBeInTheDocument();
    expect(fetchMock.mock.calls.some(([input]) =>
      String(input).includes("/credential"),
    )).toBe(true);
  });
});
