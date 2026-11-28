import { useCallback, useEffect, useRef, useState } from "react";

import { fetchReady, type ReadyState } from "./api";

type ViewState = "loading" | ReadyState;

const DETAILS: Record<ViewState, string> = {
  loading: "正在连接后端与数据库…",
  ready: "后端与数据库均可访问",
  unavailable: "后端未就绪或数据库不可用",
};

export default function ServiceStatus() {
  const [state, setState] = useState<ViewState>("loading");
  const controller = useRef<AbortController | null>(null);

  const check = useCallback(() => {
    controller.current?.abort();
    const nextController = new AbortController();
    controller.current = nextController;
    setState("loading");

    fetchReady(nextController.signal).then(
      (nextState) => setState(nextState),
      (error: unknown) => {
        if ((error as Error).name !== "AbortError") {
          setState("unavailable");
        }
      },
    );
  }, []);

  useEffect(() => {
    check();
    return () => controller.current?.abort();
  }, [check]);

  return (
    <section
      className={`service-status service-status--${state}`}
      aria-label="服务状态"
    >
      <span className="service-status__indicator" aria-hidden="true">
        <span />
      </span>
      <div className="service-status__copy">
        <span className="service-status__label">服务状态</span>
        <strong role="status" aria-live="polite">
          {DETAILS[state]}
        </strong>
      </div>
      <span className="service-status__scope">
        就绪检查 · 不自动轮询
      </span>
      <button
        className="button button--small"
        type="button"
        onClick={check}
        disabled={state === "loading"}
      >
        重试
      </button>
    </section>
  );
}
