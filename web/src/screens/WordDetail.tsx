import { useEffect } from "react";
import { useConfirmWord, useWordDetail } from "../api/hooks";
import type { ComponentKanji, Processing, SimilarItem, WordCell, WordDetail as WordData } from "../api/types";
import { isExpressionSource } from "../api/types";
import { CategoryChips, Glosses, MemoLinks } from "../parts/DetailParts";
import { ExampleSection } from "../parts/Example";
import { JapaneseText } from "../parts/JapaneseText";
import { QueryError, ReviewBanner } from "../parts/Feedback";
import { ReviewBand } from "../parts/ReviewBand";
import { KanjiTile } from "../parts/KanjiTile";
import { useKanjiZone } from "../parts/KanjiZone";
import { readingColors } from "../parts/Readings";
import { StepDots } from "../parts/StepDots";
import { WordList, isKanaOnly, kanjiItem, wordItem } from "../parts/WordList";
import type { DetailProps } from "../registry";
import { RecommendButton } from "./Recommend";
import { useNav } from "../state/app";
import { STEP_COUNT } from "../state/intake";
import { shortDay } from "../state/quiz";
import { viaText } from "../state/trail";
import type { Via } from "../state/trail";
import { MapButton } from "../parts/MapButton";

export function useWordLabel(nodeId: string, data: WordData | undefined) {
  const nav = useNav();
  const label = data && (data.other_readings.length ? `${data.surface}(${data.reading})` : data.surface);
  useEffect(() => {
    if (label !== undefined) nav.updateLabel(nodeId, label);
  }, [label, nav, nodeId]);
  return label;
}

// 처리 중 띠. 점은 단어 추가의 진행 줄과 같은 조각이다.
function ProcessingBanner({ processing }: { processing: Processing }) {
  const { step, step_index, status } = processing;
  const stopped = status === "불가";
  const state = stopped ? "처리가 멈췄다" : status === "대기" ? "대기" : "처리 중";
  return <div className={"processing-banner" + (stopped ? " stopped" : "")} role="status">
    <StepDots current={step_index} still={status !== "진행 중"} />
    <span className="processing-step">{state}{step && ` · ${step} ${step_index}/${STEP_COUNT}`}</span>
    <span className="processing-note">
      {stopped ? "단어 추가에서 다시 시도하거나 닫는다" : "끝나면 화면을 다시 불러온다"}
    </span>
  </div>;
}

export function ComponentKanjiList({ items, onSelect, summary = false }: {
  items: ComponentKanji[];
  onSelect: (char: string) => void;
  summary?: boolean;
}) {
  return <div className={summary ? "component-kanji-list summary-cards" : "component-kanji-list"}>
    {items.map(({ char, meaning, status, reading_type }, index) => <button className="component-kanji" type="button"
      key={`${char}-${index}`} onClick={() => onSelect(char)}>
      <KanjiTile char={char} status={status} />
      <span className="component-kanji-info">
        {meaning && <span className="component-meaning">{meaning}</span>}
        {!summary && reading_type !== "모름" && <span className={"component-reading-type " + readingColors[reading_type]}>
          {reading_type}
        </span>}
      </span>
    </button>)}
  </div>;
}

// 맨 위의 표기. 읽기까지가 한자의 자리이고, 누르면 가장 가까운 한자의 카드가 뜬다. 가운데는 넘어가지 않는다.
// 표현은 "표현" 표시를 달고 글자를 줄인다. 문형과 관용구는 단어보다 길다.
function WordHeading({ surface, reading, kanji, onKanji, expression }: {
  surface: string;
  reading: string | false;
  kanji: ComponentKanji[];
  onKanji: (char: string) => void;
  expression: boolean;
}) {
  const { zone, glyphs } = useKanjiZone({ surface, kanji: kanji.map((item) => item.char), go: onKanji });
  return <header className={"word-heading" + (expression ? " expression" : "")} lang="ja" {...zone}>
    {(reading || expression) && <p>
      {expression && <span className="small-tag expression-tag" lang="ko">표현</span>}
      {reading}
    </p>}
    <h1>{glyphs}</h1>
  </header>;
}

// 표현 노트의 "비슷한 것". 단어장에 있는 것은 누르면 그 단어로 가고, 없는 것은 적힌 글자만 보인다.
function SimilarSection({ items, onWord }: { items: SimilarItem[]; onWord: (word: WordCell) => void }) {
  const linked = items.flatMap((item) => item.words);
  const missing = items.filter((item) => item.words.length === 0);
  return <section className="detail-section">
    <h2 className="section-title">비슷한 것</h2>
    {linked.length > 0 && <WordList entries={linked.map((word) => ({ word }))} onWord={onWord} />}
    {missing.length > 0 && <ul className="similar-missing">
      {missing.map((item) => <li key={item.text}>
        <span lang="ja">{item.text}</span>
        <span className="similar-note">단어장에 없다</span>
      </li>)}
    </ul>}
  </section>;
}

// 빈자리(〜)를 뺀 표기가 읽기와 같은 가나 표현은 읽기를 따로 보이지 않는다.
const withoutGaps = (surface: string) => surface.replaceAll("〜", "");

const RELATED_LIMIT = 10;

export function WordDetail({ item, nodeId, canOpen }: DetailProps) {
  const id = Number(item.key);
  const query = useWordDetail(id);
  const confirmation = useConfirmWord();
  const nav = useNav();
  const data = query.isError ? undefined : query.data;
  const label = useWordLabel(nodeId, data) ?? item.label;
  if (query.isError) return <QueryError error={query.error} retry={() => void query.refetch()} missing="없는 단어다" />;
  if (!data) return null;

  const { kanji, processing, reading, surface } = data;
  const expression = isExpressionSource(data.source);
  const kanaOnly = isKanaOnly(expression ? withoutGaps(surface) : surface, reading, kanji);
  // 비슷한 것으로 이어진 단어는 그 영역에 보이므로 유의어에서는 뺀다.
  const shown = new Set(data.similar.flatMap((item) => item.words.flatMap((word) => word.readings.map(({ id }) => id))));
  const relations = {
    ...data.relations,
    유의: data.relations.유의.filter(({ word }) => !word.readings.some(({ id }) => shown.has(id))),
  };
  const relatedPicker = (via: Via) => (word: WordCell) => {
    const next = wordItem(word);
    if (next) nav.step(next, via, viaText(via, label));
  };

  const openKanji = (char: string) => nav.step(kanjiItem(char), "word_kanji", viaText("word_kanji", label));

  return <article className="word-detail">
    {/* 넓은 화면에서는 오른쪽 위에 띄우고, 좁은 화면에서는 머리 위의 한 줄이다. 그래서 머리보다 앞에 둔다. */}
    <div className="word-corner">
      <MapButton center={{ kind: "word", key: id, label: surface }} />
      <RecommendButton seed={{ kind: "word", id, label: surface }} />
    </div>
    <WordHeading surface={surface} reading={!kanaOnly && reading} kanji={kanji} onKanji={openKanji}
      expression={expression} />
    {processing && <ProcessingBanner processing={processing} />}
    <section className="word-definition">
      <h2>뜻</h2>
      <Glosses glosses={data.glosses} processing={!!processing} />
      <p className="word-source">
        출처: {data.source}{data.source === "메모" && data.source_memo && <>(<span lang="ja">{data.source_memo}</span>)</>}
        {data.pos && " · " + data.pos}
        {data.next_review && <span className="word-next-review"> · 다음 복습 {shortDay(data.next_review)}</span>}
      </p>
    </section>
    {data.needs_review && (data.fixes.length
      ? <ReviewBand fixes={data.fixes} />
      // 후보 없이 표시만 켜진 것(관리 화면에서 켠 것)은 이유와 "맞음"만 보여 준다.
      : <ReviewBanner note={data.review_note} pending={confirmation.isPending}
          error={confirmation.error} confirm={() => confirmation.mutate(id)} />)}
    {data.pattern && <section className="detail-section">
      <h2 className="section-title">붙는 꼴</h2>
      <p className="expression-pattern"><JapaneseText text={data.pattern} /></p>
    </section>}
    {data.examples.length > 0 && <ExampleSection examples={data.examples} />}
    {data.similar.length > 0 && <SimilarSection items={data.similar} onWord={relatedPicker("word_similar")} />}

    {(kanji.length > 0 || (!kanaOnly && processing)) && <section className="detail-section">
      <h2 className="section-title">구성 한자</h2>
      {kanji.length > 0
        ? <ComponentKanjiList items={kanji} onSelect={openKanji} />
        : <p className="muted">처리 중</p>}
    </section>}

    <section className="detail-section">
      <h2 className="section-title">카테고리</h2>
      {data.categories.length
        ? <CategoryChips categories={data.categories} enabled={canOpen("category")} />
        : <p className="muted">{processing ? "처리 중" : "카테고리 없음"}</p>}
    </section>

    {data.other_readings.length > 0 && <section className="detail-section">
      <h2 className="section-title">같은 표기의 다른 읽기</h2>
      <div className="other-readings">
        {data.other_readings.map((other) => <button key={other.id} className="other-reading" type="button"
          onClick={() => nav.step({ kind: "word", key: other.id, label: surface }, "word_other_reading",
            viaText("word_other_reading", label))}>
          <span lang="ja">{other.reading}</span>
          <span>{other.glosses.join(", ")}</span>
        </button>)}
      </div>
    </section>}

    {data.same_reading.length > 0 && <section className="detail-section">
      <h2 className="section-title">읽기가 같은 단어</h2>
      <WordList entries={data.same_reading.map((word) => ({ word }))}
        limit={RELATED_LIMIT} onWord={relatedPicker("word_same_reading")} />
    </section>}

    {(relations.동의.length > 0 || relations.유의.length > 0) && <section className="detail-section">
      <h2 className="section-title">뜻이 비슷한 단어</h2>
      {relations.동의.length > 0 && <div className="related-group">
        <h3>동의어</h3>
        <WordList entries={relations.동의.map(({ word }) => ({ word }))}
          limit={RELATED_LIMIT} onWord={relatedPicker("word_similar")} />
      </div>}
      {relations.유의.length > 0 && <div className="related-group">
        <h3>유의어</h3>
        <WordList entries={relations.유의} limit={RELATED_LIMIT} onWord={relatedPicker("word_similar")} />
      </div>}
    </section>}

    {relations.반의.length > 0 && <section className="detail-section">
      <h2 className="section-title">뜻이 반대인 단어</h2>
      <WordList entries={relations.반의.map(({ word }) => ({ word }))}
        limit={RELATED_LIMIT} onWord={relatedPicker("word_opposite")} />
    </section>}
    <MemoLinks memos={data.memos} enabled={canOpen("memo")} via="word_memo" />
  </article>;
}
