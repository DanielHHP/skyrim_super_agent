import { useEffect, useState, type FormEvent } from "react";

import {
  ApiError,
  createConnector,
  deleteConnector,
  getConnector,
  listConnectors,
  revokeConnectorCredential,
  saveConnectorCredential,
  setConnectorEnabled,
  testConnector,
  updateConnector,
  type ConnectorInput,
  type ConnectorSummary,
  type ConnectorTestStatus,
} from "./api";

const EMPTY_FORM: ConnectorInput = {
  name: "",
  description: "",
  endpoint: "",
  auth_method: "personal_token",
  allowed_tools: [],
};

const TEST_LABELS: Record<ConnectorTestStatus, string> = {
  untested: "尚未测试",
  available: "协议可用",
  stale: "配置已变更，需重测",
  disabled: "已停用",
  authorization_required: "需要授权或远端拒绝",
  unreachable: "不可达",
  protocol_error: "协议错误",
};

const CREDENTIAL_LABELS = {
  not_required: "无需令牌",
  configured_unverified: "已配置，待远端验证",
  missing: "尚未配置令牌",
  revoked: "已在本地撤销",
};

function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    return `${error.message}（${error.code}）`;
  }
  return error instanceof Error ? error.message : "请求失败";
}

function formatTime(value: string | null): string {
  if (!value) {
    return "—";
  }
  const timestamp = new Date(value);
  if (Number.isNaN(timestamp.getTime())) {
    return "—";
  }
  return new Intl.DateTimeFormat("zh-CN", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(timestamp);
}

function statusClass(status: ConnectorTestStatus): string {
  if (status === "available") {
    return "is-success";
  }
  if (
    status === "unreachable" ||
    status === "authorization_required" ||
    status === "protocol_error"
  ) {
    return "is-error";
  }
  return "";
}

export default function ConnectorsPage() {
  const [connectors, setConnectors] = useState<ConnectorSummary[]>([]);
  const [selected, setSelected] = useState<ConnectorSummary | null>(null);
  const [form, setForm] = useState<ConnectorInput>(EMPTY_FORM);
  const [editing, setEditing] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [testing, setTesting] = useState(false);
  const [token, setToken] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadList = async () => {
    const next = await listConnectors();
    setConnectors(next);
    return next;
  };

  useEffect(() => {
    let active = true;
    setLoading(true);
    loadList()
      .catch((reason) => {
        if (active) {
          setError(`Connector 列表加载失败：${errorText(reason)}`);
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, []);

  const openConnector = async (item: ConnectorSummary) => {
    setError(null);
    setNotice(null);
    setToken("");
    if (item.is_builtin) {
      setSelected(item);
      setEditing(false);
      return;
    }
    try {
      const detail = await getConnector(item.connector_id);
      setSelected(detail);
      setForm({
        name: detail.name,
        description: detail.description,
        endpoint: detail.endpoint || "",
        auth_method: detail.auth_method,
        allowed_tools: detail.allowed_tools,
      });
      setEditing(false);
    } catch (reason) {
      setError(`Connector 读取失败：${errorText(reason)}`);
    }
  };

  const beginCreate = () => {
    setSelected(null);
    setForm(EMPTY_FORM);
    setEditing(true);
    setError(null);
    setNotice(null);
    setToken("");
  };

  const beginEdit = () => {
    if (!selected || selected.is_builtin) {
      return;
    }
    setForm({
      name: selected.name,
      description: selected.description,
      endpoint: selected.endpoint || "",
      auth_method: selected.auth_method,
      allowed_tools: selected.allowed_tools,
    });
    setEditing(true);
    setError(null);
  };

  const replaceSelected = async (updated: ConnectorSummary) => {
    setSelected(updated);
    setForm({
      name: updated.name,
      description: updated.description,
      endpoint: updated.endpoint || "",
      auth_method: updated.auth_method,
      allowed_tools: updated.allowed_tools,
    });
    await loadList();
  };

  const save = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) {
      return;
    }
    if (!form.name.trim() || !form.endpoint.trim()) {
      setError("名称和服务地址不能为空。");
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const saved = selected
        ? await updateConnector(selected.connector_id, form)
        : await createConnector(form);
      setSelected(saved);
      setForm({
        name: saved.name,
        description: saved.description,
        endpoint: saved.endpoint || "",
        auth_method: saved.auth_method,
        allowed_tools: saved.allowed_tools,
      });
      setEditing(false);
      await loadList();
      setNotice(
        saved.enabled
          ? "配置已保存，原测试结果已按版本失效。"
          : "Connector 已保存为停用状态；授权后需要明确启用并测试。",
      );
    } catch (reason) {
      setError(`Connector 保存失败：${errorText(reason)}`);
    } finally {
      setBusy(false);
    }
  };

  const toggle = async () => {
    if (!selected || selected.is_builtin || busy) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const updated = await setConnectorEnabled(
        selected.connector_id,
        !selected.enabled,
      );
      await replaceSelected(updated);
      setNotice(
        updated.enabled
          ? "Connector 已启用；后续运行仍要求当前测试和工具允许列表有效。"
          : "Connector 已停用，新运行不会再注入它。已启动运行可能仍持有旧配置。",
      );
    } catch (reason) {
      setError(`启停失败：${errorText(reason)}`);
    } finally {
      setBusy(false);
    }
  };

  const test = async () => {
    if (!selected || selected.is_builtin || testing) {
      return;
    }
    setTesting(true);
    setError(null);
    setNotice(null);
    try {
      const tested = await testConnector(selected.connector_id);
      await replaceSelected(tested);
      setNotice(
        tested.test_status === "available"
          ? `初始化与 tools/list 成功；可用工具 ${tested.usable_tool_count} 个。测试没有调用业务工具。`
          : `测试未通过：${TEST_LABELS[tested.test_status]}`,
      );
    } catch (reason) {
      setError(`连接测试失败：${errorText(reason)}`);
    } finally {
      setTesting(false);
    }
  };

  const saveToken = async () => {
    if (!selected || !token.trim() || busy) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const updated = await saveConnectorCredential(
        selected.connector_id,
        token,
      );
      setToken("");
      await replaceSelected(updated);
      setNotice(
        "个人令牌已加密保存。该状态只表示已配置，不代表远端已经认可。",
      );
    } catch (reason) {
      setError(`令牌保存失败：${errorText(reason)}`);
    } finally {
      setBusy(false);
    }
  };

  const revoke = async () => {
    if (!selected || busy) {
      return;
    }
    if (
      !window.confirm(
        "确认在本地撤销当前身份的令牌？本操作不承诺让第三方远端令牌失效。",
      )
    ) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const updated = await revokeConnectorCredential(
        selected.connector_id,
      );
      await replaceSelected(updated);
      setNotice("本地授权已撤销；后续运行不会再使用该令牌。");
    } catch (reason) {
      setError(`撤销失败：${errorText(reason)}`);
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (!selected || selected.is_builtin || busy) {
      return;
    }
    if (
      !window.confirm(
        `确认删除 Connector「${selected.name}」？历史 Chat、Task 和调用事件会保留。`,
      )
    ) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await deleteConnector(selected.connector_id);
      setSelected(null);
      setEditing(false);
      setForm(EMPTY_FORM);
      await loadList();
      setNotice("Connector 已软删除；新运行不能再使用它。");
    } catch (reason) {
      setError(`删除失败：${errorText(reason)}`);
    } finally {
      setBusy(false);
    }
  };

  const toggleTool = (name: string) => {
    setForm((current) => ({
      ...current,
      allowed_tools: current.allowed_tools.includes(name)
        ? current.allowed_tools.filter((item) => item !== name)
        : [...current.allowed_tools, name],
    }));
  };

  const toolMap = new Map<
    string,
    {
      name: string;
      title: string | null;
      description: string | null;
      read_only: boolean | null;
      destructive: boolean | null;
    }
  >();
  for (const tool of selected?.discovered_tools || []) {
    toolMap.set(tool.name, tool);
  }
  for (const name of form.allowed_tools) {
    if (!toolMap.has(name)) {
      toolMap.set(name, {
        name,
        title: null,
        description: null,
        read_only: null,
        destructive: null,
      });
    }
  }
  const toolOptions = [...toolMap.values()];

  return (
    <div className="page-shell">
      <header className="page-heading">
        <div>
          <span className="eyebrow">EXTERNAL MCP</span>
          <h1>外部 Connector</h1>
          <p>
            管理 Streamable HTTP MCP 配置、当前身份的令牌、工具范围和真实连接测试。
          </p>
        </div>
        <button
          className="button button--primary"
          type="button"
          onClick={beginCreate}
        >
          ＋ 新建 Connector
        </button>
      </header>

      {error && (
        <div className="chat-notice chat-notice--error" role="alert">
          <span>{error}</span>
          <button type="button" onClick={() => setError(null)}>
            关闭
          </button>
        </div>
      )}
      {notice && (
        <div className="chat-notice" role="status">
          <span>{notice}</span>
          <button type="button" onClick={() => setNotice(null)}>
            关闭
          </button>
        </div>
      )}

      <div className="connector-layout">
        <section className="page-card connector-list">
          <div className="task-panel-heading">
            <div>
              <h2>连接列表</h2>
              <p>平台内部 MCP 始终保留，外部配置不能覆盖。</p>
            </div>
            <span className="count-pill">{connectors.length}</span>
          </div>
          {loading && <p className="message-loading">正在读取 Connector…</p>}
          {connectors.map((item) => (
            <button
              className={
                selected?.connector_id === item.connector_id
                  ? "connector-list__item is-active"
                  : "connector-list__item"
              }
              key={item.connector_id}
              type="button"
              onClick={() => void openConnector(item)}
            >
              <div>
                <strong>{item.name}</strong>
                {item.is_builtin && (
                  <span className="connector-tag">内置</span>
                )}
              </div>
              <span>{item.description || "无描述"}</span>
              <span>
                {item.enabled ? "已启用" : "已停用"} ·{" "}
                {TEST_LABELS[item.test_status]}
              </span>
            </button>
          ))}
        </section>

        <section className="page-card connector-detail">
          {!selected && !editing && (
            <div className="empty-state">
              <h2>选择或新建 Connector</h2>
              <p>
                新建后默认停用。先保存个人令牌（如需要），再明确启用和测试。
              </p>
            </div>
          )}

          {(selected || editing) && (
            <>
              <div className="task-panel-heading">
                <div>
                  <h2>
                    {editing
                      ? selected
                        ? "编辑 Connector"
                        : "新建 Connector"
                      : selected?.name}
                  </h2>
                  <p>
                    {selected
                      ? `配置版本 ${selected.config_revision} · 更新于 ${formatTime(selected.updated_at)}`
                      : "配置只能由服务端教学管理员提交；浏览器不能指定 owner。"}
                  </p>
                </div>
                {selected && (
                  <span
                    className={`connector-status ${statusClass(
                      selected.test_status,
                    )}`}
                  >
                    {TEST_LABELS[selected.test_status]}
                  </span>
                )}
              </div>

              {editing ? (
                <form className="connector-form" onSubmit={(event) => void save(event)}>
                  <label>
                    名称
                    <input
                      maxLength={200}
                      value={form.name}
                      onChange={(event) =>
                        setForm((current) => ({
                          ...current,
                          name: event.target.value,
                        }))
                      }
                    />
                  </label>
                  <label>
                    描述
                    <textarea
                      maxLength={1000}
                      value={form.description}
                      onChange={(event) =>
                        setForm((current) => ({
                          ...current,
                          description: event.target.value,
                        }))
                      }
                    />
                  </label>
                  <label>
                    Streamable HTTP 地址
                    <input
                      aria-label="Streamable HTTP 地址"
                      placeholder="https://mcp.example.com/mcp"
                      value={form.endpoint}
                      onChange={(event) =>
                        setForm((current) => ({
                          ...current,
                          endpoint: event.target.value,
                        }))
                      }
                    />
                    <span className="skill-form__hint">
                      默认仅 HTTPS；不得包含用户密码、查询参数或片段。本地测试地址必须由部署方精确放行。
                    </span>
                  </label>
                  <label>
                    认证方式
                    <select
                      value={form.auth_method}
                      onChange={(event) =>
                        setForm((current) => ({
                          ...current,
                          auth_method: event.target
                            .value as ConnectorInput["auth_method"],
                        }))
                      }
                    >
                      <option value="personal_token">个人令牌</option>
                      <option value="none">无需认证</option>
                    </select>
                  </label>
                  <fieldset className="connector-tools">
                    <legend>工具允许列表</legend>
                    {!toolOptions.length && (
                      <p>
                        保存并启用后先运行连接测试，再选择管理员可见的真实工具。
                        空列表不会开放任何可执行工具。
                      </p>
                    )}
                    {toolOptions.map((tool) => (
                      <label key={tool.name}>
                        <input
                          type="checkbox"
                          checked={form.allowed_tools.includes(tool.name)}
                          onChange={() => toggleTool(tool.name)}
                        />
                        <span>
                          <strong>{tool.name}</strong>
                          {tool.description && <small>{tool.description}</small>}
                          <small>
                            {tool.read_only
                              ? "只读提示"
                              : tool.destructive
                              ? "可能破坏性"
                              : "未声明只读"}
                          </small>
                        </span>
                      </label>
                    ))}
                  </fieldset>
                  <div className="skill-actions">
                    <button
                      className="button button--primary"
                      type="submit"
                      disabled={busy}
                    >
                      {busy ? "正在保存…" : "保存配置"}
                    </button>
                    <button
                      className="button"
                      type="button"
                      disabled={busy}
                      onClick={() => {
                        setEditing(false);
                        if (!selected) {
                          setForm(EMPTY_FORM);
                        }
                      }}
                    >
                      取消
                    </button>
                  </div>
                </form>
              ) : (
                selected && (
                  <>
                    <p className="connector-description">
                      {selected.description || "无描述"}
                    </p>
                    <dl className="connector-facts">
                      <div>
                        <dt>协议</dt>
                        <dd>Streamable HTTP MCP</dd>
                      </div>
                      <div>
                        <dt>地址</dt>
                        <dd>
                          <code>{selected.endpoint || "平台内置地址"}</code>
                        </dd>
                      </div>
                      <div>
                        <dt>认证</dt>
                        <dd>
                          {selected.auth_method === "none"
                            ? "无需令牌"
                            : CREDENTIAL_LABELS[selected.credential_state]}
                        </dd>
                      </div>
                      <div>
                        <dt>最近测试</dt>
                        <dd>{formatTime(selected.tested_at)}</dd>
                      </div>
                      <div>
                        <dt>SDK / 协议</dt>
                        <dd>
                          {selected.sdk_version || "—"} /{" "}
                          {selected.protocol_version || "—"}
                        </dd>
                      </div>
                      <div>
                        <dt>服务端</dt>
                        <dd>
                          {selected.server_name || "—"}{" "}
                          {selected.server_version
                            ? `v${selected.server_version}`
                            : ""}
                        </dd>
                      </div>
                    </dl>

                    {selected.is_builtin ? (
                      <div className="connector-callout">
                        平台内部 MCP 由每次 Chat Run 的短期授权保护。这里的工具名只用于展示，
                        不能编辑、删除或替换其地址。
                      </div>
                    ) : (
                      <>
                        {selected.auth_method === "personal_token" && (
                          <div className="connector-credential">
                            <div>
                              <strong>个人令牌</strong>
                              <p>
                                令牌只提交到授权接口并加密保存；页面不会读取或回显。
                              </p>
                            </div>
                            <div className="connector-credential__row">
                              <input
                                type="password"
                                aria-label="个人令牌"
                                autoComplete="off"
                                value={token}
                                onChange={(event) =>
                                  setToken(event.target.value)
                                }
                                placeholder={
                                  selected.credential_state ===
                                  "configured_unverified"
                                    ? "输入新令牌以替换"
                                    : "输入个人令牌"
                                }
                              />
                              <button
                                className="button button--primary"
                                type="button"
                                disabled={busy || !token.trim()}
                                onClick={() => void saveToken()}
                              >
                                保存令牌
                              </button>
                              {selected.credential_state ===
                                "configured_unverified" && (
                                <button
                                  className="button button--danger"
                                  type="button"
                                  disabled={busy}
                                  onClick={() => void revoke()}
                                >
                                  本地撤销
                                </button>
                              )}
                            </div>
                          </div>
                        )}

                        <div className="connector-actions">
                          <button
                            className="button button--primary"
                            type="button"
                            disabled={testing}
                            onClick={() => void test()}
                          >
                            {testing ? "正在连接…" : "测试并发现工具"}
                          </button>
                          <button
                            className="button"
                            type="button"
                            disabled={busy}
                            onClick={() => void toggle()}
                          >
                            {selected.enabled ? "停用" : "启用"}
                          </button>
                          <button
                            className="button"
                            type="button"
                            onClick={beginEdit}
                          >
                            编辑
                          </button>
                          <button
                            className="button button--danger"
                            type="button"
                            disabled={busy}
                            onClick={() => void remove()}
                          >
                            删除
                          </button>
                        </div>
                      </>
                    )}

                    <div className="connector-section">
                      <h3>当前可用工具</h3>
                      <p>
                        只有已发现、当前允许列表和运行快照上限的交集可以执行。
                        当前 {selected.usable_tool_count} 个。
                      </p>
                      {!selected.available_tools.length && (
                        <div className="connector-empty-inline">
                          暂无可用工具。空允许列表是安全的停用状态。
                        </div>
                      )}
                      <div className="connector-tool-list">
                        {selected.available_tools.map((tool) => (
                          <article key={tool.name}>
                            <div>
                              <strong>{tool.name}</strong>
                              <span>
                                {tool.read_only
                                  ? "只读"
                                  : tool.destructive
                                  ? "可能破坏性"
                                  : "权限未声明"}
                              </span>
                            </div>
                            <p>{tool.description || "无描述"}</p>
                            <code>
                              {JSON.stringify(tool.input_schema)}
                            </code>
                          </article>
                        ))}
                      </div>
                    </div>

                    <div className="connector-section">
                      <h3>调用事件</h3>
                      <p>
                        只记录实际从 CLI 观察到的工具名和结果类别，不记录参数、结果正文或令牌。
                      </p>
                      {!selected.recent_invocations?.length ? (
                        <div className="connector-empty-inline">
                          暂无已观察到的调用。
                        </div>
                      ) : (
                        <div className="connector-invocations">
                          {selected.recent_invocations.map((item, index) => (
                            <div
                              key={`${item.called_at}-${item.tool_name}-${index}`}
                            >
                              <strong>{item.tool_name}</strong>
                              <span>{item.result_category}</span>
                              <time>{formatTime(item.called_at)}</time>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  </>
                )
              )}
            </>
          )}
        </section>
      </div>

      <section className="page-card connector-unimplemented">
        <strong>当前范围之外</strong>
        <p>
          第三方 OAuth、stdio MCP、飞书文档专用读取、Figma 专用适配器、Git 凭据注入和多人
          Docker 出网隔离尚未接通。这里不会保存任意地址后自动获得这些能力。
        </p>
      </section>
    </div>
  );
}
