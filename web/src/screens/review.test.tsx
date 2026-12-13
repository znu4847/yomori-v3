import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { fixListKey, fixRows } from "../api/fixes";
import type { Fix } from "../api/fixes";
import { ReviewBand } from "../parts/ReviewBand";
import { hasDetail, pickers } from "../registry";
import { AppProvider } from "../state/app";
import { openFromPicker, createTrail, pickerNames, retarget, step } from "../state/trail";
import { ReviewList } from "./ReviewList";

function fix(id: number, field: Fix["field"], extra: Partial<Fix> = {}): Fix {
  return {
    id, kind: "word", word: { id: 49, surface: "波及", reading: "がきゅう" }, kanji: null, field,
    current: field === "읽기" ? "がきゅう" : null, suggestion: null, reason: "이유 " + id, found_by: "에이전트",
    status: "대기", fixable: field === "읽기" || field === "뜻" || field === "표기", ...extra,
  };
}

function render(node: ReactNode, fill: (client: QueryClient) => void = () => undefined) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  fill(client);
  return renderToStaticMarkup(<QueryClientProvider client={client}><AppProvider>{node}</AppProvider></QueryClientProvider>);
}

const fixes = [
  fix(1, "읽기", { found_by: "코드", reason: "사전의 읽기: はきゅう", suggestion: "はきゅう" }),
  fix(2, "읽기", { reason: "波及의 읽기는 はきゅう이다", suggestion: "はきゅう" }),
  fix(3, "그 밖", { reason: "읽기 종류를 에이전트가 확신하지 못했다" }),
  fix(4, "뜻", { word: { id: 70, surface: "大事", reading: "だいじ" }, current: "소중ㅎ마", suggestion: "소중함" }),
  fix(5, "줄", { word: { id: 80, surface: "串", reading: "くし" }, current: "음독", suggestion: "훈독" }),
  fix(6, "뜻", { kind: "kanji", word: null, kanji: { char: "収" }, current: "", reason: "뜻을 에이전트가 확신하지 못했다" }),
];

describe("후보의 줄", () => {
  it("같은 단어의 같은 칸을 의심한 후보를 한 줄로 모은다", () => {
    const rows = fixRows(fixes);
    expect(rows.map((row) => [row.fix.id, row.reasons.length, row.suggestion])).toEqual([
      [1, 2, "はきゅう"], [3, 1, ""], [4, 1, "소중함"], [5, 1, "훈독"], [6, 1, ""],
    ]);
    // 값을 고칠 수 없는 후보는 모으지 않는다. 제안이 없는 줄은 뒤의 후보의 제안을 쓴다.
    const others = fixRows([fix(7, "그 밖"), fix(8, "그 밖"), fix(9, "읽기"), fix(10, "읽기", { suggestion: "はきゅう" })]);
    expect(others.map((row) => [row.fix.id, row.suggestion])).toEqual([[7, ""], [8, ""], [9, "はきゅう"]]);
  });
});

describe("확인 필요 띠", () => {
  it("후보마다 지금 값, 제안을 적는 칸, 고침과 맞음을 보여 준다", () => {
    const html = render(<ReviewBand fixes={fixes.slice(0, 3)} />);
    expect(html).toContain("확인 필요 2");
    expect(html).toContain('<span class="fix-field">읽기</span><span class="fix-current" lang="ja">がきゅう</span>');
    expect(html).toContain('aria-label="波及 がきゅう의 읽기을 고칠 값"');
    expect(html).toContain('value="はきゅう"');
    expect(html).toContain("사전의 읽기: ");
    expect(html.match(/<span>고침<\/span>/g)).toHaveLength(1);
    expect(html.match(/<span>맞음<\/span>/g)).toHaveLength(2);
    // 띠에서는 단어를 다시 적지 않는다.
    expect(html).not.toContain("fix-target");
  });

  it("빈 값과 고칠 수 없는 후보", () => {
    const html = render(<ReviewBand fixes={fixes.slice(4)} />);
    // 줄 옮기기는 보여 주기만 한다. 고침이 없다.
    expect(html).toContain("음독 → 훈독");
    expect(html).toContain("노트에서 줄을 옮겨야 합니다");
    // 지금 값이 비어 있으면 없음이라고 적고, 제안이 없으면 칸이 비어 있어 고침이 눌리지 않는다.
    expect(html).toContain('<span class="muted">없음</span>');
    expect(html).toMatch(/<button type="submit"[^>]*disabled=""[^>]*><span>고침<\/span>/);
    expect(html.match(/<span>고침<\/span>/g)).toHaveLength(1);
  });
});

describe("확인 목록", () => {
  it("메뉴와 고르는 화면에 등록되어 있다", () => {
    expect(pickerNames).toContain("확인");
    expect(pickers.확인).toBe(ReviewList);
  });

  it("줄마다 단어, 칸, 지금 값과 제안, 이유, 고침과 맞음", () => {
    const html = render(<ReviewList compact={false} visible canOpen={hasDetail} />,
      (client) => client.setQueryData(fixListKey, { items: fixes }));
    expect(html).toContain('<h1>확인<span class="review-count">5</span></h1>');
    expect(html).toContain('<span class="fix-surface">波及</span><span class="fix-reading">がきゅう</span>');
    expect(html).toContain('<span class="fix-surface">収</span>');
    expect(html.match(/class="fix-target"/g)).toHaveLength(5);
    expect(html.match(/<span>맞음<\/span>/g)).toHaveLength(5);
    expect(html.match(/<span>고침<\/span>/g)).toHaveLength(3);
  });

  it("한자 뜻의 다른 후보는 지금 뜻 → 새 뜻과 근거로 보인다", () => {
    const other = fix(11, "뜻", {
      kind: "kanji", word: null, kanji: { char: "雪" }, found_by: "코드", current: "눈 설", suggestion: "흰 설",
      reason: "카드의 뜻이 지금 뜻과 다르다: 흰 설. 한자 사전의 한국어 음: 설",
    });
    const html = render(<ReviewList compact={false} visible canOpen={hasDetail} />,
      (client) => client.setQueryData(fixListKey, { items: [other] }));
    expect(html).toContain('<span class="fix-surface">雪</span>');
    expect(html).toContain('<span class="fix-field">뜻</span><span class="fix-current">눈 설</span>'
      + '<span class="fix-arrow" aria-hidden="true">→</span>');
    expect(html).toContain('value="흰 설"');
    expect(html).toContain("한자 사전의 한국어 음: 설");
  });

  it("없을 때와 좁아졌을 때", () => {
    const empty = render(<ReviewList compact visible canOpen={hasDetail} />,
      (client) => client.setQueryData(fixListKey, { items: [] }));
    expect(empty).toContain('class="review-list compact"');
    expect(empty).toContain("확인할 것이 없습니다");
    // 받기 전에는 수도 목록도 그리지 않는다.
    expect(render(<ReviewList compact={false} visible canOpen={hasDetail} />)).toBe('<div class="review-list"><h1>확인</h1></div>');
  });
});

describe("합쳐진 단어", () => {
  it("지나온 길의 옛 단어를 남은 단어로 바꾼다", () => {
    let trail = openFromPicker(createTrail(), "확인", { kind: "word", key: 49, label: "波及" }, "2026-11-29T00:00:00Z");
    trail = step(trail, { kind: "kanji", key: "波", label: "波" }, "word_kanji");
    trail = step(trail, { kind: "word", key: 49, label: "波及" }, "kanji_word");
    const next = retarget(trail, "word", 49, 50);
    expect(Object.values(next.nodes).map((node) => node.key)).toEqual([50, "波", 50]);
    expect(next.current).toBe(trail.current);
    expect(retarget(next, "word", 49, 51)).toBe(next);
  });
});
