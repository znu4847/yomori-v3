// 문형의 체크(44)와 지금의 테마 띠, 후리가나 숨기기. specs/screens/grammar.md
import { MutationObserver, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { readFileSync } from "node:fs";
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { markMutation, setMarkIn } from "../api/grammar";
import type { GrammarItem, GrammarNote } from "../api/grammar";
import { GrammarBody, markedCount, markedIds, visibleThemes } from "./Grammar";

function item(id: number, pattern: string, marked = false): GrammarItem {
  return { id, pattern, meaning: "뜻 " + id, open: 0, kanji: [], furigana: [], examples: [], marked };
}

const note: GrammarNote = {
  id: 3, title: "테마별", open: 0,
  themes: [
    { name: "동시발생", items: [item(11, "〜かたわら", true), item(12, "〜がてら")] },
    { name: "부정", items: [item(13, "〜まい")] },
    { name: "한정", items: [item(14, "〜をおいて", true)] },
  ],
};
const none: GrammarNote = { ...note, themes: note.themes.map((theme) => ({ ...theme, items: theme.items.map((one) => ({ ...one, marked: false })) })) };

function storage(values: Record<string, string>) {
  const store = new Map(Object.entries(values));
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => void store.set(key, value),
  });
  return store;
}

function render(node: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  return renderToStaticMarkup(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

afterEach(() => vi.unstubAllGlobals());

describe("별", () => {
  it("문형 줄 오른쪽에 체크 단추. 체크 전 ☆, 체크하면 ★이고 눌림 상태와 한국어 이름이 있다", () => {
    const html = render(<GrammarBody note={note} />);
    expect(html).toContain('<button type="button" class="grammar-star on" aria-pressed="true" aria-label="〜かたわら 체크" title="체크 풀기">★</button>');
    expect(html).toContain('<button type="button" class="grammar-star" aria-pressed="false" aria-label="〜がてら 체크" title="체크하기">☆</button>');
    expect(html.match(/class="grammar-star/g)).toHaveLength(4);
  });
});

describe("체크한 것만", () => {
  it("머리에 체크한 수가 든 칩. 처음은 꺼져 있고 모든 문형이 보인다", () => {
    expect(markedCount(note)).toBe(2);
    const html = render(<GrammarBody note={note} />);
    expect(html).toContain('<button type="button" class="grammar-only" aria-pressed="false" aria-label=');
    expect(html).toContain('aria-label="체크한 것만 (2)"');
    expect(html).toContain("★ 2");
    expect(html.match(/class="grammar-toc-entry/g)).toHaveLength(3);
    expect(html.match(/<li class="grammar-item"/g)).toHaveLength(4);
  });

  it("켜면 체크한 문형만, 그것이 있는 테마만 본문과 목차에 보인다. 켠 것은 이 브라우저에 기억한다", () => {
    storage({ "yomori.grammar.onlyMarked": "1" });
    const html = render(<GrammarBody note={note} />);
    expect(html).toContain('<button type="button" class="grammar-only" aria-pressed="true" aria-label=');
    expect(html.match(/class="grammar-toc-entry/g)).toHaveLength(2);
    expect(html).not.toContain("부정");
    expect(html).toContain('id="g11"');
    expect(html).toContain('id="g14"');
    expect(html).not.toContain('id="g12"');
    expect(html).not.toContain('id="g13"');
  });

  it("체크한 것이 없으면 체크하는 법을 알린다", () => {
    storage({ "yomori.grammar.onlyMarked": "1" });
    const html = render(<GrammarBody note={none} />);
    expect(html).toContain('aria-label="체크한 것만 (0)"');
    expect(html).toContain('<p class="grammar-empty">체크한 문형이 없다. 문형 오른쪽의 ☆를 누르면 체크된다</p>');
    expect(html).not.toContain("grammar-toc-entry");
    expect(html).not.toContain('<li class="grammar-item"');
  });

  it("주소의 문형(#g12)으로 왔으면 체크하지 않은 그 문형도 잡아 둔다. 확인 목록에서 뛰어 온 것이다", () => {
    storage({ "yomori.grammar.onlyMarked": "1" });
    vi.stubGlobal("window", { location: { hash: "#g12" } });
    const html = render(<GrammarBody note={note} />);
    expect(html).toContain('id="g12"');
    expect(html).not.toContain('id="g13"');
  });

  it("켤 때 잡아 둔 문형은 체크를 풀어도 남는다. 다시 켤 때 새로 잡는다", () => {
    const kept = markedIds(note);
    expect([...kept]).toEqual([11, 14]);
    const unmarked = setMarkIn(note, 11, false);
    expect(visibleThemes(unmarked.themes, true, kept).map((theme) => [theme.name, theme.items.map((one) => one.id)])).toEqual([
      ["동시발생", [11]], ["한정", [14]],
    ]);
    expect(visibleThemes(unmarked.themes, true, markedIds(unmarked)).map((theme) => theme.name)).toEqual(["한정"]);
    // 끄면 거르지 않는다
    expect(visibleThemes(unmarked.themes, false, new Set()).map((theme) => theme.items.length)).toEqual([2, 1, 1]);
    // 남은 문형의 별은 ☆로 바뀌고 수는 줄어든다
    expect(markedCount(unmarked)).toBe(1);
  });
});

describe("체크 바꾸기", () => {
  function setup(response: () => Promise<Response>) {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
    client.setQueryData(["grammar", "note", 3], note);
    const fetch = vi.fn(async (_path: string, _init?: RequestInit) => response());
    vi.stubGlobal("fetch", fetch);
    const observer = new MutationObserver(client, markMutation(client));
    const marked = (id: number) => client.getQueryData<GrammarNote>(["grammar", "note", 3])!
      .themes.flatMap((theme) => theme.items).find((one) => one.id === id)!.marked;
    return { client, fetch, observer, marked };
  }

  it("누르면 바로 바뀌고 서버에 새 상태를 보낸다", async () => {
    let answer!: (response: Response) => void;
    const { fetch, observer, marked } = setup(() => new Promise((resolve) => { answer = resolve; }));
    const done = observer.mutate({ id: 12, marked: true });
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled());
    expect(marked(12)).toBe(true);
    const [path, init] = fetch.mock.calls[0];
    expect(path).toBe("/api/grammar/items/12/mark");
    expect(init?.method).toBe("PUT");
    expect(JSON.parse(String(init?.body))).toEqual({ marked: true });
    answer(new Response(JSON.stringify({ id: 12, marked: true }), { status: 200 }));
    await done;
    expect(marked(12)).toBe(true);
  });

  function reply(marked: boolean) {
    return new Response(JSON.stringify({ id: 12, marked }), { status: 200 });
  }

  it("같은 문형을 빨리 두 번 누르면 차례로 보내고, 먼저 온 답이 나중에 누른 것을 덮지 않는다", async () => {
    const answers: ((response: Response) => void)[] = [];
    const { fetch, observer, client, marked } = setup(() => new Promise((resolve) => { answers.push(resolve); }));
    const second = new MutationObserver(client, markMutation(client));
    const first = observer.mutate({ id: 12, marked: true });
    const then = second.mutate({ id: 12, marked: false });
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
    expect(marked(12)).toBe(false);
    answers[0](reply(true));
    await first;
    // 먼저 누른 것의 답이 와도 나중에 누른 것이 보인다
    expect(marked(12)).toBe(false);
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
    expect(fetch.mock.calls.map(([, init]) => JSON.parse(String(init?.body)).marked)).toEqual([true, false]);
    answers[1](reply(false));
    await then;
    expect(marked(12)).toBe(false);
  });

  it("나중에 누른 것이 실패하면 서버에 들어간 마지막 상태로 돌아간다", async () => {
    let calls = 0;
    const { client, observer, marked } = setup(async () => ++calls === 1 ? reply(true)
      : new Response(JSON.stringify({ code: "server_error", message: "서버에서 오류가 났다" }), { status: 500 }));
    const second = new MutationObserver(client, markMutation(client));
    const first = observer.mutate({ id: 12, marked: true });
    const then = second.mutate({ id: 12, marked: false });
    await first;
    await expect(then).rejects.toThrow("서버에서 오류가 났다");
    expect(marked(12)).toBe(true);
  });

  it("체크하느라 멈춘 노트 받기는 체크가 끝난 뒤 다시 받게 한다(맞음, 지움 뒤의 새 예문)", async () => {
    const { client, observer } = setup(async () => reply(true));
    let fetched = 0;
    const loading = client.fetchQuery({ queryKey: ["grammar", "note", 3], staleTime: 0,
      queryFn: () => new Promise<GrammarNote>((resolve) => { fetched += 1; setTimeout(() => resolve(note), 50); }) }).catch(() => null);
    expect(client.isFetching({ queryKey: ["grammar", "note"] })).toBe(1);
    await observer.mutate({ id: 12, marked: true });
    await loading;
    expect(fetched).toBe(1);
    expect(client.getQueryState(["grammar", "note", 3])?.isInvalidated).toBe(true);
  });

  it("실패하면 되돌린다. 다른 문형의 바꾼 것은 그대로다", async () => {
    const { client, observer, marked } = setup(async () =>
      new Response(JSON.stringify({ code: "server_error", message: "서버에서 오류가 났다" }), { status: 500 }));
    client.setQueryData<GrammarNote>(["grammar", "note", 3], (old) => setMarkIn(old!, 13, true));
    await expect(observer.mutate({ id: 11, marked: false })).rejects.toThrow("서버에서 오류가 났다");
    expect(marked(11)).toBe(true);
    expect(marked(13)).toBe(true);
  });
});

describe("지금의 테마 띠", () => {
  it("머리 아래에 자리를 늘 두고, 재기 전에는 글을 감춘다. 목차는 첫 테마를 지금의 것으로 강조한다", () => {
    const html = render(<GrammarBody note={note} />);
    expect(html).toContain('<div class="grammar-current" aria-hidden="true"><span class="grammar-current-name off">동시발생</span></div>');
    expect(html).toContain('<button type="button" class="grammar-toc-entry active" aria-current="true">동시발생</button>');
    expect(html.match(/aria-current/g)).toHaveLength(1);
  });
});

describe("후리가나 표시", () => {
  const ruby: GrammarNote = { ...note, themes: [{ name: "한정", items: [{ ...item(15, "〜を余儀なくされる"),
    furigana: [{ text: "余儀なく", ruby: [["余儀", "よぎ"], ["なく", ""]] }] }] }] };

  it("예문 표시 오른쪽의 체크 상자. 처음은 켜져 있다", () => {
    const html = render(<GrammarBody note={ruby} />);
    expect(html).toContain('<input type="checkbox" aria-label="예문 표시" checked=""/>예</label><label class="grammar-hide"><input type="checkbox" aria-label="후리가나 표시" checked=""/>후리가나</label>');
    expect(html).toContain('<div class="grammar-scroll">');
  });

  it("켜면 스크롤 칸의 후리가나를 감춘다. 후리가나는 그대로 두어 자리를 지킨다. 이 브라우저에 기억한다", () => {
    storage({ "yomori.grammar.hideFurigana": "1" });
    const html = render(<GrammarBody note={ruby} />);
    expect(html).toContain('aria-label="후리가나 표시"/>후리가나');
    expect(html).toContain('<div class="grammar-scroll no-furigana">');
    expect(html).toContain("<ruby>余儀<rt>よぎ</rt></ruby>");
  });

  it("감추는 것은 visibility다. 줄의 높이와 줄바꿈이 바뀌지 않는다", () => {
    const css = readFileSync(new URL("../styles/grammar.css", import.meta.url), "utf8");
    const rule = css.match(/\.no-furigana rt\s*\{([^}]*)\}/);
    expect(rule?.[1]).toContain("visibility: hidden");
    expect(rule?.[1]).not.toMatch(/display|font-size|height/);
  });
});

describe("뜻 표시", () => {

  it("후리가나 오른쪽의 체크 상자. 처음은 켜져 있고 뜻이 보인다", () => {
    const html = render(<GrammarBody note={note} />);
    expect(html).toContain('aria-label="후리가나 표시" checked=""/>후리가나</label><label class="grammar-hide"><input type="checkbox" aria-label="뜻 표시" checked=""/>뜻</label>');
    expect(html).not.toContain("no-meaning");
    expect(html).toContain('<span class="grammar-mask">');
  });

  it("끄면 스크롤 칸이 뜻을 가린다. 이 브라우저에 기억한다", () => {
    storage({ "yomori.grammar.hideMeanings": "1" });
    const html = render(<GrammarBody note={note} />);
    expect(html).toContain('aria-label="뜻 표시"/>뜻</label>');
    expect(html).toContain('<div class="grammar-scroll no-meaning">');
  });
});
