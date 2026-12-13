import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, Suspense } from "react";
import { createRoot } from "react-dom/client";
import { SphereFrame } from "./frame/SphereFrame";
import { AppProvider } from "./state/app";
import { ReadOnlyProvider } from "./state/readOnly";
import { viewOf } from "./state/view";
import "./styles/tokens.css";
import "./styles/frame.css";
import "./styles/screens.css";
import "./styles/parts.css";
// 좁은 화면의 것은 맨 뒤에 싣는다. 화면마다 불러오는 스타일보다도 뒤여야 같은 무게의 규칙을 이긴다.
import "./styles/narrow.css";

// 에이전트 페이지(?view=agent, 노트 넣기와 비교)와 실험실의 허브(?view=lab)는 따로 받는다
const AgentPage = lazy(() => import("./screens/AgentPage").then((module) => ({ default: module.AgentPage })));
// 관리(?view=admin)도 따로 받는다
const AdminPage = lazy(() => import("./screens/admin/AdminPage").then((module) => ({ default: module.AdminPage })));
const LabPage = lazy(() => import("./screens/LabPage").then((module) => ({ default: module.LabPage })));

function Root() {
  const view = viewOf(window.location.search);
  if (view === "agent") return <Suspense fallback={null}><AgentPage /></Suspense>;
  if (view === "admin") return <Suspense fallback={null}><AdminPage /></Suspense>;
  if (view === "lab") return <Suspense fallback={null}><LabPage /></Suspense>;
  return <SphereFrame />;
}

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
});

createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={queryClient}>
    <AppProvider>
      <ReadOnlyProvider>
        <Root />
      </ReadOnlyProvider>
    </AppProvider>
  </QueryClientProvider>,
);
