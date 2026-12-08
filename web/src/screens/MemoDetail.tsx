// 메모 상세와 그 요약. 화면의 정의는 specs/screens/memo-detail.md에 있다.
import { useQuery } from "@tanstack/react-query";
import { Fragment, useMemo, useState } from "react";
import { fetchApi } from "../api/fetch";
import type { KanjiCell, WordCell } from "../api/types";
import { QueryError } from "../parts/Feedback";
import { JapaneseText } from "../parts/JapaneseText";
import { kanjiItem, wordItem } from "../parts/WordList";
import type { DetailProps } from "../registry";
import { useApp, useNav } from "../state/app";
import type { Item, Via } from "../state/trail";
import "../styles/memo.css";
import { SUPPLEMENT_TITLE, parseMemoBody, splitExample, supplementKeys } from "./memoBody";
import type { Block, MemoBody } from "./memoBody";

export type MemoData = {
  slug: string;
  kind: "같은 훈 다른 한자" | "비슷한 말 비교" | "설명" | null;
  body: string | null;
  original: string;
  additions: string[];
  covers: { kanji: KanjiCell[]; words: WordCell[] };
};

const kindLabels: Record<string, string> = { "같은 훈 다른 한자": "같은 훈, 다른 한자" };
const EMPTY: MemoBody = { kind: null, covers: [], sections: [] };

export function useMemoDetail(slug: string, summary = false) {
  return useQuery({
    queryKey: ["memos", "detail", slug],
    queryFn: ({ signal }) => fetchApi<MemoData>("/memos/" + encodeURIComponent(slug), { signal }),
    refetchOnMount: !summary,
  });
}

type Target = { item: Item; via: Extract<Via, "memo_kanji" | "memo_word"> };

// "다루는 것"의 표기가 무엇으로 이어지는가. 단어가 먼저이고, 없으면 한 글자의 한자다.
function targetOf(cover: string, covers: MemoData["covers"]): Target | null {
  const word = covers.words.find(({ surface }) => surface === cover);
  const item = word && wordItem(word);
  if (item) return { item, via: "memo_word" };
  if (covers.kanji.some(({ char }) => char === cover)) return { item: kanjiItem(cover), via: "memo_kanji" };
  return null;
}

function Supplement() {
  return <span className="small-tag supplement-tag">보충</span>;
}

function Inline({ text }: { text: string }) {
  return text.split(/<br\s*\/?>/i).filter((line, _, lines) => line.trim() || lines.length === 1)
    .map((line, lineIndex) => <Fragment key={lineIndex}>
      {lineIndex > 0 && <br />}
      {line.replace(/`/g, "").split("**").map((part, index) => index % 2
        ? <strong key={index}><JapaneseText text={part} /></strong>
        : <JapaneseText key={index} text={part} />)}
    </Fragment>);
}

function Covers({ covers, data, supplemented, onOpen, selected, summary = false }: {
  covers: string[];
  data: MemoData;
  supplemented: Set<string>;
  onOpen: (target: Target) => void;
  selected?: (item: Item) => boolean;
  summary?: boolean;
}) {
  return <div className="pill-list">
    {covers.map((cover, index) => {
      const target = targetOf(cover, data.covers);
      const pill = <span className={"pill memo-cover" + (target && selected?.(target.item) ? " selected" : "")} lang="ja">
        {cover}{!summary && supplemented.has(cover) && <Supplement />}
      </span>;
      return target
        ? <button key={index} type="button" className="pill-action" onClick={() => onOpen(target)}>{pill}</button>
        : <span key={index} className="memo-cover-plain">{pill}</span>;
    })}
  </div>;
}

function BlockView({ block, examples, supplemented }: { block: Block; examples: boolean; supplemented: Set<string> }) {
  if (block.type === "heading") {
    return <h3 className="memo-item-title">
      <JapaneseText text={block.text} />{supplemented.has(block.text) && <Supplement />}
    </h3>;
  }
  if (block.type === "paragraph") return <p className="memo-paragraph"><Inline text={block.text} /></p>;
  if (block.type === "list") {
    return <ul className="memo-list">
      {block.items.map(({ text, depth }, index) => {
        const example = splitExample(text, examples);
        return <li key={index} className={depth ? "nested" : undefined}>
          {example
            ? <><span className="memo-example" lang="ja"><Inline text={example.example} /></span>
                <span className="memo-example-gloss"><Inline text={example.gloss} /></span></>
            : <Inline text={text} />}
        </li>;
      })}
    </ul>;
  }
  // 열이 넷인 표는 "한눈에 보기"의 폭으로 그린다. 표기 100, 핵심 200, 주로 쓰는 대상 220, 나머지.
  const overview = block.head.length === 4;
  // 머리보다 칸이 많은 줄이 있어도 내용을 버리지 않는다.
  const columns = Array.from({ length: Math.max(block.head.length, ...block.rows.map((row) => row.length)) }, (_, index) => index);
  return <div className="memo-table-frame">
    <table className={"memo-table" + (overview ? " overview" : "")}>
      {overview && <colgroup><col className="col-surface" /><col className="col-core" /><col className="col-target" /><col /></colgroup>}
      <thead><tr>{columns.map((index) => <th key={index}><Inline text={block.head[index] ?? ""} /></th>)}</tr></thead>
      <tbody>
        {block.rows.map((row, rowIndex) => {
          const added = supplemented.has(row[0]);
          return <tr key={rowIndex} className={added ? "supplemented" : undefined}>
            {columns.map((index) => index === 0
              ? <th key={index} scope="row"><Inline text={row[0] ?? ""} />{added && <Supplement />}</th>
              : <td key={index}><Inline text={row[index] ?? ""} /></td>)}
          </tr>;
        })}
      </tbody>
    </table>
  </div>;
}

function Original({ text }: { text: string }) {
  if (!text.trim()) return <p className="muted memo-empty-original">원본이 비어 있다</p>;
  return <pre className="memo-original"><JapaneseText text={text} /></pre>;
}

export function MemoDetail({ item }: DetailProps) {
  const slug = String(item.key);
  const query = useMemoDetail(slug);
  const nav = useNav();
  const [showOriginal, setShowOriginal] = useState(false);
  const data = query.isError ? undefined : query.data;
  const parsed = useMemo(() => data?.body ? parseMemoBody(data.body) : EMPTY, [data?.body]);
  const supplemented = useMemo(() => supplementKeys(data?.additions ?? []), [data?.additions]);
  if (query.isError) return <QueryError error={query.error} retry={() => void query.refetch()} missing="없는 메모다" />;
  if (!data) return null;

  const tidied = !!data.body;
  return <article className="memo-detail">
    <header className="memo-heading">
      <h1 lang="ja">{data.slug}</h1>
      <span className="memo-kind">{tidied ? data.kind && (kindLabels[data.kind] ?? data.kind) : "정리 중"}</span>
      {tidied && <button type="button" className="memo-toggle" onClick={() => setShowOriginal(!showOriginal)}>
        <span>{showOriginal ? "정리본 보기" : "원본 보기"}</span>
      </button>}
    </header>
    {parsed.covers.length > 0 && <div className="memo-covers">
      <span className="memo-covers-label">다루는 것</span>
      <Covers covers={parsed.covers} data={data} supplemented={supplemented}
        onOpen={({ item: next, via }) => nav.step(next, via)} />
    </div>}

    {!tidied || showOriginal
      ? <Original text={data.original} />
      : <>
          {parsed.sections.filter(({ title }) => title !== SUPPLEMENT_TITLE).map((section, index) =>
            <section className="memo-section" key={index}>
              {section.title && <h2><JapaneseText text={section.title} /></h2>}
              {section.blocks.map((block, blockIndex) => <BlockView key={blockIndex} block={block}
                examples={section.title === "하나씩"} supplemented={supplemented} />)}
            </section>)}
          {data.additions.length > 0 && <section className="memo-section">
            <h2>{SUPPLEMENT_TITLE}</h2>
            <ul className="memo-additions">
              {data.additions.map((line, index) => <li key={index}><Supplement /><span><JapaneseText text={line} /></span></li>)}
            </ul>
          </section>}
        </>}
  </article>;
}

export function MemoSummary({ item, nodeId }: DetailProps) {
  const { trail } = useApp();
  const nav = useNav();
  const query = useMemoDetail(String(item.key), true);
  const data = query.isError ? undefined : query.data;
  const parsed = useMemo(() => data?.body ? parseMemoBody(data.body) : EMPTY, [data?.body]);
  if (query.isError) return <QueryError error={query.error} retry={() => void query.refetch()} missing="없는 메모다" />;
  if (!data) return null;

  const current = trail.current ? trail.nodes[trail.current] : null;
  return <article className="summary">
    <button type="button" className="memo-summary-heading" onClick={() => nav.goTo(nodeId)}>
      <strong lang="ja">{data.slug}</strong>
      <span>{data.body ? data.kind && (kindLabels[data.kind] ?? data.kind) : "정리 중"}</span>
    </button>
    {parsed.covers.length > 0 && <section className="summary-section">
      <h2 className="section-title">다루는 것</h2>
      <Covers summary covers={parsed.covers} data={data} supplemented={new Set()}
        selected={(next) => current?.kind === next.kind && current.key === next.key}
        onOpen={({ item: next, via }) => nav.stepFromParent(next, via)} />
    </section>}
  </article>;
}
