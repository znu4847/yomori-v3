// 흐름 확대(데스크톱만, 시안 11·13). 같은 작업의 기록을 표로: 기록·사용 도구 | 입력 | 출력 | 응답 상태 | ›
import type { TaskTrace, WorkflowTask } from "../../../api/admin";
import { isTaskFinished } from "../../../api/admin";
import { FlowEmpty, traceBadge } from "./Flow";
import { Badge, KanjiBox, TimeTokens, useFollow } from "./parts";
import type { ScrollMemory } from "./parts";
import { argumentEntries, CALL_STATE, callCount, eventNote, eventText, shortValue, tableRows } from "./trace";
import type { CallView, TableRow } from "./trace";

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

function Row({ row, onOpenCall }: { row: TableRow; onOpenCall: (seq: number) => void }) {
  if (row.kind === "span") {
    const { event } = row;
    return <li className={`wf-trow wf-trow-span wf-trow-${event.type}`} data-seq={event.seq}>
      <span className="wf-tcell wf-tcell-record">
        <span className="wf-num">{number(row.number)}</span>
        <span className="wf-span-label">{SPAN_LABEL[event.type] ?? event.type}</span>
        <TimeTokens event={event} inline />
      </span>
      <span className="wf-tcell wf-tcell-wide">
        {eventNote(event) && <span className="wf-out-note">{eventNote(event)}</span>}{eventText(event)}</span>
    </li>;
  }
  const { call, state } = row.view;
  const args = argumentEntries(call.arguments);
  return <li className={`wf-trow wf-trow-call wf-state-${state}`} data-seq={call.seq}>
    <button type="button" className="wf-trow-button" data-call-seq={call.seq}
      aria-label={`${call.tool ?? "도구"} 호출 상세, ${CALL_STATE[state].text}`} onClick={() => onOpenCall(call.seq)}>
      <span className="wf-tcell wf-tcell-record">
        <span className="wf-num wf-num-call">{number(row.number)}</span>
        <span className="wf-tool wf-tool-lg">{call.tool ?? "–"}</span>
        <TimeTokens event={call} inline />
        {eventNote(call) && <span className="wf-out-note">{eventNote(call)}</span>}
      </span>
      <span className="wf-tcell wf-tcell-input">
        {args.length === 0 && <span className="wf-arg"><span className="wf-arg-name">인자 없음</span></span>}
        {args.map(([name, value]) => <span className="wf-arg" key={name}>
          <span className="wf-arg-name">{name}</span><span className="wf-arg-value">{shortValue(value)}</span>
        </span>)}
      </span>
      <span className="wf-tcell wf-tcell-output"><Output view={row.view} /></span>
      <span className="wf-tcell wf-tcell-state"><Badge tone={CALL_STATE[state].tone}>{CALL_STATE[state].text}</Badge></span>
      <span className="wf-tcell wf-chev" aria-hidden="true">›</span>
    </button>
  </li>;
}

export function FlowTable({ task, trace, loading, error, memory, onCollapse, onOpenCall }: {
  task: WorkflowTask | undefined;
  trace: TaskTrace | undefined;
  loading: boolean;
  error: Error | null;
  memory: ScrollMemory;
  onCollapse: () => void;
  onOpenCall: (seq: number) => void;
}) {
  const { rows, final } = trace ? tableRows(trace) : { rows: [], final: null };
  const follow = useFollow(memory, rows.length + (final ? 1 : 0), false);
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
      {rows.length > 0 && <ol className="wf-trows">
        {rows.map((row) => <Row key={row.kind === "call" ? row.view.call.seq : row.event.seq} row={row} onOpenCall={onOpenCall} />)}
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
          <span className="wf-band-note">도구를 누르면 입력 인자와 출력 원문을 볼 수 있어요.</span>
        </footer>}
  </section>;
}
