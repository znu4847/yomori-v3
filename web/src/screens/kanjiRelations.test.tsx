import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { KanjiCell, KanjiDetail, SamePart } from "../api/types";
import { AllRelations, KanjiRelations, RadicalLine } from "../parts/KanjiRelations";
import { AppProvider } from "../state/app";

function cell(char: string, status: KanjiCell["status"] = "등록"): KanjiCell {
  return { char, status, has_review: false };
}

function render(similar: KanjiCell[], sameParts: SamePart[]) {
  const client = new QueryClient();
  return renderToStaticMarkup(<QueryClientProvider client={client}><AppProvider>
    <KanjiRelations similar={similar} sameParts={sameParts} />
  </AppProvider></QueryClientProvider>);
}

describe("한자 상세의 한자 관계", () => {
  it("음독, 형태, 구성 요소, 소리의 순서로 그린다", () => {
    const data = {
      same_on: [{ reading: "せい", kanji: [cell("青")] }],
      similar: [cell("情")],
      same_part: [{ part: "青", role: "소리", kanji: [cell("精")] }],
      same_sound: [{ phonetic: "青", readings: ["セイ"], kanji: [cell("晴")], others: [] }],
    } as unknown as KanjiDetail;
    const html = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}><AppProvider>
      <AllRelations data={data} />
    </AppProvider></QueryClientProvider>);
    expect(html.match(/<h2[^>]*>([^<]+)</g)?.map((title) => title.replace(/.*>/, "").replace("<", "")))
      .toEqual(["음독이 같은 한자", "형태가 비슷한 한자", "구성 요소가 같은 한자", "소리가 비슷한 한자"]);
  });

  it("부수는 한 줄이고 모르면 그리지 않는다", () => {
    expect(renderToStaticMarkup(<RadicalLine radical="氵" />))
      .toBe('<p class="radical-line"><span class="reading-badge">부수</span><span lang="ja">氵</span></p>');
    expect(renderToStaticMarkup(<RadicalLine radical={null} />)).toBe("");
  });

  it("형태가 비슷한 한자와 부품마다의 묶음을 보여 준다", () => {
    const html = render([cell("情"), cell("晴", "임시")], [
      { part: "氵", role: "뜻", kanji: [cell("江")] },
      { part: "青", role: "소리", kanji: [cell("青"), cell("精")] },
      { part: "龶", role: null, kanji: [cell("責")] },
    ]);
    expect(html.match(/<h2[^>]*>([^<]+)</g)?.map((title) => title.replace(/.*>/, "").replace("<", "")))
      .toEqual(["형태가 비슷한 한자", "구성 요소가 같은 한자"]);
    // 누를 수 있는 한자가 여섯이고 카드가 없는 한자(晴)도 같은 칸이다.
    expect(html.match(/<button[^>]*kanji-tile/g)).toHaveLength(6);
    expect(html).toContain('<button type="button" class="kanji-tile"><span lang="ja">晴</span></button>');
    expect(html).not.toContain("provisional");
    // 소리 부분과 뜻 부분에만 말이 붙는다.
    expect(html.match(/small-tag">([^<]+)/g)?.map((tag) => tag.replace(/.*>/, ""))).toEqual(["뜻", "소리"]);
  });

  it("없는 묶음은 그리지 않는다", () => {
    expect(render([], [])).toBe("");
    expect(render([cell("未")], [])).not.toContain("구성 요소가 같은 한자");
    expect(render([], [{ part: "青", role: null, kanji: [cell("清")] }])).not.toContain("형태가 비슷한 한자");
  });
});
