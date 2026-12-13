// 흐름 확대(데스크톱만, 시안 11·13). 같은 작업의 기록을 표로: 기록·사용 도구 | 입력 | 출력 | 응답 상태 | ›
// 기본 흐름과 같이 모델 응답별로 묶고(머리에 응답 n · 시각 · 도구 n개 · 토큰), 한 응답에서 같은 도구를 여러 번
// 부른 것은 한 줄로 접는다. 응답을 가를 수 없는 줄은 묶지 않고 줄마다 시각과 토큰을 적는다.
import { useState } from "react";
import type { TaskEvent, TaskTrace, WorkflowTask } from "../../../api/admin";
import { isTaskFinished, useToolCatalog } from "../../../api/admin";
import { FlowEmpty, FoldParts, ToolHead, traceBadge } from "./Flow";
import type { Catalog } from "./Flow";
import { Badge, KanjiBox, TimeTokens, useFollow } from "./parts";
import type { ScrollMemory } from "./parts";
import {
  argumentEntries, CALL_STATE, callCount, eventNote, eventText, foldSummary, responseHead, shortValue, tableItems,
} from "./trace";
import type { CallView, FlowItem } from "./trace";

const SPAN_LABEL: Record<string, string> = {
  prompt: "지시문", speech: "에이전트의 말", result: "결과", refused: "서버 거절", error: "오류", final: "마지막 답",
};

function number(value: number) {
  return String(value).padStart(2, "0");
}

function Output({ view }: { view: CallView }) {
  if (view.state === "received") {
    const note = eventNote(view.reply);
    return <>
      {note && <span className="wf-out-note">{note}</span>}
      <span className="wf-out">{eventText(view.reply!)}</span>
    </>;
  }
  if (view.state === "refused") return <span className="wf-out wf-out-refused">{eventText(view.reply!)}</span>;
  if (view.state === "waiting") return <span className="wf-out wf-out-waiting">도구 응답을 기다리는 중</span>;
  return <span className="wf-out wf-out-missing">개별 응답 기록 없음</span>;
}

// 확대 표의 읽던 자리와 편 접은 호출(첫 호출의 seq). 작업 목록으로 돌아갔다 와도 남는다
export type TableMemory = { scroll: ScrollMemory; folds: Set<number> };

type RowProps = { number: string; grouped: boolean; catalog: Catalog; onOpenCall: (seq: number) => void };

function SpanRow({ event, number: label, grouped }: { event: TaskEvent } & Omit<RowProps, "catalog" | "onOpenCall">) {
  return <li className={`wf-trow wf-trow-span wf-trow-${event.type}`} data-seq={event.seq}>
    <span className="wf-tcell wf-tcell-record">
      <span className="wf-num">{label}</span>
      <span className="wf-span-label">{SPAN_LABEL[event.type] ?? event.type}</span>
      {!grouped && <TimeTokens event={event} inline />}
    </span>
    <span className="wf-tcell wf-tcell-wide">
      {eventNote(event) && <span className="wf-out-note">{eventNote(event)}</span>}{eventText(event)}</span>
  </li>;
}

function CallRow({ view, number: label, grouped, catalog, onOpenCall, nested = false }: { view: CallView; nested?: boolean } & RowProps) {
  const { call, state } = view;
  const args = argumentEntries(call.arguments);
  return <li className={`wf-trow wf-trow-call wf-state-${state}${nested ? " is-nested" : ""}`} data-seq={call.seq}>
    <button type="button" className="wf-trow-button" data-call-seq={call.seq}
      aria-label={`${call.tool ?? "도구"} 호출 상세, ${CALL_STATE[state].text}`} onClick={() => onOpenCall(call.seq)}>
      <span className="wf-tcell wf-tcell-record">
        <span className="wf-num wf-num-call">{label}</span>
        <ToolHead tool={call.tool} catalog={catalog} large />
        {!grouped && <TimeTokens event={call} inline />}
        {eventNote(call) && <span className="wf-out-note">{eventNote(call)}</span>}
      </span>
      <span className="wf-tcell wf-tcell-input">
        {args.length === 0 && <span className="wf-arg"><span className="wf-arg-name">인자 없음</span></span>}
        {args.map(([name, value]) => <span className="wf-arg" key={name}>
          <span className="wf-arg-name">{name}</span><span className="wf-arg-value">{shortValue(value)}</span>
        </span>)}
      </span>
      <span className="wf-tcell wf-tcell-output"><Output view={view} /></span>
      <span className="wf-tcell wf-tcell-state"><Badge tone={CALL_STATE[state].tone}>{CALL_STATE[state].text}</Badge></span>
      <span className="wf-tcell wf-chev" aria-hidden="true">›</span>
    </button>
  </li>;
}

// 한 응답에서 같은 도구를 여러 번 부른 것을 한 줄로 접는다. 누르면 아래에 호출마다 편다
function FoldRow({ tool, views, open, onToggle, ...props }: {
  tool: string; views: CallView[]; open: boolean; onToggle: () => void;
} & RowProps) {
  return <>
    <li className="wf-trow wf-trow-call wf-trow-fold" data-seq={views[0].call.seq}>
      <button type="button" className="wf-trow-button" aria-expanded={open}
        aria-label={`${tool} ${views.length}번 호출, ${foldSummary(tool, views)}, ${open ? "접기" : "펼치기"}`} onClick={onToggle}>
        <span className="wf-tcell wf-tcell-record">
          <span className="wf-num wf-num-call">{props.number}</span>
          <ToolHead tool={tool} catalog={props.catalog} large
            extra={<span className="wf-fold-count">× {views.length}</span>} />
        </span>
        <span className="wf-tcell wf-tcell-input" />
        <span className="wf-tcell wf-tcell-output"><span className="wf-out"><FoldParts tool={tool} views={views} /></span></span>
        <span className="wf-tcell wf-tcell-state" />
        <span className={`wf-tcell wf-chev wf-fold-mark${open ? " is-open" : ""}`} aria-hidden="true">›</span>
      </button>
    </li>
    {open && views.map((view, index) => <CallRow key={view.call.seq} view={view} {...props}
      number={`${props.number}.${index + 1}`} nested />)}
  </>;
}

// 표의 항목들. 줄 번호는 위에서부터 01, 02 …이고 접은 호출 안은 03.1처럼 적는다
function Rows({ items, catalog, folds, onFold, onOpenCall }: {
  items: FlowItem[]; catalog: Catalog; folds: Set<number>; onFold: (seq: number) => void; onOpenCall: (seq: number) => void;
}) {
  let counter = 0;
  const next = () => number(++counter);
  return <>{items.map((item) => {
    if (item.kind === "event") {
      const { event, view } = item;
      if (view) return <CallRow key={`e${event.seq}`} view={view} number={next()} grouped={false} catalog={catalog} onOpenCall={onOpenCall} />;
      return <SpanRow key={`e${event.seq}`} event={event} number={next()} grouped={false} />;
    }
    const head = responseHead(item);
    return <li key={`r${item.number}`} className="wf-tgroup" data-response={item.number}>
      <p className="wf-resp-head">
        <strong>{head[0]}</strong>
        {head.slice(1).map((text) => ` · ${text}`).join("")}
      </p>
      <ol className="wf-trows">
        {item.parts.map((part) => {
          const common = { grouped: true, catalog, onOpenCall };
          if (part.kind === "event") return <SpanRow key={part.event.seq} event={part.event} number={next()} grouped />;
          if (part.kind === "call") return <CallRow key={part.view.call.seq} view={part.view} number={next()} {...common} />;
          const first = part.views[0].call.seq;
          return <FoldRow key={`f${first}`} tool={part.tool} views={part.views} number={next()} {...common}
            open={folds.has(first)} onToggle={() => onFold(first)} />;
        })}
      </ol>
    </li>;
  })}</>;
}

export function FlowTable({ task, trace, loading, error, memory, onCollapse, onOpenCall }: {
  task: WorkflowTask | undefined;
  trace: TaskTrace | undefined;
  loading: boolean;
  error: Error | null;
  memory: TableMemory;
  onCollapse: () => void;
  onOpenCall: (seq: number) => void;
}) {
  const { items, final } = trace ? tableItems(trace) : { items: [], final: null };
  const catalog = useToolCatalog().data;
  const [folds, setFolds] = useState<Set<number>>(() => new Set(memory.folds));
  const fold = (seq: number) => setFolds((prior) => {
    const next = new Set(prior);
    if (next.has(seq)) next.delete(seq);
    else next.add(seq);
    memory.folds = next;
    return next;
  });
  // 새 기록의 수는 표의 줄로 센다(호출에 들어간 답은 따로 세지 않는다)
  const rowCount = items.reduce((sum, item) => sum + (item.kind === "event" ? 1 : item.parts.length), 0) + (final ? 1 : 0);
  const follow = useFollow(memory.scroll, rowCount, folds.size > 0);
  const status = trace?.task.status ?? task?.status;
  const finished = status ? isTaskFinished(status) : false;
  const calls = callCount(trace?.events ?? []);

  return <section className="wf-panel wf-table" aria-label="에이전트 흐름 확대">
    <header className="wf-table-head">
      <KanjiBox char={task?.target ?? null} />
      <h3>에이전트 흐름</h3>
      <span className="wf-flow-sub">Hermes Agent <span aria-hidden="true">·</span> {task?.kind ?? "–"}</span>
      {traceBadge(task, trace)}
      <button type="button" className="wf-button wf-button-soft wf-table-back" onClick={onCollapse}>작업 목록 보기</button>
    </header>
    <div className="wf-thead" aria-hidden="true">
      <span>기록 · 사용 도구</span><span>입력</span><span>출력</span><span>응답 상태</span><span />
    </div>
    <div className="wf-table-scroll" ref={follow.ref} onScroll={follow.onScroll}>
      <FlowEmpty task={task} trace={trace} loading={loading} error={error} />
      {items.length > 0 && <ol className="wf-trows">
        <Rows items={items} catalog={catalog} folds={folds} onFold={fold} onOpenCall={onOpenCall} />
      </ol>}
    </div>
    {follow.unseen > 0 && <button type="button" className="wf-unseen" onClick={follow.jump}>새 기록 {follow.unseen}개 ↓</button>}
    {final
      ? <footer className="wf-band wf-band-final">
        <strong>마지막 답</strong><span className="wf-band-text">{eventText(final)}</span><TimeTokens event={final} inline />
      </footer>
      : finished && trace
        ? <footer className="wf-band wf-band-muted"><strong>마지막 답</strong><span className="wf-band-text">기록 없음</span></footer>
        : trace && <footer className="wf-band wf-band-live">
          {trace.task.waiting
            ? <><span className="wf-dots" aria-hidden="true"><i /><i /><i /></span><strong>지금 생각하는 중</strong></>
            : <strong>도는 중</strong>}
          <span className="wf-band-sep">도구 호출 {calls}회</span>
          <span className="wf-band-note">도구를 누르면 입력 인자와 출력 원문을 볼 수 있습니다.</span>
        </footer>}
  </section>;
}
