import {
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import SkillsPage from "./SkillsPage";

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

describe("Skill management", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("creates, safely displays, edits and soft-deletes a Skill", async () => {
    let listed = false;
    let deleted = false;
    let content = "<script>window.__skillExecuted = true</script>\n第一版";
    const summary = {
      skill_id: "skill-1",
      name: "内容审阅规范",
      description: "保留来源",
      created_at: "2026-12-01T10:00:00Z",
      updated_at: "2026-12-01T10:00:00Z",
    };
    const fetchMock = vi.fn(
      (input: RequestInfo | URL, init?: RequestInit) => {
        const path = String(input);
        if (path.endsWith("/skills") && (!init?.method || init.method === "GET")) {
          return Promise.resolve(
            envelope({
              skills: listed && !deleted ? [summary] : [],
            }),
          );
        }
        if (path.endsWith("/skills") && init?.method === "POST") {
          listed = true;
          return Promise.resolve(
            envelope({ ...summary, content }),
          );
        }
        if (path.endsWith("/skills/skill-1") && init?.method === "PUT") {
          content = "# 更新后的工作说明";
          return Promise.resolve(
            envelope({ ...summary, content }),
          );
        }
        if (path.endsWith("/skills/skill-1") && init?.method === "DELETE") {
          deleted = true;
          return Promise.resolve(
            envelope({
              skill_id: "skill-1",
              deleted: true,
              deleted_at: "2026-12-01T10:05:00Z",
            }),
          );
        }
        throw new Error(`unexpected request: ${path}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    vi.spyOn(window, "confirm").mockReturnValue(true);

    render(<SkillsPage />);
    await screen.findByText("暂无 Skill");
    fireEvent.click(screen.getByRole("button", { name: "＋ 新建 Skill" }));
    fireEvent.change(screen.getByLabelText("名称"), {
      target: { value: "内容审阅规范" },
    });
    fireEvent.change(screen.getByLabelText("描述"), {
      target: { value: "保留来源" },
    });
    fireEvent.change(screen.getByLabelText("Markdown 工作说明"), {
      target: { value: content },
    });
    fireEvent.click(screen.getByRole("button", { name: "保存" }));

    await screen.findByText(/本课不会自动加载/);
    expect(screen.getByText(/window.__skillExecuted/)).toBeVisible();
    expect(document.querySelector("script")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "编辑" }));
    fireEvent.change(screen.getByLabelText("Markdown 工作说明"), {
      target: { value: "# 更新后的工作说明" },
    });
    fireEvent.click(screen.getByRole("button", { name: "保存" }));
    await screen.findByText("# 更新后的工作说明");

    fireEvent.click(screen.getByRole("button", { name: "删除" }));
    await waitFor(() => {
      expect(screen.getByText("Skill 已软删除。")).toBeVisible();
    });
    expect(screen.getByText("暂无 Skill")).toBeVisible();
    expect(
      fetchMock.mock.calls.some(
        ([input, init]) =>
          String(input).endsWith("/skills/skill-1") &&
          init?.method === "DELETE",
      ),
    ).toBe(true);
  });
});
