import { useEffect, useMemo, useState } from "react";

import {
  AgentInvite,
  Agent,
  ApiError,
  DirectoryUser,
  ProjectInvite,
  agentInviteAction,
  createAgentInvite,
  listAgentInvites,
  listAgents,
  listDirectoryUsers,
  listMyAgentInvites,
  listMyProjectInvites,
  projectInviteAction,
} from "./api";

export default function CollaborationPage() {
  const [agents, setAgents] = useState<Agent[]>([]);
  const [directory, setDirectory] = useState<DirectoryUser[]>([]);
  const [incoming, setIncoming] = useState<AgentInvite[]>([]);
  const [projectInvites, setProjectInvites] = useState<ProjectInvite[]>([]);
  const [outgoing, setOutgoing] = useState<AgentInvite[]>([]);
  const [selectedAgent, setSelectedAgent] = useState("");
  const [invitee, setInvitee] = useState("");
  const [shareHistory, setShareHistory] = useState(true);
  const [shareMaterials, setShareMaterials] = useState(true);
  const [shareSkills, setShareSkills] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const ownedAgents = useMemo(
    () =>
      agents.filter(
        (agent) =>
          agent.kind === "standard" && agent.access_role === "owner",
      ),
    [agents],
  );

  const load = async () => {
    setLoading(true);
    try {
      const [agentList, people, mine, projects] = await Promise.all([
        listAgents(),
        listDirectoryUsers(),
        listMyAgentInvites(),
        listMyProjectInvites(),
      ]);
      setAgents(agentList.agents);
      setDirectory(people);
      setIncoming(mine);
      setProjectInvites(projects);
      const owned = agentList.agents.filter(
        (agent) =>
          agent.kind === "standard" && agent.access_role === "owner",
      );
      const outgoingLists = await Promise.all(
        owned.map((agent) => listAgentInvites(agent.agent_id)),
      );
      setOutgoing(outgoingLists.flat());
      if (!selectedAgent && owned.length) {
        setSelectedAgent(owned[0].agent_id);
      }
      setError(null);
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "协作信息加载失败",
      );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const invite = async () => {
    try {
      await createAgentInvite(selectedAgent, invitee, {
        share_existing_history: shareHistory,
        share_confirmed_materials: shareMaterials,
        share_skill_copies: shareSkills,
      });
      setInvitee("");
      await load();
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "邀请创建失败",
      );
    }
  };

  const act = async (
    inviteId: string,
    action: "confirm" | "accept" | "decline" | "cancel",
  ) => {
    try {
      await agentInviteAction(inviteId, action);
      await load();
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "邀请操作失败",
      );
    }
  };

  const projectAct = async (
    inviteId: string,
    action: "accept" | "decline" | "cancel",
  ) => {
    try {
      await projectInviteAction(inviteId, action);
      await load();
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "项目邀请操作失败",
      );
    }
  };

  return (
    <div className="page-shell">
      <header className="page-heading">
        <div>
          <span className="eyebrow">COLLABORATION</span>
          <h1>协作授权</h1>
          <p>
            普通 Agent 需要所有者确认共享范围，受邀员工接受后才获得访问；
            个人 SuperAgent 不可共享。
          </p>
        </div>
      </header>

      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}

      <section className="page-card">
        <div className="section-heading">
          <h2>邀请同事使用普通 Agent</h2>
          <span>两步授权</span>
        </div>
        <div className="form-grid form-grid--inline">
          <label>
            <span>我的 Agent</span>
            <select
              value={selectedAgent}
              onChange={(event) => setSelectedAgent(event.target.value)}
            >
              {ownedAgents.map((agent) => (
                <option key={agent.agent_id} value={agent.agent_id}>
                  {agent.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span>受邀员工</span>
            <select
              value={invitee}
              onChange={(event) => setInvitee(event.target.value)}
            >
              <option value="">请选择</option>
              {directory.map((person) => (
                <option key={person.user_id} value={person.user_id}>
                  {person.display_name}（{person.username}）
                </option>
              ))}
            </select>
          </label>
          <label className="check-row">
            <input
              type="checkbox"
              checked={shareHistory}
              onChange={(event) => setShareHistory(event.target.checked)}
            />
            <span>共享既有纯文本历史</span>
          </label>
          <label className="check-row">
            <input
              type="checkbox"
              checked={shareMaterials}
              onChange={(event) => setShareMaterials(event.target.checked)}
            />
            <span>共享已确认材料范围</span>
          </label>
          <label className="check-row">
            <input
              type="checkbox"
              checked={shareSkills}
              onChange={(event) => setShareSkills(event.target.checked)}
            />
            <span>提供 Skill 只读副本</span>
          </label>
          <button
            className="button button--primary"
            type="button"
            disabled={!selectedAgent || !invitee}
            onClick={() => void invite()}
          >
            保存共享提议
          </button>
        </div>
        <p className="muted">
          Connector Token、其他 Agent、私有 Task 和 CLI HOME 不随普通 Agent
          共享。
        </p>
      </section>

      <section className="page-card">
        <div className="section-heading">
          <h2>我发出的 Agent 邀请</h2>
          <span>{outgoing.length} 条</span>
        </div>
        {loading ? (
          <p className="muted">正在读取邀请…</p>
        ) : outgoing.length === 0 ? (
          <p className="muted">暂无发出的邀请。</p>
        ) : (
          <div className="invite-list">
            {outgoing.map((item) => (
              <article className="invite-row" key={item.invite_id}>
                <div>
                  <strong>{item.invitee_name}</strong>
                  <p>{statusLabel(item.status)}</p>
                </div>
                {item.status === "pending_owner_confirmation" && (
                  <button
                    className="button button--primary button--small"
                    type="button"
                    onClick={() => void act(item.invite_id, "confirm")}
                  >
                    确认共享范围
                  </button>
                )}
                {item.status === "pending_invitee" && (
                  <button
                    className="button button--ghost button--small"
                    type="button"
                    onClick={() => void act(item.invite_id, "cancel")}
                  >
                    取消邀请
                  </button>
                )}
              </article>
            ))}
          </div>
        )}
      </section>

      <section className="page-card">
        <div className="section-heading">
          <h2>发给我的邀请</h2>
          <span>{incoming.length + projectInvites.length} 条</span>
        </div>
        <div className="invite-list">
          {incoming.map((item) => (
            <article className="invite-row" key={item.invite_id}>
              <div>
                <strong>Agent：{item.agent_name || item.agent_id}</strong>
                <p>
                  {item.owner_name || "所有者"} · {statusLabel(item.status)}
                </p>
              </div>
              {item.status === "pending_invitee" && (
                <div className="button-row">
                  <button
                    className="button button--primary button--small"
                    type="button"
                    onClick={() => void act(item.invite_id, "accept")}
                  >
                    接受
                  </button>
                  <button
                    className="button button--ghost button--small"
                    type="button"
                    onClick={() => void act(item.invite_id, "decline")}
                  >
                    拒绝
                  </button>
                </div>
              )}
            </article>
          ))}
          {projectInvites.map((item) => (
            <article className="invite-row" key={item.invite_id}>
              <div>
                <strong>项目：{item.project_name}</strong>
                <p>项目邀请 · {statusLabel(item.status)}</p>
              </div>
              {item.status === "pending" && (
                <div className="button-row">
                  <button
                    className="button button--primary button--small"
                    type="button"
                    onClick={() =>
                      void projectAct(item.invite_id, "accept")
                    }
                  >
                    接受
                  </button>
                  <button
                    className="button button--ghost button--small"
                    type="button"
                    onClick={() =>
                      void projectAct(item.invite_id, "decline")
                    }
                  >
                    拒绝
                  </button>
                </div>
              )}
            </article>
          ))}
          {!loading &&
            incoming.length === 0 &&
            projectInvites.length === 0 && (
              <p className="muted">暂无待处理邀请。</p>
            )}
        </div>
      </section>
    </div>
  );
}

function statusLabel(status: AgentInvite["status"] | ProjectInvite["status"]) {
  return (
    {
      pending_owner_confirmation: "待所有者确认范围",
      pending_invitee: "待受邀员工接受",
      pending: "待接受",
      accepted: "已接受",
      declined: "已拒绝",
      cancelled: "已取消",
      expired: "已过期",
    }[status] || status
  );
}
