import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { KanjiDetail as KanjiData } from "../api/types";
import { AppProvider } from "../state/app";
import { KanjiHeading } from "./KanjiDetail";

const idle = { meaning: false, readings: false };

const kanji = (extra: Partial<KanjiData> = {}): KanjiData => ({
  char: "叩", status: "임시", book_id: null, meaning: "두드릴 고", needs_review: false, review_note: null, fixes: [],
  on: [], kun: [], readings_filled_by: null, processing: idle, word_count: 1, groups: [], same_on: [], radical: null,
  similar: [], same_part: [], same_sound: [],
  ...extra,
});

function render(data: KanjiData) {
  return renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}><AppProvider>
    <KanjiHeading data={data} />
  </AppProvider></QueryClientProvider>);
}

// 명세 "v3 한자 상세" 빈 값 · 오류: 카드가 있든 없든 같은 모양이다. 점선, "임시", 출처의 꼬리표, 옮겨 적으라는 안내가 없다.
describe("한자 상세의 한자 정보", () => {
  it("카드가 없는 한자도 카드가 있는 한자와 같은 모양이다", () => {
    const readings = { on: ["せつ"], kun: [{ surface: "雪", reading: "ゆき" }] };
    const without = render(kanji({ char: "雪", meaning: "눈 설", status: "임시", readings_filled_by: "에이전트", ...readings }));
    const card = render(kanji({ char: "雪", meaning: "눈 설", status: "등록", readings_filled_by: null, ...readings }));
    expect(without).toBe(card);
    expect(without).toContain('<header class="kanji-heading">');
    for (const gone of ["provisional", "임시", "small-tag", "에이전트가 채운", "상용한자표", "옮겨 적", "카드가 없는"]) {
      expect(without).not.toContain(gone);
    }
    expect(without).toContain("せつ");
    expect(without).toContain("ゆき");
  });

  it("책 번호는 있을 때만 보인다", () => {
    expect(render(kanji({ status: "등록", book_id: "0412" }))).toContain('<span class="kanji-id">ID 0412</span>');
    expect(render(kanji({ status: "등록", book_id: null }))).not.toContain("kanji-id");
  });

  it("빈 칸은 그 칸의 작업이 대기나 진행 중일 때만 처리 중이다", () => {
    const empty = { meaning: null, on: [], kun: [] };
    const quiet = render(kanji(empty));
    expect(quiet).not.toContain("처리 중");
    expect(quiet).not.toContain("kanji-meaning");
    expect(quiet).not.toContain("readings");

    const meaning = render(kanji({ ...empty, processing: { meaning: true, readings: false } }));
    expect(meaning).toContain('<p class="kanji-meaning">처리 중</p>');
    expect(meaning).not.toContain("음훈 처리 중");

    const readings = render(kanji({ ...empty, meaning: "누를 압", processing: { meaning: false, readings: true } }));
    expect(readings).toContain('<p class="kanji-meaning">누를 압</p>');
    expect(readings).toContain('<p class="readings-pending">음훈 처리 중</p>');

    // 값이 있으면 작업 중이어도 값을 보인다.
    const filled = render(kanji({ meaning: "두드릴 고", on: ["こう"], processing: { meaning: true, readings: true } }));
    expect(filled).not.toContain("처리 중");
  });
});
