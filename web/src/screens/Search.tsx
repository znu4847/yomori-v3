import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { fetchApi } from "../api/fetch";
import type { SearchResult } from "../api/types";
import { CategoryRow } from "../parts/CategoryRow";
import { QueryError } from "../parts/Feedback";
import { KanjiTile } from "../parts/KanjiTile";
import { WordList, kanjiItem, wordItem } from "../parts/WordList";
import { reveal } from "../parts/reveal";
import type { PickerProps } from "../registry";
import { useApp, useNav } from "../state/app";
import { createSearchStore, useSearchState } from "../state/search";
import type { Item } from "../state/trail";

const japanese = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/u;

let searchInput: HTMLInputElement | null = null;

// 메뉴에서 검색을 골랐을 때 커서를 검색 칸에 둔다. 누른 그 자리에서 불러야 아이패드의 자판이 올라온다.
export function focusSearch() {
  searchInput?.focus();
}

// 좁은 화면의 탭에서 검색으로 올 때. 찾던 것이 있으면 자판을 올리지 않는다.
export function focusEmptySearch() {
  if (searchInput && !searchInput.value) searchInput.focus();
}

function findWords(query: string, signal: AbortSignal) {
  return fetchApi<SearchResult>("/search?q=" + encodeURIComponent(query), { signal });
}

export function Search({ compact, visible, canOpen }: PickerProps) {
  const { trail } = useApp();
  const nav = useNav();
  const queryClient = useQueryClient();
  const [store] = useState(() => createSearchStore(findWords));
  const { text, result, pending, error } = useSearchState(store);
  const results = useRef<HTMLDivElement>(null);
  const current = trail.current ? trail.nodes[trail.current] : null;

  // "맞음"처럼 단어장을 고친 뒤에는 보이는 결과의 점도 다시 받는다.
  useEffect(() => queryClient.getMutationCache().subscribe((event) => {
    if (event.type === "updated" && event.action.type === "success") store.refresh();
  }), [queryClient, store]);

  const query = result?.q;
  useLayoutEffect(() => {
    if (results.current) results.current.scrollTop = 0;
  }, [query]);

  // 좁아지거나 다시 보일 때 가운데에 열린 결과가 가려져 있으면 데려온다.
  useLayoutEffect(() => {
    const selected = results.current?.querySelector<HTMLElement>(".selected");
    if (visible && selected) reveal(results.current!, selected);
  }, [compact, visible, current?.kind, current?.key]);

  function clear() {
    store.setText("");
    focusSearch();
  }

  const select = (item: Item) => nav.openFromPicker("검색", item);
  const groups = result ? [
    {
      title: "한자", total: result.totals.kanji, shown: result.kanji.length, empty: "맞는 한자가 없다",
      body: <div className="search-kanji">
        {result.kanji.map((item) => <KanjiTile key={item.char} char={item.char} status={item.status}
          hasReview={item.has_review} selected={current?.kind === "kanji" && current.key === item.char}
          onClick={() => select(kanjiItem(item.char))} />)}
      </div>,
    },
    {
      title: "단어", total: result.totals.words, shown: result.words.length, empty: "맞는 단어가 없다",
      body: <WordList entries={result.words.map((word) => ({ word }))} columns={compact ? 1 : 3}
        selectedId={current?.kind === "word" ? current.key : undefined}
        onWord={(word) => { const item = wordItem(word); if (item) select(item); }}
        onKanji={(char) => select(kanjiItem(char))} />,
    },
    {
      title: "카테고리", total: result.totals.categories, shown: result.categories.length, empty: "맞는 카테고리가 없다",
      body: <div className="search-categories">
        {result.categories.map(({ id, name, word_count }) => <CategoryRow key={id} name={name} wordCount={word_count}
          selected={current?.kind === "category" && current.key === id}
          onClick={canOpen("category") ? () => select({ kind: "category", key: id, label: name }) : undefined} />)}
      </div>,
    },
  ] : [];
  // 좁아졌을 때 결과가 없는 묶음은 아래로 모은다. 정렬이 안정적이라 나머지의 차례는 그대로다.
  if (compact) groups.sort((a, b) => Number(!a.total) - Number(!b.total));

  return <div className={"search" + (compact ? " compact" : "")}>
    <div className="search-head">
      <div className="search-box">
        <svg className="search-icon" viewBox="0 0 20 20" aria-hidden="true">
          <circle cx="8.5" cy="8.5" r="5.75" /><path d="m13 13 5 5" />
        </svg>
        <input ref={(element) => { searchInput = element; }} type="text" inputMode="search" enterKeyHint="search"
          aria-label="검색어" autoCapitalize="none" autoCorrect="off" autoComplete="off" spellCheck={false}
          lang={japanese.test(text) ? "ja" : undefined}
          value={text} onChange={(event) => store.setText(event.target.value)} />
        {text && <button type="button" className="search-clear" aria-label="검색어 지우기" onClick={clear}>
          <svg viewBox="0 0 20 20" aria-hidden="true"><path d="m5 5 10 10m0-10L5 15" /></svg>
        </button>}
      </div>
      {(!compact || !text.trim()) && <p className="search-hint">표기, 읽기, 한국어 뜻, 카테고리 이름으로 찾는다</p>}
      {error && <QueryError error={error} retry={store.retry} />}
    </div>
    <div ref={results} className={"search-results" + (pending ? " stale" : "")}>
      {groups.map(({ title, total, shown, empty, body }) =>
        <section className={"search-group" + (total ? "" : " empty")} key={title}>
          <h2>{title} {total}</h2>
          {total ? body : !compact && <p className="search-note">{empty}</p>}
          {shown < total && <p className="search-note">처음 {shown}개만 보인다</p>}
        </section>)}
    </div>
  </div>;
}
