// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FAKE_RUN, FakeServer, SNOW_FINAL, SNOW_TASK } from "./fake";
import type { FakeScene } from "./fake";
import { FoldParts } from "./Flow";
import { forgetWorkflowMemory, WorkflowTab } from "./WorkflowTab";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

// jsdom은 배치를 하지 않는다. 스크롤하는 칸의 높이를 정해 두고 scrollTop을 적어 둔다.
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
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

async function settle() {
  for (let i = 0; i < 20; i += 1) await tick(1);
}

async function mount(scene: FakeScene | FakeServer = "running", fresh = true) {
  server = typeof scene === "string" ? new FakeServer(scene) : scene;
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

const $ = <T extends Element = HTMLElement>(selector: string) => host.querySelector<T & HTMLElement>(selector);
const $$ = (selector: string) => [...host.querySelectorAll<HTMLElement>(selector)];
const selected = () => $(".wf-task.is-selected, .wf-strip-card.is-selected")?.dataset.task;
const flowSeqs = () => $$(".wf-flow .wf-ev").map((row) => Number(row.dataset.seq));
const afters = () => server.requests.filter((path) => path.includes(`/tasks/${SNOW_TASK}/events`))
  .map((path) => Number(new URL(path, "http://x").searchParams.get("after")));

async function click(element: Element | null) {
  expect(element).not.toBeNull();
  await act(async () => (element as HTMLElement).click());
  await settle();
}

function button(text: string | RegExp) {
  return $$("button").find((element) => (typeof text === "string" ? element.textContent === text : text.test(element.textContent ?? ""))) ?? null;
}

async function poll() {
  await tick(5100);
  await settle();
}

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

describe("작업 고르기", () => {
  it("처음에는 도는 작업을 고르고 그 기록을 보인다", async () => {
    await mount();
    expect(selected()).toBe(String(SNOW_TASK));
    expect($(".wf-count")?.textContent).toBe("3/7");
    expect(flowSeqs()).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9]);
    expect($(".wf-flow-calls")?.textContent).toBe("도구 호출 4회");
    expect($(".wf-flow .wf-badge")?.textContent).toBe("실시간");
    expect($(".wf-thinking")?.textContent).toContain("지금 생각하는 중");
    // 도는 동안에는 확정할 것을 보이지도 묻지도 않는다
    expect($(".wf-confirm")).toBeNull();
    expect(server.requests.some((path) => path.includes("/to-confirm"))).toBe(false);
  });

  it("사람이 고른 작업은 새 기록이나 상태 변화가 와도 바뀌지 않는다", async () => {
    await mount();
    await click($('[data-task="32"]'));
    expect(selected()).toBe("32");
    server.push(SNOW_TASK, { type: "result", at: null, tokens: null, call_id: "c4", text: "예문을 넣었다" });
    server.setTask(SNOW_TASK, "done");
    server.setTask(36, "running");
    await poll();
    expect(selected()).toBe("32");
    expect($(".wf-flow-head .wf-kanji")?.textContent).toBe("冷");
  });

  it("고르지 않았으면 다음에 도는 작업으로 따라간다", async () => {
    await mount();
    server.setTask(SNOW_TASK, "done");
    server.setTask(36, "running");
    await poll();
    expect(selected()).toBe("36");
  });
});

describe("기록 이어 받기", () => {
  it("after로 새 것만 받아 한 건씩 붙이고, 끊겨도 빠짐·겹침 없이 같은 자리부터 다시 묻는다", async () => {
    await mount();
    expect(afters()).toEqual([0]);
    server.push(SNOW_TASK, { type: "result", at: null, tokens: null, call_id: "c4", text: "예문을 넣었다" });
    await tick(2100);
    await settle();
    expect(afters()).toEqual([0, 9]);
    expect(flowSeqs()).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
    // 끊김: 쥔 기록을 그대로 두고 다음 간격에 같은 자리(10)부터 다시 묻는다
    server.eventFailures = 1;
    server.push(SNOW_TASK, { type: "speech", at: null, tokens: null, text: "다음 단어를 본다." });
    await tick(2100);
    await settle();
    expect(flowSeqs()).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
    await tick(2100);
    await settle();
    expect(afters().slice(-2)).toEqual([10, 10]);
    expect(flowSeqs()).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]);
  });

  it("탭을 바꿔 내려갔다 다시 와도 고른 작업과 확대가 남는다", async () => {
    await mount();
    await click($('[data-task="33"]'));
    await click(button("흐름 확대"));
    await unmount();
    await mount(server, false);
    expect($(".wf-table")).not.toBeNull();
    expect($(".wf-table-head .wf-kanji")?.textContent).toBe("蔵");
  });

  it("새로고침하면 처음부터 다시 받아 같은 기록을 한 번씩만 보인다", async () => {
    await mount();
    await unmount();
    forgetWorkflowMemory();
    const reloaded = server;
    reloaded.requests = [];
    await mount(reloaded, true);
    expect(afters()).toEqual([0]);
    expect(flowSeqs()).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9]);
  });

  it("거절 하나로 작업을 실패로 보이지 않고 거절 뒤의 다음 호출까지 잇는다", async () => {
    await mount();
    const types = $$(".wf-flow .wf-ev").map((row) => row.className.replace("wf-ev wf-ev-", ""));
    expect(types.slice(-3)).toEqual(["call", "refused", "call"]);
    expect($(".wf-ev-refused")?.textContent).toContain("읽기가 맞지 않는다");
    expect($('[data-task="35"] .wf-badge')?.textContent).toBe("도는 중");
    expect($(".wf-head .wf-badge")?.textContent).toBe("검사 중 3/7");
  });
});

describe("흐름 확대", () => {
  it("응답 상태 넷과 표의 줄", async () => {
    await mount();
    await click(button("흐름 확대"));
    expect($(".wf-tasks")).toBeNull();
    const states = $$(".wf-trow-call .wf-badge").map((badge) => badge.textContent);
    expect(states).toEqual(["결과 수신", "결과 수신", "서버 거절", "응답 대기"]);
    expect($(".wf-state-refused .wf-out")?.textContent).toBe("「昨夜の積雪で道が…」 읽기가 맞지 않는다");
    expect($(".wf-state-waiting .wf-out")?.textContent).toBe("도구 응답을 기다리는 중");
    expect($$(".wf-num").map((element) => element.textContent)).toEqual(["01", "02", "03", "04", "05", "06"]);
    expect($(".wf-trow-call .wf-arg")?.textContent).toBe("task_id35");
    expect($(".wf-band-live")?.textContent).toContain("도구 호출 4회");
    await unmount();
    forgetWorkflowMemory();
    await mount("done");
    await click($(`[data-task="${SNOW_TASK}"]`));
    await click(button("흐름 확대"));
    expect($$(".wf-trow-call .wf-badge").map((badge) => badge.textContent).at(-1)).toBe("기록 없음");
    expect($(".wf-state-missing .wf-out")?.textContent).toBe("개별 응답 기록 없음");
  });

  it("서버에 닿지 않은 호출의 결과는 서버의 말을 함께 적는다(표와 상세 창)", async () => {
    const live = new FakeServer("running");
    live.push(SNOW_TASK, {
      type: "result", at: null, tokens: null, call_id: "c4", tool: "add_example",
      text: '{"error": "validation error"}', message: "서버에 이 호출의 기록이 없습니다",
    });
    await mount(live);
    await click(button("흐름 확대"));
    expect($(".wf-trow-call:last-of-type .wf-out-note")?.textContent).toBe("서버에 이 호출의 기록이 없습니다");
    expect($$(".wf-out-note")).toHaveLength(1);
    await click($(".wf-trow-call:last-of-type .wf-trow-button"));
    expect($(".wf-box-note")?.textContent).toBe("서버에 이 호출의 기록이 없습니다");
  });

  it("펼침 단추는 확대로 치지 않고, 흐름 칸을 누르면 확대한다. 돌아오면 작업과 읽던 자리가 그대로", async () => {
    await mount();
    await click($('[data-task="35"]'));
    const fold = $<HTMLButtonElement>(".wf-ev-prompt .wf-fold");
    await click(fold);
    expect($(".wf-table")).toBeNull();
    expect($(".wf-ev-prompt .wf-ev-text")?.textContent).toBe("카드 한 장을 처음부터 끝까지 맡는다.\nread_card로 카드를 읽고 …");
    const scroll = $(".wf-flow-scroll")!;
    scroll.scrollTop = 120;
    await act(async () => scroll.dispatchEvent(new Event("scroll")));
    await click($(".wf-ev-speech"));
    expect($(".wf-table")).not.toBeNull();
    await click(button("작업 목록 보기"));
    expect($(".wf-table")).toBeNull();
    expect(selected()).toBe("35");
    expect($(".wf-flow-scroll")!.scrollTop).toBe(120);
    expect($(".wf-ev-prompt .wf-fold")?.getAttribute("aria-expanded")).toBe("true");
  });

  it("태블릿에는 확대가 없고 호출 줄이 상세 창을 연다", async () => {
    media("tablet");
    await mount();
    expect(button("흐름 확대")).toBeNull();
    expect($(".wf-hints")).not.toBeNull();
    await click($('.wf-ev-open[data-call-seq="5"]'));
    expect($('[role="dialog"] h2')?.textContent).toContain("propose_fix");
  });
});

describe("호출 상세 창", () => {
  it("열고 Esc로 닫으면 초점이 그 줄로 돌아간다. 상태마다 다른 안내", async () => {
    await mount();
    await click(button("흐름 확대"));
    await click($('.wf-trow-button[data-call-seq="7"]'));
    const dialog = $('[role="dialog"]')!;
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    expect(dialog.textContent).toContain("#15 0364~0370.md");
    expect(dialog.textContent).toContain("card_agent · 雪");
    expect(dialog.querySelector(".wf-box-error")?.textContent).toBe("서버 거절 사유「昨夜の積雪で道が…」 읽기가 맞지 않는다");
    expect(dialog.querySelector(".wf-raw")?.textContent).toBe('check_examples {"word": "積雪", "examples": ["昨夜の積雪で道が…", "積雪が一メートルを超えた"]}');
    expect(dialog.querySelector(".wf-dialog-next")?.textContent).toBe("이후 같은 단어로 add_example 호출이 이어졌습니다.");
    expect(document.activeElement?.textContent).toBe("닫기");
    // 기록을 받아 다시 그려도 초점이 그대로다
    await poll();
    expect(document.activeElement?.textContent).toBe("닫기");
    await act(async () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" })));
    await settle();
    expect($('[role="dialog"]')).toBeNull();
    expect((document.activeElement as HTMLElement).dataset.callSeq).toBe("7");

    await click($('.wf-trow-button[data-call-seq="9"]'));
    expect($(".wf-box-running")?.textContent).toBe("출력도구 응답을 기다리는 중");
    // 기다리던 응답이 오면 창도 결과 수신으로 바뀐다
    server.push(SNOW_TASK, { type: "result", at: "2026-12-13T10:20:30", tokens: 120, call_id: "c4", text: "예문 #7을 넣었다" });
    await tick(2100);
    await settle();
    expect($('[role="dialog"] .wf-badge')?.textContent).toBe("결과 수신");
    expect($(".wf-box-done")?.textContent).toBe("출력예문 #7을 넣었다");
    await click(button("닫기"));
    expect((document.activeElement as HTMLElement).dataset.callSeq).toBe("9");
  });

  it("작업이 끝났는데 결과가 없으면 기록 없음과 마지막 답", async () => {
    await mount("done");
    await click($(`[data-task="${SNOW_TASK}"]`));
    await click(button("흐름 확대"));
    await click($('.wf-trow-button[data-call-seq="9"]'));
    expect($('[role="dialog"]')?.textContent).toContain("개별 응답 기록 없음");
    expect($(".wf-dialog-final")?.textContent).toContain(SNOW_FINAL.text!);
  });
});

describe("읽던 자리 지키기", () => {
  it("맨 아래에 붙어 있으면 따라 내려가고, 위로 올려 읽으면 자리를 두고 새 기록 수만 알린다", async () => {
    await mount();
    const scroll = $(".wf-flow-scroll")!;
    expect(scroll.scrollTop).toBe(600);
    server.push(SNOW_TASK, { type: "result", at: null, tokens: null, call_id: "c4", text: "예문을 넣었다" });
    await tick(2100);
    await settle();
    expect(scroll.scrollTop).toBe(600);
    expect($(".wf-unseen")).toBeNull();

    scroll.scrollTop = 100;
    await act(async () => scroll.dispatchEvent(new Event("scroll")));
    server.push(SNOW_TASK, { type: "speech", at: null, tokens: null, text: "다음 단어를 본다." });
    await tick(2100);
    await settle();
    expect(scroll.scrollTop).toBe(100);
    expect($(".wf-unseen")?.textContent).toBe("새 기록 1개 ↓");
    await click($(".wf-unseen"));
    expect(scroll.scrollTop).toBe(600);
    expect($(".wf-unseen")).toBeNull();
  });

  it("지시문이나 결과를 펼친 중이면 맨 아래여도 따라가지 않는다", async () => {
    await mount();
    await click($(".wf-ev-result .wf-fold"));
    const scroll = $(".wf-flow-scroll")!;
    scroll.scrollTop = 600;
    await act(async () => scroll.dispatchEvent(new Event("scroll")));
    scroll.scrollTop = 580;
    server.push(SNOW_TASK, { type: "speech", at: null, tokens: null, text: "다음 단어를 본다." });
    await tick(2100);
    await settle();
    expect(scroll.scrollTop).toBe(580);
    expect($(".wf-unseen")?.textContent).toBe("새 기록 1개 ↓");
    // 펼친 것을 접으면 맨 아래로 내려가 새 기록을 보이고 표시를 지운다
    await click($(".wf-ev-result .wf-fold"));
    expect(scroll.scrollTop).toBe(600);
    expect($(".wf-unseen")).toBeNull();
  });
});

describe("넣기 바꾸기", () => {
  it("runId가 바뀌면 고른 작업을 그 넣기의 것으로 새로 고른다", async () => {
    await mount();
    await click($('[data-task="32"]'));
    const other = new FakeServer("running");
    other.workflow.id = 16;
    other.tasks = other.tasks.map((task) => ({ ...task, id: task.id + 100 }));
    other.events.set(SNOW_TASK + 100, other.events.get(SNOW_TASK)!);
    other.tasks[3].status = "running";
    vi.stubGlobal("fetch", other.fetch);
    server = other;
    await act(async () => root!.render(<QueryClientProvider client={client}><WorkflowTab runId={16} /></QueryClientProvider>));
    await settle();
    expect(selected()).toBe(String(SNOW_TASK + 100));
    expect($(".wf-title")?.textContent).toBe("#16 0364~0370.md");
  });

  it("고르지 않은 채 확대했다 돌아오면 보던 작업을 고른 것으로 둔다", async () => {
    await mount();
    await click(button("흐름 확대"));
    await click(button("작업 목록 보기"));
    server.setTask(SNOW_TASK, "done");
    server.setTask(36, "running");
    await poll();
    expect(selected()).toBe(String(SNOW_TASK));
  });

  it("보지 않는 사이에 끝난 작업은 작업 목록의 상태를 따른다", async () => {
    await mount();
    await click($('[data-task="32"]'));
    server.setTask(SNOW_TASK, "done");
    await poll();
    await click($(`[data-task="${SNOW_TASK}"]`));
    expect($(".wf-flow .wf-badge")?.textContent).toBe("완료 로그");
  });
});

describe("서버의 상태", () => {
  it("워크플로가 끝나면 작업 목록을 한 번 더 받아 마지막 상태를 맞춘다", async () => {
    await mount();
    const tasks = () => server.requests.filter((path) => path.endsWith("/tasks")).length;
    server.workflow.status = "done";
    server.tasks.forEach((task) => server.setTask(task.id, "done"));
    await poll();
    const before = tasks();
    await settle();
    expect($('[data-task="38"] .wf-badge')?.textContent).toBe("끝남");
    // 끝난 뒤로는 더 묻지 않는다
    await poll();
    expect(tasks()).toBe(before);
  });

  it("오류로 멈추면 까닭을 적고 읽기를 멈춘 단계로 보인다(수가 없는 단계는 수를 적지 않는다)", async () => {
    media("tablet");
    const errored = new FakeServer("running");
    Object.assign(errored.workflow, {
      mode: "v2", status: "error", error: "넣기가 끝나지 않고 멈췄습니다", elapsed_s: null, tokens: null,
      steps: errored.workflow.steps.map((step) => ({
        ...step, state: step.key === "read" ? "current" : "todo", done: null, total: null,
      })),
    });
    errored.tasks = [];
    await mount(errored);
    expect($(".wf-head .wf-badge")?.textContent).toBe("오류");
    expect($(".wf-error")?.textContent).toBe("오류 · 넣기가 끝나지 않고 멈췄습니다");
    expect($(".wf-step-stopped .wf-step-label")?.textContent).toBe("읽기");
    expect($(".wf-step-count")).toBeNull();
    expect($(".wf-summary")?.textContent).toContain("고칠 후보 –");
  });

  it("방식 A와 v2의 작업은 대상이 글이라 상자를 글 폭으로 둔다", async () => {
    const vocab = new FakeServer("running");
    vocab.tasks = vocab.tasks.map((task) => ({ ...task, kind: "check_words", target: "積雪 외 5" }));
    await mount(vocab);
    expect($(".wf-task .wf-kanji")?.className).toContain("is-text");
    expect($(".wf-tasks-group")).toBeNull();
  });

  it("방식 C의 어휘 노트: 한자 에이전트는 한자 한 글자, 단어 에이전트는 묶음의 첫 단어 外 n으로 한 줄씩 보인다", async () => {
    const words = new FakeServer("running");
    const [first, second, third] = words.tasks;
    words.tasks = [
      { ...first, kind: "kanji_agent", target: "乾" },
      { ...second, kind: "kanji_agent", target: "停" },
      { ...third, kind: "word_agent", target: "快晴 外 4" },
    ];
    await mount(words);
    const rows = [...document.querySelectorAll(".wf-task")];
    expect(rows.map((row) => row.querySelector(".wf-task-kind")?.textContent)).toEqual(["kanji_agent", "kanji_agent", "word_agent"]);
    expect(rows.map((row) => row.querySelector(".wf-kanji")?.textContent)).toEqual(["乾", "停", "快晴 外 4"]);
    // 한자 한 글자는 한자 상자, 묶음의 이름은 글 폭의 상자다
    expect(rows.map((row) => row.querySelector(".wf-kanji")?.className.includes("is-text"))).toEqual([false, false, true]);
    // 종류가 섞인 목록에는 머리의 묶음 이름을 적지 않는다
    expect($(".wf-tasks-group")).toBeNull();
    words.tasks = words.tasks.slice(0, 2);
    await mount(words);
    expect($(".wf-tasks-group")?.textContent).toBe("한자별");
  });
});

describe("완료 로그", () => {
  it("같은 기록에 마지막 답, 결과 요약은 워크플로 전체의 수이고 모르면 –", async () => {
    await mount("done");
    await click($(`[data-task="${SNOW_TASK}"]`));
    expect($(".wf-head .wf-badge")?.textContent).toBe("끝남");
    expect($(".wf-count")?.textContent).toBe("7/7");
    expect($(".wf-flow .wf-badge")?.textContent).toBe("완료 로그");
    expect($(".wf-ev-final")?.textContent).toContain("마지막 답");
    expect($(".wf-thinking")).toBeNull();
    expect($(".wf-summary")?.textContent).toBe("결과 요약고칠 후보 1개넣은 단어 –예문 18개관련어 –");
    // 끝난 넣기에는 결과 요약 아래에 확정할 것이 있다(도는 동안에는 없다: "진행 중" 시험들)
    expect($(".wf-summary + .wf-confirm h3")?.textContent).toBe("확정할 것");
    expect(server.requests.some((path) => path.includes(`/imports/${FAKE_RUN}/to-confirm`))).toBe(true);
    expect($(".wf-head .wf-meta")?.textContent).toBe("한자 카드에이전트 주도 · 카드gpt-5.6-luna19분 전 시작19분38만 토큰");
    // 방식은 서버의 이름표로 적고, 한 줄 설명은 머리 아래와 마우스를 올린 때에 있다
    expect($(".wf-mode-about")?.textContent).toBe("에이전트 주도 · 카드 · 책에서 옮긴 한자 카드 한 장을 에이전트 하나가 맡습니다. 차례와 도구는 에이전트가 정합니다");
    expect(($$(".wf-head .wf-meta li") as HTMLElement[]).find((li) => li.textContent === "에이전트 주도 · 카드")?.title).toContain("에이전트 하나가 맡습니다");
    // 데스크톱은 요약이 단계 줄(B는 에이전트가 한 일)의 자리에 들고, 확대하면 돌아온다. 토큰 줄은 늘 있다
    expect($(".wf-work")).toBeNull();
    expect($(".wf-tokens")).not.toBeNull();
    await click(button("흐름 확대"));
    expect($(".wf-work")).not.toBeNull();
    expect($(".wf-steps")).toBeNull();
    expect($(".wf-band-final")?.textContent).toContain(SNOW_FINAL.text!);
  });

  it("끝난 작업은 기록을 더 묻지 않는다", async () => {
    await mount("done");
    await click($(`[data-task="${SNOW_TASK}"]`));
    const before = afters().length;
    await tick(10000);
    await settle();
    expect(afters().length).toBe(before);
  });

  it("끝난 작업의 기록이 한 번에 다 오지 않으면 next로 이어 받아 모두 보인다", async () => {
    const done = new FakeServer("done");
    const many = Array.from({ length: 640 }, (_, index) => ({ type: "speech" as const, at: null, tokens: null, text: `말 ${index}` }));
    done.events.set(SNOW_TASK, []);
    done.push(SNOW_TASK, ...many);
    await mount(done);
    await click($(`[data-task="${SNOW_TASK}"]`));
    expect(afters()).toEqual([0, 500]);
    expect($$(".wf-flow .wf-ev")).toHaveLength(640);
    // 여러 쪽에 걸친 처음 받기는 변화로 치지 않아, 끝난 넣기의 끝난 작업은 더 묻지 않는다
    await tick(10000);
    await settle();
    expect(afters()).toEqual([0, 500]);
  });
});

describe("좁은 화면", () => {
  it("한자 단추로 작업을 고르고, 최근 기록 셋 위에 이전 기록을 접는다", async () => {
    media("phone");
    await mount();
    expect($(".wf-tasks")).toBeNull();
    expect(button("흐름 확대")).toBeNull();
    expect(selected()).toBe(String(SNOW_TASK));
    expect($(".wf-strip-now")?.textContent).toBe("雪 도는 중도구 4회– 토큰–분");
    expect(flowSeqs()).toEqual([7, 8, 9]);
    await click(button("이전 기록 6개 보기 ›"));
    expect(flowSeqs()).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9]);
    await click(button("이전 기록 접기"));
    expect(flowSeqs()).toEqual([7, 8, 9]);
    await click($('.wf-strip-card[data-task="32"]'));
    expect(selected()).toBe("32");
    expect($(".wf-strip-now")?.textContent).toContain("冷 끝남");
    await click($('.wf-strip-card[data-task="35"]'));
    await click($('.wf-ev-open[data-call-seq="9"]'));
    expect($('[role="dialog"]')?.textContent).toContain("응답 대기");
    // 창을 연 사이에 기록이 셋 넘게 붙어 그 줄이 최근 셋 밖으로 밀리면 초점은 흐름 칸으로 간다
    for (const text of ["一", "二", "三"]) server.push(SNOW_TASK, { type: "speech", at: null, tokens: null, text });
    await tick(2100);
    await settle();
    await click(button("닫기"));
    expect(document.activeElement?.classList.contains("wf-flow-phone")).toBe(true);
  });
});

// 지금 서버의 모양: 줄마다 모델 응답의 차례(response)가 있고 토큰은 그 응답의 첫 줄에만 있다
function groupedServer(scene: FakeScene = "running") {
  const grouped = new FakeServer(scene);
  grouped.events.set(SNOW_TASK, []);
  grouped.push(SNOW_TASK,
    { type: "prompt", at: null, tokens: null, text: "카드 한 장을 맡는다" },
    { type: "call", at: null, tokens: 5215, call_id: "c1", tool: "read_card", arguments: {}, response: 1 },
    { type: "result", at: null, tokens: null, call_id: "c1", text: "雪", response: 1 },
    { type: "speech", at: null, tokens: 5798, text: "예문을 검사한다", response: 2 },
    { type: "call", at: null, tokens: null, call_id: "c2", tool: "check_example", arguments: { word_id: 1 }, response: 2 },
    { type: "call", at: null, tokens: null, call_id: "c3", tool: "check_example", arguments: { word_id: 2 }, response: 2 },
    { type: "call", at: null, tokens: null, call_id: "c4", tool: "check_examples", arguments: {}, response: 2 },
    { type: "result", at: null, tokens: null, call_id: "c2", text: '{"passes": true, "reasons": []}', response: 2 },
    { type: "result", at: null, tokens: null, call_id: "c3", text: '{"passes": false, "reasons": ["읽기가 다르다"]}', response: 2 },
    { type: "refused", at: null, tokens: null, call_id: "c4", message: "그런 도구가 없다", response: 2 },
  );
  return grouped;
}

const STEP_STATES = ["끝남", "지금 단계", "남음", "없음"];

function stepText(step: HTMLElement) {
  const text = step.textContent ?? "";
  const state = STEP_STATES.find((word) => text.endsWith(word));
  return state ? text.slice(0, text.length - state.length) : text;
}

describe("에이전트가 한 일과 토큰", () => {
  it("B는 단계 줄 대신 에이전트가 한 일을, 방식을 가리지 않고 토큰 줄을 보인다", async () => {
    const b = new FakeServer("running");
    b.workflow.tokens = 76239;
    b.workflow.usage = {
      tokens: 76239, input: 1239, output: 5000, cache_read: 60000, cache_write: 10000, reasoning: 2000,
      estimated: false, cost_usd: null, unpriced_tokens: null,
    };
    await mount(b);
    expect($(".wf-steps")).toBeNull();
    expect($(".wf-work")?.textContent).toBe(
      "에이전트가 한 일확인한 단어18개고칠 후보1개읽기 종류1개관련어0개예문9개도구 호출30회 (거절 1)모델 응답11회");
    expect($(".wf-tokens")?.textContent).toBe("토큰총76,239입력1,239출력5,000캐시70,000읽기 60,000 · 쓰기 10,000");
    // 도는 중에 서버의 수가 오르면 따라 오른다
    b.workflow.work = { ...b.workflow.work!, examples: 12, calls: 34 };
    await poll();
    expect($(".wf-work")?.textContent).toContain("예문12개도구 호출34회");
  });

  it("C(단어 에이전트)는 한자 에이전트가 끝낸 한자 수도 보인다", async () => {
    const c = new FakeServer("running");
    Object.assign(c.workflow, { mode: "C", format: "vocab" });
    c.workflow.work = { ...c.workflow.work!, words_checked: 20, kanji_checked: 24 };
    await mount(c);
    expect($(".wf-steps")).toBeNull();
    expect($(".wf-work")?.textContent).toContain("확인한 단어20개확인한 한자24자고칠 후보");
  });

  it("종류별 기록이 없는 예전 넣기는 총만 보이고, v2는 누를 수 없는 진행 표시로 단계를 보인다", async () => {
    const v2 = new FakeServer("running");
    Object.assign(v2.workflow, { mode: "v2", work: null, usage: null });
    await mount(v2);
    expect($(".wf-work")).toBeNull();
    expect($$(".wf-step").map(stepText)).toEqual(["✓읽기", "2검사3/7", "3합치기", "–한자 정보없음", "5관련어", "6예문"]);
    expect($(".wf-steps button, .wf-steps a, .wf-steps [role=tab]")).toBeNull();
    expect($(".wf-tokens")?.textContent).toBe("토큰총380,000입력–출력–캐시–읽기 – · 쓰기 –");
    // 어림이 섞인 기록도 종류는 –. 총은 머리의 토큰과 같다
    v2.workflow.usage = {
      tokens: 380000, input: 100, output: 100, cache_read: 0, cache_write: 0, reasoning: 0,
      estimated: true, cost_usd: null, unpriced_tokens: null,
    };
    await poll();
    expect($(".wf-tokens")?.textContent).toBe("토큰총380,000입력–출력–캐시–읽기 – · 쓰기 –");
    // 아직 모르면 머리처럼 –
    v2.workflow.tokens = null;
    await poll();
    expect($(".wf-tokens .is-total dd")?.textContent).toBe("–");
  });
});

describe("모델 응답별 묶음", () => {
  it("묶음 머리에 응답 · 시각 · 도구 수 · 토큰을 적고, 줄마다 토큰을 적지 않는다", async () => {
    media("tablet");
    await mount(groupedServer());
    expect($$(".wf-flow .wf-resp-head").map((head) => head.textContent)).toEqual([
      "응답 1 · –:–:– · 도구 1개 · 5,215 토큰", "응답 2 · –:–:– · 도구 3개 · 5,798 토큰"]);
    // 가를 수 없는 지시문은 묶지 않고 지금처럼 시각과 토큰을 적는다
    expect($(".wf-flow .wf-ev-prompt:not(.is-grouped) .wf-tt")).not.toBeNull();
    expect($$(".wf-resp .wf-tt")).toHaveLength(0);
    // 보기/쓰기 표와 한 줄 설명. 표에 없는 도구는 이름만
    const read = $('.wf-resp[data-response="1"] .wf-ev-call');
    expect(read?.querySelector(".wf-use-read")?.textContent).toBe("보기");
    expect(read?.querySelector(".wf-tool-about")?.textContent).toBe("맡은 카드의 한자, 뜻, 적힌 단어를 꺼내 봅니다");
    const unknown = $$(".wf-resp .wf-ev-call").find((line) => line.querySelector(".wf-tool")?.textContent === "check_examples");
    expect(unknown?.querySelector(".wf-use")).toBeNull();
    expect(unknown?.querySelector(".wf-tool-about")).toBeNull();
  });

  it("한 응답에서 같은 도구를 여러 번 부르면 한 줄로 접고 누르면 편다", async () => {
    media("tablet");
    await mount(groupedServer());
    const fold = $<HTMLButtonElement>(".wf-fold-calls");
    expect(fold?.textContent).toContain("check_example× 2 · 통과 1 · 불통과 1");
    expect(fold?.getAttribute("aria-expanded")).toBe("false");
    expect($('.wf-ev-open[data-call-seq="5"]')).toBeNull();
    await click(fold);
    expect($(".wf-fold-calls")?.getAttribute("aria-expanded")).toBe("true");
    expect($$(".wf-fold-list .wf-ev-call")).toHaveLength(2);
    expect($$(".wf-fold-list .wf-ev-result")).toHaveLength(2);
    // 편 호출을 누르면 상세 창. 토큰은 그 호출의 것이 아니라 응답의 것이다
    await click($('.wf-ev-open[data-call-seq="5"]'));
    expect($('[role="dialog"] .wf-tt-inline')?.textContent).toBe("시각 –:–:– · 응답 2의 5,798 토큰");
    expect($('[role="dialog"] .wf-use-read')?.textContent).toBe("보기");
  });

  it("흐름 확대 표도 응답별로 묶고 같은 도구를 접는다", async () => {
    await mount(groupedServer());
    await click(button("흐름 확대"));
    expect($$(".wf-table .wf-resp-head").map((head) => head.textContent)).toEqual([
      "응답 1 · –:–:– · 도구 1개 · 5,215 토큰", "응답 2 · –:–:– · 도구 3개 · 5,798 토큰"]);
    expect($$(".wf-tgroup .wf-tt")).toHaveLength(0);
    const fold = $<HTMLButtonElement>(".wf-trow-fold .wf-trow-button");
    expect(fold?.textContent).toContain("통과 1 · 불통과 1");
    await click(fold);
    expect($$(".wf-trow.is-nested").map((row) => row.querySelector(".wf-num")?.textContent)).toEqual(["04.1", "04.2"]);
    expect($(".wf-trow-fold .wf-trow-button")?.getAttribute("aria-label")).toBe("check_example 2번 호출, 통과 1 · 불통과 1, 접기");
    // 작업 목록으로 돌아갔다 다시 확대해도 편 것이 남는다
    await click(button("작업 목록 보기"));
    await click(button("흐름 확대"));
    expect($$(".wf-trow.is-nested")).toHaveLength(2);
  });

  it("다시 시도한 작업은 응답 머리에 몇 번째 시도인지 적는다", async () => {
    media("tablet");
    const retried = groupedServer();
    retried.attempts.set(SNOW_TASK, 2);
    retried.push(SNOW_TASK, { type: "call", at: null, tokens: 900, call_id: "c1", tool: "read_card", arguments: {}, response: 3 });
    await mount(retried);
    expect($$(".wf-flow .wf-resp-head").map((head) => head.textContent)).toEqual([
      "응답 1 · –:–:– · 도구 1개 · 5,215 토큰", "응답 2 · –:–:– · 도구 3개 · 5,798 토큰",
      "시도 2 · 응답 3 · –:–:– · 도구 1개 · 900 토큰"]);
  });

  it("좁은 화면은 최근 항목(줄이나 응답 하나) 셋을 보이고 그 위를 접는다", async () => {
    media("phone");
    const grouped = groupedServer();
    grouped.push(SNOW_TASK, { type: "final", at: null, tokens: 300, text: "끝", response: 3 });
    await mount(grouped);
    expect($$(".wf-flow-phone .wf-resp-head").map((head) => head.textContent?.split(" · ")[0])).toEqual(["응답 1", "응답 2", "응답 3"]);
    expect(button("이전 기록 1개 보기 ›")).not.toBeNull();
  });
});

describe("접은 호출의 거절", () => {
  it("거절만 빨갛게 적고, 사이의 점은 빨갛지 않다", () => {
    const base = { at: null, tokens: null, attempt: 1 };
    const call = (seq: number) => ({ ...base, seq, type: "call" as const, call_id: `c${seq}`, tool: "add_example" });
    const html = renderToStaticMarkup(<FoldParts tool="add_example" views={[
      { call: call(1), reply: { ...base, seq: 11, type: "result", call_id: "c1", text: '{"example_id": 3, "count": 1}' }, state: "received" },
      { call: call(2), reply: { ...base, seq: 12, type: "refused", call_id: "c2", message: "이미 셋이다" }, state: "refused" },
    ]} />);
    expect(html).toBe('<span>넣음 1</span><span aria-hidden="true"> · </span><span class="wf-fold-refused">거절 1</span>');
  });
});
