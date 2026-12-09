import { useEffect, useState, type FormEvent } from "react";

import {
  ApiError,
  createAdminUser,
  listAdminUsers,
  updateAdminUser,
  type CurrentUser,
} from "./api";

export default function UsersPage() {
  const [users, setUsers] = useState<CurrentUser[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<"admin" | "member">("member");

  const load = async () => {
    setLoading(true);
    try {
      setUsers(await listAdminUsers());
      setError(null);
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "用户列表加载失败",
      );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    try {
      await createAdminUser({
        username,
        display_name: displayName || username,
        password,
        company_role: role,
      });
      setUsername("");
      setDisplayName("");
      setPassword("");
      await load();
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "创建用户失败",
      );
    }
  };

  const toggleStatus = async (user: CurrentUser) => {
    try {
      await updateAdminUser(user.user_id, {
        expected_version: user.version || 1,
        status: user.status === "active" ? "disabled" : "active",
      });
      await load();
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "更新用户失败",
      );
    }
  };

  return (
    <div className="page-shell">
      <header className="page-heading">
        <div>
          <span className="eyebrow">COMPANY ADMINISTRATION</span>
          <h1>用户管理</h1>
          <p>账号属于当前公司；停用会撤销旧会话，但不取消已授权的后台任务。</p>
        </div>
      </header>

      <form className="page-card form-grid" onSubmit={submit}>
        <h2>创建员工账号</h2>
        <label>
          <span>账号</span>
          <input
            value={username}
            onChange={(event) => setUsername(event.target.value)}
            required
          />
        </label>
        <label>
          <span>显示名</span>
          <input
            value={displayName}
            onChange={(event) => setDisplayName(event.target.value)}
          />
        </label>
        <label>
          <span>初始密码</span>
          <input
            type="password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            minLength={12}
            required
          />
        </label>
        <label>
          <span>公司角色</span>
          <select
            value={role}
            onChange={(event) =>
              setRole(event.target.value as "admin" | "member")
            }
          >
            <option value="member">员工</option>
            <option value="admin">管理员</option>
          </select>
        </label>
        <button className="button button--primary" type="submit">
          创建账号
        </button>
      </form>

      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      <section className="page-card">
        <div className="section-heading">
          <h2>公司用户</h2>
          <span>{users.length} 个账号</span>
        </div>
        {loading ? (
          <p className="muted">正在读取用户…</p>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>账号</th>
                  <th>显示名</th>
                  <th>角色</th>
                  <th>状态</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {users.map((user) => (
                  <tr key={user.user_id}>
                    <td>{user.username}</td>
                    <td>{user.display_name}</td>
                    <td>{user.company_role === "admin" ? "管理员" : "员工"}</td>
                    <td>{user.status === "active" ? "有效" : "已停用"}</td>
                    <td>
                      <button
                        className="button button--ghost"
                        type="button"
                        onClick={() => void toggleStatus(user)}
                      >
                        {user.status === "active" ? "停用" : "启用"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
