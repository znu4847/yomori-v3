import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { KanjiDetail as KanjiData } from "../api/types";
import { AppProvider } from "../state/app";
import { KanjiHeading } from "./KanjiDetail";

const kanji = (extra: Partial<KanjiData> = {}): KanjiData => ({
  char: "叩", status: "임시", book_id: null, meaning: "두드릴 고", needs_review: false, review_note: null, fixes: [],
  on: [], kun: [], readings_filled_by: null, word_count: 1, groups: [], same_on: [], radical: null, similar: [], same_part: [], same_sound: [], memos: [],
  ...extra,
});

function render(data: KanjiData) {
  return renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}><AppProvider>
    <KanjiHeading data={data} />
  </AppProvider></QueryClientProvider>);
}

const tags = (html: string) => html.match(/small-tag">([^<]+)/g)?.map((tag) => tag.replace(/.*>/, ""));

describe("한자 상세의 한자 정보", () => {
  it("임시 한자에 채운 음훈과 출처의 표시를 보여 준다", () => {
    const html = render(kanji({ on: ["こう"], kun: [{ surface: "叩く", reading: "たたく" }], readings_filled_by: "에이전트" }));
    expect(tags(html)).toEqual(["임시", "에이전트가 채운 뜻", "에이전트가 채운 음훈"]);
    expect(html).toContain("こう");
    expect(html).toContain("たたく");
    // 임시 표시와 점선은 그대로다.
    expect(html).toContain("kanji-heading provisional");
    expect(html).toContain("에이전트가 한자 사전에서 고른 것이다");

    const table = render(kanji({ char: "学", on: ["がく"], kun: [{ surface: "学ぶ", reading: "まなぶ" }], readings_filled_by: "사전" }));
    expect(tags(table)).toEqual(["임시", "에이전트가 채운 뜻", "상용한자표에서 채운 음훈"]);
    expect(table).toContain("상용한자표에서 옮긴 것이다");
  });

  it("음훈이 없는 임시 한자는 전과 같다", () => {
    const html = render(kanji());
    expect(tags(html)).toEqual(["임시", "에이전트가 채운 뜻"]);
    expect(html).not.toContain("에이전트가 채운 음훈");
    expect(html).toContain("음과 훈은 책에서 옮겨 적으면 채워진다");
  });
});
