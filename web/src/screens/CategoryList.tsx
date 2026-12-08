import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { cleanName, useAcceptSuggestion, useAddCategory, useCategoryList, useRejectSuggestion } from "../api/categories";
import type { Suggestion } from "../api/categories";
import { ApiError } from "../api/fetch";
import type { CategoryItem } from "../api/types";
import { CategoryRow } from "../parts/CategoryRow";
import { QueryError } from "../parts/Feedback";
import { reveal } from "../parts/reveal";
import type { PickerProps } from "../registry";
import { useApp, useNav } from "../state/app";
import "../styles/categories.css";

function SuggestionRow({ suggestion, onAdded }: { suggestion: Suggestion; onAdded: (item: CategoryItem) => void }) {
  const accept = useAcceptSuggestion();
  const reject = useRejectSuggestion();
  const busy = accept.isPending || reject.isPending;
  return <li className="suggestion">
    <div className="suggestion-row">
      <div className="suggestion-text">
        <p className="suggestion-name">{suggestion.name}</p>
        <p className="suggestion-examples" lang="ja">{suggestion.examples.join(", ")}</p>
      </div>
      <button type="button" className="chip-button" disabled={busy} aria-label={suggestion.name + " 추가"}
        onClick={() => {
          reject.reset();
          // 목록을 다시 받으면 이 줄이 사라진다. 사라진 뒤에도 불리도록 약속으로 잇는다.
          accept.mutateAsync(suggestion.id).then(onAdded, () => undefined);
        }}>
        <span>추가</span>
      </button>
      <button type="button" className="chip-button quiet" disabled={busy} aria-label={suggestion.name + " 버림"}
        onClick={() => { accept.reset(); reject.mutate(suggestion.id); }}>
        <span>버림</span>
      </button>
    </div>
    {(accept.isError || reject.isError) && <p className="category-problem" role="alert">하지 못했다</p>}
  </li>;
}

// 고르는 곳의 카테고리 목록. 카테고리 추가, 추천된 카테고리, 목록이 한데 스크롤된다.
export function CategoryList({ compact, visible, canOpen }: PickerProps) {
  const { trail } = useApp();
  const nav = useNav();
  const list = useCategoryList();
  const add = useAddCategory();
  const [name, setName] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  // 방금 추가했거나 같은 이름이라 만들지 못한 줄을 강조한다. 추가한 줄은 보이는 곳으로 데려온다.
  // 같은 이름의 줄은 데려오지 않는다. 고칠 입력 칸과 그 아래의 알림이 화면 밖으로 밀려나기 때문이다.
  const [marked, setMarked] = useState<{ id: number; why: "added" | "same" } | null>(null);
  const toBring = useRef<number | null>(null);
  const typed = useRef(name);
  typed.current = name;
  const root = useRef<HTMLDivElement>(null);
  const current = trail.current ? trail.nodes[trail.current] : null;
  const selectedId = current?.kind === "category" ? current.key : undefined;
  const items = list.data?.items;
  const loaded = items !== undefined;
  const suggestions = list.data?.suggestions ?? [];
  const cleaned = cleanName(name);

  function bring(selector: string) {
    const scroller = root.current?.closest<HTMLElement>(".picker-view");
    const row = root.current?.querySelector<HTMLElement>(selector);
    if (scroller && row) reveal(scroller, row);
  }

  function markAdded(item: CategoryItem) {
    toBring.current = item.id;
    setMarked({ id: item.id, why: "added" });
  }

  // 한 번만 데려온다. 목록을 다시 받을 때마다 그 줄로 되돌아가지 않는다.
  useLayoutEffect(() => {
    if (toBring.current === null || !items?.some((item) => item.id === toBring.current)) return;
    toBring.current = null;
    bring(".category-mark.added .category-row");
  }, [marked, items]);

  // 추가한 줄의 강조는 잠깐이다. 남겨 두면 가려졌던 목록이 다시 보일 때마다 되풀이된다.
  useEffect(() => {
    if (marked?.why !== "added") return;
    const timer = setTimeout(() => setMarked((now) => (now === marked ? null : now)), 2000);
    return () => clearTimeout(timer);
  }, [marked]);

  // 좁아지거나 다시 보일 때 가운데에 열린 카테고리가 가려져 있으면 데려온다.
  useLayoutEffect(() => {
    if (visible) bring(".category-row.selected");
  }, [compact, visible, selectedId, loaded]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!cleaned || add.isPending) return;
    setProblem(null);
    setMarked(null);
    try {
      const created = await add.mutateAsync(cleaned);
      // 기다리는 사이에 다른 이름을 적기 시작했으면 지우지 않는다.
      setName((now) => (cleanName(now) === cleaned ? "" : now));
      markAdded(created);
    } catch (error) {
      if (!(error instanceof ApiError) || error.status !== 409) return setProblem("추가하지 못했다");
      setProblem("같은 이름이 있다");
      const same = (await list.refetch()).data?.items.find((item) => item.name === cleaned);
      // 목록을 기다리는 사이에 글자를 고쳤으면 알림이 이미 지워졌다. 강조도 하지 않는다.
      if (same && cleanName(typed.current) === cleaned) setMarked({ id: same.id, why: "same" });
    }
  }

  return <div ref={root} className={"category-list" + (compact ? " compact" : "")}>
    <form className="category-add" onSubmit={(event) => void submit(event)}>
      <input type="text" aria-label="새 카테고리 이름" placeholder="새 카테고리 이름" enterKeyHint="done"
        autoCapitalize="none" autoCorrect="off" autoComplete="off" spellCheck={false}
        value={name} onChange={(event) => {
          setName(event.target.value);
          setProblem(null);
          if (marked?.why === "same") setMarked(null);
        }} />
      <button type="submit" className="chip-button" disabled={!cleaned || add.isPending}><span>추가</span></button>
    </form>
    {problem && <p className="category-problem" role="alert">{problem}</p>}
    {list.isError && <QueryError error={list.error} retry={() => void list.refetch()} />}

    {suggestions.length > 0 && <section className="suggestions" aria-labelledby="suggestions-title">
      <h2 id="suggestions-title">추천된 카테고리</h2>
      <ul>
        {suggestions.map((suggestion) => <SuggestionRow key={suggestion.id} suggestion={suggestion}
          onAdded={markAdded} />)}
      </ul>
    </section>}

    {items && (items.length
      ? <ul className="category-rows">
          {items.map(({ id, name: label, word_count }) => <li key={id}
            className={marked?.id === id ? "category-mark " + marked.why : undefined}>
            <CategoryRow name={label} wordCount={word_count} selected={id === selectedId}
              onClick={canOpen("category")
                ? () => nav.openFromPicker("카테고리", { kind: "category", key: id, label }) : undefined} />
          </li>)}
        </ul>
      : <p className="category-empty">아직 카테고리가 없다</p>)}
  </div>;
}
