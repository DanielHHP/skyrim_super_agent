import { useEffect, useState, type FormEvent } from "react";

import {
  ApiError,
  createAgent,
  deleteAgent,
  listAgents,
  listConnectors,
  listSkills,
  updateAgent,
  type Agent,
  type AgentExecution,
  type AgentInput,
  type ConnectorSummary,
  type SkillSummary,
} from "./api";

type FormState = {
  name: string;
  role_description: string;
  personality: string;
  avatar: string;
  model_mode: "default" | "pinned";
  execution_config_ref: string;
  skill_ids: string[];
  connector_ids: string[];
};

const EMPTY_FORM: FormState = {
  name: "",
  role_description: "",
  personality: "",
  avatar: "",
  model_mode: "default",
  execution_config_ref: "",
  skill_ids: [],
  connector_ids: [],
};

function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    return `${error.message}（${error.code}）`;
  }
  return error instanceof Error ? error.message : "请求失败";
}

export default function AgentsPage({
  onOpenAgent,
}: {
  onOpenAgent: (agentId: string) => void;
}) {
  const [agents, setAgents] = useState<Agent[]>([]);
  const [configs, setConfigs] = useState<AgentExecution[]>([]);
  const [skills, setSkills] = useState<SkillSummary[]>([]);
  const [connectors, setConnectors] = useState<ConnectorSummary[]>([]);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [form, setForm] = useState<FormState>(EMPTY_FORM);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  async function refresh() {
    const [agentData, skillData, connectorData] = await Promise.all([
      listAgents(),
      listSkills(),
      listConnectors(),
    ]);
    setAgents(agentData.agents);
    setConfigs(agentData.execution_configs);
    setSkills(skillData);
    setConnectors(
      connectorData.filter((item) => !item.is_builtin),
    );
  }

  useEffect(() => {
    let active = true;
    setLoading(true);
    refresh()
      .catch((error) => {
        if (active) {
          setNotice(`Agent 列表加载失败：${errorText(error)}`);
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

  function startCreate() {
    setEditingId(null);
    setForm(EMPTY_FORM);
    setNotice(null);
  }

  function startEdit(agent: Agent) {
    setEditingId(agent.agent_id);
    setForm({
      name: agent.name,
      role_description: agent.role_description,
      personality: agent.personality,
      avatar: agent.avatar || "",
      model_mode: agent.model_mode,
      execution_config_ref: agent.execution_config_ref || "",
      skill_ids: agent.skills
        .filter((item) => item.available)
        .map((item) => item.skill_id),
      connector_ids: agent.connector_bindings.map(
        (item) => item.connector_id,
      ),
    });
    setNotice(null);
  }

  function toggleValue(
    field: "skill_ids" | "connector_ids",
    value: string,
  ) {
    setForm((current) => ({
      ...current,
      [field]: current[field].includes(value)
        ? current[field].filter((item) => item !== value)
        : [...current[field], value],
    }));
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (saving) {
      return;
    }
    const current = editingId
      ? agents.find((item) => item.agent_id === editingId)
      : null;
    const payload: AgentInput = {
      avatar: form.avatar || null,
      model_mode: form.model_mode,
      execution_config_ref:
        form.model_mode === "pinned"
          ? form.execution_config_ref || null
          : null,
      skill_ids: form.skill_ids,
      connector_bindings: form.connector_ids.map((connectorId) => ({
        connector_id: connectorId,
        allowed_tools:
          connectors.find((item) => item.connector_id === connectorId)
            ?.allowed_tools || [],
      })),
    };
    if (current?.kind !== "super") {
      payload.name = form.name;
      payload.role_description = form.role_description;
      payload.personality = form.personality;
    }
    setSaving(true);
    setNotice(null);
    try {
      if (editingId) {
        await updateAgent(editingId, payload);
        setNotice("Agent 配置已保存；之后的运行会使用新快照。");
      } else {
        await createAgent({ ...payload, name: form.name });
        setNotice("普通 Agent 和首个会话已创建。");
      }
      setEditingId(null);
      setForm(EMPTY_FORM);
      await refresh();
    } catch (error) {
      setNotice(`保存失败：${errorText(error)}`);
    } finally {
      setSaving(false);
    }
  }

  async function remove(agent: Agent) {
    if (
      !window.confirm(
        `确认软删除“${agent.name}”？历史消息和任务记录会保留。`,
      )
    ) {
      return;
    }
    setNotice(null);
    try {
      await deleteAgent(agent.agent_id);
      setNotice("Agent 已软删除，历史记录仍可查询。");
      if (editingId === agent.agent_id) {
        setEditingId(null);
        setForm(EMPTY_FORM);
      }
      await refresh();
    } catch (error) {
      setNotice(`删除失败：${errorText(error)}`);
    }
  }

  const editing = editingId
    ? agents.find((item) => item.agent_id === editingId) || null
    : null;

  return (
    <div className="page-shell agent-page">
      <header className="page-heading">
        <div>
          <span className="eyebrow">DIGITAL TEAM</span>
          <h1>数字员工</h1>
          <p>
            管理角色、性格、模型配置与 Skill；打开 Agent
            会进入它自己的当前会话。
          </p>
        </div>
        <button className="button button--primary" type="button" onClick={startCreate}>
          ＋ 新建普通 Agent
        </button>
      </header>

      {notice && (
        <div className="chat-notice" role="status">
          <span>{notice}</span>
          <button type="button" onClick={() => setNotice(null)}>
            关闭
          </button>
        </div>
      )}

      <div className="agent-management-grid">
        <section className="page-card">
          <div className="section-heading">
            <div>
              <span className="eyebrow">AGENTS</span>
              <h2>Agent 列表</h2>
            </div>
            <span className="count-pill">{agents.length}</span>
          </div>
          {loading && <p className="side-empty">正在读取 Agent…</p>}
          {!loading && !agents.length && (
            <p className="side-empty">暂无 Agent。</p>
          )}
          <div className="agent-management-list">
            {agents.map((agent) => (
              <article className="agent-management-card" key={agent.agent_id}>
                <div className="agent-management-card__head">
                  <span className="agent-mark" aria-hidden="true">
                    {agent.avatar || (agent.kind === "super" ? "✦" : "AI")}
                  </span>
                  <div>
                    <div className="agent-mark__title">
                      <h3>{agent.name}</h3>
                      <span className="mode-badge">
                        {agent.kind === "super" ? "SuperAgent" : "普通 Agent"}
                      </span>
                    </div>
                    <p>
                      {agent.execution.adapter} ·{" "}
                      {agent.execution.environment} · 修订{" "}
                      {agent.agent_revision}
                    </p>
                  </div>
                </div>
                <p>{agent.role_description || "未填写角色说明"}</p>
                <p className="demo-muted">
                  {agent.personality || "未填写性格与工作方式"}
                </p>
                <div className="agent-chip-row">
                  {agent.skills.length ? (
                    agent.skills.map((skill) => (
                      <span
                        className={
                          skill.available
                            ? "agent-chip"
                            : "agent-chip agent-chip--muted"
                        }
                        key={skill.skill_id}
                      >
                        {skill.name}
                        {!skill.available && " · 已不可用"}
                      </span>
                    ))
                  ) : (
                    <span className="agent-chip agent-chip--muted">
                      未绑定 Skill
                    </span>
                  )}
                </div>
                <div className="button-row">
                  <button
                    className="button button--primary button--small"
                    type="button"
                    onClick={() => onOpenAgent(agent.agent_id)}
                  >
                    打开聊天
                  </button>
                  <button
                    className="button button--small"
                    type="button"
                    onClick={() => startEdit(agent)}
                  >
                    详情 / 编辑
                  </button>
                  {agent.kind !== "super" && (
                    <button
                      className="button button--danger button--small"
                      type="button"
                      onClick={() => void remove(agent)}
                    >
                      删除
                    </button>
                  )}
                </div>
              </article>
            ))}
          </div>
        </section>

        <aside className="page-card agent-editor">
          <div className="section-heading">
            <div>
              <span className="eyebrow">CONFIGURATION</span>
              <h2>
                {editing
                  ? editing.kind === "super"
                    ? "编辑 SuperAgent"
                    : "编辑 Agent"
                  : "创建普通 Agent"}
              </h2>
            </div>
          </div>
          <form className="skill-form" onSubmit={(event) => void save(event)}>
            {editing?.kind !== "super" && (
              <>
                <label>
                  <span>名称</span>
                  <input
                    required
                    maxLength={200}
                    value={form.name}
                    onChange={(event) =>
                      setForm({ ...form, name: event.target.value })
                    }
                  />
                </label>
                <label>
                  <span>角色说明</span>
                  <textarea
                    rows={4}
                    value={form.role_description}
                    onChange={(event) =>
                      setForm({
                        ...form,
                        role_description: event.target.value,
                      })
                    }
                  />
                </label>
                <label>
                  <span>性格与工作方式</span>
                  <textarea
                    rows={3}
                    value={form.personality}
                    onChange={(event) =>
                      setForm({
                        ...form,
                        personality: event.target.value,
                      })
                    }
                  />
                </label>
              </>
            )}
            {editing?.kind === "super" && (
              <p className="skill-form__hint">
                SuperAgent 的名称和协调职责由服务端固定，只能调整头像、模型与
                Skill。
              </p>
            )}
            <label>
              <span>头像文本</span>
              <input
                maxLength={32}
                value={form.avatar}
                onChange={(event) =>
                  setForm({ ...form, avatar: event.target.value })
                }
              />
            </label>
            <label>
              <span>模型模式</span>
              <select
                value={form.model_mode}
                onChange={(event) =>
                  setForm({
                    ...form,
                    model_mode: event.target.value as
                      | "default"
                      | "pinned",
                  })
                }
              >
                <option value="default">default · 服务端默认</option>
                <option value="pinned">pinned · 固定允许配置</option>
              </select>
            </label>
            {form.model_mode === "pinned" && (
              <label>
                <span>允许的执行配置</span>
                <select
                  required
                  value={form.execution_config_ref}
                  onChange={(event) =>
                    setForm({
                      ...form,
                      execution_config_ref: event.target.value,
                    })
                  }
                >
                  <option value="">请选择</option>
                  {configs.map((item) => (
                    <option value={item.ref} key={item.ref}>
                      {item.ref} · {item.config_version}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <fieldset>
              <legend>Skill 绑定</legend>
              {skills.length ? (
                skills.map((skill) => (
                  <label className="check-row" key={skill.skill_id}>
                    <input
                      type="checkbox"
                      checked={form.skill_ids.includes(skill.skill_id)}
                      onChange={() =>
                        toggleValue("skill_ids", skill.skill_id)
                      }
                    />
                    <span>
                      <strong>{skill.name}</strong>
                      <small>{skill.description}</small>
                    </span>
                  </label>
                ))
              ) : (
                <p className="skill-form__hint">暂无可绑定 Skill。</p>
              )}
            </fieldset>
            <fieldset>
              <legend>Connector 绑定</legend>
              {connectors.length ? (
                connectors.map((connector) => (
                  <label className="check-row" key={connector.connector_id}>
                    <input
                      type="checkbox"
                      checked={form.connector_ids.includes(
                        connector.connector_id,
                      )}
                      onChange={() =>
                        toggleValue(
                          "connector_ids",
                          connector.connector_id,
                        )
                      }
                    />
                    <span>
                      <strong>{connector.name}</strong>
                      <small>
                        {connector.enabled
                          ? `${connector.allowed_tools.length} 个允许工具`
                          : "当前未启用，新运行会被阻止"}
                      </small>
                    </span>
                  </label>
                ))
              ) : (
                <p className="skill-form__hint">
                  暂无外部 Connector；未绑定时不连接外部服务。
                </p>
              )}
            </fieldset>
            <button
              className="button button--primary"
              type="submit"
              disabled={saving}
            >
              {saving ? "正在保存…" : editing ? "保存配置" : "创建 Agent"}
            </button>
            {editing && (
              <button
                className="button"
                type="button"
                onClick={startCreate}
              >
                取消编辑
              </button>
            )}
          </form>
        </aside>
      </div>
    </div>
  );
}
