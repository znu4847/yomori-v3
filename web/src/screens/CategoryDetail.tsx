import { useEffect } from "react";
import { useCategoryDetail } from "../api/categories";
import type { WordCell } from "../api/types";
import { QueryError } from "../parts/Feedback";
import { WordList, wordItem } from "../parts/WordList";
import type { DetailProps } from "../registry";
import { useApp, useNav } from "../state/app";
import { RecommendButton } from "./Recommend";
import { SummaryWordPill } from "./Summaries";
import "../styles/categories.css";

// 관리 화면에서 이름을 바꿨으면 지나온 길의 글자도 맞춘다.
function useCategoryLabel(nodeId: string, name: string | undefined) {
  const nav = useNav();
  useEffect(() => {
    if (name !== undefined) nav.updateLabel(nodeId, name);
  }, [name, nav, nodeId]);
}

export function CategoryDetail({ item, nodeId }: DetailProps) {
  const nav = useNav();
  const query = useCategoryDetail(Number(item.key));
  const data = query.isError ? undefined : query.data;
  useCategoryLabel(nodeId, data?.name);
  if (query.isError) return <QueryError error={query.error} retry={() => void query.refetch()} missing="없는 카테고리다" />;
  if (!data) return null;

  function chooseWord(word: WordCell) {
    const next = wordItem(word);
    if (next) nav.step(next, "category_word");
  }

  return <article className="category-detail">
    <header className="category-heading">
      <h1>{data.name}</h1>
      <p>단어 {data.word_count}</p>
      <RecommendButton seed={{ kind: "category", id: data.id, label: data.name }} />
    </header>
    {data.words.length
      ? <WordList entries={data.words.map((word) => ({ word }))} onWord={chooseWord} />
      : <p className="muted">아직 단어가 없다</p>}
  </article>;
}

// 이전 화면 요약. 이름과 단어 목록의 표기다.
// 표기의 한자를 따로 누르게 하지 않는다. 한자가 모두 눌리면 알약에 단어를 누를 자리가 남지 않는다.
export function CategorySummary({ item, nodeId }: DetailProps) {
  const { trail } = useApp();
  const nav = useNav();
  const query = useCategoryDetail(Number(item.key), true);
  const data = query.isError ? undefined : query.data;
  useCategoryLabel(nodeId, data?.name);
  if (query.isError) return <QueryError error={query.error} retry={() => void query.refetch()} missing="없는 카테고리다" />;
  if (!data) return null;

  const current = trail.current ? trail.nodes[trail.current] : null;
  const currentWordId = current?.kind === "word" ? current.key : undefined;

  return <article className="summary">
    <button type="button" className="category-summary-heading" onClick={() => nav.goTo(nodeId)}>
      <strong>{data.name}</strong>
      <span>단어 {data.word_count}</span>
    </button>
    <div className="pill-list summary-words">
      {data.words.map((word) => {
        const selected = word.readings.some(({ id }) => id === currentWordId);
        const next = wordItem(word, selected ? currentWordId : undefined);
        return <SummaryWordPill key={word.surface} word={word} selected={selected}
          onWord={next && (() => nav.stepFromParent(next, "category_word"))}>
          {word.surface}
        </SummaryWordPill>;
      })}
    </div>
  </article>;
}
