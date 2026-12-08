import type { ReactNode } from "react";
import { useKanjiDetail, useWordDetail } from "../api/hooks";
import type { WordCell } from "../api/types";
import { Glosses } from "../parts/DetailParts";
import { QueryError } from "../parts/Feedback";
import { Readings } from "../parts/Readings";
import { isKanaOnly, kanjiItem, wordItem } from "../parts/WordList";
import type { DetailProps } from "../registry";
import { useApp, useNav } from "../state/app";
import { viaText } from "../state/trail";
import { ComponentKanjiList, useWordLabel } from "./WordDetail";

// 요약의 단어 알약. 알약 전체가 그 단어로 가는 자리이고, 안에 든 것(표기)은 부르는 쪽이 그린다.
// 알약에는 뜻의 자리가 없어 한자와 단어를 가를 수 없다. 표기의 한자를 따로 누르지 않는다.
export function SummaryWordPill({ word, selected, onWord, children }: {
  word: WordCell;
  selected: boolean;
  onWord?: () => void;
  children: ReactNode;
}) {
  return <div className="pill-action summary-pill" lang="ja">
    <button type="button" className="word-hit" aria-label={word.surface}
      aria-current={selected || undefined} disabled={!onWord} onClick={onWord} />
    <span className={"pill summary-word" + (selected ? " selected" : "")}>{children}</span>
  </div>;
}

export function KanjiSummary({ item, nodeId }: DetailProps) {
  const { trail } = useApp();
  const nav = useNav();
  const query = useKanjiDetail(String(item.key), true);
  if (query.isError) return <QueryError error={query.error} retry={() => void query.refetch()} />;
  if (!query.data) return null;

  const data = query.data;
  const current = trail.current ? trail.nodes[trail.current] : null;
  const currentWordId = current?.kind === "word" ? current.key : undefined;
  const words = new Map<string, { word: WordCell; selected: boolean }>();
  for (const { words: group } of data.groups) {
    for (const word of group) {
      const old = words.get(word.surface);
      const selected = word.readings.some(({ id }) => id === currentWordId);
      if (!old || (selected && !old.selected)) words.set(word.surface, { word, selected });
    }
  }
  return <article className="summary">
    <button type="button" className="kanji-summary-heading" onClick={() => nav.goTo(nodeId)}>
      <span className="summary-kanji" lang="ja">{data.char}</span>
      <span>{data.meaning || (data.status === "임시" ? "처리 중" : "")}</span>
    </button>
    <Readings on={data.on} kun={data.kun} small />
    <section className="summary-section">
      <h2 className="section-title">단어</h2>
      <div className="pill-list summary-words">
        {[...words.values()].map(({ word, selected }) => {
          const next = wordItem(word, selected ? currentWordId : undefined);
          return <SummaryWordPill key={word.surface} word={word} selected={selected}
            onWord={next && (() => nav.stepFromParent(next, "kanji_word"))}>
            {word.surface}
          </SummaryWordPill>;
        })}
      </div>
    </section>
  </article>;
}

export function WordSummary({ item, nodeId }: DetailProps) {
  const nav = useNav();
  const query = useWordDetail(Number(item.key), true);
  const data = query.isError ? undefined : query.data;
  const label = useWordLabel(nodeId, data) ?? item.label;
  if (query.isError) return <QueryError error={query.error} retry={() => void query.refetch()} />;
  if (!data) return null;

  return <article className="summary">
    <button type="button" lang="ja" className="word-summary-heading" onClick={() => nav.goTo(nodeId)}>
      {!isKanaOnly(data.surface, data.reading, data.kanji) && data.reading && <span>{data.reading}</span>}
      <strong>{data.surface}</strong>
    </button>
    <Glosses glosses={data.glosses} processing={!!data.processing} summary />
    {(data.kanji.length > 0 || (data.processing && !isKanaOnly(data.surface, data.reading, data.kanji))) &&
      <section className="summary-section">
        <h2 className="section-title">구성 한자</h2>
        {data.kanji.length > 0
          ? <ComponentKanjiList summary items={data.kanji}
              onSelect={(char) => nav.stepFromParent(kanjiItem(char), "word_kanji", viaText("word_kanji", label))} />
          : <p className="muted">처리 중</p>}
      </section>}
  </article>;
}
