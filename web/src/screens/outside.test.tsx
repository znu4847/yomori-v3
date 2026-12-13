import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { OutsideWord, WordDetail as WordData } from "../api/types";
import { AppProvider } from "../state/app";
import { ReadOnlyFrame } from "../state/readOnly";
import { WordDetail } from "./WordDetail";

// 단어장에 없는 비슷한 말·반대말(명세 "화면/v3 단어 상세")

const word: WordData = {
  id: 7, surface: "入口", reading: "いりぐち", pos: "명사", source: "책", source_memo: null,
  glosses: [{ gloss: "입구", written_by: "옮겨 적음" }], needs_review: false, review_note: null, fixes: [],
  processing: null, pattern: null, examples: [], similar: [], kanji: [], other_readings: [], same_reading: [],
  relations: { 동의: [], 유의: [], 반의: [] }, outside: { similar: [], opposite: [] },
};

const row = (id: number, surface: string, reading: string, kind: OutsideWord["kind"], more: Partial<OutsideWord> = {}) =>
  ({ id, surface, reading, kind, source: "에이전트", importing: false, can_import: true, ...more }) as OutsideWord;

function renderWord(data: WordData, readOnly = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  client.setQueryData(["words", "detail", data.id], data);
  return renderToStaticMarkup(<QueryClientProvider client={client}><ReadOnlyFrame readOnly={readOnly}><AppProvider>
    <WordDetail item={{ kind: "word", key: data.id, label: data.surface, parent: null, via: null, via_text: null, children: [] }}
      nodeId="n1" canOpen={() => true} />
  </AppProvider></ReadOnlyFrame></QueryClientProvider>);
}

const withRows: WordData = {
  ...word,
  outside: {
    similar: [row(1, "玄関", "げんかん", "유의"), row(2, "ドア", "ドア", "동의", { can_import: false }),
      row(4, "門", "もん", "참조", { source: "사전" })],
    opposite: [row(3, "出口", "でぐち", "반의", { importing: true, source: "사전" })],
  },
};

describe("단어장에 없는 말", () => {
  it("없으면 영역을 두지 않는다", () => {
    const html = renderWord(word);
    expect(html).not.toContain("단어장에 없는");
    expect(html).not.toContain("단어장에 넣기");
  });

  it("비슷한 말과 반대말을 나눠 표기, 읽기, 종류, 낸 곳을 보인다", () => {
    const html = renderWord(withRows);
    expect(html).toContain("단어장에 없는 비슷한 말");
    expect(html).toContain("단어장에 없는 반대말");
    expect(html.indexOf("玄関")).toBeGreaterThan(html.indexOf("단어장에 없는 비슷한 말"));
    expect(html.indexOf("出口")).toBeGreaterThan(html.indexOf("단어장에 없는 반대말"));
    for (const text of ["げんかん", "유의", "반의", "에이전트", "사전"]) expect(html).toContain(text);
    // 사전의 참조는 종류를 참조로 보이고 비슷한 말 쪽에 둔다
    expect(html.indexOf("참조")).toBeGreaterThan(html.indexOf("門"));
    expect(html.indexOf("門")).toBeLessThan(html.indexOf("단어장에 없는 반대말"));
    // 표기와 읽기가 같은 가나 단어는 읽기를 한 번만 보인다
    expect(html.split("ドア").length - 1).toBe(1);
  });

  it("넣을 수 있는 줄에 단어장에 넣기, 넣는 중인 줄에 넣는 중, 한자가 없는 표기에는 단추가 없다", () => {
    const html = renderWord(withRows);
    expect(html.split("단어장에 넣기").length - 1).toBe(2);
    expect(html).toContain("넣는 중");
    const doorRow = html.slice(html.indexOf("ドア"), html.indexOf("</li>", html.indexOf("ドア")));
    expect(doorRow).not.toContain("<button");
  });

  it("공개 데모(읽기 전용)는 줄을 보이지만 단어장에 넣기는 없다", () => {
    const html = renderWord(withRows, true);
    expect(html).toContain("玄関");
    expect(html).not.toContain("단어장에 넣기");
    expect(html).not.toContain("넣는 중");
  });
});
