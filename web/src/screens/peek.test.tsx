import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { KanjiDetail as KanjiData, WordCell as WordData, WordDetail as WordInfo } from "../api/types";
import { nearestBox } from "../parts/KanjiZone";
import { liftNeed } from "../parts/lift";
import { WordCell, WordList } from "../parts/WordList";
import { hasDetail, mounted } from "../registry";
import { AppProvider } from "../state/app";
import { closePeek, currentPeek, pressPeek } from "../state/peek";
import type { Peek } from "../state/peek";
import type { TrailNode } from "../state/trail";
import { KanjiPeekHost, PeekBody, recentSpeed, swipeCloses } from "./KanjiPeek";
import { KanjiSummary } from "./Summaries";
import { WordDetail } from "./WordDetail";

function word(surface: string, readings: string[], glosses: string[], kanji = ""): WordData {
  return {
    surface, glosses, needs_review: false, processing: false,
    readings: readings.map((reading, index) => ({ id: surface.charCodeAt(0) + index, reading })),
    kanji: Array.from(kanji, (char) => ({ char, status: "등록" as const })),
  };
}

function render(node: ReactNode, fill: (client: QueryClient) => void = () => undefined) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  fill(client);
  return renderToStaticMarkup(<QueryClientProvider client={client}><AppProvider>{node}</AppProvider></QueryClientProvider>);
}

const kanji = (extra: Partial<KanjiData> = {}): KanjiData => ({
  char: "説", status: "등록", book_id: "1322", meaning: "말씀 설", needs_review: false, review_note: null, fixes: [],
  on: ["せつ", "ぜい"], kun: [{ surface: "説く", reading: "とく" }], readings_filled_by: null, word_count: 12, groups: [], same_on: [], radical: null, similar: [], same_part: [], same_sound: [], memos: [],
  ...extra,
});

const peek = (char: string, source: string, go = () => undefined): Peek =>
  ({ char, source, go, anchor: {} as HTMLElement });

afterEach(closePeek);

describe("표기의 자리에서 한자 고르기", () => {
  // 説明: 두 글자가 붙어 있다. 글자의 폭은 28, 줄의 높이는 36이다.
  const boxes = [
    { left: 100, right: 128, top: 26, bottom: 62 },
    { left: 128, right: 156, top: 26, bottom: 62 },
  ];

  it("글자 위를 누르면 그 글자다", () => {
    expect(nearestBox(boxes, 114, 40)).toBe(0);
    expect(nearestBox(boxes, 142, 40)).toBe(1);
  });

  it("글자 밖(읽기, 왼쪽과 오른쪽의 빈 곳, 아래)을 누르면 가장 가까운 글자다", () => {
    expect(nearestBox(boxes, 110, 5)).toBe(0);
    expect(nearestBox(boxes, 150, 5)).toBe(1);
    expect(nearestBox(boxes, 90, 40)).toBe(0);
    expect(nearestBox(boxes, 250, 40)).toBe(1);
    expect(nearestBox(boxes, 250, 70)).toBe(1);
  });

  it("두 글자의 경계에서 자리가 갈린다. 겹치는 곳이 없다", () => {
    expect(nearestBox(boxes, 127.5, 40)).toBe(0);
    expect(nearestBox(boxes, 128.5, 40)).toBe(1);
    // 딱 경계이면 앞의 글자다.
    expect(nearestBox(boxes, 128, 40)).toBe(0);
  });

  it("사이에 가나가 있으면 가나의 가운데에서 갈린다", () => {
    const apart = [boxes[0], { left: 156, right: 184, top: 26, bottom: 62 }];
    expect(nearestBox(apart, 141, 40)).toBe(0);
    expect(nearestBox(apart, 143, 40)).toBe(1);
  });

  it("두 줄로 넘어간 표기는 누른 줄의 글자를 고른다", () => {
    const wrapped = [boxes[0], { left: 100, right: 128, top: 62, bottom: 98 }];
    expect(nearestBox(wrapped, 110, 50)).toBe(0);
    expect(nearestBox(wrapped, 110, 80)).toBe(1);
  });

  it("글자의 높이가 달라도 경계가 휘지 않는다. 읽기의 줄에서도 글자의 경계에서 갈린다", () => {
    // 지금 보고 있는 한자는 버튼이 아니라서 상자가 조금 높다.
    const uneven = [boxes[0], { left: 128, right: 156, top: 24, bottom: 64 }];
    expect(nearestBox(uneven, 127, 2)).toBe(0);
    expect(nearestBox(uneven, 129, 2)).toBe(1);
    expect(nearestBox(uneven, 127, 70)).toBe(0);
  });

  it("누를 글자가 없으면 -1이다", () => {
    expect(nearestBox([], 10, 10)).toBe(-1);
  });
});

describe("단어 칸의 누르는 자리", () => {
  const list = (cell: WordData, excludeKanji?: string) =>
    render(<WordList entries={[{ word: cell }]} onWord={() => undefined} excludeKanji={excludeKanji} />);

  it("표기의 자리와 뜻의 자리가 나란히 있고 칸을 덮는 자리는 없다", () => {
    const html = list(word("説明", ["せつめい"], ["설명"], "説明"));
    expect(html).toMatch(/<div class="word-term" lang="ja" data-kanji-zone="">/);
    expect(html.match(/<button type="button" class="word-kanji"/g)).toHaveLength(2);
    // 카드가 뜨지 않은 한자는 펼쳐지지 않았다고 알린다.
    expect(html.match(/aria-haspopup="dialog" aria-expanded="false"/g)).toHaveLength(2);
    // 뜻은 단어로 가는 버튼 안에 있다. 표기와 읽기는 그 밖에 있다.
    expect(html).toMatch(/<button type="button" class="word-go" aria-label="説明 せつめい"><span class="word-gloss">설명<\/span><\/button>/);
    expect(html).not.toContain("word-hit");
    expect(html.indexOf("word-reading")).toBeLessThan(html.indexOf("word-go"));
  });

  it("지금 보고 있는 한자는 누를 수 없다. 누를 한자가 없으면 표기의 자리도 없다", () => {
    const html = list(word("説明", ["せつめい"], ["설명"], "説明"), "明");
    expect(html.match(/class="word-kanji"[^>]*>(.)</g)).toEqual([expect.stringContaining(">説<")]);
    // 지금 보고 있는 한자는 버튼이 아니지만 자리의 주인이다. 그 둘레를 눌러도 옆 한자의 카드가 뜨지 않게 표시해 둔다.
    expect(html).toContain('<span class="word-kanji-self">明</span>');
    const alone = list(word("明るい", ["あかるい"], ["밝다"], "明"), "明");
    expect(alone).not.toContain('class="word-kanji"');
    expect(alone).not.toContain("data-kanji-zone");
    expect(alone).toContain('class="word-go"');
  });

  it("가나만으로 된 단어는 표기를 눌러도 아무 일도 없고 뜻으로 단어에 간다", () => {
    const html = list(word("とっくに", ["とっくに"], ["진작에"]));
    expect(html).not.toContain("data-kanji-zone");
    expect(html).not.toContain("word-kanji");
    expect(html).toMatch(/<button type="button" class="word-go" aria-label="とっくに">/);
  });

  it("퀴즈 결과처럼 칸 전체가 단어로 가는 칸에는 한자의 자리가 없다", () => {
    const html = render(<WordCell whole word={word("説明", ["せつめい"], ["설명"], "説明")} onWord={() => undefined} />);
    expect(html).toContain('<button type="button" class="word-hit" aria-label="説明 せつめい" lang="ja"></button>');
    expect(html).not.toContain("word-kanji");
    expect(html).not.toContain("data-kanji-zone");
    expect(html).toContain('<div class="word-go">');
  });
});

describe("표기에서 한자를 누르는 그 밖의 곳", () => {
  const node = (kind: "kanji" | "word", key: string | number, label: string) =>
    ({ kind, key, label, parent: null, via: null, via_text: null, children: [] }) as TrailNode;

  it("왼쪽 요약의 단어 알약은 통째로 단어로 간다", () => {
    const data = kanji({ char: "明", groups: [{ reading_type: "음독", words: [word("説明", ["せつめい"], ["설명"], "説明")] }] });
    const html = render(<KanjiSummary item={node("kanji", "明", "明")} nodeId="n1" canOpen={hasDetail} />,
      (client) => client.setQueryData(["kanji", "detail", "明"], data));
    expect(html).toContain('aria-label="説明"');
    expect(html).not.toContain("word-kanji");
    expect(html).not.toContain("data-kanji-zone");
  });

  it("단어 상세 맨 위의 표기는 읽기까지가 한자의 자리이고 한자만 버튼이다", () => {
    const data: WordInfo = {
      id: 7, surface: "明るい", reading: "あかるい", pos: null, source: "책", source_memo: null,
      glosses: [{ gloss: "밝다", written_by: "옮겨 적음" }], needs_review: false, review_note: null, fixes: [],
      processing: null, kanji: [{ char: "明", status: "등록", meaning: "밝을 명", reading_type: "훈독" }],
      categories: [], other_readings: [], same_reading: [], relations: { 동의: [], 유의: [], 반의: [] }, memos: [], pattern: null, examples: [], similar: [], next_review: null,
    };
    const html = render(<WordDetail item={node("word", 7, "明るい")} nodeId="n1" canOpen={hasDetail} />,
      (client) => client.setQueryData(["words", "detail", 7], data));
    expect(html).toMatch(/<header class="word-heading" lang="ja" data-kanji-zone=""><p>あかるい<\/p><h1><button[^>]*class="word-kanji"[^>]*>明<\/button><span>る<\/span><span>い<\/span><\/h1>/);
  });
});

describe("한자 카드에 뜬 것", () => {
  it("다른 한자를 누르면 바뀌고, 떠 있는 한자를 다시 누르면 닫힌다", () => {
    const first = peek("説", "a:0");
    pressPeek(first);
    expect(currentPeek()).toBe(first);
    const second = peek("明", "a:1");
    pressPeek(second);
    expect(currentPeek()).toBe(second);
    pressPeek(peek("明", "a:1"));
    expect(currentPeek()).toBeNull();
  });

  it("같은 한자라도 다른 칸의 것이면 바뀐다", () => {
    pressPeek(peek("明", "a:1"));
    const other = peek("明", "b:0");
    pressPeek(other);
    expect(currentPeek()).toBe(other);
  });
});

describe("카드를 쓸어내려 닫기", () => {
  it("56 넘게 내리면 느려도 닫는다", () => {
    expect(swipeCloses(56, 0)).toBe(true);
    expect(swipeCloses(55, 0)).toBe(false);
  });

  it("16 넘게 빠르게 내리면 닫는다. 느리거나 짧으면 제자리로 돌아간다", () => {
    expect(swipeCloses(30, 0.5)).toBe(true);
    expect(swipeCloses(30, 0.49)).toBe(false);
    expect(swipeCloses(15, 3)).toBe(false);
    expect(swipeCloses(-40, 3)).toBe(false);
  });

  it("빠르기는 손을 떼기 전 100밀리초의 움직임으로 잰다", () => {
    // 누르고 300밀리초 머문 뒤 빠르게 48 내렸다.
    expect(recentSpeed([{ time: 0, y: 900 }, { time: 300, y: 900 }, { time: 316, y: 924 }, { time: 332, y: 948 }, { time: 340, y: 948 }]))
      .toBe(48 / 40);
    // 머문 동안 움직임이 없어 첫 움직임까지 적힌 것이 없어도 마지막 100밀리초만 본다.
    expect(recentSpeed([{ time: 0, y: 900 }, { time: 316, y: 924 }, { time: 332, y: 948 }, { time: 340, y: 948 }]))
      .toBe(24 / 24);
    // 빠르게 내린 뒤 멈췄다가 뗐다.
    expect(recentSpeed([{ time: 0, y: 900 }, { time: 20, y: 940 }, { time: 400, y: 940 }])).toBe(0);
    // 천천히 끝까지 내렸다.
    expect(recentSpeed([{ time: 0, y: 900 }, { time: 200, y: 920 }, { time: 400, y: 940 }])).toBe(20 / 200);
    expect(recentSpeed([])).toBe(0);
  });
});

describe("카드에 가려진 칸 올리기", () => {
  const card = { left: 451, right: 1011, top: 872, bottom: 1008 };

  it("칸의 아래가 카드의 위에서 8 안으로 들어오면 그만큼 올린다", () => {
    expect(liftNeed({ left: 408, right: 719, top: 953, bottom: 1024 }, card)).toBe(160);
    expect(liftNeed({ left: 408, right: 719, top: 794, bottom: 865 }, card)).toBe(1);
    expect(liftNeed({ left: 408, right: 719, top: 793, bottom: 864 }, card)).toBe(0);
    // 카드가 높아 틈이 없으면 칸을 목록의 위 끝까지만 올린다. 목록 밖으로 밀어 숨기지 않는다.
    expect(liftNeed({ left: 408, right: 719, top: 953, bottom: 1024 }, { ...card, top: 100 }, 44)).toBe(909);
  });

  it("카드와 옆으로 겹치지 않는 칸은 올리지 않는다", () => {
    expect(liftNeed({ left: 68, right: 364, top: 953, bottom: 1024 }, card)).toBe(0);
    expect(liftNeed({ left: 1011, right: 1300, top: 953, bottom: 1024 }, card)).toBe(0);
  });
});

describe("한자 카드", () => {
  const body = (data: KanjiData | undefined, error: Error | null = null) =>
    renderToStaticMarkup(<PeekBody char={data?.char ?? "説"} data={data} error={error} retry={() => undefined} />);

  it("부수가 있으면 한 줄로 보인다. 임시 한자도 같다", () => {
    expect(body(kanji({ radical: "言" }))).toContain('<p class="radical-line small"><span class="reading-badge">부수</span><span lang="ja">言</span></p>');
    expect(body(kanji({ status: "임시", radical: "言" }))).toContain('<span lang="ja">言</span></p>');
    expect(body(kanji())).not.toContain("부수");
  });

  it("한자, 뜻, ID, 단어의 수, 음과 훈을 보여 준다", () => {
    const html = body(kanji());
    expect(html).toContain('<span lang="ja">説</span>');
    expect(html).toContain('<p class="kanji-meaning">말씀 설</p>');
    expect(html).toContain("ID 1322");
    expect(html).toContain("단어 12");
    expect(html).toContain('<span class="reading-badge">음</span>');
    expect(html).toContain('<span class="kun-reading">とく</span>');
    expect(html).not.toContain("임시");
    expect(html).not.toContain("kanji-tile-dot");
  });

  it("임시 한자는 임시라는 표시와 뜻만 보인다", () => {
    const html = body(kanji({ status: "임시", book_id: null, on: [], kun: [], word_count: 2 }));
    expect(html).toContain("kanji-tile provisional");
    expect(html).toContain('<p class="kanji-meaning">말씀 설</p><span class="small-tag">임시</span>');
    expect(html).not.toContain("ID ");
    expect(html).not.toContain("단어 ");
    expect(html).not.toContain("readings");
    // 뜻이 아직 없으면 그 자리에 처리 중이라고 적는다.
    expect(body(kanji({ status: "임시", book_id: null, meaning: null }))).toContain('<p class="kanji-meaning">처리 중</p>');
  });

  // 35에서 임시 한자에 채운 음훈. 한자 상세와 같은 말로 출처를 단다(37).
  const tags = (html: string) => html.match(/small-tag">([^<]+)/g)?.map((tag) => tag.replace(/.*>/, ""));

  it("상용한자표에서 채운 임시 한자는 음과 훈을 작게 보이고 출처를 단다", () => {
    const html = body(kanji({
      char: "圧", status: "임시", book_id: null, meaning: "누를 압", word_count: 3,
      on: ["あつ"], kun: [], readings_filled_by: "사전",
    }));
    expect(html).toContain("kanji-tile provisional");
    expect(tags(html)).toEqual(["임시", "상용한자표에서 채운 음훈"]);
    expect(html).toContain('<div class="readings small">');
    expect(html).toContain("<span>あつ</span>");
    expect(html).not.toContain('class="reading-line kun"');
    expect(html).not.toContain("ID ");
    expect(html).not.toContain("단어 ");
  });

  it("에이전트가 채운 임시 한자는 에이전트가 채운 음훈이라고 단다", () => {
    const html = body(kanji({
      char: "孟", status: "임시", book_id: null, meaning: "맏 맹",
      on: ["もう"], kun: [{ surface: "孟", reading: "かしら" }], readings_filled_by: "에이전트",
    }));
    expect(tags(html)).toEqual(["임시", "에이전트가 채운 음훈"]);
    expect(html).toContain('<div class="readings small">');
    expect(html).toContain('<span class="kun-reading">かしら</span>');
  });

  it("음훈을 채우지 않은 임시 한자는 전과 같다", () => {
    const html = body(kanji({ status: "임시", book_id: null, on: [], kun: [], readings_filled_by: null }));
    expect(tags(html)).toEqual(["임시"]);
    expect(html).not.toContain("readings");
    expect(html).not.toContain("채운 음훈");
  });

  it("등록 한자에는 출처의 꼬리표가 없다", () => {
    const html = body(kanji({ readings_filled_by: "사전" }));
    expect(html).not.toContain("small-tag");
    expect(html).toContain('<div class="readings small">');
  });

  it("확인 필요가 있는 한자는 한자 칸에 점을 찍는다", () => {
    expect(body(kanji({ needs_review: true }))).toContain("kanji-tile-dot");
  });

  it("받는 동안에는 한자만 보이고, 받지 못하면 까닭과 다시 시도가 나온다", () => {
    const loading = body(undefined);
    expect(loading).toContain('<span lang="ja">説</span>');
    expect(loading).not.toContain("kanji-meaning");
    const failed = body(undefined, new Error("끊김"));
    expect(failed).toContain("불러오지 못했다");
    expect(failed).toContain("다시 시도");
  });

  it("늘 떠 있는 것으로 등록되어 있고, 뜬 것이 없으면 아무것도 그리지 않는다", () => {
    expect(mounted).toContain(KanjiPeekHost);
    expect(render(<KanjiPeekHost />)).toBe("");
  });

  it("뜬 것이 있으면 카드에 닫기와 한자 상세가 있다", () => {
    const go = vi.fn();
    pressPeek(peek("説", "a:0", go));
    const html = render(<KanjiPeekHost />, (client) => client.setQueryData(["kanji", "detail", "説"], kanji()));
    expect(html).toContain('role="dialog" aria-label="説 한자 카드"');
    expect(html).toContain('aria-label="카드 닫기"');
    expect(html).toContain("<span>한자 상세</span>");
    expect(html).toContain("말씀 설");
    expect(html).not.toContain("scrim");
    expect(go).not.toHaveBeenCalled();
  });

  const related = kanji({
    same_on: [{ reading: "せつ", kanji: [{ char: "節", status: "등록", has_review: false }] }],
    similar: [{ char: "税", status: "등록", has_review: false }],
    same_part: [{ part: "言", role: "뜻", kanji: [{ char: "語", status: "등록", has_review: false }] }],
    same_sound: [{ phonetic: "兌", readings: ["エツ"], kanji: [{ char: "悦", status: "임시", has_review: false }], others: ["脱"] }],
  });
  const titles = (html: string) => html.match(/<h2[^>]*>([^<]+)</g)?.map((title) => title.replace(/.*>/, "").replace("<", ""));

  it("휴대폰에서는 카드 안에 관계 영역이 있고 그 영역만 스크롤한다", () => {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("max-width"), addEventListener() {}, removeEventListener() {} }));
    try {
      pressPeek(peek("説", "a:0"));
      const html = render(<KanjiPeekHost />, (client) => client.setQueryData(["kanji", "detail", "説"], related));
      expect(html).toContain('class="kanji-peek-scroll"');
      expect(titles(html)).toEqual(["음독이 같은 한자", "형태가 비슷한 한자", "구성 요소가 같은 한자", "소리가 비슷한 한자"]);
      // 관계 영역은 "한자 상세" 앞에 있다.
      expect(html.indexOf("kanji-peek-scroll")).toBeLessThan(html.indexOf("<span>한자 상세</span>"));
      // 관계가 하나도 없으면 영역도 없다.
      pressPeek(peek("説", "b:0"));
      expect(render(<KanjiPeekHost />, (client) => client.setQueryData(["kanji", "detail", "説"], kanji())))
        .not.toContain("kanji-peek-scroll");
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("넓은 화면의 카드에는 관계 영역이 없다", () => {
    pressPeek(peek("説", "a:0"));
    const html = render(<KanjiPeekHost />, (client) => client.setQueryData(["kanji", "detail", "説"], related));
    expect(html).not.toContain("kanji-peek-scroll");
    expect(titles(html)).toBeUndefined();
  });
});
