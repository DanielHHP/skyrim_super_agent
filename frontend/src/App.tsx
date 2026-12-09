import { useEffect, useState, type ReactNode } from "react";

import AutomationsPage from "./AutomationsPage";
import AgentsPage from "./AgentsPage";
import ChatWorkbench from "./ChatWorkbench";
import CollaborationPage from "./CollaborationPage";
import ConnectorsPage from "./ConnectorsPage";
import CostAuditPage from "./CostAuditPage";
import InboxPage from "./InboxPage";
import LoginPage from "./LoginPage";
import ProjectsPage from "./ProjectsPage";
import SkillsPage from "./SkillsPage";
import TasksPage from "./TasksPage";
import UsersPage from "./UsersPage";
import {
  ApiError,
  getCurrentIdentity,
  logout,
  type CurrentIdentity,
} from "./api";

type View =
  | "workbench"
  | "inbox"
  | "agents"
  | "collaboration"
  | "projects"
  | "tasks"
  | "automations"
  | "skills"
  | "connectors"
  | "cost"
  | "results"
  | "admin";

const NAVIGATION: Array<{ id: View; label: string }> = [
  { id: "workbench", label: "工作台" },
  { id: "inbox", label: "收件箱" },
  { id: "agents", label: "Agent" },
  { id: "collaboration", label: "协作" },
  { id: "projects", label: "项目" },
  { id: "tasks", label: "任务" },
  { id: "automations", label: "Automation" },
  { id: "skills", label: "Skill" },
  { id: "connectors", label: "Connector" },
  { id: "cost", label: "成本审计" },
  { id: "results", label: "工作成果" },
  { id: "admin", label: "管理" },
];

function viewFromHash(): View {
  const candidate = window.location.hash.replace(/^#\/?/, "");
  const root = candidate.split(/[/?]/)[0];
  return NAVIGATION.some((item) => item.id === root)
    ? (root as View)
    : "workbench";
}

function agentFromHash(): string | null {
  const query = window.location.hash.split("?")[1] || "";
  return new URLSearchParams(query).get("agent");
}

function Later() {
  return <span className="later-badge">后续实现</span>;
}

function EmptyState({
  title,
  description,
  children,
}: {
  title: string;
  description: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty-state">
      <span className="empty-state__mark" aria-hidden="true">
        <span />
      </span>
      <h2>{title}</h2>
      <p>{description}</p>
      {children}
    </div>
  );
}

function Workbench({ agentId }: { agentId: string | null }) {
  return <ChatWorkbench initialAgentId={agentId} />;
}

function ResultsPage() {
  return (
    <div className="page-shell">
      <header className="page-heading">
        <div>
          <span className="eyebrow">DELIVERABLES</span>
          <h1>工作成果</h1>
          <p>集中查看 Agent 交付物与人工审阅记录。</p>
        </div>
      </header>
      <section className="page-card">
        <EmptyState
          title="暂无工作成果"
          description="交付物随任务保存在任务详情中，可预览文件、查看审阅结论并下载。跨任务成果目录属于后续实现，这里不会使用 Demo 数据填充。"
        >
          <Later />
        </EmptyState>
      </section>
    </div>
  );
}

const ADMIN_ITEMS = [
  {
    index: "01",
    title: "用户",
    description: "账号、角色与成员管理",
  },
  {
    index: "02",
    title: "模型",
    description: "模型服务与路由配置",
  },
  {
    index: "03",
    title: "用量",
    description: "运行用量与费用归因",
  },
];

function AdminPage({ identity }: { identity: CurrentIdentity }) {
  if (identity.user.company_role === "admin") {
    return <UsersPage />;
  }
  return (
    <div className="page-shell">
      <header className="page-heading">
        <div>
          <span className="eyebrow">ADMINISTRATION</span>
          <h1>管理</h1>
          <p>面向企业管理员的基础配置与使用概览。</p>
        </div>
        <span className="local-chip">普通员工</span>
      </header>

      <div className="admin-notice">
        <strong>需要公司管理员权限</strong>
        <span>
          以下入口仅说明后续职责，不会读取或展示任何企业数据。
        </span>
      </div>

      <div className="admin-grid">
        {ADMIN_ITEMS.map((item) => (
          <article className="admin-card" key={item.title}>
            <span className="admin-card__index">{item.index}</span>
            <div>
              <h2>{item.title}</h2>
              <p>{item.description}</p>
            </div>
            <Later />
          </article>
        ))}
      </div>
    </div>
  );
}

export default function App() {
  const [view, setView] = useState<View>(viewFromHash);
  const [activeAgentId, setActiveAgentId] = useState<string | null>(
    agentFromHash,
  );
  const [identity, setIdentity] = useState<CurrentIdentity | null>(null);
  const [authChecking, setAuthChecking] = useState(true);

  useEffect(() => {
    let active = true;
    getCurrentIdentity()
      .then((current) => {
        if (active) setIdentity(current);
      })
      .catch((caught) => {
        if (
          !(caught instanceof ApiError) ||
          caught.status !== 401
        ) {
          // A database outage is still shown by ServiceStatus after login.
        }
      })
      .finally(() => {
        if (active) setAuthChecking(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    const unauthorized = () => {
      setIdentity(null);
      setActiveAgentId(null);
      setView("workbench");
    };
    window.addEventListener("superagent:unauthorized", unauthorized);
    return () => {
      window.removeEventListener(
        "superagent:unauthorized",
        unauthorized,
      );
    };
  }, []);

  useEffect(() => {
    const syncView = () => {
      setView(viewFromHash());
      setActiveAgentId(agentFromHash());
    };
    window.addEventListener("popstate", syncView);
    window.addEventListener("hashchange", syncView);
    return () => {
      window.removeEventListener("popstate", syncView);
      window.removeEventListener("hashchange", syncView);
    };
  }, []);

  const navigate = (nextView: View) => {
    setView(nextView);
    window.history.replaceState(null, "", `#/${nextView}`);
  };

  const signOut = async () => {
    try {
      await logout();
    } finally {
      setIdentity(null);
      setView("workbench");
      setActiveAgentId(null);
      window.history.replaceState(null, "", "#/workbench");
    }
  };

  if (authChecking) {
    return (
      <main className="login-page">
        <section className="login-card">
          <span className="eyebrow">SUPERAGENT</span>
          <h1>正在确认身份…</h1>
          <p>只显示服务端会话能够确认的企业工作空间。</p>
        </section>
      </main>
    );
  }

  if (!identity) {
    return <LoginPage onAuthenticated={setIdentity} />;
  }

  return (
    <div className="app">
      <header className="topbar">
        <button
          className="brand"
          type="button"
          onClick={() => {
            setActiveAgentId(null);
            navigate("workbench");
          }}
          aria-label="进入 SuperAgent 工作台"
        >
          <span className="brand-mark" aria-hidden="true">
            <span />
          </span>
          <span className="brand-word">SuperAgent</span>
        </button>

        <nav className="topnav" aria-label="主导航">
          {NAVIGATION.map((item) => (
            <button
              key={item.id}
              type="button"
              className={
                view === item.id
                  ? "topnav__item is-active"
                  : "topnav__item"
              }
              aria-current={view === item.id ? "page" : undefined}
              onClick={() => {
                if (item.id === "workbench") {
                  setActiveAgentId(null);
                }
                navigate(item.id);
              }}
            >
              {item.label}
            </button>
          ))}
        </nav>

        <div className="account-chip" aria-label="当前账号">
          <span className="account-chip__avatar" aria-hidden="true">
            {identity.user.display_name.slice(0, 2).toUpperCase()}
          </span>
          <span>
            <strong>{identity.user.display_name}</strong>
            <small>
              {identity.company.name} ·{" "}
              {identity.user.company_role === "admin" ? "管理员" : "员工"}
            </small>
          </span>
          <button
            className="button button--ghost button--small"
            type="button"
            onClick={() => void signOut()}
          >
            退出
          </button>
        </div>
      </header>

      <div className="app-body">
        {view === "workbench" && <Workbench agentId={activeAgentId} />}
        {view === "inbox" && <InboxPage />}
        {view === "agents" && (
          <AgentsPage
            onOpenAgent={(agentId) => {
              setActiveAgentId(agentId);
              setView("workbench");
              window.history.replaceState(
                null,
                "",
                `#/workbench?agent=${encodeURIComponent(agentId)}`,
              );
            }}
          />
        )}
        {view === "collaboration" && <CollaborationPage />}
        {view === "projects" && (
          <ProjectsPage
            onOpenTask={() => {
              setView("tasks");
              window.history.replaceState(null, "", "#/tasks");
            }}
          />
        )}
        {view === "tasks" && <TasksPage />}
        {view === "automations" && <AutomationsPage />}
        {view === "skills" && <SkillsPage />}
        {view === "connectors" && <ConnectorsPage />}
        {view === "cost" && (
          <CostAuditPage
            isAdmin={identity.user.company_role === "admin"}
          />
        )}
        {view === "results" && <ResultsPage />}
        {view === "admin" && <AdminPage identity={identity} />}
      </div>
    </div>
  );
}
