// 개발용 하네스(workflow-harness.html). 워크플로 탭을 가짜 응답으로 혼자 띄운다. 앱에는 들지 않는다.
// ?scene=running|done 은 시안 10·11 / 12·13의 자료, ?live=1 은 雪의 기록을 몇 초마다 한 건씩 붙인다.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createRoot } from "react-dom/client";
import "../../../styles/tokens.css";
import { FAKE_RUN, FakeServer, SNOW_TASK } from "./fake";
import type { FakeScene } from "./fake";
import { WorkflowTab } from "./WorkflowTab";

const params = new URLSearchParams(window.location.search);
const scene: FakeScene = params.get("scene") === "done" ? "done" : "running";
const server = new FakeServer(scene);
window.fetch = server.fetch;

if (params.has("live")) {
  const all = server.events.get(SNOW_TASK) ?? [];
  server.events.set(SNOW_TASK, all.slice(0, 1));
  let index = 1;
  const timer = setInterval(() => {
    const next = all[index++];
    if (!next) {
      clearInterval(timer);
      return;
    }
    server.push(SNOW_TASK, next);
  }, 2500);
}

const style = document.createElement("style");
style.textContent = `
  body { margin: 0; background: #fff; }
  .harness { display: grid; grid-template-columns: 182px 1fr; min-height: 100vh; }
  .harness-side { border-right: 1px solid #dfe5ef; }
  .harness-top { height: 116px; border-bottom: 1px solid #dfe5ef; color: #929fb1; font: 13px sans-serif; display: grid; place-items: center; }
  .harness-main { padding: 24px 69px 32px; }
  @media (max-width: 1400px) { .harness-main { padding: 24px 32px 32px; } }
  @media (max-width: 599.98px) {
    .harness { grid-template-columns: 1fr; }
    .harness-side { display: none; }
    .harness-main { padding: 16px; }
  }
`;
document.head.append(style);

const client = new QueryClient({ defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } } });

createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={client}>
    <div className="harness">
      <div className="harness-side" />
      <div>
        <div className="harness-top">관리 틀과 탭 줄 자리(web-admin-import)</div>
        <main className="harness-main"><WorkflowTab runId={FAKE_RUN} /></main>
      </div>
    </div>
  </QueryClientProvider>,
);
