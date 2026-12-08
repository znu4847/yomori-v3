import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, Suspense } from "react";
import { createRoot } from "react-dom/client";
import { AppFrame } from "./frame/AppFrame";
import { AppProvider } from "./state/app";
import { viewOf } from "./state/view";
import "./styles/tokens.css";
import "./styles/frame.css";
import "./styles/screens.css";
import "./styles/parts.css";
// 좁은 화면의 것은 맨 뒤에 싣는다. 화면마다 불러오는 스타일보다도 뒤여야 같은 무게의 규칙을 이긴다.
import "./styles/narrow.css";

// 구체 화면은 따로 받는다. 기본 틀이지만 바둑판(?view=grid)만 쓸 때 묶음을 키우지 않는다.
const SphereFrame = lazy(() => import("./frame/SphereFrame").then((module) => ({ default: module.SphereFrame })));
// 문법 페이지(?view=grammar)도 따로 받는다. 틀이 아니라 따로 여는 페이지다.
const GrammarPage = lazy(() => import("./screens/Grammar").then((module) => ({ default: module.GrammarPage })));
// 에이전트 페이지(?view=agent, v3)도 따로 받는다
const AgentPage = lazy(() => import("./screens/AgentPage").then((module) => ({ default: module.AgentPage })));
// 실험실의 허브(?view=lab, v3)
const LabPage = lazy(() => import("./screens/LabPage").then((module) => ({ default: module.LabPage })));

function Root() {
  const view = viewOf(window.location.search);
  if (view === "grammar") return <Suspense fallback={null}><GrammarPage /></Suspense>;
  if (view === "agent") return <Suspense fallback={null}><AgentPage /></Suspense>;
  if (view === "lab") return <Suspense fallback={null}><LabPage /></Suspense>;
  return view === "sphere" ? <Suspense fallback={null}><SphereFrame /></Suspense> : <AppFrame />;
}

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
});

createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={queryClient}>
    <AppProvider>
      <Root />
    </AppProvider>
  </QueryClientProvider>,
);
