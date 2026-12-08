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
    id, kind: "word", word: { id: 49, surface: "波及", reading: "がきゅう" }, kanji: null, grammar: null, grammar_note: null, field,
    current: field === "읽기" ? "がきゅう" : null, suggestion: null, reason: "이유 " + id, found_by: "에이전트",
    status: "대기", fixable: field === "읽기" || field === "뜻" || field === "표기" || field === "문형", ...extra,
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
    expect(html).toContain("노트에서 줄을 옮긴다");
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

  it("없을 때와 좁아졌을 때", () => {
    const empty = render(<ReviewList compact visible canOpen={hasDetail} />,
      (client) => client.setQueryData(fixListKey, { items: [] }));
    expect(empty).toContain('class="review-list compact"');
    expect(empty).toContain("확인할 것이 없다");
    // 받기 전에는 수도 목록도 그리지 않는다.
    expect(render(<ReviewList compact={false} visible canOpen={hasDetail} />)).toBe('<div class="review-list"><h1>확인</h1></div>');
  });
});

describe("문법 노트의 후보", () => {
  const grammar = { id: 7, pattern: "〜なばならない", meaning: "~해야 한다", theme: "부정", note: "테마별 문법 정리", note_id: 3 };
  const items = [
    fix(11, "문형", { kind: "grammar", word: null, grammar, current: "〜なばならない", suggestion: "〜ねばならない", fixable: true }),
    fix(12, "뜻", { kind: "grammar", word: null, grammar, current: "~해야 한다", suggestion: "~하지 않으면 안 된다" }),
    fix(13, "줄", { kind: "grammar", word: null, grammar: { ...grammar, id: 8, pattern: "〜ごとき" }, reason: "한 줄에 문형이 둘이다" }),
    fix(14, "줄", {
      kind: "grammar_note", word: null, grammar_note: { id: 3, title: "테마별 문법 정리" },
      current: "〜まい", reason: "뜻이 없는 줄: 〜まい", found_by: "코드",
    }),
  ];
  const list = () => render(<ReviewList compact={false} visible canOpen={hasDetail} />,
    (client) => client.setQueryData(fixListKey, { items }));

  it("문형 후보를 문형 글로 보이고 제안을 고칠 값에 채운다", () => {
    const html = list();
    expect(html).toContain('<span class="fix-surface" lang="ja">〜なばならない</span><span class="fix-source">테마별 문법 정리 · 부정</span>');
    expect(html).toContain('<span class="fix-field">문형</span><span class="fix-current" lang="ja">〜なばならない</span>');
    expect(html).toContain('aria-label="〜なばならない의 문형을 고칠 값"');
    expect(html).toContain('value="〜ねばならない"');
    expect(html).toContain('aria-label="〜なばならない의 문형 고침"');
    // 뜻은 한국어다.
    expect(html).toContain('<span class="fix-field">뜻</span><span class="fix-current">~해야 한다</span>');
    expect(html).toContain('value="~하지 않으면 안 된다"');
  });

  it("줄 후보와 노트 후보는 노트에서 직접 고친다고 보이고 맞음만 된다", () => {
    const html = list();
    expect(html.match(/노트에서 직접 고친다/g)).toHaveLength(2);
    expect(html).toContain('<span lang="ja">〜まい</span>');
    expect(html).toContain('<span class="fix-surface fix-note">테마별 문법 정리</span>');
    expect(html).not.toContain("노트에서 줄을 옮긴다");
    expect(html.match(/<span>고침<\/span>/g)).toHaveLength(2);
    expect(html.match(/<span>맞음<\/span>/g)).toHaveLength(4);
    expect(html).toContain('aria-label="테마별 문법 정리의 줄 맞음"');
  });

  it("문형과 노트를 누르면 문법 페이지의 그 문형으로 간다", () => {
    const html = list();
    expect(html).toContain('<h1>확인<span class="review-count">4</span></h1>');
    expect(html).not.toContain("<button type=\"button\" class=\"fix-target\"");
    expect(html.match(/<a class="fix-target" href="\/\?view=grammar&amp;from=sphere&amp;note=3#g7"/g)).toHaveLength(2);
    expect(html).toContain('<a class="fix-target" href="/?view=grammar&amp;from=sphere&amp;note=3#g8"');
    expect(html).toContain('<a class="fix-target" href="/?view=grammar&amp;from=sphere&amp;note=3"');
    // 단어의 줄은 그대로 누를 수 있다.
    const mixed = render(<ReviewList compact={false} visible canOpen={hasDetail} />,
      (client) => client.setQueryData(fixListKey, { items: [fixes[0], items[0]] }));
    expect(mixed.match(/<button type="button" class="fix-target"/g)).toHaveLength(1);
    expect(mixed.match(/<a class="fix-target"/g)).toHaveLength(1);
  });

  it("같은 문형의 같은 칸은 한 줄로 모으고 문형끼리는 섞지 않는다", () => {
    const rows = fixRows([
      items[0], fix(15, "문형", { kind: "grammar", word: null, grammar, current: "〜なばならない", reason: "다른 이유" }),
      fix(16, "문형", { kind: "grammar", word: null, grammar: { ...grammar, id: 9 }, current: "〜なばならない" }),
    ]);
    expect(rows.map((row) => [row.fix.id, row.reasons.length])).toEqual([[11, 2], [16, 1]]);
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
