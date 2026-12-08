import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { GrammarNote } from "../api/grammar";
import { Menu } from "../frame/Menu";
import { AppProvider } from "../state/app";
import { grammarBackUrl, grammarUrl, viewOf } from "../state/view";
import { GrammarBody, markGroups, PatternText, nextOpened, nextPeek, rubySpans, shortTitle, ThemeSections } from "./Grammar";

function render(node: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  return renderToStaticMarkup(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

const note: GrammarNote = {
  id: 3, title: "테마별 문법 정리", open: 2,
  themes: [
    { name: "동시발생", items: [
      { id: 11, pattern: "〜かたわら", meaning: "~하는 한편으로", open: 0,
        kanji: [{ text: "かたわら", spelling: "傍ら", ruby: [["傍", "かたわ"], ["ら", ""]], rare: false }], furigana: [],
        examples: [
          { id: 7, sentence: "仕事の傍ら、小説を書く。", pieces: [["仕事", "しごと"], ["の", ""], ["傍", "かたわ"], ["ら、", ""],
            ["小説", "しょうせつ"], ["を", ""], ["書", "か"], ["く。", ""]], korean: "일하는 한편으로 소설을 쓴다.",
          written_by: "에이전트", unsure: false, unsure_reason: null, highlights: [[3, 5]] },
          { id: 8, sentence: "駅へ行くかたわら、郵便局に寄った。", pieces: [["駅", "えき"], ["へ", ""], ["行", "い"], ["くかたわら、", ""],
            ["郵便局", "ゆうびんきょく"], ["に", ""], ["寄", "よ"], ["った。", ""]], korean: "역에 가는 한편으로 우체국에 들렀다.",
          written_by: "에이전트", unsure: true, unsure_reason: "한 번의 일에는 ついでに가 맞다", highlights: [[4, 8]] },
        ], marked: false },
      { id: 12, pattern: "〜をおいて〜ない", meaning: "~를 제외하고 ~없다", open: 1,
        kanji: [
          { text: "おいて", spelling: "措いて", ruby: [["措", "お"], ["いて", ""]], rare: false },
          { text: "おいて", spelling: "置いて", ruby: [["置", "お"], ["いて", ""]], rare: true },
        ], furigana: [], examples: [], marked: false },
    ] },
    { name: "부정", items: [
      { id: 13, pattern: "〜を余儀なくされる", meaning: "어쩔 수 없이 ~하게 되다 <문말>", open: 0, kanji: [],
        furigana: [{ text: "余儀なく", ruby: [["余儀", "よぎ"], ["なく", ""]] }], examples: [], marked: false },
    ] },
  ],
};

describe("주소", () => {
  it("문법 페이지는 ?view=grammar이고 어디서 왔는지와 노트, 문형을 싣는다", () => {
    expect(viewOf("?view=grammar&note=3")).toBe("grammar");
    expect(grammarUrl("http://h/?view=grid", {})).toBe("/?view=grammar&from=grid");
    expect(grammarUrl("http://h/?fps", { note: 3, item: 12 })).toBe("/?fps=&view=grammar&from=sphere&note=3#g12");
    expect(grammarBackUrl("http://h/?view=grammar&from=grid&note=3#g12")).toBe("/?view=grid");
    expect(grammarBackUrl("http://h/?fps=&view=grammar&note=3")).toBe("/?fps=");
  });
});

describe("후리가나", () => {
  it("문형의 한자 말에 읽기를 단다. 긴 것이 먼저다", () => {
    expect(rubySpans("〜を余儀なくされる", [{ text: "余儀なく", ruby: [["余儀", "よぎ"], ["なく", ""]] }])).toEqual([
      "〜を", [["余儀", "よぎ"], ["なく", ""]], "される",
    ]);
    expect(rubySpans("〜に言わせれば・〜に言わせると", [{ text: "言わせ", ruby: [["言", "い"], ["わせ", ""]] }])).toEqual([
      "〜に", [["言", "い"], ["わせ", ""]], "れば・〜に", [["言", "い"], ["わせ", ""]], "ると",
    ]);
    expect(rubySpans("〜まい", [])).toEqual(["〜まい"]);
  });

  it("히라가나 뒤에 괄호로 한자 표기를 덧붙이고 드묾은 옅게 보인다", () => {
    const html = render(<PatternText item={note.themes[0].items[1]} />);
    expect(html).toContain("〜をおいて〜ない");
    expect(html).toContain('<span class="grammar-kanji">（<span><ruby>措<rt>お</rt></ruby>いて</span>・'
      + '<span class="rare" title="드물게 쓰는 표기"><ruby>置<rt>お</rt></ruby>いて</span>）</span>');
  });
});

describe("문법 페이지", () => {
  it("테마 목차와 테마별 문형, 뜻, 확인 중인 수를 보인다", () => {
    const html = render(<GrammarBody note={note} />);
    expect(html).toContain('<nav class="grammar-toc" aria-label="테마 목차">');
    expect(html.match(/class="grammar-toc-entry/g)).toHaveLength(2);
    expect(html).toContain('<h2 id="grammar-theme-0"');
    expect(html).toContain('id="g12"');
    expect(html).toContain("<ruby>余儀<rt>よぎ</rt></ruby>なく");
    expect(html).toContain("~하는 한편으로");
    expect(html).toContain("확인 중 2건");
    // 열린 후보가 있는 문형에도 작게 적는다.
    expect(html.match(/<span class="grammar-item-open">확인 중<\/span>/g)).toHaveLength(1);
    expect(html).toContain("&lt;문말&gt;");
  });

  it("머리의 제목은 \"문법 정리\"를 떼고 보이고, 전체 제목은 title로 남긴다(50)", () => {
    const html = render(<GrammarBody note={note} />);
    expect(html).toContain('<h1 class="grammar-title" title="테마별 문법 정리">테마별</h1>');
    expect(shortTitle("테마별 문법 정리")).toBe("테마별");
    expect(shortTitle("문법 정리")).toBe("문법 정리");
    expect(shortTitle("N1 기능어")).toBe("N1 기능어");
  });
});

describe("스크롤 위치 표시", () => {
  it("스크롤 칸 옆에 두고, 재기 전에는 감춰 둔다. 읽는 프로그램에는 보이지 않는다", () => {
    const html = render(<GrammarBody note={note} />);
    expect(html).toContain('<div class="grammar-scroll-area"><div class="grammar-scroll">');
    expect(html).toContain('<div aria-hidden="true" class="grammar-scrollbar off">');
    expect(html).toContain('class="grammar-scrollbar-thumb"');
    expect(html).not.toContain("grammar-scrollbar-bubble");
  });
});

describe("예문", () => {
  it("문형 아래에 후리가나를 단 예문과 한국어, 에이전트 표시를 보인다", () => {
    const html = render(<GrammarBody note={note} />);
    expect(html).toContain('<label class="grammar-hide"><input type="checkbox" aria-label="예문 표시" checked=""/>예</label>');
    expect(html.match(/<li class="grammar-example/g)).toHaveLength(2);
    expect(html).toContain('<p class="grammar-sentence" lang="ja"><ruby>仕事<rt>しごと</rt></ruby>の'
      + '<mark class="grammar-mark"><ruby>傍<rt>かたわ</rt></ruby>ら</mark>、');
    expect(html).toContain('<p class="grammar-korean"><span class="grammar-mask">일하는 한편으로 소설을 쓴다.</span></p>');
    expect(html.match(/<span class="grammar-agent">에이전트<\/span>/g)).toHaveLength(2);
  });

  it("가나 조각은 그 안에서 나누어 표시한다", () => {
    const html = render(<GrammarBody note={note} />);
    expect(html).toContain('<ruby>行<rt>い</rt></ruby>く<mark class="grammar-mark">かたわら</mark>、');
  });

  it("조각을 이은 것이 문장과 다르면 표시하지 않는다", () => {
    const [mine] = note.themes[0].items[0].examples;
    const item = { ...note.themes[0].items[0], examples: [{ ...mine, sentence: "仕事の傍ら、小説を書いた。" }] };
    const html = render(<GrammarBody note={{ ...note, themes: [{ ...note.themes[0], items: [item] }] }} />);
    expect(html).toContain("<ruby>傍<rt>かたわ</rt></ruby>ら、");
    expect(html).not.toContain("grammar-mark");
  });

  it("확인 필요인 예문은 까닭과 맞음, 지움을 보인다", () => {
    const html = render(<GrammarBody note={note} />);
    expect(html).toContain('<li class="grammar-example unsure">');
    expect(html).toContain('<span class="grammar-unsure">확인 필요</span><span class="grammar-unsure-reason">한 번의 일에는 ついでに가 맞다</span>');
    expect(html.match(/<div class="grammar-example-actions">/g)).toHaveLength(1);
    expect(html).toContain('aria-label="駅へ行くかたわら、郵便局に寄った。 맞음"');
    expect(html).toContain('aria-label="駅へ行くかたわら、郵便局に寄った。 지움"');
  });

  it("내가 쓴 예문은 표시 줄을 두지 않는다", () => {
    const [mine] = note.themes[0].items[0].examples;
    const item = { ...note.themes[0].items[0], examples: [{ ...mine, written_by: "나" as const }] };
    const html = render(<GrammarBody note={{ ...note, themes: [{ ...note.themes[0], items: [item] }] }} />);
    expect(html).toContain('<p class="grammar-korean"><span class="grammar-mask">일하는 한편으로 소설을 쓴다.</span></p>');
    expect(html).not.toContain("grammar-example-tags");
  });
});

describe("예문의 표시", () => {
  const pieces: [string, string][] = [["仕事", "しごと"], ["の", ""], ["傍", "かたわ"], ["ら、", ""], ["小説", "しょうせつ"], ["を", ""]];

  it("가나 조각은 표시의 경계에서 나눈다", () => {
    expect(markGroups(pieces, [[3, 5]])).toEqual([
      { mark: false, pieces: [["仕事", "しごと"], ["の", ""]] },
      { mark: true, pieces: [["傍", "かたわ"], ["ら", ""]] },
      { mark: false, pieces: [["、", ""], ["小説", "しょうせつ"], ["を", ""]] },
    ]);
  });

  it("한자 조각의 가운데서 시작하거나 끝나면 그 조각을 통째로 표시한다", () => {
    expect(markGroups(pieces, [[1, 3]])).toEqual([
      { mark: true, pieces: [["仕事", "しごと"], ["の", ""]] },
      { mark: false, pieces: [["傍", "かたわ"], ["ら、", ""], ["小説", "しょうせつ"], ["を", ""]] },
    ]);
    expect(markGroups(pieces, [[4, 7]])).toEqual([
      { mark: false, pieces: [["仕事", "しごと"], ["の", ""], ["傍", "かたわ"]] },
      { mark: true, pieces: [["ら、", ""], ["小説", "しょうせつ"]] },
      { mark: false, pieces: [["を", ""]] },
    ]);
  });

  it("표시가 여럿이면 따로 묶는다", () => {
    const one: [string, string][] = [["ひとり", ""], ["都市部", "としぶ"], ["のみならず、", ""]];
    expect(markGroups(one, [[0, 3], [6, 11]])).toEqual([
      { mark: true, pieces: [["ひとり", ""]] },
      { mark: false, pieces: [["都市部", "としぶ"]] },
      { mark: true, pieces: [["のみならず", ""]] },
      { mark: false, pieces: [["、", ""]] },
    ]);
  });

  it("표시가 없으면 그대로 두고, 문장 밖으로 나간 표시는 끝에서 자른다", () => {
    expect(markGroups(pieces, [])).toEqual([{ mark: false, pieces }]);
    expect(markGroups([], [[0, 2]])).toEqual([]);
    expect(markGroups(pieces, [[3, 40]])).toEqual([
      { mark: false, pieces: [["仕事", "しごと"], ["の", ""]] },
      { mark: true, pieces: [["傍", "かたわ"], ["ら、", ""], ["小説", "しょうせつ"], ["を", ""]] },
    ]);
  });
});

describe("메뉴", () => {
  it("햄버거 메뉴에 문법이 있다", () => {
    const html = render(<AppProvider><Menu picker="한자" close={() => undefined}
      showOverlay={() => undefined} showToast={() => undefined} /></AppProvider>);
    expect(html).toContain("<span>문법</span><span class=\"menu-hint\">문법 노트</span>");
  });
});

describe("가린 뜻 잠깐 보기(51)", () => {
  it("가림막을 누르면 보이고, 같은 것을 다시 누르면 가리고, 다른 것을 누르면 그것만 보인다", () => {
    const a = { id: "a" };
    const b = { id: "b" };
    expect(nextPeek(null, a)).toBe(a);
    expect(nextPeek(a, a)).toBeNull();
    expect(nextPeek(a, b)).toBe(b);
    expect(nextPeek(a, null)).toBeNull();
    expect(nextPeek<object>(null, null)).toBeNull();
  });
});

describe("감춘 예문 펼치기(52)", () => {
  it("예문을 감췄을 때 펼친 문형의 예문만 보이고, 예문이 있는 문형만 누를 수 있다", () => {
    const html = render(<ThemeSections themes={note.themes} examples={false} openId={11} onOpen={() => {}} />);
    expect(html).toContain("일하는 한편으로 소설을 쓴다.");
    expect(html.match(/class="grammar-examples"/g)).toHaveLength(1);
    expect(html).toContain('<li class="grammar-item can-open" id="g11">');
    expect(html).toContain('<li class="grammar-item" id="g12">');
  });

  it("누르면 펼치고, 같은 것을 다시 누르면 접고, 다른 것을 누르면 그것만 펼친다. 다른 노트의 것은 없는 것으로 본다", () => {
    expect(nextOpened(null, 3, 11)).toEqual({ note: 3, id: 11 });
    expect(nextOpened({ note: 3, id: 11 }, 3, 11)).toBeNull();
    expect(nextOpened({ note: 3, id: 11 }, 3, 13)).toEqual({ note: 3, id: 13 });
    expect(nextOpened({ note: 4, id: 11 }, 3, 11)).toEqual({ note: 3, id: 11 });
  });

  it("펼친 것이 없으면 예문이 하나도 없고, 예문을 보일 때는 누를 수 없다", () => {
    const closed = render(<ThemeSections themes={note.themes} examples={false} openId={null} onOpen={() => {}} />);
    expect(closed).not.toContain("grammar-examples");
    const shown = render(<ThemeSections themes={note.themes} examples />);
    expect(shown).toContain("일하는 한편으로 소설을 쓴다.");
    expect(shown).not.toContain("can-open");
  });
});
