// @vitest-environment jsdom
// 리뷰(c7799d6..95e919d)에서 나온 것을 화면으로 재현하고, 고친 뒤의 모양을 단언한다.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FAKE_RUN, FakeServer, SNOW_TASK } from "./workflow/fake";
import { forgetWorkflowMemory, WorkflowTab } from "./workflow/WorkflowTab";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const scrollState = new WeakMap<Element, number>();
Object.defineProperty(HTMLElement.prototype, "scrollHeight", { configurable: true, get: () => 1000 });
Object.defineProperty(HTMLElement.prototype, "clientHeight", { configurable: true, get: () => 400 });
Object.defineProperty(HTMLElement.prototype, "scrollTop", {
  configurable: true,
  get(this: Element) { return scrollState.get(this) ?? 0; },
  set(this: Element, value: number) { scrollState.set(this, Math.max(0, Math.min(600, value))); },
});

let server: FakeServer;
let root: Root | null = null;
let host: HTMLDivElement;
let client: QueryClient;

function media(layout: "desktop" | "tablet" | "phone") {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: query.includes("max-width") ? layout === "phone" : layout === "desktop",
    addEventListener: () => {},
    removeEventListener: () => {},
  }));
}

async function tick(ms = 0) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms); });
}

async function settle() {
  for (let i = 0; i < 20; i += 1) await tick(1);
}

async function mount(target: FakeServer, fresh = true) {
  server = target;
  vi.stubGlobal("fetch", server.fetch);
  if (fresh) client = new QueryClient({ defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } } });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  await act(async () => root!.render(<QueryClientProvider client={client}><WorkflowTab runId={FAKE_RUN} /></QueryClientProvider>));
  await settle();
}

async function unmount() {
  if (root) await act(async () => root!.unmount());
  root = null;
  host?.remove();
}

const $ = (selector: string) => host.querySelector<HTMLElement>(selector);
const $$ = (selector: string) => [...host.querySelectorAll<HTMLElement>(selector)];
const flowSeqs = () => $$(".wf-flow .wf-ev").map((row) => Number(row.dataset.seq));
const selected = () => $(".wf-task.is-selected, .wf-strip-card.is-selected")?.dataset.task;
const eventRequests = () => server.requests.filter((path) => path.includes(`/tasks/${SNOW_TASK}/events`)).length;

beforeEach(() => {
  vi.useFakeTimers();
  forgetWorkflowMemory();
  vi.unstubAllGlobals();
  media("desktop");
});

afterEach(async () => {
  await unmount();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("리뷰: 작업이 실패로 굳은 뒤에 붙는 기록", () => {
  // 서버의 tools.py는 호출 수 한도에 닿으면 Hermes가 도는 중에 작업을 "실패"로 굳힌다(settle).
  // Hermes는 계속 돌고 작업꾼은 그 뒤의 메시지(마지막 답 포함)를 올리며, 서버는 닫힌 시도의 기록도 받는다(add_events).
  it("실패를 본 뒤에도 늦게 붙는 기록을 받아 실시간 화면과 새로고침한 화면이 같다. 워크플로가 끝나고 기록이 그치면 묻기를 멈춘다", async () => {
    const live = new FakeServer("running");
    await mount(live);
    expect(selected()).toBe(String(SNOW_TASK));
    // 한도에 닿아 실패로 굳었다
    live.setTask(SNOW_TASK, "failed");
    live.push(SNOW_TASK, { type: "error", at: null, tokens: null, message: "도구 호출이 너무 많다" });
    await tick(2100);
    await settle();
    expect(flowSeqs()).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
    // 그 뒤에 작업꾼이 올린 Hermes의 나머지 기록
    live.push(SNOW_TASK,
      { type: "speech", at: null, tokens: null, text: "도구가 거절되었다." },
      { type: "final", at: null, tokens: null, text: "마지막 답" });
    await tick(10000);
    await settle();
    expect(flowSeqs()).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]);
    // 워크플로가 도는 동안은 30초가 지나도 계속 묻는다(Hermes의 한 차례가 길어도 마지막 답을 받는다)
    await tick(40000);
    live.push(SNOW_TASK, { type: "speech", at: null, tokens: null, text: "40초 뒤의 말" });
    await tick(2100);
    await settle();
    expect(flowSeqs()).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13]);
    // 워크플로가 끝나고 마지막 변화 뒤 30초가 지나면 더 묻지 않는다
    live.workflow.status = "error";
    await tick(5100);
    await tick(31000);
    await settle();
    const quiet = eventRequests();
    await tick(10000);
    await settle();
    expect(eventRequests()).toBe(quiet);
    // 새로고침: 같은 기록
    await unmount();
    forgetWorkflowMemory();
    await mount(live, true);
    await act(async () => $(`[data-task="${SNOW_TASK}"]`)!.click());
    await settle();
    expect(flowSeqs()).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13]);
  });

  it("오래전에 끝난 작업은 처음 한 번만 묻는다(마지막 기록의 시각이 지났다)", async () => {
    const done = new FakeServer("done");
    done.events.set(SNOW_TASK, done.events.get(SNOW_TASK)!.map((event) => ({ ...event, at: "2026-12-01T09:00:00+09:00" })));
    await mount(done);
    await act(async () => $(`[data-task="${SNOW_TASK}"]`)!.click());
    await settle();
    const first = eventRequests();
    expect(first).toBe(1);
    await tick(10000);
    await settle();
    expect(eventRequests()).toBe(first);
  });
});

describe("리뷰: 고르지 않은 채 위로 올려 읽는 중", () => {
  it("맨 아래를 떠나 위로 올리면 보던 작업을 고른 것으로 두어, 다음 작업이 돌아도 읽던 흐름이 바뀌지 않는다", async () => {
    await mount(new FakeServer("running"));
    const scroll = $(".wf-flow-scroll")!;
    scroll.scrollTop = 100;
    await act(async () => scroll.dispatchEvent(new Event("scroll")));
    server.setTask(SNOW_TASK, "done");
    server.setTask(36, "running");
    await tick(5100);
    await settle();
    expect(selected()).toBe(String(SNOW_TASK));
    expect($(".wf-flow-head .wf-kanji")?.textContent).toBe("雪");
  });

  it("맨 아래에 붙어 있으면 그대로 다음에 도는 작업으로 따라간다", async () => {
    await mount(new FakeServer("running"));
    server.setTask(SNOW_TASK, "done");
    server.setTask(36, "running");
    await tick(5100);
    await settle();
    expect(selected()).toBe("36");
  });

  it("휴대폰에서 이전 기록을 펼쳐 읽으면 그 작업을 고른 것으로 둔다", async () => {
    media("phone");
    await mount(new FakeServer("running"));
    await act(async () => $(".wf-more")!.click());
    await settle();
    server.setTask(SNOW_TASK, "done");
    server.setTask(36, "running");
    await tick(5100);
    await settle();
    expect(selected()).toBe(String(SNOW_TASK));
  });
});

describe("리뷰: 기록이 없는 작업", () => {
  it("흐름 기록 전에 돈 작업(시도의 기록이 없고 호출 수만 있다)은 그 까닭을 보인다", async () => {
    const old = new FakeServer("done");
    old.events.set(SNOW_TASK, []);
    old.attempts.set(SNOW_TASK, null);
    await mount(old);
    await act(async () => $(`[data-task="${SNOW_TASK}"]`)!.click());
    await settle();
    expect($(".wf-flow .wf-empty")?.textContent).toBe("흐름 기록을 남기기 전에 돈 작업이라 기록이 없습니다.");
  });

  it("기록을 가진 뒤에 404가 되어도 까닭을 보이고 생각 중 표시를 거둔다", async () => {
    const gone = new FakeServer("running");
    await mount(gone);
    expect($(".wf-thinking")).not.toBeNull();
    gone.missingTasks.add(SNOW_TASK);
    await tick(2100);
    await settle();
    const first = eventRequests();
    await tick(10000);
    await settle();
    expect(eventRequests()).toBe(first);
    expect($(".wf-flow .wf-empty")?.textContent).toBe("기록을 찾지 못했습니다(없다). 다시 묻지 않습니다.");
    expect($(".wf-thinking")).toBeNull();
    expect(flowSeqs()).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9]);
  });

  it("흐름 요청이 404면 다시 묻지 않고 까닭을 보인다", async () => {
    const gone = new FakeServer("running");
    gone.missingTasks.add(SNOW_TASK);
    await mount(gone);
    const first = eventRequests();
    await tick(10000);
    await settle();
    expect(eventRequests()).toBe(first);
    expect($(".wf-flow .wf-empty")?.textContent).toBe("기록을 찾지 못했습니다(없다). 다시 묻지 않습니다.");
  });
});
