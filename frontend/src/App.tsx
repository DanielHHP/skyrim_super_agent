import { useEffect, useState, type ReactNode } from "react";

import ServiceStatus from "./ServiceStatus";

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
  return (
    <div className="workbench">
      <aside className="agent-rail" aria-label="Agent 列表">
        <div className="rail-heading">
          <span>AGENT 列表</span>
          <span className="count-pill">0</span>
        </div>
        <div className="rail-empty">
          <span className="rail-empty__icon" aria-hidden="true">
            ＋
          </span>
          <p>Agent 接入后将在这里显示</p>
          <Later />
        </div>
        <button className="button button--wide" type="button" disabled>
          ＋ 新建 Agent
        </button>
      </aside>

      <main className="conversation" aria-label="对话工作台">
        <div className="conversation__header">
          <div>
            <span className="eyebrow">SUPERAGENT</span>
            <h1>今天，想完成什么工作？</h1>
            <p>
              描述目标、选择 Agent、补充资料。当前阶段只验证服务基础链路。
            </p>
          </div>
          <span className="local-chip">本地工作台</span>
        </div>

        <ServiceStatus />

        <div className="conversation__canvas">
          <div className="welcome-card">
            <span className="welcome-card__symbol" aria-hidden="true">
              ✦
            </span>
            <div>
              <h2>工作对话尚未接入</h2>
              <p>
                这里不会展示示例回复，也不会创建任务。后续课程将接入
                Agent Runtime 与真实执行过程。
              </p>
            </div>
            <Later />
          </div>
        </div>

        <div className="composer" aria-label="工作目标输入区">
          <textarea
            rows={3}
            disabled
            aria-label="工作目标"
            placeholder="工作目标输入将在后续课程开放"
          />
          <div className="composer__toolbar">
            <button className="icon-button" type="button" disabled>
              <span aria-hidden="true">⌕</span>
              选择资料
            </button>
            <label className="select-wrap">
              <span className="sr-only">选择 Agent</span>
              <select disabled defaultValue="">
                <option value="">选择 Agent · 后续实现</option>
              </select>
            </label>
            <button
              className="button button--primary"
              type="button"
              disabled
            >
              发送
            </button>
          </div>
        </div>
      </main>

      <aside className="info-panel" aria-label="Agent 工作信息">
        <section className="info-panel__summary">
          <span className="agent-mark" aria-hidden="true">
            ✦
          </span>
          <div>
            <div className="agent-mark__title">
              <h2>SuperAgent</h2>
              <Later />
            </div>
            <p>理解目标，协调工作</p>
          </div>
        </section>

        <section className="side-card">
          <div className="side-card__heading">
            <h2>最近任务</h2>
          </div>
          <p className="side-empty">暂无任务数据</p>
        </section>

        <section className="side-card">
          <div className="side-card__heading">
            <h2>工作成果</h2>
          </div>
          <p className="side-empty">暂无成果数据</p>
        </section>

        <section className="side-card side-card--method">
          <div className="side-card__heading">
            <h2>工作方法</h2>
          </div>
          <ol className="method-list">
            <li>澄清目标</li>
            <li>确认任务</li>
            <li>查看交付</li>
          </ol>
          <p>完整工作方法将在任务与成果能力接入后生效。</p>
        </section>
      </aside>
    </div>
  );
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
