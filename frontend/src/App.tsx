import { useEffect, useState, type ReactNode } from "react";

import ChatWorkbench from "./ChatWorkbench";

type View = "workbench" | "tasks" | "results" | "admin";

const NAVIGATION: Array<{ id: View; label: string }> = [
  { id: "workbench", label: "工作台" },
  { id: "tasks", label: "任务" },
  { id: "results", label: "工作成果" },
  { id: "admin", label: "管理" },
];

function viewFromHash(): View {
  const candidate = window.location.hash.replace(/^#\/?/, "");
  return NAVIGATION.some((item) => item.id === candidate)
    ? (candidate as View)
    : "workbench";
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

function Workbench() {
  return <ChatWorkbench />;
}

function TasksPage() {
  return (
    <div className="page-shell">
      <header className="page-heading">
        <div>
          <span className="eyebrow">WORK</span>
          <h1>任务</h1>
          <p>查看执行进度、交付结果与审阅结论。</p>
        </div>
        <button className="button button--primary" type="button" disabled>
          ＋ 发起工作
        </button>
      </header>
      <section className="page-card">
        <EmptyState
          title="暂无任务"
          description="任务创建、执行进度和人工审阅将在后续课程接入。当前没有后台任务数据。"
        >
          <Later />
        </EmptyState>
      </section>
    </div>
  );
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
          description="输入资料、交付物和成果预览将在文件与任务能力接入后显示。这里不会使用 Demo 数据填充。"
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
    title: "Agent",
    description: "数字员工与执行能力配置",
  },
  {
    index: "03",
    title: "模型",
    description: "模型服务与路由配置",
  },
  {
    index: "04",
    title: "用量",
    description: "运行用量与费用归因",
  },
];

function AdminPage() {
  return (
    <div className="page-shell">
      <header className="page-heading">
        <div>
          <span className="eyebrow">ADMINISTRATION</span>
          <h1>管理</h1>
          <p>面向企业管理员的基础配置与使用概览。</p>
        </div>
        <span className="local-chip">尚未登录</span>
      </header>

      <div className="admin-notice">
        <strong>当前没有账号与授权能力</strong>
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

  useEffect(() => {
    const syncView = () => setView(viewFromHash());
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

  return (
    <div className="app">
      <header className="topbar">
        <button
          className="brand"
          type="button"
          onClick={() => navigate("workbench")}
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
              onClick={() => navigate(item.id)}
            >
              {item.label}
            </button>
          ))}
        </nav>

        <div className="account-chip" aria-label="当前状态">
          <span className="account-chip__avatar" aria-hidden="true">
            SA
          </span>
          <span>
            <strong>本地演示</strong>
            <small>未登录</small>
          </span>
        </div>
      </header>

      <div className="app-body">
        {view === "workbench" && <Workbench />}
        {view === "tasks" && <TasksPage />}
        {view === "results" && <ResultsPage />}
        {view === "admin" && <AdminPage />}
      </div>
    </div>
  );
}
