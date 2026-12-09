import { useEffect, useMemo, useState } from "react";

import {
  Agent,
  ApiError,
  DirectoryUser,
  Project,
  ProjectBrief,
  ProjectFile,
  ProjectMember,
  TaskSummary,
  addProjectAgent,
  addProjectFile,
  createProject,
  createProjectInvite,
  createProjectTask,
  getProject,
  getProjectBrief,
  listAgents,
  listDirectoryUsers,
  listProjectFiles,
  listProjectMembers,
  listProjects,
  listProjectTasks,
  removeProjectMember,
  setProjectArchived,
  updateProjectBrief,
} from "./api";

export default function ProjectsPage({
  onOpenTask,
}: {
  onOpenTask?: (taskId: string) => void;
}) {
  const [projects, setProjects] = useState<Project[]>([]);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [directory, setDirectory] = useState<DirectoryUser[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [project, setProject] = useState<Project | null>(null);
  const [members, setMembers] = useState<ProjectMember[]>([]);
  const [brief, setBrief] = useState<ProjectBrief | null>(null);
  const [files, setFiles] = useState<ProjectFile[]>([]);
  const [tasks, setTasks] = useState<TaskSummary[]>([]);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [leadAgent, setLeadAgent] = useState("");
  const [invitee, setInvitee] = useState("");
  const [addAgentId, setAddAgentId] = useState("");
  const [goal, setGoal] = useState("");
  const [acceptance, setAcceptance] = useState("");
  const [fileName, setFileName] = useState("");
  const [fileContent, setFileContent] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const ownAgents = useMemo(
    () =>
      agents.filter(
        (agent) =>
          agent.kind === "standard" && agent.access_role === "owner",
      ),
    [agents],
  );
  const projectAgents = useMemo(
    () =>
      agents.filter((agent) =>
        project?.agent_ids.includes(agent.agent_id),
      ),
    [agents, project],
  );

  const loadProjects = async () => {
    setLoading(true);
    try {
      const [projectList, agentList, people] = await Promise.all([
        listProjects(),
        listAgents(),
        listDirectoryUsers(),
      ]);
      setProjects(projectList);
      setAgents(agentList.agents);
      setDirectory(people);
      const owned = agentList.agents.filter(
        (agent) =>
          agent.kind === "standard" && agent.access_role === "owner",
      );
      if (!leadAgent && owned.length) {
        setLeadAgent(owned[0].agent_id);
      }
      setError(null);
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "项目列表加载失败",
      );
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadProjects();
  }, []);

  const openProject = async (projectId: string) => {
    setSelectedId(projectId);
    try {
      const [detail, memberList, briefValue, fileList, taskList] =
        await Promise.all([
          getProject(projectId),
          listProjectMembers(projectId),
          getProjectBrief(projectId),
          listProjectFiles(projectId),
          listProjectTasks(projectId),
        ]);
      setProject(detail);
      setMembers(memberList);
      setBrief(briefValue);
      setFiles(fileList);
      setTasks(taskList);
      setError(null);
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "项目详情加载失败",
      );
    }
  };

  const submitProject = async () => {
    try {
      const created = await createProject({
        name,
        description,
        lead_agent_id: leadAgent,
      });
      setName("");
      setDescription("");
      await loadProjects();
      await openProject(created.project_id);
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "项目创建失败",
      );
    }
  };

  const invite = async () => {
    if (!project || !invitee) return;
    try {
      await createProjectInvite(project.project_id, invitee, {
        share_brief: true,
        share_files: true,
        share_memory: true,
        share_tasks: true,
      });
      setInvitee("");
      setError("邀请已保存，等待员工接受。");
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "邀请发送失败",
      );
    }
  };

  const addAgent = async () => {
    if (!project || !addAgentId) return;
    try {
      await addProjectAgent(project.project_id, addAgentId);
      setAddAgentId("");
      await openProject(project.project_id);
      await loadProjects();
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "Agent 入项失败",
      );
    }
  };

  const createTask = async () => {
    if (!project) return;
    try {
      await createProjectTask(project.project_id, {
        goal,
        acceptance_criteria: acceptance,
        input_template_id: "member-feature-code",
        assignee_agent_id: project.lead_agent_id,
      });
      setGoal("");
      setAcceptance("");
      await openProject(project.project_id);
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "项目任务创建失败",
      );
    }
  };

  const saveBrief = async () => {
    if (!project || !brief) return;
    try {
      const next = await updateProjectBrief(project.project_id, {
        goal: brief.goal,
        background: brief.background,
        conventions: brief.conventions,
        terminology: brief.terminology,
        expected_version: brief.version || undefined,
      });
      setBrief(next);
      await openProject(project.project_id);
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "项目说明保存失败",
      );
    }
  };

  const addFile = async () => {
    if (!project || !fileName) return;
    try {
      await addProjectFile(project.project_id, {
        name: fileName,
        content: fileContent,
        media_type: "text/plain",
      });
      setFileName("");
      setFileContent("");
      await openProject(project.project_id);
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "资料挂载失败",
      );
    }
  };

  const toggleArchive = async () => {
    if (!project) return;
    try {
      const next = await setProjectArchived(
        project.project_id,
        project.status !== "archived",
      );
      setProject(next);
      await loadProjects();
    } catch (caught) {
      setError(
        caught instanceof ApiError ? caught.message : "项目状态更新失败",
      );
    }
  };

  if (selectedId && project) {
    return (
      <div className="page-shell">
        <button
          className="button button--ghost task-back"
          type="button"
          onClick={() => {
            setSelectedId(null);
            setProject(null);
          }}
        >
          ← 返回项目
        </button>
        <header className="page-heading">
          <div>
            <span className="eyebrow">PROJECT</span>
            <h1>{project.name}</h1>
            <p>{project.description}</p>
          </div>
          <div className="heading-actions">
            <span className="status-pill">{project.status}</span>
            {project.can_manage && (
              <button
                className="button button--ghost"
                type="button"
                onClick={() => void toggleArchive()}
              >
                {project.status === "archived" ? "恢复项目" : "归档项目"}
              </button>
            )}
          </div>
        </header>
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}

        <div className="project-grid">
          <section className="page-card">
            <div className="section-heading">
              <h2>项目说明</h2>
              <span>版本 {brief?.version || 0}</span>
            </div>
            <label>
              <span>目标</span>
              <textarea
                value={brief?.goal || ""}
                onChange={(event) =>
                  setBrief((current) =>
                    current
                      ? { ...current, goal: event.target.value }
                      : current,
                  )
                }
              />
            </label>
            <label>
              <span>背景</span>
              <textarea
                value={brief?.background || ""}
                onChange={(event) =>
                  setBrief((current) =>
                    current
                      ? { ...current, background: event.target.value }
                      : current,
                  )
                }
              />
            </label>
            <button
              className="button button--primary"
              type="button"
              onClick={() => void saveBrief()}
              disabled={project.status === "archived"}
            >
              保存共同上下文
            </button>
          </section>

          <section className="page-card">
            <div className="section-heading">
              <h2>成员</h2>
              <span>{members.length} 人</span>
            </div>
            <div className="invite-list">
              {members.map((member) => (
                <div className="invite-row" key={member.user_id}>
                  <div>
                    <strong>{member.display_name}</strong>
                    <p>{member.role === "owner" ? "项目负责人" : "成员"}</p>
                  </div>
                  {project.can_manage && member.role !== "owner" && (
                    <button
                      className="button button--ghost button--small"
                      type="button"
                      onClick={async () => {
                        await removeProjectMember(
                          project.project_id,
                          member.user_id,
                        );
                        await openProject(project.project_id);
                      }}
                    >
                      移出
                    </button>
                  )}
                </div>
              ))}
            </div>
            {project.can_manage && project.status === "active" && (
              <div className="inline-controls">
                <select
                  value={invitee}
                  onChange={(event) => setInvitee(event.target.value)}
                >
                  <option value="">选择员工</option>
                  {directory
                    .filter(
                      (person) =>
                        !members.some(
                          (member) => member.user_id === person.user_id,
                        ),
                    )
                    .map((person) => (
                      <option key={person.user_id} value={person.user_id}>
                        {person.display_name}
                      </option>
                    ))}
                </select>
                <button
                  className="button button--primary button--small"
                  type="button"
                  onClick={() => void invite()}
                  disabled={!invitee}
                >
                  邀请成员
                </button>
              </div>
            )}
          </section>

          <section className="page-card">
            <div className="section-heading">
              <h2>执行 Agent</h2>
              <span>{projectAgents.length} 个</span>
            </div>
            <div className="chip-row">
              {projectAgents.map((agent) => (
                <span className="info-chip" key={agent.agent_id}>
                  {agent.name}
                  {agent.agent_id === project.lead_agent_id ? " · lead" : ""}
                </span>
              ))}
            </div>
            {project.can_manage && project.status === "active" && (
              <div className="inline-controls">
                <select
                  value={addAgentId}
                  onChange={(event) => setAddAgentId(event.target.value)}
                >
                  <option value="">选择我的 Agent</option>
                  {ownAgents
                    .filter(
                      (agent) =>
                        !project.agent_ids.includes(agent.agent_id),
                    )
                    .map((agent) => (
                      <option key={agent.agent_id} value={agent.agent_id}>
                        {agent.name}
                      </option>
                    ))}
                </select>
                <button
                  className="button button--primary button--small"
                  type="button"
                  onClick={() => void addAgent()}
                  disabled={!addAgentId}
                >
                  加入项目
                </button>
              </div>
            )}
          </section>

          <section className="page-card project-wide">
            <div className="section-heading">
              <h2>项目任务</h2>
              <span>{tasks.length} 个</span>
            </div>
            <div className="inline-controls">
              <input
                value={goal}
                onChange={(event) => setGoal(event.target.value)}
                placeholder="任务目标"
              />
              <input
                value={acceptance}
                onChange={(event) => setAcceptance(event.target.value)}
                placeholder="验收要求"
              />
              <button
                className="button button--primary"
                type="button"
                onClick={() => void createTask()}
                disabled={!goal || project.status !== "active"}
              >
                创建项目 Task
              </button>
            </div>
            <p className="muted">
              项目归属由服务端推导。未配置并验证 Docker 沙箱时会拒绝启动，
              不回退 Local。
            </p>
            <div className="invite-list">
              {tasks.map((task) => (
                <button
                  className="task-list-row"
                  type="button"
                  key={task.task_id}
                  onClick={() => onOpenTask?.(task.task_id)}
                >
                  <span>{task.title}</span>
                  <span>
                    {task.status} · {task.review_status}
                  </span>
                </button>
              ))}
            </div>
          </section>

          <section className="page-card project-wide">
            <div className="section-heading">
              <h2>项目资料</h2>
              <span>{files.length} 个文件</span>
            </div>
            <div className="file-list">
              {files.map((file) => (
                <a
                  key={file.file_id}
                  href={`/api/v1/projects/${encodeURIComponent(
                    project.project_id,
                  )}/files/${encodeURIComponent(file.file_id)}/content`}
                >
                  <strong>{file.name}</strong>
                  <span>
                    {file.media_type} · {file.size_bytes} bytes
                  </span>
                </a>
              ))}
            </div>
            <div className="form-grid form-grid--inline">
              <input
                value={fileName}
                onChange={(event) => setFileName(event.target.value)}
                placeholder="文件名"
              />
              <textarea
                value={fileContent}
                onChange={(event) => setFileContent(event.target.value)}
                placeholder="受控文本内容"
              />
              <button
                className="button button--primary"
                type="button"
                onClick={() => void addFile()}
                disabled={!fileName || project.status !== "active"}
              >
                挂载资料
              </button>
            </div>
          </section>
        </div>
      </div>
    );
  }

  return (
    <div className="page-shell">
      <header className="page-heading">
        <div>
          <span className="eyebrow">PROJECTS</span>
          <h1>协作项目</h1>
          <p>围绕共同目标组织普通 Agent、成员、资料和独立任务。</p>
        </div>
      </header>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      <section className="page-card">
        <div className="section-heading">
          <h2>新建项目</h2>
          <span>负责人只使用普通 Agent</span>
        </div>
        <div className="form-grid form-grid--inline">
          <input
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="项目名称"
          />
          <input
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="项目说明"
          />
          <select
            value={leadAgent}
            onChange={(event) => setLeadAgent(event.target.value)}
          >
            {ownAgents.map((agent) => (
              <option key={agent.agent_id} value={agent.agent_id}>
                {agent.name}
              </option>
            ))}
          </select>
          <button
            className="button button--primary"
            type="button"
            onClick={() => void submitProject()}
            disabled={!name || !leadAgent}
          >
            创建项目
          </button>
        </div>
      </section>
      <section className="page-card">
        <div className="section-heading">
          <h2>我参与的项目</h2>
          <span>{projects.length} 个</span>
        </div>
        {loading ? (
          <p className="muted">正在读取项目…</p>
        ) : projects.length === 0 ? (
          <p className="muted">暂无项目。</p>
        ) : (
          <div className="project-list">
            {projects.map((item) => (
              <button
                className="project-list__item"
                type="button"
                key={item.project_id}
                onClick={() => void openProject(item.project_id)}
              >
                <span>
                  <strong>{item.name}</strong>
                  <small>{item.description || "暂无说明"}</small>
                </span>
                <span>
                  {item.status} · {item.member_count} 人 ·{" "}
                  {item.task_count} 个 Task
                </span>
              </button>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
