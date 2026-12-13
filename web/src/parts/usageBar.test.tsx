// @vitest-environment jsdom
// 맨 위 띠(오늘 쓴 토큰 / 하루 몫, 정가, 다시 채워지는 때)와 워크플로 머리의 토큰 펼침(입력·출력·캐시와 정가)
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import type { ReactNode } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { TokenUsage, UsageToday } from "../api/usage";
import { costText } from "../api/usage";
import { FAKE_RUN, FakeServer } from "../screens/admin/workflow/fake";
import { forgetWorkflowMemory, WorkflowTab } from "../screens/admin/workflow/WorkflowTab";
import { priceNote } from "./TokenBreakdown";
import { priceText, resetText, UsageBar } from "./UsageBar";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const LUNA: TokenUsage = {
  tokens: 24_000, input: 4000, output: 2000, cache_read: 18_000, cache_write: 0, reasoning: 800,
  estimated: false, cost_usd: 0.00284, unpriced_tokens: 0,
};
const NONE: TokenUsage = { ...LUNA, tokens: 0, input: 0, output: 0, cache_read: 0, reasoning: 0, cost_usd: 0 };

function today(fields: Partial<UsageToday> = {}): UsageToday {
  return {
    ...LUNA, since: "2026-12-14T09:00:00+09:00", resets_at: "2026-12-15T09:00:00+09:00", prices: true,
    free_share: LUNA, paid: NONE,
    models: [{ ...LUNA, model: "gpt-5.6-luna", free_share: true }],
    ...fields,
  };
}

describe("글", () => {
  it("가격은 정가의 달러, 1센트 밑은 두 자리 유효숫자", () => {
    expect(costText(1.234)).toBe("$1.23");
    expect(costText(0.00284)).toBe("$0.0028");
    expect(costText(0)).toBe("$0");
    expect(costText(null)).toBe("–");
  });

  it("무료 몫 모델만 썼으면 '무료 몫'과 정가, 섞였으면 나눠, 단가표가 없으면 없다고", () => {
    expect(priceText(today())).toBe("무료 몫 · 정가 $0.0028");
    expect(priceText(today({ free_share: NONE, paid: { ...LUNA, cost_usd: 1.5 } }))).toBe("정가 $1.50");
    expect(priceText(today({ paid: { ...LUNA, cost_usd: 1.5 } }))).toBe("무료 몫 정가 $0.0028 · 그 밖 $1.50");
    expect(priceText(today({ prices: false }))).toBe("가격 – (단가표 없음)");
    expect(priceText(today({ ...NONE, free_share: NONE }))).toBe("정가 $0");
  });

  it("가격의 덧말: 단가표가 없거나, 값이 없는 모델이 있거나, 어림이면", () => {
    expect(priceNote(LUNA)).toBeNull();
    expect(priceNote({ ...LUNA, cost_usd: null, unpriced_tokens: null })).toBe("단가표가 없어 가격을 매기지 않았습니다");
    expect(priceNote({ ...LUNA, unpriced_tokens: 30 })).toBe("단가표에 없는 모델의 30 토큰은 가격에서 빠졌습니다");
  });

  it("다시 채워지는 때는 그 기기의 시각", () => {
    expect(resetText(new Date(2026, 11, 15, 9, 0).toISOString())).toBe("09:00");
    expect(resetText("모름")).toBe("–");
  });
});

describe("화면", () => {
  let root: Root | null = null;
  let host: HTMLDivElement;

  async function mount(node: ReactNode, fetcher: typeof fetch) {
    vi.stubGlobal("fetch", fetcher);
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: !query.includes("max-width"), addEventListener: () => {}, removeEventListener: () => {},
    }));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } } });
    host = document.createElement("div");
    document.body.append(host);
    root = createRoot(host);
    await act(async () => root!.render(<QueryClientProvider client={client}>{node}</QueryClientProvider>));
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

  it("띠는 오늘 쓴 양 / 하루 몫, 가격, 다시 채워지는 때를 늘 보이고 자세히를 누르면 종류와 모델을 펼친다", async () => {
    const body = today({ resets_at: new Date(2026, 11, 15, 9, 0).toISOString() });
    const fetcher = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      const json = url.endsWith("/api/usage/today") ? body : url.endsWith("/api/status") ? { token_limit: 10_000_000 } : null;
      return new Response(JSON.stringify(json), { status: json ? 200 : 404 });
    });
    await mount(<UsageBar />, fetcher as unknown as typeof fetch);
    const line = host.querySelector(".usage-bar-line")!;
    expect(line.querySelector(".usage-bar-tokens")?.textContent).toBe("오늘 2.4만 / 1000만 토큰");
    expect(line.querySelector(".usage-bar-price")?.textContent).toBe("무료 몫 · 정가 $0.0028");
    expect(line.querySelector(".usage-bar-reset")?.textContent).toBe("09:00에 다시 채워짐");
    const toggle = host.querySelector<HTMLButtonElement>(".usage-bar-toggle")!;
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(host.querySelector(".usage-bar-panel")).toBeNull();
    await act(async () => toggle.click());
    const rows = [...host.querySelectorAll(".token-breakdown-row")].map((row) => row.textContent);
    expect(rows).toEqual(["입력4,000", "캐시 읽기1.8만", "캐시 쓰기0", "출력2,000", "그중 추론800", "정가$0.0028"]);
    expect(host.querySelector(".usage-bar-models li")?.textContent).toBe("gpt-5.6-luna무료 몫2.4만 토큰$0.0028");
  });

  it("워크플로 머리의 토큰 옆 단추가 입력·출력·캐시와 정가를 펼치고, 어림이면 그렇다고 적는다", async () => {
    const server = new FakeServer("done");
    server.workflow.usage = { ...LUNA, estimated: true, tokens: 30_000 };
    await mount(<WorkflowTab runId={FAKE_RUN} />, server.fetch);
    const toggle = host.querySelector<HTMLButtonElement>(".wf-head .wf-token-toggle")!;
    expect(toggle.textContent).toBe("입력·출력·가격");
    await act(async () => toggle.click());
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    const panel = host.querySelector(".wf-token-panel")!;
    expect(panel.querySelector(".token-breakdown-row")?.textContent).toBe("입력4,000");
    expect(panel.querySelector(".token-breakdown-note")?.textContent).toContain("합계 3만");
  });

  it("usage를 주지 않는 서버면 단추가 없다", async () => {
    const server = new FakeServer("done");
    await mount(<WorkflowTab runId={FAKE_RUN} />, server.fetch);
    expect(host.querySelector(".wf-token-toggle")).toBeNull();
  });
});
