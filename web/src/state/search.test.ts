import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SearchResult } from "../api/types";
import { SEARCH_DELAY, createSearchStore } from "./search";

type Call = {
  query: string;
  signal: AbortSignal;
  answer: (result: SearchResult) => Promise<void>;
  fail: (error: Error) => Promise<void>;
};

const resultOf = (q: string): SearchResult => ({
  q, kanji: [], words: [], categories: [], totals: { kanji: 0, words: 0, categories: 0 },
});

function setup() {
  const calls: Call[] = [];
  const store = createSearchStore((query, signal) => new Promise((resolve, reject) => {
    // 답을 받은 쪽의 then이 돌 때까지 기다린다.
    const settle = <T,>(finish: (value: T) => void) => async (value: T) => {
      finish(value);
      await Promise.resolve();
      await Promise.resolve();
    };
    calls.push({ query, signal, answer: settle(resolve), fail: settle(reject) });
  }));
  const type = (text: string, wait = SEARCH_DELAY) => {
    store.setText(text);
    vi.advanceTimersByTime(wait);
  };
  return { calls, store, type, state: store.getSnapshot };
}

describe("검색의 찾는 때", () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.useRealTimers(); });

  it("적다가 0.3초 멈추면 찾는다", () => {
    const { calls, store, state } = setup();
    store.setText("め");
    vi.advanceTimersByTime(SEARCH_DELAY - 1);
    store.setText("めい");
    vi.advanceTimersByTime(SEARCH_DELAY - 1);
    expect(calls).toHaveLength(0);
    expect(state()).toMatchObject({ text: "めい", pending: false });

    vi.advanceTimersByTime(1);
    expect(calls.map((call) => call.query)).toEqual(["めい"]);
    expect(state().pending).toBe(true);
  });

  it("한 글자로도 찾고 앞뒤의 공백은 지우고 보낸다", () => {
    const { calls, type, state } = setup();
    type(" 明　");
    expect(calls.map((call) => call.query)).toEqual(["明"]);
    expect(state().text).toBe(" 明　");
  });

  it("바로 앞에 찾은 것과 같으면 다시 찾지 않는다", async () => {
    const { calls, type } = setup();
    type("めい");
    await calls[0].answer(resultOf("めい"));
    type("めい ");
    type("めいx", SEARCH_DELAY - 1);
    type("めい");
    expect(calls).toHaveLength(1);

    type("めいじ");
    type("めい");
    expect(calls.map((call) => call.query)).toEqual(["めい", "めいじ", "めい"]);
  });

  it("늦게 온 앞선 검색의 답은 버린다", async () => {
    const { calls, type, state } = setup();
    type("め");
    type("めい");
    expect(calls[0].signal.aborted).toBe(true);

    await calls[1].answer(resultOf("めい"));
    await calls[0].answer(resultOf("め"));
    expect(state()).toMatchObject({ result: resultOf("めい"), pending: false });

    type("めいじ");
    type("めいじん");
    await calls[2].fail(new Error("늦은 오류"));
    expect(state()).toMatchObject({ result: resultOf("めい"), pending: true, error: null });
  });

  it("새 결과를 받는 동안 앞의 결과를 그대로 둔다", async () => {
    const { calls, type, state } = setup();
    type("め");
    expect(state()).toMatchObject({ result: null, pending: true });
    await calls[0].answer(resultOf("め"));
    expect(state()).toMatchObject({ result: resultOf("め"), pending: false });

    type("めい");
    expect(state()).toMatchObject({ result: resultOf("め"), pending: true });
    await calls[1].answer(resultOf("めい"));
    expect(state()).toMatchObject({ result: resultOf("めい"), pending: false });
  });

  it("검색어를 비우면 기다리지 않고 결과도 비운다", async () => {
    const { calls, store, type, state } = setup();
    type("めい");
    await calls[0].answer(resultOf("めい"));
    type("めいじ");
    store.setText("  ");
    expect(state()).toEqual({ text: "  ", result: null, pending: false, error: null });
    expect(calls[1].signal.aborted).toBe(true);
    await calls[1].answer(resultOf("めいじ"));
    expect(state().result).toBeNull();

    // 비운 뒤에는 같은 검색어도 다시 찾는다.
    type("めい");
    expect(calls).toHaveLength(3);

    store.setText("め");
    store.setText("");
    vi.advanceTimersByTime(SEARCH_DELAY);
    expect(calls).toHaveLength(3);
  });

  it("받지 못하면 앞의 결과를 지우고 다시 시도할 수 있다", async () => {
    const { calls, store, type, state } = setup();
    type("め");
    await calls[0].answer(resultOf("め"));
    type("めい");
    const error = new Error("서버에 연결하지 못했다");
    await calls[1].fail(error);
    expect(state()).toEqual({ text: "めい", result: null, pending: false, error });

    store.retry();
    expect(calls.map((call) => call.query)).toEqual(["め", "めい", "めい"]);
    expect(state()).toMatchObject({ pending: true, error: null });
    await calls[2].answer(resultOf("めい"));
    expect(state()).toMatchObject({ result: resultOf("めい"), pending: false, error: null });
  });

  it("오류 뒤에는 같은 검색어를 다시 적어도 찾는다", async () => {
    const { calls, type } = setup();
    type("めい");
    await calls[0].fail(new Error("오류"));
    type("めい");
    expect(calls).toHaveLength(2);
  });

  it("다시 받을 때는 흐리게 하지 않고, 받지 못해도 앞의 결과를 둔다", async () => {
    const { calls, store, type, state } = setup();
    store.refresh();
    expect(calls).toHaveLength(0);

    type("めい");
    await calls[0].answer(resultOf("めい"));
    store.refresh();
    expect(calls.map((call) => call.query)).toEqual(["めい", "めい"]);
    expect(state().pending).toBe(false);
    const fresh = { ...resultOf("めい"), totals: { kanji: 1, words: 0, categories: 0 } };
    await calls[1].answer(fresh);
    expect(state().result).toBe(fresh);

    store.refresh();
    await calls[2].fail(new Error("오류"));
    expect(state()).toMatchObject({ result: fresh, pending: false, error: null });

    // 다시 받는 중에 검색어가 바뀌면 새 검색의 답만 쓴다.
    store.refresh();
    type("めいじ");
    await calls[3].answer(resultOf("めい"));
    expect(state()).toMatchObject({ result: fresh, pending: true });
    await calls[4].answer(resultOf("めいじ"));
    expect(state().result).toEqual(resultOf("めいじ"));
  });

  it("바뀔 때마다 알린다", async () => {
    const { calls, store, type } = setup();
    const listener = vi.fn();
    const unsubscribe = store.subscribe(listener);
    type("め");
    expect(listener).toHaveBeenCalledTimes(2);
    await calls[0].answer(resultOf("め"));
    expect(listener).toHaveBeenCalledTimes(3);
    unsubscribe();
    type("めい");
    expect(listener).toHaveBeenCalledTimes(3);
  });
});
