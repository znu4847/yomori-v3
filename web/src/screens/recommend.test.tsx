import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it } from "vitest";
import { menuActions, mounted } from "../registry";
import {
  closeRecommend, headline, needsPolling, openRecommend, recommendationsKey, registeredLabel, setSeeds, showReading,
} from "../state/recommend";
import type { RecommendedItem, Recommendations, Seed } from "../state/recommend";
import { RecommendHost } from "./Recommend";

function item(surface: string, reading: string, state: RecommendedItem["state"] = "new",
  intake: RecommendedItem["intake"] = null): RecommendedItem {
  return { id: surface.charCodeAt(0), surface, reading, glosses: ["뜻"], reason: "説明과 뜻이 가깝다. 까닭", state, word_id: null, intake };
}

const seeds: Seed[] = [{ kind: "word", id: 950, label: "説明" }, { kind: "category", id: 3, label: "학교" }];

function render(data?: Recommendations) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  if (data) client.setQueryData(recommendationsKey(data.seeds), data);
  return renderToStaticMarkup(<QueryClientProvider client={client}><RecommendHost /></QueryClientProvider>);
}

afterEach(() => {
  closeRecommend();
  setSeeds([]);
});

describe("추천받기", () => {
  it("메뉴의 추천과 늘 떠 있는 창을 등록한다", () => {
    expect(menuActions.추천).toBeDefined();
    expect(mounted).toContain(RecommendHost);
  });

  it("머리 줄은 수와 등록한 수, 이미 있는 수를 적는다", () => {
    expect(headline([item("解説", "かいせつ"), item("釈明", "しゃくめい")])).toBe("추천 2");
    expect(headline([item("解説", "かいせつ", "exists"), item("釈明", "しゃくめい")])).toBe("추천 2 · 이미 있는 것 1");
    expect(headline([item("解説", "かいせつ", "registered"), item("証明", "しょうめい", "exists")])).toBe("추천 2 · 1개 등록함");
  });

  it("등록한 추천은 단계가 끝날 때까지 처리 중이다", () => {
    const step = { step: "뜻 쓰기", step_index: 1 };
    expect(registeredLabel(item("解説", "かいせつ", "registered", { status: "진행 중", ...step }))).toBe("등록함 · 처리 중");
    expect(registeredLabel(item("解説", "かいせつ", "registered", { status: "끝남", ...step }))).toBe("등록함");
    expect(registeredLabel(item("解説", "かいせつ", "registered", null))).toBe("등록함");
    const done: Recommendations = { seeds, paused_until: null, rounds: [
      { id: 1, status: "done", reason: null, tokens: 4100, created_at: "", items: [item("解説", "かいせつ")] },
    ] };
    expect(needsPolling(done)).toBe(false);
    done.rounds[0].items[0] = item("解説", "かいせつ", "registered", { status: "대기", ...step });
    expect(needsPolling(done)).toBe(true);
    expect(needsPolling({ ...done, rounds: [{ ...done.rounds[0], items: [], status: "waiting" }] })).toBe(true);
  });

  it("가나만으로 된 말은 읽기를 따로 적지 않는다", () => {
    expect(showReading({ surface: "解説", reading: "かいせつ" })).toBe(true);
    expect(showReading({ surface: "うっかり", reading: "うっかり" })).toBe(false);
    expect(showReading({ surface: "ニュアンス", reading: "にゅあんす" })).toBe(false);
  });

  it("씨앗이 없으면 고르는 법을 적고, 받기 전에는 추천받기 단추를 둔다", () => {
    openRecommend();
    expect(render()).toContain("단어와 카테고리를 다섯까지 섞어 고른다");
    openRecommend(seeds[0]);
    setSeeds(seeds);
    const html = render({ seeds, rounds: [], paused_until: null });
    expect(html).toContain('<span class="seed-kind">단어</span><span lang="ja">説明</span>');
    expect(html).toContain('<button type="button" class="rec-ask">추천받기</button>');
  });

  it("받는 동안과 큐가 멈춘 동안을 가른다", () => {
    openRecommend();
    setSeeds(seeds);
    const waiting = { id: 1, status: "waiting" as const, reason: null, tokens: 0, created_at: "", items: [] };
    expect(render({ seeds, rounds: [waiting], paused_until: null })).toContain("추천을 받는 중");
    const paused = render({ seeds, rounds: [waiting], paused_until: "2026-12-01T09:00:00+09:00" });
    expect(paused).toMatch(/대기 · \d+시 이후에 이어서/);
    expect(paused).not.toContain("rec-ask");
  });

  it("받은 추천은 상태마다 단추가 다르고 아래에 더 받기가 있다", () => {
    openRecommend();
    setSeeds(seeds);
    const html = render({ seeds, paused_until: null, rounds: [{
      id: 1, status: "done", reason: null, tokens: 4100, created_at: "",
      items: [
        item("解説", "かいせつ"),
        item("釈明", "しゃくめい", "registered", { status: "진행 중", step: "뜻 쓰기", step_index: 1 }),
        item("証明", "しょうめい", "exists"),
      ],
    }] });
    expect(html).toContain("추천 3 · 1개 등록함");
    expect(html).toContain('<button type="button" class="rec-register">등록</button>');
    expect(html).toContain('<span class="rec-done">등록함 · 처리 중</span>');
    expect(html).toContain('<span class="rec-exists">이미 있다</span>');
    expect(html).toContain("다른 추천 더 받기");
    expect(html).toContain("에이전트가 골랐다 · 4,100 토큰");
    expect(html).not.toContain("rec-ask");
  });

  it("받지 못한 것은 까닭과 함께 다시 누르게 한다", () => {
    openRecommend();
    setSeeds(seeds);
    const html = render({ seeds, paused_until: null, rounds: [{
      id: 1, status: "failed", reason: "출력의 모양이 맞지 않는다", tokens: 3000, created_at: "", items: [],
    }] });
    expect(html).toContain("추천을 받지 못했다. 다시 눌러 주세요");
    expect(html).toContain("출력의 모양이 맞지 않는다");
    expect(html).toContain("rec-ask");
  });
});
