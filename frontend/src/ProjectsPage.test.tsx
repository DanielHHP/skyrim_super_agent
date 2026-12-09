import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import ProjectsPage from "./ProjectsPage";

function response(data: unknown) {
  return Promise.resolve({
    ok: true,
    status: 200,
    json: async () => ({
      code: "OK",
      message: "success",
      data,
      request_id: "request-1",
    }),
  } as Response);
}

describe("project collaboration page", () => {
  it("opens a persisted project with members, tasks and isolation guidance", async () => {
    const project = {
      project_id: "project-1",
      company_id: "company-1",
      owner_id: "user-1",
      name: "会员平台建设",
      description: "共同完成会员权益",
      status: "active",
      lead_agent_id: "agent-1",
      agent_ids: ["agent-1"],
      member_count: 2,
      task_count: 1,
      version: 2,
      access_role: "owner",
      can_manage: true,
      created_at: "2026-12-09T00:00:00Z",
      updated_at: "2026-12-09T00:00:00Z",
    };
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const path = String(input);
        if (path.endsWith("/projects")) {
          return response({ projects: [project] });
        }
        if (path.endsWith("/agents")) {
          return response({
            agents: [
              {
                agent_id: "agent-1",
                kind: "standard",
                name: "研发助手",
                access_role: "owner",
                status: "active",
              },
            ],
            execution_configs: [],
          });
        }
        if (path.endsWith("/directory/users")) {
          return response({ users: [] });
        }
        if (path.endsWith("/projects/project-1")) {
          return response(project);
        }
        if (path.endsWith("/projects/project-1/members")) {
          return response({
            members: [
              {
                user_id: "user-1",
                display_name: "项目负责人",
                username: "owner",
                role: "owner",
                version: 1,
                created_at: "2026-12-09T00:00:00Z",
              },
            ],
          });
        }
        if (path.endsWith("/projects/project-1/brief")) {
          return response({
            project_id: "project-1",
            goal: "统一会员权益",
            background: "",
            conventions: "",
            terminology: "",
            version: 1,
            updated_by: "user-1",
            updated_at: "2026-12-09T00:00:00Z",
          });
        }
        if (path.endsWith("/projects/project-1/files")) {
          return response({ files: [] });
        }
        if (path.endsWith("/projects/project-1/tasks")) {
          return response({
            tasks: [
              {
                task_id: "task-1",
                title: "生成会员交付",
                status: "queued",
                review_status: "pending",
                stop_requested: false,
                project_id: "project-1",
              },
            ],
          });
        }
        throw new Error(`unexpected request: ${path}`);
      }),
    );

    render(<ProjectsPage />);
    fireEvent.click(await screen.findByText("会员平台建设"));

    expect(
      await screen.findByRole("heading", { name: "会员平台建设" }),
    ).toBeVisible();
    expect(screen.getAllByText("项目负责人").length).toBeGreaterThan(0);
    expect(screen.getByText("生成会员交付")).toBeVisible();
    expect(screen.getByText(/未配置并验证 Docker 沙箱/)).toBeVisible();
  });
});
