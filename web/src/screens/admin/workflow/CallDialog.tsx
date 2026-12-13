// 호출 상세 창(시안 d1~d5). 입력 인자, 호출 원문, 상태에 따른 응답·거절 사유·대기·기록 없음, 이어진 일
import { useEffect, useRef } from "react";
import type { TaskEvent, Workflow, WorkflowTask } from "../../../api/admin";
import { useToolCatalog } from "../../../api/admin";
import { noteName } from "../tabs";
import { ToolHead } from "./Flow";
import { Badge } from "./parts";
import { argumentEntries, argumentsJson, CALL_STATE, clock, eventNote, eventText, followUp, fullValue, tokensLabel } from "./trace";
import type { CallView } from "./trace";

export function CallDialog({ workflow, task, view, events, final, onClose }: {
  workflow: Workflow;
  task: WorkflowTask | undefined;
  view: CallView;
  events: TaskEvent[];
  final: TaskEvent | null;
  onClose: () => void;
}) {
  const closeRef = useRef<HTMLButtonElement>(null);
  // 기록을 받을 때마다 다시 그려져도 초점을 옮기지 않도록 처음 한 번만 건다
  const closeNow = useRef(onClose);
  closeNow.current = onClose;
  const { call, reply, state } = view;
  const args = argumentEntries(call.arguments);
  const next = followUp(call, events);
  const titleId = `wf-call-${call.seq}`;
  const catalog = useToolCatalog().data;
  // 토큰은 호출이 아니라 모델 응답의 것이다. 응답을 가를 수 있으면 그 응답의 토큰을 응답 번호와 함께 적는다
  const response = call.response ?? null;
  const responseTokens = response === null ? null
    : events.find((event) => event.response === response && event.tokens !== null)?.tokens ?? null;

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        closeNow.current();
      }
      // 창 안에서 누를 수 있는 것은 닫기 하나다. 초점이 창 밖으로 나가지 않게 한다.
      if (event.key === "Tab") {
        event.preventDefault();
        closeRef.current?.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  return <div className="wf-dialog-layer">
    <div className="wf-scrim" aria-hidden="true" onClick={onClose} />
    <section className="wf-dialog" role="dialog" aria-modal="true" aria-labelledby={titleId}>
      <header className="wf-dialog-head">
        <div>
          <p className="wf-dialog-path">
            #{workflow.id} {noteName(workflow.note, workflow.source)} <span aria-hidden="true">/</span> {task?.kind ?? "–"} · <span lang="ja">{task?.target ?? "–"}</span>
          </p>
          <h2 id={titleId}><ToolHead tool={call.tool} catalog={catalog} large about={false} /><Badge tone={CALL_STATE[state].tone}>{CALL_STATE[state].text}</Badge></h2>
          {call.tool && catalog?.get(call.tool)?.about && <p className="wf-tool-about">{catalog.get(call.tool)!.about}</p>}
        </div>
        <button type="button" ref={closeRef} className="wf-button" onClick={onClose}>닫기</button>
      </header>
      <div className="wf-dialog-body">
        <div className="wf-dialog-args-head">
          <h3>입력 인자</h3>
          <span className="wf-tt-inline">시각 {clock(call.at)} <span aria-hidden="true">·</span> {response === null
            ? tokensLabel(call.tokens) : `응답 ${response}의 ${tokensLabel(responseTokens)}`}</span>
        </div>
        <dl className="wf-dialog-args">
          {args.length === 0 && <div><dt>인자 없음</dt><dd /></div>}
          {args.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{fullValue(value)}</dd></div>)}
        </dl>
        <div className="wf-box">
          <h4>호출 원문</h4>
          <p className="wf-raw"><span className="wf-tool">{call.tool ?? "–"}</span> {argumentsJson(call.arguments)}</p>
          {eventNote(call) && <p className="wf-box-note">{eventNote(call)}</p>}
        </div>
        {state === "received" && <div className="wf-box wf-box-done"><h4>출력</h4><p className="wf-raw-text">{eventText(reply!)}</p>
          {eventNote(reply) && <p className="wf-box-note">{eventNote(reply)}</p>}</div>}
        {state === "refused" && <div className="wf-box wf-box-error"><h4>서버 거절 사유</h4><p className="wf-raw-text">{eventText(reply!)}</p></div>}
        {state === "waiting" && <div className="wf-box wf-box-running"><h4>출력</h4><p>도구 응답을 기다리는 중</p></div>}
        {state === "missing" && <>
          <div className="wf-box"><h4>출력</h4><p>개별 응답 기록 없음</p></div>
          {final && <div className="wf-dialog-final"><h4>에이전트의 마지막 답</h4><p>{eventText(final)}</p></div>}
        </>}
        {next && <p className="wf-dialog-next">{next}</p>}
      </div>
    </section>
  </div>;
}
