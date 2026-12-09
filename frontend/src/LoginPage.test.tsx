import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import LoginPage from "./LoginPage";

describe("enterprise login", () => {
  it("submits organization credentials and returns the trusted identity", async () => {
    const onAuthenticated = vi.fn();
    const fetchMock = vi.fn(() =>
      Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({
          code: "OK",
          message: "success",
          request_id: "request-1",
          data: {
            user: {
              user_id: "user-1",
              username: "alice",
              display_name: "Alice",
              company_role: "member",
            },
            company: {
              company_id: "company-1",
              slug: "acme",
              name: "Acme",
            },
            csrf_token: "csrf-1",
            session_expires_at: null,
          },
        }),
      } as Response),
    );
    vi.stubGlobal("fetch", fetchMock);

    render(<LoginPage onAuthenticated={onAuthenticated} />);
    fireEvent.change(screen.getByLabelText("组织"), {
      target: { value: "acme" },
    });
    fireEvent.change(screen.getByLabelText("账号"), {
      target: { value: "alice" },
    });
    fireEvent.change(screen.getByLabelText("密码"), {
      target: { value: "long-test-password" },
    });
    fireEvent.click(screen.getByRole("button", { name: "登录" }));

    await waitFor(() => expect(onAuthenticated).toHaveBeenCalled());
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/auth/login",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          organization: "acme",
          username: "alice",
          password: "long-test-password",
        }),
      }),
    );
  });
});
