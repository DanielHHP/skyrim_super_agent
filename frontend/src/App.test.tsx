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

describe("application shell", () => {
  beforeEach(() => {
    window.history.replaceState(null, "", "#/workbench");
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(readyResponse(true)),
    );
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
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(readyResponse(false))
      .mockResolvedValueOnce(readyResponse(true));
    vi.stubGlobal("fetch", fetchMock);

    render(<App />);
    await screen.findByText("后端未就绪或数据库不可用");

    fireEvent.click(screen.getByRole("button", { name: "重试" }));

    await waitFor(() => {
      expect(screen.getByText("后端与数据库均可访问")).toBeVisible();
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      "/api/v1/health/ready",
      { signal: expect.any(AbortSignal) },
    );
  });

  it("marks unavailable work controls without submitting anything", async () => {
    render(<App />);
    await screen.findByText("后端与数据库均可访问");

    expect(
      screen.getByRole("textbox", { name: "工作目标" }),
    ).toBeDisabled();
    expect(screen.getByRole("button", { name: "发送" })).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "选择资料" }),
    ).toBeDisabled();
    expect(
      screen.getByRole("combobox", { name: "选择 Agent" }),
    ).toBeDisabled();
  });
});
