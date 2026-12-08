import { useSyncExternalStore } from "react";
import type { SearchResult } from "../api/types";

export const SEARCH_DELAY = 300;

export type SearchState = {
  // 칸에 적힌 그대로다. 보낼 때 앞뒤의 공백을 지운다.
  text: string;
  result: SearchResult | null;
  // 새 결과를 받는 중이다. 앞의 결과는 그대로 두고 흐리게 한다.
  pending: boolean;
  error: Error | null;
};

type Fetch = (query: string, signal: AbortSignal) => Promise<SearchResult>;

export function createSearchStore(fetchResult: Fetch) {
  let state: SearchState = { text: "", result: null, pending: false, error: null };
  // 바로 앞에 찾은 검색어다. 받지 못했으면 비운다.
  let sent = "";
  let timer: ReturnType<typeof setTimeout> | undefined;
  let request: AbortController | null = null;
  const listeners = new Set<() => void>();

  function set(next: Partial<SearchState>) {
    state = { ...state, ...next };
    for (const listener of listeners) listener();
  }

  function send(query: string, quiet = false) {
    request?.abort();
    const mine = request = new AbortController();
    sent = query;
    if (!quiet) set({ pending: true, error: null });
    // 늦게 온 앞선 검색의 답은 버린다.
    fetchResult(query, mine.signal).then((result) => {
      if (request === mine) set({ result, pending: false, error: null });
    }, (error: Error) => {
      if (request !== mine || quiet) return;
      sent = "";
      set({ result: null, pending: false, error });
    });
  }

  function search() {
    clearTimeout(timer);
    const query = state.text.trim();
    if (query && query !== sent) send(query);
  }

  return {
    getSnapshot: () => state,
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => { listeners.delete(listener); };
    },
    setText(text: string) {
      clearTimeout(timer);
      if (text.trim()) {
        set({ text });
        timer = setTimeout(search, SEARCH_DELAY);
      } else {
        request?.abort();
        request = null;
        sent = "";
        set({ text, result: null, pending: false, error: null });
      }
    },
    retry() {
      sent = "";
      search();
    },
    // 보이는 결과를 흐리게 하지 않고 다시 받는다. 받지 못하면 앞의 결과를 그대로 둔다.
    refresh() {
      if (sent && state.result && !state.pending) send(sent, true);
    },
  };
}

export type SearchStore = ReturnType<typeof createSearchStore>;

export function useSearchState(store: SearchStore) {
  return useSyncExternalStore(store.subscribe, store.getSnapshot);
}
