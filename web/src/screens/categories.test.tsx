import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { categoryListKey, cleanName } from "../api/categories";
import type { CategoryDetail as CategoryData, CategoryList as ListData } from "../api/categories";
import type { WordCell } from "../api/types";
import { details, hasDetail, pickers } from "../registry";
import { AppProvider } from "../state/app";
import type { TrailNode } from "../state/trail";
import { CategoryDetail, CategorySummary } from "./CategoryDetail";
import { CategoryList } from "./CategoryList";

function word(surface: string, readings: string[], glosses: string[], kanji = ""): WordCell {
  return {
    surface, glosses, needs_review: false, processing: false,
    readings: readings.map((reading, index) => ({ id: surface.charCodeAt(0) + index, reading })),
    kanji: Array.from(kanji, (char) => ({ char, status: "등록" as const })),
  };
}

function render(node: ReactNode, fill: (client: QueryClient) => void) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  fill(client);
  return renderToStaticMarkup(<QueryClientProvider client={client}><AppProvider>{node}</AppProvider></QueryClientProvider>);
}

const item = { kind: "category", key: 3, label: "시간", parent: null, via: null, via_text: null, children: [] } as TrailNode;
const time: CategoryData = {
  id: 3, name: "시간", word_count: 3,
  words: [word("明日", ["あした", "あす"], ["내일"], "明日"), word("とっくに", ["とっくに"], ["진작에", "벌써"])],
};

describe("카테고리 상세", () => {
  it("이름, 단어 수, 단어 칸을 보여 준다", () => {
    const html = render(<CategoryDetail item={item} nodeId="n1" canOpen={hasDetail} />,
      (client) => client.setQueryData(["categories", "detail", 3], time));
    expect(html).toContain("<h1>시간</h1><p>단어 3</p>");
    // 표기가 같은 단어는 한 칸에 읽기를 가운뎃점으로 잇고, 가나만으로 된 단어는 읽기를 올리지 않는다.
    expect(html).toContain('<div class="word-reading">あした・あす</div>');
    expect(html).toContain('<div class="word-reading"></div>');
    expect(html).toContain("진작에, 벌써");
    // 지금 보고 있는 한자가 없으므로 표기의 한자 모두에 밑줄을 긋는다.
    expect(html.match(/class="word-kanji"/g)).toHaveLength(2);
    expect(html).not.toContain("아직 단어가 없다");
  });

  it("단어가 없으면 그렇다고 적는다", () => {
    const html = render(<CategoryDetail item={item} nodeId="n1" canOpen={hasDetail} />,
      (client) => client.setQueryData(["categories", "detail", 3], { id: 3, name: "시간", word_count: 0, words: [] }));
    expect(html).toContain("<p>단어 0</p>");
    expect(html).toContain("아직 단어가 없다");
  });

  it("요약은 이름과 표기뿐이고 한자를 따로 누르지 않는다", () => {
    const html = render(<CategorySummary item={item} nodeId="n1" canOpen={hasDetail} />,
      (client) => client.setQueryData(["categories", "detail", 3], time));
    expect(html).toContain("<strong>시간</strong>");
    expect(html).toContain('aria-label="明日"');
    expect(html).not.toContain("word-kanji");
    expect(html).not.toContain("あした");
    expect(html).not.toContain("내일");
  });
});

describe("카테고리 목록", () => {
  const list: ListData = {
    items: [{ id: 1, name: "가족", word_count: 5 }, { id: 3, name: "시간", word_count: 7 }],
    suggestions: [{ id: 2, name: "요리", examples: ["煮る", "焼く"] }],
  };
  const show = (data: ListData) => render(<CategoryList compact={false} visible canOpen={hasDetail} />,
    (client) => client.setQueryData(categoryListKey, data));

  it("추가, 추천, 목록의 순서로 놓는다", () => {
    const html = show(list);
    const order = ["새 카테고리 이름", "추천된 카테고리", "요리", "煮る, 焼く", "가족", "시간"].map((text) => html.indexOf(text));
    expect(order).toEqual([...order].sort((a, b) => a - b));
    expect(order[0]).toBeGreaterThan(-1);
    // 비어 있으면 "추가"가 눌리지 않는다.
    expect(html).toMatch(/<button type="submit" class="chip-button" disabled="">/);
    expect(html).toContain('aria-label="요리 추가"');
    expect(html).toContain('aria-label="요리 버림"');
    expect(html.match(/<button type="button" class="category-row"/g)).toHaveLength(2);
  });

  it("추천이 없으면 상자가 없고, 카테고리가 없으면 그렇다고 적는다", () => {
    const html = show({ items: [], suggestions: [] });
    expect(html).not.toContain("추천된 카테고리");
    expect(html).toContain("아직 카테고리가 없다");
    expect(html).toContain("새 카테고리 이름");
  });
});

describe("등록과 이름", () => {
  it("카테고리 목록과 상세가 등록되어 있다", () => {
    expect(pickers.카테고리).toBe(CategoryList);
    expect(details.category).toEqual({ Detail: CategoryDetail, Summary: CategorySummary });
    expect(hasDetail("category")).toBe(true);
  });

  it("이름은 앞뒤의 공백을 지우고 이어진 공백을 줄여서 본다", () => {
    expect(cleanName("  요리 ")).toBe("요리");
    expect(cleanName("집  안\t일")).toBe("집 안 일");
    expect(cleanName(" \n ")).toBe("");
  });
});
