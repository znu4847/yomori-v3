import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { WordDetail as WordData, WordExample } from "../api/types";
import { ExampleSection, splitSentence } from "../parts/Example";
import { AppProvider } from "../state/app";
import { WordDetail } from "./WordDetail";

const example: WordExample = {
  sentence: "諸般の事情を勘案して、日程を決めた。", reading: "しょはんのじじょうをかんあんして、にっていをきめた。",
  korean: "여러 사정을 감안해서 일정을 정했다.", form: "勘案", written_by: "에이전트", unsure: false,
};

const word: WordData = {
  id: 7, surface: "勘案", reading: "かんあん", pos: "명사", source: "책", source_memo: null,
  glosses: [{ gloss: "감안", written_by: "옮겨 적음" }], needs_review: false, review_note: null, fixes: [],
  processing: null, pattern: null, examples: [], similar: [], kanji: [], categories: [], other_readings: [], same_reading: [],
  relations: { 동의: [], 유의: [], 반의: [] }, memos: [], next_review: null,
};

function renderWord(data: WordData) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  client.setQueryData(["words", "detail", data.id], data);
  return renderToStaticMarkup(<QueryClientProvider client={client}><AppProvider>
    <WordDetail item={{ kind: "word", key: data.id, label: data.surface, parent: null, via: null, via_text: null, children: [] }}
      nodeId="n1" canOpen={() => true} />
  </AppProvider></QueryClientProvider>);
}

describe("예문", () => {
  it("문장을 그 단어의 자리에서 나눈다", () => {
    expect(splitSentence(example.sentence, "勘案")).toEqual(["諸般の事情を", "勘案", "して、日程を決めた。"]);
    expect(splitSentence("夜が明けた。", "明けた")).toEqual(["夜が", "明けた", "。"]);
    // 자리를 찾지 못하면 문장을 그대로 둔다.
    expect(splitSentence(example.sentence, "考慮")).toEqual([example.sentence, "", ""]);
    expect(splitSentence(example.sentence, "")).toEqual([example.sentence, "", ""]);
  });

  it("문장, 읽기, 뜻을 보여 주고 그 단어의 자리를 표시한다", () => {
    const html = renderToStaticMarkup(<ExampleSection examples={[example]} />);
    expect(html).toContain("諸般の事情を<mark>勘案</mark>して、日程を決めた。");
    expect(html).toContain(example.reading);
    expect(html).toContain(example.korean);
    expect(html).not.toContain("확신하지 못한 예문");
    expect(renderToStaticMarkup(<ExampleSection examples={[{ ...example, unsure: true }]} />)).toContain("확신하지 못한 예문");
  });

  it("단어 상세는 예문이 있을 때만 예문의 영역을 둔다", () => {
    const without = renderWord(word);
    expect(without).not.toContain("예문");
    // 예문이 없다고 처리 중으로 보이지 않는다.
    expect(without).not.toContain("처리 중");
    const withExample = renderWord({ ...word, examples: [example] });
    expect(withExample).toContain("<mark>勘案</mark>");
    // 뜻 다음, 구성 한자와 카테고리 앞이다.
    expect(withExample.indexOf("예문")).toBeGreaterThan(withExample.indexOf("감안"));
    expect(withExample.indexOf("예문")).toBeLessThan(withExample.indexOf("카테고리"));
  });

  it("복습 상태가 있는 단어는 출처의 줄에 다음 복습 날을 적는다", () => {
    expect(renderWord(word)).not.toContain("다음 복습");
    expect(renderWord({ ...word, next_review: "2026-12-03" })).toMatch(/출처: 책 · 명사<span class="word-next-review"> · 다음 복습 12\/3<\/span>/);
  });

  it("단어의 예문 여럿을 받은 차례로 모두 보이고, 확신하지 못한 것에만 표를 붙인다", () => {
    const second = { ...example, sentence: "費用の面も勘案したうえで、計画を見直す。", reading: "ひようのめんもかんあんしたうえで、けいかくをみなおす。",
      korean: "비용 면도 감안한 다음에 계획을 다시 검토한다." };
    const third = { ...example, sentence: "勘案すべき点が多い。", reading: "かんあんすべきてんがおおい。", korean: "감안해야 할 점이 많다.",
      unsure: true };
    const html = renderWord({ ...word, examples: [example, second, third] });
    expect(html.match(/class="example-item"/g)).toHaveLength(3);
    expect(html.match(/<mark>勘案<\/mark>/g)).toHaveLength(3);
    expect(html.indexOf("諸般の事情を")).toBeLessThan(html.indexOf("費用の面も"));
    expect(html.indexOf("費用の面も")).toBeLessThan(html.indexOf("すべき点が多い"));
    expect(html.match(/확신하지 못한 예문/g)).toHaveLength(1);
    expect(html.indexOf("확신하지 못한 예문")).toBeGreaterThan(html.indexOf("すべき点が多い"));
  });
});

const cell = (id: number, surface: string, reading: string, gloss: string) => ({
  surface, readings: [{ id, reading }], glosses: [gloss], kanji: [], processing: false, needs_review: false,
});

describe("표현", () => {
  const expression: WordData = {
    ...word, id: 9, surface: "〜ざるを得ない", reading: "ざるをえない", source: "표현 노트", pos: null,
    glosses: [{ gloss: "하지 않을 수 없다", written_by: "옮겨 적음" }],
    pattern: "동사 ない형 (する → せざる)",
    examples: [
      { sentence: "雨なので、中止せざるを得ない。", reading: "", korean: "비가 와서 중지하지 않을 수 없다.",
        form: "ざるを得ない", written_by: "나", unsure: false },
      { sentence: "上司の頼みなら、引き受けざるを得ない。", reading: "", korean: "상사의 부탁이라면 맡지 않을 수 없다.",
        form: "ざるを得ない", written_by: "나", unsure: false },
    ],
    similar: [
      { text: "〜しかない", words: [cell(10, "〜しかない", "しかない", "~할 수밖에 없다")] },
      { text: "〜ないわけにはいかない", words: [] },
    ],
    relations: { 동의: [], 유의: [{ word: cell(10, "〜しかない", "しかない", "~할 수밖에 없다"), note: null },
      { word: cell(11, "やむを得ない", "やむをえない", "어쩔 수 없다"), note: null }], 반의: [] },
  };

  it("표현 표시, 붙는 꼴, 예문 여럿, 비슷한 것의 두 꼴을 보여 준다", () => {
    const html = renderWord(expression);
    expect(html).toContain('<span class="small-tag expression-tag" lang="ko">표현</span>ざるをえない');
    expect(html).toContain('word-heading expression');
    expect(html).toContain("붙는 꼴");
    expect(html).toContain('동사 <span lang="ja">ない</span>형 (<span lang="ja">する</span> → <span lang="ja">せざる</span>)');
    expect(html).toContain("雨なので、中止せ<mark>ざるを得ない</mark>。");
    expect(html).toContain("上司の頼みなら、引き受け<mark>ざるを得ない</mark>。");
    // 표현 노트의 예문에는 읽기가 없다. 빈 줄을 두지 않는다.
    expect(html).not.toContain('<p class="example-reading" lang="ja"></p>');
    expect(html).toContain("비슷한 것");
    expect(html).toContain('<li><span lang="ja">〜ないわけにはいかない</span><span class="similar-note">단어장에 없다</span></li>');
    // 비슷한 것으로 이어진 단어는 유의어에 다시 보이지 않는다. 다른 유의어는 그대로다.
    expect(html.split("〜しかない").length - 1).toBe(1);
    expect(html).toContain("やむを得ない");
    // 순서: 뜻, 붙는 꼴, 예문, 비슷한 것, 카테고리
    const at = (text: string) => html.indexOf(text);
    expect(at("하지 않을 수 없다")).toBeLessThan(at("붙는 꼴"));
    expect(at("붙는 꼴")).toBeLessThan(at("예문"));
    expect(at("예문")).toBeLessThan(at("비슷한 것"));
    expect(at("비슷한 것")).toBeLessThan(at("카테고리"));
  });

  it("가나만으로 된 표현은 읽기를 따로 보이지 않는다", () => {
    const html = renderWord({ ...expression, surface: "〜しかない", reading: "しかない", pattern: null, examples: [], similar: [] });
    expect(html).toContain('<p><span class="small-tag expression-tag" lang="ko">표현</span></p>');
    expect(html).not.toContain("붙는 꼴");
    expect(html).not.toContain("비슷한 것");
  });

  it("표현이 아닌 단어에는 표현 표시가 없다", () => {
    expect(renderWord(word)).not.toContain("expression-tag");
  });
});
