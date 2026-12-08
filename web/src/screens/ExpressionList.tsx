// 고르는 곳의 "표현". 표현만 카테고리별로 묶어 보인다. specs/screens/expression-list.md를 따른다.
import { useQuery } from "@tanstack/react-query";
import { useLayoutEffect, useRef } from "react";
import { fetchApi } from "../api/fetch";
import type { WordCell } from "../api/types";
import { QueryError } from "../parts/Feedback";
import { reveal } from "../parts/reveal";
import { WordList, kanjiItem, wordItem } from "../parts/WordList";
import type { PickerProps } from "../registry";
import { useApp, useNav } from "../state/app";
import type { Item } from "../state/trail";
import "../styles/expressions.css";

// category가 null이면 내가 부여한 카테고리가 없는 표현("분류 없음")이다.
export type ExpressionGroup = { category: { id: number; name: string } | null; items: WordCell[] };
export type ExpressionListData = { total: number; groups: ExpressionGroup[] };

export const expressionListKey = ["expressions"] as const;

export function useExpressionList() {
  return useQuery({
    queryKey: expressionListKey,
    queryFn: ({ signal }) => fetchApi<ExpressionListData>("/expressions", { signal }),
  });
}

export function ExpressionList({ compact, visible }: PickerProps) {
  const { trail } = useApp();
  const nav = useNav();
  const list = useExpressionList();
  const root = useRef<HTMLDivElement>(null);
  const current = trail.current ? trail.nodes[trail.current] : null;
  const selectedId = current?.kind === "word" ? current.key : undefined;
  const select = (item: Item) => nav.openFromPicker("표현", item);
  const loaded = list.data !== undefined;

  // 좁아지거나 다시 보일 때 가운데에 열린 표현이 가려져 있으면 데려온다.
  useLayoutEffect(() => {
    const scroller = root.current?.closest<HTMLElement>(".picker-view");
    const row = root.current?.querySelector<HTMLElement>(".word-cell.selected");
    if (visible && scroller && row) reveal(scroller, row);
  }, [compact, visible, selectedId, loaded]);

  return <div ref={root} className={"expression-list" + (compact ? " compact" : "")}>
    {list.isError && <QueryError error={list.error} retry={() => void list.refetch()} />}
    {list.data && (list.data.total
      ? <>
        <p className="expression-total">표현 {list.data.total.toLocaleString("ko-KR")}</p>
        {list.data.groups.map((group) => <section className="expression-group"
          key={group.category?.id ?? "none"} aria-label={group.category?.name ?? "분류 없음"}>
          <h2 className={group.category ? undefined : "uncategorized"}>
            <span>{group.category?.name ?? "분류 없음"}</span>
            <span className="expression-count">{group.items.length}</span>
          </h2>
          <WordList entries={group.items.map((word) => ({ word }))} columns={compact ? 1 : 3} selectedId={selectedId}
            onWord={(word) => { const item = wordItem(word); if (item) select(item); }}
            onKanji={(char) => select(kanjiItem(char))} />
        </section>)}
      </>
      : <div className="expression-empty">
        <p>아직 표현이 없다</p>
        <p className="muted">추가에서 "표현"으로 넣거나 표현 노트(<span lang="ja">표현/</span>)에 적는다</p>
      </div>)}
  </div>;
}
