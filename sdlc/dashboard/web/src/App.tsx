import { lazy, Suspense, type ComponentType, type LazyExoticComponent } from "react";
import { useApi, useLiveUpdates } from "./api/client";
import type { Overview, StateResponse } from "./api/types";
import { HarnessBadge } from "./components/Harness";
import { LimitsBar } from "./components/Limits";
import { ErrorBox } from "./components/ui";
import { useLang, useT } from "./i18n";
import { href, useRoute, VIEWS, type Route, type View } from "./router";

export interface ViewProps { route: Route; state: StateResponse }

const PAGES: Record<View, LazyExoticComponent<ComponentType<ViewProps>>> = {
  overview: lazy(() => import("./views/Overview")),
  live: lazy(() => import("./views/Live")),
  flow: lazy(() => import("./views/Flow")),
  agents: lazy(() => import("./views/Agents")),
  usage: lazy(() => import("./views/Usage")),
  questions: lazy(() => import("./views/Questions")),
  decisions: lazy(() => import("./views/Decisions")),
  backlog: lazy(() => import("./views/Backlog")),
  spec: lazy(() => import("./views/Spec")),
  context: lazy(() => import("./views/Context")),
  mockups: lazy(() => import("./views/Mockups")),
  quality: lazy(() => import("./views/Quality")),
  project: lazy(() => import("./views/Project")),
  changes: lazy(() => import("./views/Changes")),
};

const NEEDS_STATE: View[] = ["overview", "flow", "decisions", "backlog", "quality", "mockups"];

function Sidebar({ current, overview }: { current: View; overview?: Overview }) {
  const t = useT();
  const counters: Partial<Record<View, number>> = {
    decisions: overview?.decisions_waiting, questions: overview?.questions_open, agents: overview?.agents_running, mockups: overview?.feedback_open,
    context: (overview?.context?.new ?? 0) + (overview?.context?.changed ?? 0),
  };
  return (
    <nav className="sidebar" aria-label="main">
      <div className="brand">SDLC Factory</div>
      {VIEWS.map((v) => (
        <a key={v} href={href(v)} className={v === current ? "active" : ""} aria-current={v === current ? "page" : undefined}>
          <span>{t(`nav.${v}`)}</span>
          {!!counters[v] && <span className={`count${v === "decisions" || v === "questions" ? " count-warn" : ""}`}>{counters[v]}</span>}
        </a>
      ))}
    </nav>
  );
}

function Header({ state }: { state?: StateResponse }) {
  const t = useT();
  const { lang, setLang } = useLang();
  const live = useLiveUpdates();
  const project = state?.state?.project;
  return (
    <header className="topbar">
      <div>
        <strong>{project?.name ?? "—"}</strong>
        {project?.client && <span className="muted"> · {project.client}</span>}
        {state?.state && <span className="muted"> · {t("phase")}: {t(`phase.${state.state.phase}` as never)}</span>}
      </div>
      <div className="row">
        <HarnessBadge />
        <LimitsBar />
        <span className={`live live-${live}`}>● {t(`live.${live}`)}</span>
        {state?.user && <span className="muted">{state.user}</span>}
        <button type="button" className="ghost" onClick={() => setLang(lang === "pl" ? "en" : "pl")}>{lang === "pl" ? "EN" : "PL"}</button>
      </div>
    </header>
  );
}

export default function App() {
  const t = useT();
  const route = useRoute();
  const state = useApi<StateResponse>("state", "/api/state");
  const overview = useApi<Overview>("overview", "/api/overview");
  const Page = PAGES[route.view];
  let body;
  if (state.isError) body = <ErrorBox error={state.error} />;
  else if (!state.data) body = <p className="muted">{t("loading")}</p>;
  else if (!state.data.initialized && NEEDS_STATE.includes(route.view)) body = <p className="notice">{t("not.initialized")}</p>;
  else body = <Page route={route} state={state.data} />;
  return (
    <div className="layout">
      <Sidebar current={route.view} overview={overview.data} />
      <div className="main">
        <Header state={state.data} />
        <main className="content">
          <Suspense fallback={<p className="muted">{t("loading")}</p>}>{body}</Suspense>
        </main>
      </div>
    </div>
  );
}
