// @vitest-environment jsdom
// 워크플로 탭 머리의 형식 판별 칩(jev)과 한자 없는 항목의 제외 한 줄, 넣기 목록의 제외 수, 새로 넣기의 안내 문구
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ImportItem } from "../../../api/admin";
import { cellText } from "../importList";
import { KANJI_ONLY } from "../newImport";
import { FAKE_RUN, FakeServer, SERVER_MODES, serverModes } from "./fake";
import { chipText, decidedText, excludedText, routeText } from "./FormatHead";
import { forgetWorkflowMemory, WorkflowTab } from "./WorkflowTab";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const PROBS = { kanji_card: 0.01, vocab: 0.97, expression: 0.015, not_study: 0.005 };
const FIVE = { count: 2, surfaces: ["とっくに", "うっかり"], items: 5, kept: 3 };

describe("글", () => {
  it("칩은 고른 형식과 그 확률, jev가 답하지 않았으면 사람이 고른 것", () => {
    expect(chipText({ format: "kanji_card", probabilities: { ...PROBS, kanji_card: 0.98 } })).toBe("jev · 한자 카드 0.98");
    expect(chipText({ format: "vocab", probabilities: PROBS })).toBe("jev · 어휘 0.97");
    expect(chipText({ format: "vocab", probabilities: null })).toBe("jev 답 없음 · 사람이 고름");
    // 에이전트로 넣은 것은 칩 옆에 정해진 워크플로를 보인다. jev가 한 일은 형식 판별이고 워크플로는 그 형식에 정해진 것이다
    expect(chipText({ format: "vocab", probabilities: PROBS, mode: "C" }, serverModes())).toBe("jev · 어휘 0.97 → 에이전트 주도 · 단어");
    // 이름표를 받기 전에는 코드 그대로다
    expect(chipText({ format: "vocab", probabilities: PROBS, mode: "C" })).toBe("jev · 어휘 0.97 → C");
    expect(chipText({ format: "kanji_card", probabilities: { ...PROBS, kanji_card: 0.98 }, mode: "B" }, serverModes()))
      .toBe("jev · 한자 카드 0.98 → 에이전트 주도 · 카드");
    expect(chipText({ format: "expression", probabilities: null, mode: "C" }, serverModes())).toBe("jev 답 없음 · 사람이 고름 → 에이전트 주도 · 단어");
    // 워크플로 방식(v2, A)에는 정해진 워크플로 이름이 붙지 않는다
    expect(chipText({ format: "vocab", probabilities: PROBS, mode: "v2" })).toBe("jev · 어휘 0.97");
    expect(chipText({ format: "vocab", probabilities: PROBS, mode: "A" })).toBe("jev · 어휘 0.97");
    // 노트 폴더의 넣기는 형식이 없어 칩이 없다
    expect(chipText({ format: null, probabilities: null })).toBeNull();
  });

  it("누가 정했는지와 선", () => {
    expect(decidedText({ format_decided_by: "auto", format_threshold: 0.8 })).toBe("선 0.80 · 선을 넘어 자동으로 정함");
    expect(decidedText({ format_decided_by: "person", format_threshold: 0.8 })).toBe("선 0.80 · 넘은 것이 없어 사람이 고름");
    expect(decidedText({ format_decided_by: "person", format_threshold: null })).toBe("선 없음 · 사람이 고름");
    expect(decidedText({ format_decided_by: null, format_threshold: null })).toBe("선 없음 · 누가 정했는지 기록 없음");
  });

  it("제외 한 줄은 뺀 것이 있을 때만", () => {
    expect(excludedText({ format: "vocab", excluded: FIVE })).toBe("5개 중 3개 처리 대상 · 가나 단어 2개 제외");
    expect(excludedText({ format: "expression", excluded: { count: 1, surfaces: ["〜しかない"], items: 2, kept: 1 } }))
      .toBe("2개 중 1개 처리 대상 · 가나 표현 1개 제외");
    expect(excludedText({ format: "vocab", excluded: { count: 0, surfaces: [], items: 3, kept: 3 } })).toBeNull();
    expect(excludedText({ format: "vocab", excluded: null })).toBeNull();
  });

  it("간 길 한 줄: 형식을 누가 정했나와, 표가 고른 에이전트의 작업 수", () => {
    const words = { agents: [{ kind: "kanji_agent", count: 24 }, { kind: "word_agent", count: 4 }] };
    const run = { format: "vocab", format_decided_by: "auto", route: words } as const;
    expect(routeText(run)).toBe("jev가 어휘로 판별 → 한자 에이전트 24, 단어 에이전트 4");
    // 선을 넘지 못해 사람이 형식을 골라도 같은 표를 따른다
    expect(routeText({ ...run, format: "expression", format_decided_by: "person" }))
      .toBe("사람이 표현으로 고름 → 한자 에이전트 24, 단어 에이전트 4");
    const cards = { agents: [{ kind: "kanji_agent", count: 2 }, { kind: "card_agent", count: 7 }] };
    expect(routeText({ ...run, format: "kanji_card", route: cards })).toBe("jev가 한자 카드로 판별 → 한자 에이전트 2, 카드 에이전트 7");
    // 작업을 올리기 전(줄에서 기다림)이거나 올리지 못하고 끝난 넣기는 수가 없다. 0으로 적지 않는다
    const waiting = { agents: [{ kind: "kanji_agent", count: null }, { kind: "word_agent", count: null }] };
    expect(routeText({ ...run, route: waiting })).toBe("jev가 어휘로 판별 → 한자 에이전트, 단어 에이전트");
    // 노트 폴더의 넣기는 형식이 섞여 있다. 항목마다 같은 표를 따른다
    const mixed = { agents: [{ kind: "kanji_agent", count: 3 }, { kind: "card_agent", count: 2 }, { kind: "word_agent", count: 1 }] };
    expect(routeText({ format: null, format_decided_by: null, route: { ...mixed, plain: [] } }))
      .toBe("형식이 섞인 넣기는 항목마다 → 한자 에이전트 3, 카드 에이전트 2, 단어 에이전트 1");
    // B는 한자 카드 전용이다. 섞여 온 어휘와 표현은 v2의 작업으로 간다고 적는다
    const onlyCards = { agents: [{ kind: "card_agent", count: 2 }], plain: ["vocab", "expression"] as const };
    expect(routeText({ format: null, format_decided_by: null, route: { ...onlyCards, plain: [...onlyCards.plain] } }))
      .toBe("형식이 섞인 넣기는 항목마다 → 카드 에이전트 2 · 어휘, 표현은 워크플로 작업");
    // 단어 에이전트(C)는 단어 노트 전용이다. 섞여 온 한자 카드는 워크플로(v2)의 작업으로 간다
    const onlyWords = { agents: [{ kind: "kanji_agent", count: 3 }, { kind: "word_agent", count: 1 }], plain: ["kanji_card" as const] };
    expect(routeText({ format: null, format_decided_by: null, route: onlyWords }))
      .toBe("형식이 섞인 넣기는 항목마다 → 한자 에이전트 3, 단어 에이전트 1 · 한자 카드는 워크플로 작업");
    // 에이전트가 맡지 않는 방식(v2, A)에는 줄이 없다
    expect(routeText({ ...run, route: null })).toBeNull();
    expect(routeText({ ...run, route: undefined })).toBeNull();
  });

  it("넣기 목록의 단어 수에 제외 수를 짧게 붙인다", () => {
    const item = { id: 1, note: "a.md", source: "file", format: "vocab", mode: "v2", words: 5, status: "done" } as ImportItem;
    expect(cellText({ ...item, excluded_count: 2 }, "words", 0)).toBe("5 · 제외 2");
    expect(cellText({ ...item, excluded_count: 0 }, "words", 0)).toBe("5");
    expect(cellText({ ...item, excluded_count: null }, "words", 0)).toBe("5");
  });

  it("새로 넣기의 안내 문구", () => {
    expect(KANJI_ONLY).toBe("v3에서는 표기에 한자가 들어간 단어와 표현만 등록할 수 있습니다.");
  });
});

describe("워크플로 탭 머리", () => {
  let root: Root | null = null;
  let host: HTMLDivElement;

  function media(layout: "desktop" | "phone") {
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: query.includes("max-width") ? layout === "phone" : layout === "desktop",
      addEventListener: () => {},
      removeEventListener: () => {},
    }));
  }

  async function mount(server: FakeServer) {
    vi.stubGlobal("fetch", server.fetch);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } } });
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
    await act(async () => root!.render(<QueryClientProvider client={client}><WorkflowTab runId={FAKE_RUN} /></QueryClientProvider>));
    for (let i = 0; i < 20; i += 1) await act(async () => { await vi.advanceTimersByTimeAsync(1); });
  }

  beforeEach(() => {
    vi.useFakeTimers();
    forgetWorkflowMemory();
  });

  afterEach(async () => {
    if (root) await act(async () => root!.unmount());
    root = null;
    host?.remove();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("간 길을 머리 아래에 한 줄로 보인다. 길이 없는 방식에는 없다", async () => {
    media("desktop");
    const server = new FakeServer("running");
    server.modes = SERVER_MODES;
    Object.assign(server.workflow, {
      format: "vocab", mode: "C", probabilities: PROBS, format_decided_by: "auto", format_threshold: 0.8,
      route: { agents: [{ kind: "kanji_agent", count: 24 }, { kind: "word_agent", count: 4 }] },
    });
    await mount(server);
    expect(host.querySelector(".wf-route")?.textContent).toBe("jev가 어휘로 판별 → 한자 에이전트 24, 단어 에이전트 4");
    // 칩 옆에는 정해진 워크플로가 있다
    expect(host.querySelector(".wf-format-chip")?.textContent).toContain("jev · 어휘 0.97 → 에이전트 주도 · 단어");
    await act(async () => root!.unmount());
    root = null;
    host.remove();
    forgetWorkflowMemory();
    const plain = new FakeServer("running");
    Object.assign(plain.workflow, { mode: "v2", route: null });
    await mount(plain);
    expect(host.querySelector(".wf-route")).toBeNull();
  });

  for (const layout of ["desktop", "phone"] as const) {
    it(`칩을 누르면 네 확률과 정한 방식을 펼친다(${layout})`, async () => {
      media(layout);
      const server = new FakeServer("done");
      Object.assign(server.workflow, {
        format: "vocab", probabilities: PROBS, format_decided_by: "auto", format_threshold: 0.8, excluded: FIVE, ended: null,
      });
      await mount(server);
      const chip = host.querySelector<HTMLButtonElement>(".wf-head .wf-format-chip")!;
      expect(chip.tagName).toBe("BUTTON");
      expect(chip.textContent).toContain("jev · 어휘 0.97");
      expect(chip.getAttribute("aria-expanded")).toBe("false");
      expect(host.querySelector(".wf-format-panel")).toBeNull();
      await act(async () => chip.click());
      expect(chip.getAttribute("aria-expanded")).toBe("true");
      const probs = [...host.querySelectorAll(".wf-format-probs li")].map((row) => row.textContent);
      expect(probs).toEqual(["한자 카드0.01", "어휘0.97", "표현0.01", "아님0.01"]);
      expect(host.querySelector(".wf-format-probs .is-chosen")?.textContent).toBe("어휘0.97");
      expect(host.querySelector(".wf-format-decided")?.textContent).toBe("선 0.80 · 선을 넘어 자동으로 정함");
      // 제외 한 줄과 뺀 표기
      expect(host.querySelector(".wf-excluded")?.textContent).toBe("5개 중 3개 처리 대상 · 가나 단어 2개 제외とっくに, うっかり");
      await act(async () => chip.click());
      expect(host.querySelector(".wf-format-panel")).toBeNull();
    });
  }

  it("jev가 답하지 않았으면 누를 것 없이 사람이 고른 것을 적는다", async () => {
    media("desktop");
    const server = new FakeServer("done");
    Object.assign(server.workflow, { format: "vocab", mode: "v2", probabilities: null, format_decided_by: "person", excluded: null });
    await mount(server);
    const chip = host.querySelector(".wf-format-chip")!;
    expect(chip.tagName).toBe("SPAN");
    expect(chip.textContent).toBe("jev 답 없음 · 사람이 고름");
    expect(host.querySelector(".wf-excluded")).toBeNull();
  });

  it("전부 제외되어 끝난 넣기는 까닭을 보인다", async () => {
    media("desktop");
    const server = new FakeServer("done");
    Object.assign(server.workflow, {
      format: "vocab", probabilities: PROBS, format_decided_by: "auto", format_threshold: 0.8,
      excluded: { count: 2, surfaces: ["とっくに", "うっかり"], items: 2, kept: 0 },
      ended: "표기에 한자가 든 항목이 없어 후속 작업 없이 끝냈습니다",
    });
    server.tasks = [];
    await mount(server);
    expect(host.querySelector(".wf-excluded")?.textContent).toContain("2개 중 0개 처리 대상 · 가나 단어 2개 제외");
    expect(host.querySelector(".wf-ended")?.textContent).toBe("표기에 한자가 든 항목이 없어 후속 작업 없이 끝냈습니다");
  });
});
