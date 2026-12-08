import { useState } from "react";
import type { WordCell as WordData } from "../api/types";
import { useNav } from "../state/app";
import { viaText } from "../state/trail";
import type { Item } from "../state/trail";
import { JapaneseText } from "./JapaneseText";
import { useKanjiZone } from "./KanjiZone";

export function wordItem(word: WordData, preferredId?: number): Item | undefined {
  const reading = word.readings.find(({ id }) => id === preferredId) ?? word.readings[0];
  return reading && { kind: "word", key: reading.id, label: word.surface };
}

export function kanjiItem(char: string): Item {
  return { kind: "kanji", key: char, label: char };
}

export function isKanaOnly(surface: string, reading: string, kanji: readonly unknown[]) {
  return kanji.length === 0 && surface === reading;
}

// 누르는 자리는 둘이다. 표기의 자리(읽기까지)는 한자의 것이고 뜻의 자리는 단어의 것이다. 둘은 겹치지 않는다.
// whole이면 칸 전체가 단어로 간다. 퀴즈 결과의 틀린 문제가 그렇게 쓴다.
export function WordCell({ word, excludeKanji, onWord, onKanji, forceProcessing = false, selected = false, whole = false }: {
  word: WordData;
  excludeKanji?: string;
  onWord: (word: WordData) => void;
  // 한자 카드의 "한자 상세"가 할 일
  onKanji?: (char: string, surface: string) => void;
  forceProcessing?: boolean;
  selected?: boolean;
  whole?: boolean;
}) {
  const { surface, readings, glosses, kanji, needs_review, processing } = word;
  const readingLine = readings.map(({ reading }) => reading).join("・");
  const showReading = !isKanaOnly(surface, readingLine, kanji);
  const { zone, glyphs } = useKanjiZone({
    surface,
    kanji: whole || !onKanji ? [] : kanji.map((item) => item.char),
    exclude: excludeKanji,
    go: (char) => onKanji?.(char, surface),
  });
  const label = showReading && readingLine ? surface + " " + readingLine : surface;
  const rest = <>
    <span className="word-gloss">{glosses.join(", ")}</span>
    {needs_review && <span className="word-review-dot" role="img" aria-label="확인 필요" />}
    {(processing || forceProcessing) && <span className="word-processing">처리 중</span>}
  </>;
  return <div className={"word-cell" + (selected ? " selected" : "")}>
    {whole && readings.length > 0 && <button type="button" className="word-hit" onClick={() => onWord(word)}
      aria-label={label} lang="ja" />}
    <div className="word-term" lang="ja" {...(whole ? undefined : zone)}>
      <div className="word-reading">{showReading && readingLine}</div>
      <div className="word-surface">{glyphs}</div>
    </div>
    {!whole && readings.length > 0
      ? <button type="button" className="word-go" onClick={() => onWord(word)}
          aria-current={selected || undefined} aria-label={label}>{rest}</button>
      : <div className="word-go">{rest}</div>}
  </div>;
}

type WordEntry = { word: WordData; note?: string | null };

export function WordList({ entries, onWord, onKanji, excludeKanji, columns = 2, limit, forceProcessing, selectedId }: {
  entries: WordEntry[];
  onWord: (word: WordData) => void;
  onKanji?: (char: string, surface: string) => void;
  excludeKanji?: string;
  columns?: 1 | 2 | 3;
  limit?: number;
  forceProcessing?: boolean;
  // 지금 가운데에 열린 단어의 id. 그 읽기가 든 칸을 강조한다.
  selectedId?: number;
}) {
  const [expanded, setExpanded] = useState(false);
  const nav = useNav();
  const selectKanji = onKanji ?? ((char, surface) => nav.step(kanjiItem(char), "cell_kanji", viaText("cell_kanji", surface)));
  const collapsed = limit !== undefined && !expanded && entries.length > limit;
  return <>
    <div className={"word-grid columns-" + columns}>
      {(collapsed ? entries.slice(0, limit) : entries).map(({ word, note }, index) =>
        <div className="word-entry" key={word.readings[0]?.id ?? index}>
          <WordCell word={word} excludeKanji={excludeKanji} onWord={onWord} onKanji={selectKanji}
            forceProcessing={forceProcessing}
            selected={selectedId !== undefined && word.readings.some(({ id }) => id === selectedId)} />
          {note && <p className="word-difference">차이: <JapaneseText text={note} /></p>}
        </div>)}
    </div>
    {collapsed && <button type="button" className="text-button" onClick={() => setExpanded(true)}>모두 보기</button>}
  </>;
}
