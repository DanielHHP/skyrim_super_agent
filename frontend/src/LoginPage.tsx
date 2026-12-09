import { useState, type FormEvent } from "react";

import {
  ApiError,
  login,
  type CurrentIdentity,
} from "./api";

export default function LoginPage({
  onAuthenticated,
}: {
  onAuthenticated: (identity: CurrentIdentity) => void;
}) {
  const [organization, setOrganization] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const identity = await login({
        organization,
        username,
        password,
      });
      setPassword("");
      onAuthenticated(identity);
    } catch (caught) {
      setError(
        caught instanceof ApiError
          ? caught.message
          : "登录失败，请检查组织、账号和密码。",
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="login-page">
      <section className="login-card" aria-labelledby="login-title">
        <div className="login-brand">
          <span className="brand-mark" aria-hidden="true">
            <span />
          </span>
          <span>SuperAgent</span>
        </div>
        <span className="eyebrow">ENTERPRISE WORKSPACE</span>
        <h1 id="login-title">登录企业工作台</h1>
        <p>
          使用公司组织、员工账号和密码登录。个人 SuperAgent、普通 Agent
          共享和项目权限都由服务端判定。
        </p>
        <form onSubmit={submit} className="login-form">
          <label>
            <span>组织</span>
            <input
              autoComplete="organization"
              value={organization}
              onChange={(event) => setOrganization(event.target.value)}
              required
              placeholder="例如 your-company"
            />
          </label>
          <label>
            <span>账号</span>
            <input
              autoComplete="username"
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              required
              placeholder="员工账号"
            />
          </label>
          <label>
            <span>密码</span>
            <input
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              required
              placeholder="至少 12 个字符"
            />
          </label>
          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
          <button
            className="button button--primary"
            type="submit"
            disabled={submitting}
          >
            {submitting ? "正在登录…" : "登录"}
          </button>
        </form>
        <p className="login-footnote">
          首次管理员由受控初始化命令创建，系统没有默认公开密码。
        </p>
      </section>
    </main>
  );
}
