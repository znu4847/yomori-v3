// 관리 > 노트 넣기 > 워크플로 탭의 본문(시안 10~13, d1~d5, 05·06, 09). 관리 틀과 탭 줄, 대기 화면은 넣기 탭의 몫이고,
// 진행·끝남·오류인 넣기에서 이 컴포넌트를 꽂는다. 명세 "관리 > 노트 넣기"의 워크플로와 에이전트 흐름
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import type { ReactNode } from "react";
import type { AgentWork, Workflow, WorkflowResult, WorkflowStep } from "../../../api/admin";
import {
  isActive, isTaskFinished, tasksKey, traceMissing, useModeNames, useTaskTrace, useWorkflow, useWorkflowTasks,
} from "../../../api/admin";
import { QueryError } from "../../../parts/Feedback";
import { TokenBreakdown } from "../../../parts/TokenBreakdown";
import { modeText } from "../importList";
import { noteName } from "../tabs";
import { CallDialog } from "./CallDialog";
import { ConfirmSection } from "./ConfirmSection";
import { FlowPanel, PhoneFlow } from "./Flow";
import type { FlowMemory } from "./Flow";
import { FlowTable } from "./FlowTable";
import type { TableMemory } from "./FlowTable";
import { ExcludedLine, FormatChip } from "./FormatHead";
import { Badge, newScrollMemory, useLayout, useNow } from "./parts";
import type { Layout } from "./parts";
import { TaskList, TaskStrip } from "./TaskList";
import {
  ago, autoTask, callView, count, DASH, duration, finalOf, formatName, fraction, tokenText, workflowBadge,
} from "./trace";
import "../../../styles/admin-tokens.css";
import "../../../styles/admin-workflow.css";

// 넣기마다 사람이 고른 작업, 확대 여부, 흐름마다 읽던 자리. 탭을 바꿔 이 컴포넌트가 내려가도 남는다.
type RunMemory = {
  picked: number | null;
  auto: number | null;
  expanded: boolean;
  flows: Map<number, FlowMemory>;
  tables: Map<number, TableMemory>;
};
const runs = new Map<number, RunMemory>();

function memoryOf(runId: number) {
  let memory = runs.get(runId);
  if (!memory) {
    memory = { picked: null, auto: null, expanded: false, flows: new Map(), tables: new Map() };
    runs.set(runId, memory);
  }
  return memory;
}

// 시험에서 넣기마다의 기억을 비운다
export function forgetWorkflowMemory() {
  runs.clear();
}

function flowMemory(memory: RunMemory, taskId: number) {
  let flow = memory.flows.get(taskId);
  if (!flow) {
    flow = { scroll: newScrollMemory(), open: new Set(), folds: new Set(), showAll: false };
    memory.flows.set(taskId, flow);
  }
  return flow;
}

function tableMemory(memory: RunMemory, taskId: number) {
  let table = memory.tables.get(taskId);
  if (!table) {
    table = { scroll: newScrollMemory(), folds: new Set() };
    memory.tables.set(taskId, table);
  }
  return table;
}

type MetaItem = { label?: string; value: string; strong?: boolean; title?: string };

function Meta({ items }: { items: MetaItem[] }) {
  return <ul className="wf-meta">
    {items.map((item, index) => <li key={index} className={item.strong ? "is-strong" : undefined} title={item.title}>
      {item.label && <span className="wf-meta-label">{item.label}</span>}{item.value}
    </li>)}
  </ul>;
}

// 머리의 토큰 옆: 입력·출력·캐시와 정가를 펼치는 단추. 서버가 usage를 주지 않으면(예전 서버) 없다
function TokenToggle({ open, onToggle, panel }: { open: boolean; onToggle: () => void; panel: string }) {
  return <button type="button" className="token-toggle wf-token-toggle" aria-expanded={open} aria-controls={panel}
    onClick={onToggle}>{open ? "토큰 접기" : "입력·출력·가격"}</button>;
}

function Head({ workflow, layout }: { workflow: Workflow; layout: Layout }) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const usage = workflow.usage ?? null;
  const toggle = usage && <TokenToggle open={open} onToggle={() => setOpen(!open)} panel={panelId} />;
  const panel = usage && open && <div id={panelId} className="wf-token-panel"><TokenBreakdown usage={usage} /></div>;
  return <>{<HeadLine workflow={workflow} layout={layout} toggle={toggle} />}{panel}</>;
}

function HeadLine({ workflow, layout, toggle }: { workflow: Workflow; layout: Layout; toggle: ReactNode }) {
  const now = useNow();
  const badge = workflowBadge(workflow);
  const live = isActive(workflow.status);
  const started = ago(workflow.started_at, now);
  const elapsed = duration(workflow.elapsed_s);
  const tokens = tokenText(workflow.tokens);
  // 방식은 화면 이름으로 적고, 한 줄 설명은 머리 아래에 둔다(마우스를 올려도 보인다)
  const modes = useModeNames().data;
  const mode = modeText(workflow.mode, modes);
  const modeAbout = (workflow.mode && modes?.get(workflow.mode)?.about) || undefined;
  const about = modeAbout && <p className="wf-mode-about">{mode} <span aria-hidden="true">·</span> {modeAbout}</p>;
  const title = <h2 className="wf-title"><span className="wf-run">#{workflow.id}</span> {noteName(workflow.note, workflow.source)}</h2>;
  if (layout === "desktop") {
    return <header className="wf-head wf-head-desktop">
      {title}
      <Badge tone={badge.tone}>{badge.text}</Badge>
      <Meta items={[
        { value: formatName(workflow.format) }, { value: mode, title: modeAbout }, { value: workflow.model ?? DASH },
        { value: workflow.started_at ? `${started} 시작` : `시작 ${DASH}` },
        { value: live && workflow.elapsed_s !== null ? `${elapsed} 경과` : elapsed, strong: true },
        { value: `${tokens} 토큰`, strong: true },
      ]} />
      {toggle}
      <FormatChip workflow={workflow} />
      {about}
    </header>;
  }
  const kind = [
    { label: layout === "phone" ? undefined : "형식", value: formatName(workflow.format) },
    { label: "방식", value: mode, title: modeAbout },
    { label: "모델", value: workflow.model ?? DASH },
  ];
  const time = [
    { label: "시작", value: started },
    { label: layout === "phone" ? "경과" : "걸린 시간", value: elapsed },
    { label: "토큰", value: tokens },
  ];
  if (layout === "phone") {
    return <header className="wf-head wf-head-phone">
      <div className="wf-head-line">{title}<Badge tone={badge.tone}>{badge.text}</Badge></div>
      <Meta items={kind} />
      <Meta items={time} />
      {toggle}
      <FormatChip workflow={workflow} />
      {about}
    </header>;
  }
  return <header className="wf-head wf-head-tablet">
    <div className="wf-head-line">{title}<Badge tone={badge.tone}>{badge.text}</Badge><Meta items={time} />{toggle}</div>
    <Meta items={kind} />
    <FormatChip workflow={workflow} />
    {about}
  </header>;
}

function StepIcon({ step, index }: { step: WorkflowStep; index: number }) {
  if (step.state === "done") return <span className="wf-step-icon" aria-hidden="true">✓</span>;
  if (step.state === "none") return <span className="wf-step-icon" aria-hidden="true">–</span>;
  return <span className="wf-step-icon" aria-hidden="true">{index + 1}</span>;
}

const STEP_STATE: Record<WorkflowStep["state"], string> = { done: "끝남", current: "지금 단계", todo: "남음", none: "없음" };

// 작업이 단계별로 나뉜 방식(v2, A)의 단계 줄. 누르는 것이 아니라 진행 표시다: 번호(끝난 단계는 ✓)와 잇는 선.
// 오류로 멈춘 워크플로의 지금 단계는 멈춘 단계로 보인다(서버는 오류에도 그 단계를 current로 준다)
function Steps({ steps, compact, stopped }: { steps: WorkflowStep[]; compact: boolean; stopped: boolean }) {
  return <ol className={`wf-steps${compact ? " is-compact" : ""}`} aria-label="단계">
    {steps.map((step, index) => <li key={step.key}
      className={`wf-step wf-step-${step.state}${stopped && step.state === "current" ? " wf-step-stopped" : ""}`}
      aria-current={step.state === "current" ? "step" : undefined}>
      <StepIcon step={step} index={index} />
      <span className="wf-step-text">
        <span className="wf-step-label">{step.label}</span>
        {step.state === "current" && step.done !== null && step.total !== null
          && <span className="wf-step-count">{fraction(step.done, step.total)}</span>}
        {!compact && step.state === "none" && <span className="wf-step-none">없음</span>}
      </span>
      <span className="wf-visually-hidden">{stopped && step.state === "current" ? "멈춘 단계" : STEP_STATE[step.state]}</span>
    </li>)}
  </ol>;
}

// 단계가 나뉘는 방식. B, C는 에이전트가 도구와 순서를 스스로 정해 단계가 나뉘지 않는다
export function hasSteps(mode: string | null) {
  return mode === null || mode === "v2" || mode === "A";
}

// 방식 B, C의 "에이전트가 한 일". 서버가 실제 기록에서 센 수이고, 모르면 –
function WorkSummary({ work }: { work: AgentWork | null | undefined }) {
  const items: [string, string][] = [
    ["확인한 단어", count(work?.words_checked, "개")],
    // 한자 에이전트가 있는 넣기(단어 에이전트, C)에만
    ...(work?.kanji_checked !== null && work?.kanji_checked !== undefined
      ? [["확인한 한자", count(work.kanji_checked, "자")] as [string, string]] : []),
    ["고칠 후보", count(work?.fixes, "개")],
    ["읽기 종류", count(work?.reading_types, "개")],
    ["관련어", count(work?.relations, "개")],
    ["예문", count(work?.examples, "개")],
    ["도구 호출", work ? `${count(work.calls, "회")} (거절 ${count(work.refused)})` : DASH],
    ["모델 응답", count(work?.responses, "회")],
  ];
  return <section className="wf-work" aria-label="에이전트가 한 일">
    <h3>에이전트가 한 일</h3>
    <dl className="wf-work-list">
      {items.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
    </dl>
  </section>;
}

// 토큰: 총 / 입력 / 출력 / 캐시. 캐시는 읽기와 쓰기를 합친 수를 크게, 그 아래에 나눠 작게(단가가 다르다).
// 입력은 캐시를 뺀 것이다. 종류별 기록이 없는(예전 넣기, 어림이 섞인) 넣기는 총만 보이고 나머지는 –
function TokenLine({ workflow }: { workflow: Workflow }) {
  const usage = workflow.usage ?? null;
  const kinds = usage && !usage.estimated ? usage : null;
  // 총은 머리의 토큰과 같은 값이다(아직 모르면 –)
  const total = workflow.tokens;
  return <section className="wf-tokens" aria-label="토큰">
    <h3>토큰</h3>
    <dl className="wf-tokens-list">
      <div className="is-total"><dt>총</dt><dd>{count(total)}</dd></div>
      <div><dt>입력</dt><dd>{count(kinds?.input)}</dd></div>
      <div><dt>출력</dt><dd>{count(kinds?.output)}</dd></div>
      <div><dt>캐시</dt><dd>{count(kinds ? kinds.cache_read + kinds.cache_write : null)}
        <span className="wf-tokens-sub">읽기 {count(kinds?.cache_read)} <span aria-hidden="true">·</span> 쓰기 {count(kinds?.cache_write)}</span>
      </dd></div>
    </dl>
  </section>;
}

// 결과 요약. 워크플로 전체의 수이고 모르면 –. 고칠 후보는 확인 목록이 넣기로 거를 수 없어 아직 잇지 않는다.
function Summary({ result }: { result: WorkflowResult | null }) {
  return <section className="wf-summary" aria-label="결과 요약">
    <h3>결과 요약</h3>
    <span className="wf-summary-fixes">고칠 후보 <strong>{count(result?.fixes, "개")}</strong></span>
    <span>넣은 단어 <strong>{count(result?.words_added, "개")}</strong></span>
    <span>예문 <strong>{count(result?.examples, "개")}</strong></span>
    <span>관련어 <strong>{count(result?.relations, "개")}</strong></span>
  </section>;
}

// 넣기가 바뀌면 고른 작업과 확대, 열린 창을 그 넣기의 것으로 새로 시작한다
export function WorkflowTab({ runId }: { runId: number }) {
  return <WorkflowBody key={runId} runId={runId} />;
}

function WorkflowBody({ runId }: { runId: number }) {
  const layout = useLayout();
  const client = useQueryClient();
  const workflow = useWorkflow(runId);
  const status = workflow.data?.status;
  const live = isActive(status);
  const tasks = useWorkflowTasks(runId, live);
  const memory = memoryOf(runId);
  const [picked, setPicked] = useState(memory.picked);
  const [expanded, setExpanded] = useState(memory.expanded);
  const [callSeq, setCallSeq] = useState<number | null>(null);
  const returnTo = useRef<number | null>(null);
  const root = useRef<HTMLDivElement>(null);

  const items = tasks.data?.items ?? [];
  const auto = autoTask(items, memory.auto);
  const selectedId = picked ?? auto;
  const selected = items.find((task) => task.id === selectedId);
  const trace = useTaskTrace(selectedId, live);
  // 기록은 고른 작업만 묻는다. 보지 않는 사이에 끝난 작업은 작업 목록이 먼저 알 수 있다.
  // 기록이 404가 되면(더 묻지 않는다) 생각 중 표시를 거둔다.
  const traceData = trace.data && selected && trace.data.task.status === "running" && isTaskFinished(selected.status)
    ? { ...trace.data, task: { ...trace.data.task, status: selected.status, waiting: false } }
    : trace.data && traceMissing(trace.error)
      ? { ...trace.data, task: { ...trace.data.task, waiting: false } }
      : trace.data;

  useEffect(() => {
    memory.auto = auto;
  }, [memory, auto]);

  // 워크플로가 끝나면 작업 목록을 한 번 더 받아 마지막 상태를 맞춘다
  const wasLive = useRef(live);
  useEffect(() => {
    if (wasLive.current && !live) void client.invalidateQueries({ queryKey: tasksKey(runId) });
    wasLive.current = live;
  }, [client, live, runId]);

  // 사람이 고르면 새 기록이나 상태 변화가 와도 바뀌지 않는다
  const pick = useCallback((id: number) => {
    memory.picked = id;
    setPicked(id);
  }, [memory]);

  const pin = () => {
    if (picked === null && selectedId !== null) pick(selectedId);
  };

  const setExpand = (value: boolean) => {
    if (value) pin();
    memory.expanded = value;
    setExpanded(value);
  };

  const openCall = (seq: number) => {
    pin();
    setCallSeq(seq);
  };

  const closeCall = useCallback(() => {
    setCallSeq((seq) => {
      returnTo.current = seq;
      return null;
    });
  }, []);

  // 창을 닫으면 초점을 그 호출의 줄로 돌린다
  useEffect(() => {
    if (callSeq !== null || returnTo.current === null) return;
    // 좁은 화면에서 그 줄이 최근 셋 밖으로 밀렸으면 흐름 칸으로 돌린다
    const target = root.current?.querySelector<HTMLElement>(`[data-call-seq="${returnTo.current}"]`)
      ?? root.current?.querySelector<HTMLElement>(".wf-flow-phone");
    returnTo.current = null;
    target?.focus();
  }, [callSeq]);

  if (workflow.isPending) return <div className="wf"><p className="wf-empty">불러오는 중</p></div>;
  if (workflow.isError && !workflow.data) {
    return <div className="wf"><QueryError error={workflow.error} retry={() => void workflow.refetch()} missing="그런 넣기가 없습니다." /></div>;
  }
  const run = workflow.data;
  const finished = !isActive(run.status);
  const flowProps = {
    task: selected,
    trace: traceData,
    loading: trace.isPending || tasks.isPending,
    error: trace.error,
  };
  const desktop = layout === "desktop";
  const showTable = desktop && expanded;
  const showSteps = !(desktop && !expanded && finished);
  const dialogCall = callSeq !== null && traceData
    ? traceData.events.find((event) => event.seq === callSeq && event.type === "call") : undefined;

  return <div className={`wf wf-${layout}`} ref={root}>
    <Head workflow={run} layout={layout} />
    <ExcludedLine workflow={run} />
    {run.status === "error" && <p className="wf-error" role="alert">오류 · {run.error ?? DASH}</p>}
    <div className="wf-progress">
      {showSteps && (hasSteps(run.mode)
        ? <Steps steps={run.steps} compact={layout === "phone"} stopped={run.status === "error"} />
        : <WorkSummary work={run.work} />)}
      <TokenLine workflow={run} />
    </div>
    {finished && !showTable && <Summary result={run.result} />}
    {/* 확정할 것은 끝남과 멈춤(오류)에서만. 취소된 넣기에는 만든 것이 없다 */}
    {(run.status === "done" || run.status === "error") && !showTable && <ConfirmSection runId={runId} />}
    {tasks.isError && !tasks.data && <QueryError error={tasks.error} retry={() => void tasks.refetch()} />}
    {layout === "phone"
      ? <>
        <TaskStrip tasks={items} selected={selectedId} onPick={pick} />
        <PhoneFlow key={selectedId ?? "none"} {...flowProps}
          memory={flowMemory(memory, selectedId ?? -1)} onOpenCall={openCall} onRead={pin} />
      </>
      : showTable
        ? <FlowTable key={selectedId ?? "none"} {...flowProps} memory={tableMemory(memory, selectedId ?? -1)}
          onCollapse={() => setExpand(false)} onOpenCall={openCall} />
        : <div className="wf-body">
          <TaskList tasks={items} selected={selectedId} loading={tasks.isPending} onPick={pick} />
          <FlowPanel key={selectedId ?? "none"} {...flowProps} memory={flowMemory(memory, selectedId ?? -1)}
            onExpand={desktop ? () => setExpand(true) : undefined} onOpenCall={desktop ? undefined : openCall} onRead={pin} />
        </div>}
    {layout === "tablet" && !finished && <p className="wf-hints">
      <span>작업을 누르면 그 작업의 에이전트 흐름을 볼 수 있습니다.</span><span>탭을 닫아도 작업은 계속됩니다.</span>
    </p>}
    {dialogCall && traceData && <CallDialog workflow={run} task={selected} events={traceData.events}
      view={callView(dialogCall, traceData.events, traceData.task)}
      final={finalOf(traceData)} onClose={closeCall} />}
  </div>;
}
