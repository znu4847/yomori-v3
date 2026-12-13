// 에이전트 흐름(기본, 시안 10·12·05·06·09). 고른 작업의 기록을 시간순으로, 모델 응답별로 묶어 보인다
// (명세 "워크플로 탭", 묶는 규칙은 trace.ts의 flowItems).
import { Fragment, useState } from "react";
import type { MouseEvent, ReactNode } from "react";
import type { TaskEvent, TaskTrace, ToolInfo, WorkflowTask } from "../../../api/admin";
import { isTaskFinished, traceMissing, useToolCatalog } from "../../../api/admin";
import { Badge, KanjiBox, TimeTokens, useFollow } from "./parts";
import type { ScrollMemory } from "./parts";
import {
  argumentsJson, callCount, EVENT_TAG, eventText, firstLine, flowItems, foldParts, foldSummary, isFoldable, responseHead, toolUse,
} from "./trace";
import type { CallView, FlowItem, ResponsePart } from "./trace";

// open: 펼친 글(seq), folds: 펼친 접은 호출(첫 호출의 seq)
export type FlowMemory = { scroll: ScrollMemory; open: Set<number>; folds: Set<number>; showAll: boolean };
export type Catalog = Map<string, ToolInfo> | undefined;

// 도구 이름 앞의 보기/쓰기 표와 이름 아래의 한 줄 설명. 표에 없는 도구는 이름만이다
export function ToolHead({ tool, catalog, extra, large = false, about = true }: {
  tool: string | null | undefined;
  catalog: Catalog;
  extra?: ReactNode;
  large?: boolean;
  // 설명을 이름 아래에 둘까(상세 창은 제목 밖에 따로 둔다)
  about?: boolean;
}) {
  const info = tool ? catalog?.get(tool) : undefined;
  const use = toolUse(info?.use);
  return <span className="wf-toolhead">
    <span className="wf-toolhead-line">
      {use && <span className={`wf-use wf-use-${use}`}>{info!.use}</span>}
      <span className={`wf-tool${large ? " wf-tool-lg" : ""}`}>{tool ?? "–"}</span>
      {extra}
    </span>
    {about && info?.about && <span className="wf-tool-about">{info.about}</span>}
  </span>;
}

export function traceBadge(task: WorkflowTask | undefined, trace: TaskTrace | undefined) {
  const status = trace?.task.status ?? task?.status;
  if (!status) return null;
  if (status === "done") return <Badge tone="done">완료 로그</Badge>;
  if (status === "failed") return <Badge tone="error">실패</Badge>;
  if (status === "queued") return <Badge tone="waiting">대기</Badge>;
  return <Badge tone="running">실시간</Badge>;
}

export function FlowEmpty({ task, trace, loading, error }: {
  task: WorkflowTask | undefined;
  trace: TaskTrace | undefined;
  loading: boolean;
  error: Error | null;
}): ReactNode {
  if (!task) return loading ? null : <p className="wf-empty">고른 작업이 없습니다.</p>;
  // 404는 기록을 이미 가졌어도 알린다(더 묻지 않으므로)
  if (traceMissing(error)) return <p className="wf-empty">기록을 찾지 못했습니다({error.message}). 다시 묻지 않습니다.</p>;
  if (trace?.events.length) return null;
  if ((trace?.task.status ?? task.status) === "queued") return <p className="wf-empty">아직 시작하지 않은 작업입니다. 시작하면 기록이 여기에 붙습니다.</p>;
  if (error && !trace) return <p className="wf-empty">기록을 불러오지 못했습니다. 몇 초 뒤에 다시 묻습니다.</p>;
  if (loading) return <p className="wf-empty">기록을 불러오는 중</p>;
  if (trace && isTaskFinished(trace.task.status)) {
    // 흐름 기록(0024) 전에 돈 작업은 시도의 기록이 없고, 도구를 불렀어도 흐름이 비어 있다
    return trace.task.attempt === null || (task.calls ?? 0) > 0
      ? <p className="wf-empty">흐름 기록을 남기기 전에 돈 작업이라 기록이 없습니다.</p>
      : <p className="wf-empty">남은 기록이 없습니다.</p>;
  }
  return null;
}

export function Thinking({ compact = false }: { compact?: boolean }) {
  return <div className="wf-thinking" role="status">
    <span className="wf-dots" aria-hidden="true"><i /><i /><i /></span>
    <strong>지금 생각하는 중</strong>
    {!compact && <span className="wf-thinking-note">몇 초 간격으로 기록이 추가됩니다.</span>}
  </div>;
}

function EventBody({ event, open, catalog }: { event: TaskEvent; open: boolean; catalog: Catalog }) {
  if (event.type === "call") {
    return <span className="wf-ev-text wf-call-line">
      <ToolHead tool={event.tool} catalog={catalog} />
      <span className="wf-args">{argumentsJson(event.arguments)}</span>
    </span>;
  }
  const text = eventText(event);
  if (isFoldable(event) && !open) return <span className="wf-ev-text wf-folded">{firstLine(text)}</span>;
  return <span className={`wf-ev-text${isFoldable(event) ? " wf-unfolded" : ""}`}>{text}</span>;
}

// 한 줄. 왼쪽 연결선과 점, 종류 표, 내용, 펼침 단추, 시각과 토큰.
// 모델 응답의 묶음 안(grouped)이면 시각과 토큰은 묶음 머리에 있어 적지 않는다
export function EventLine({ event, open, onToggle, onOpenCall, catalog, phone = false, grouped = false }: {
  event: TaskEvent;
  open: boolean;
  onToggle: (seq: number) => void;
  onOpenCall?: (seq: number) => void;
  catalog: Catalog;
  phone?: boolean;
  grouped?: boolean;
}) {
  const tag = <span className={`wf-tag wf-tag-${event.type}`}>{EVENT_TAG[event.type]}</span>;
  const body = <EventBody event={event} open={open} catalog={catalog} />;
  const content = event.type === "call" && onOpenCall
    ? <button type="button" className="wf-ev-content wf-ev-open" data-call-seq={event.seq}
      aria-label={`${event.tool ?? "도구"} 호출 상세`} onClick={() => onOpenCall(event.seq)}>{body}</button>
    : <span className="wf-ev-content">{body}</span>;
  const toggle = isFoldable(event)
    ? <button type="button" className={`wf-fold${open ? " is-open" : ""}`} aria-expanded={open}
      aria-label={`${EVENT_TAG[event.type]} ${open ? "접기" : "펼치기"}`} onClick={() => onToggle(event.seq)}>›</button>
    : <span className="wf-fold-space" />;
  const className = `wf-ev wf-ev-${event.type}${grouped ? " is-grouped" : ""}`;
  if (phone) {
    return <li className={className} data-seq={event.seq}>
      <span className="wf-ev-dot" aria-hidden="true" />
      <div className="wf-ev-top">{tag}{!grouped && <TimeTokens event={event} inline />}</div>
      <div className="wf-ev-row">{content}{isFoldable(event) && toggle}</div>
    </li>;
  }
  return <li className={className} data-seq={event.seq}>
    <span className="wf-ev-dot" aria-hidden="true" />
    {tag}
    {content}
    {toggle}
    {!grouped && <TimeTokens event={event} />}
  </li>;
}

type LineProps = {
  open: Set<number>;
  onToggle: (seq: number) => void;
  folds: Set<number>;
  onFold: (seq: number) => void;
  onOpenCall?: (seq: number) => void;
  catalog: Catalog;
  phone?: boolean;
};

// 호출 한 번: 호출의 줄과 그 답의 줄
function CallLines({ view, ...props }: { view: CallView } & LineProps) {
  const line = (event: TaskEvent) => <EventLine key={event.seq} event={event} open={props.open.has(event.seq)}
    onToggle={props.onToggle} onOpenCall={props.onOpenCall} catalog={props.catalog} phone={props.phone} grouped />;
  return <>{line(view.call)}{view.reply && line(view.reply)}</>;
}

// 접은 호출의 요약: 도구의 판정과 거절(빨갛게)
export function FoldParts({ tool, views }: { tool: string; views: CallView[] }) {
  return <>{foldParts(tool, views).map((part, index) => <Fragment key={part.text}>
    {index > 0 && <span aria-hidden="true"> · </span>}
    <span className={part.refused ? "wf-fold-refused" : undefined}>{part.text}</span>
  </Fragment>)}</>;
}

// 한 응답에서 같은 도구를 여러 번 부른 것을 한 줄로 접는다. 누르면 호출마다 편다
function FoldLine({ tool, views, ...props }: { tool: string; views: CallView[] } & LineProps) {
  const first = views[0].call.seq;
  const isOpen = props.folds.has(first);
  return <li className="wf-ev wf-ev-call wf-ev-fold is-grouped" data-seq={first}>
    <span className="wf-ev-dot" aria-hidden="true" />
    <span className="wf-tag wf-tag-call">{EVENT_TAG.call}</span>
    <button type="button" className="wf-ev-content wf-fold-calls" aria-expanded={isOpen}
      aria-label={`${tool} ${views.length}번 호출, ${foldSummary(tool, views)}, ${isOpen ? "접기" : "펼치기"}`} onClick={() => props.onFold(first)}>
      <ToolHead tool={tool} catalog={props.catalog}
        extra={<span className="wf-fold-count">× {views.length} <span aria-hidden="true">·</span> <FoldParts tool={tool} views={views} /></span>} />
      <span className={`wf-fold-mark${isOpen ? " is-open" : ""}`} aria-hidden="true">›</span>
    </button>
    {isOpen && <ol className="wf-events wf-fold-list">
      {views.map((view) => <CallLines key={view.call.seq} view={view} {...props} />)}
    </ol>}
  </li>;
}

function Part({ part, ...props }: { part: ResponsePart } & LineProps) {
  if (part.kind === "call") return <CallLines view={part.view} {...props} />;
  if (part.kind === "fold") return <FoldLine tool={part.tool} views={part.views} {...props} />;
  return <EventLine event={part.event} open={props.open.has(part.event.seq)} onToggle={props.onToggle}
    onOpenCall={props.onOpenCall} catalog={props.catalog} phone={props.phone} grouped />;
}

// 흐름의 한 항목: 묶지 않은 한 줄, 또는 모델 응답 하나의 묶음(머리: 응답 n · 시각 · 도구 n개 · 토큰)
export function FlowEntry({ item, ...props }: { item: FlowItem } & LineProps) {
  if (item.kind === "event") {
    return <EventLine event={item.event} open={props.open.has(item.event.seq)} onToggle={props.onToggle}
      onOpenCall={props.onOpenCall} catalog={props.catalog} phone={props.phone} />;
  }
  const head = responseHead(item);
  return <li className="wf-resp" data-response={item.number}>
    <p className="wf-resp-head">
      <strong>{head[0]}</strong>
      {head.slice(1).map((text) => ` · ${text}`).join("")}
    </p>
    <ol className="wf-events wf-resp-list">
      {item.parts.map((part) => <Part key={part.kind === "event" ? part.event.seq : part.kind === "call" ? part.view.call.seq
        : `fold-${part.views[0].call.seq}`} part={part} {...props} />)}
    </ol>
  </li>;
}

function useToggles(memory: FlowMemory, name: "open" | "folds") {
  const [open, setOpen] = useState(() => new Set(memory[name]));
  const toggle = (seq: number) => setOpen((prior) => {
    const next = new Set(prior);
    if (next.has(seq)) next.delete(seq);
    else next.add(seq);
    memory[name] = next;
    return next;
  });
  return { open, toggle };
}

function useLines(memory: FlowMemory, trace: TaskTrace | undefined, onOpenCall?: (seq: number) => void, phone = false) {
  const events = trace?.events ?? [];
  const texts = useToggles(memory, "open");
  const folds = useToggles(memory, "folds");
  const catalog = useToolCatalog().data;
  const items = trace ? flowItems(events, trace.task) : [];
  const props: LineProps = {
    open: texts.open, onToggle: texts.toggle, folds: folds.open, onFold: folds.toggle, onOpenCall, catalog, phone,
  };
  return { events, items, props, held: texts.open.size + folds.open.size > 0 };
}

const itemKey = (item: FlowItem) => item.kind === "event" ? `e${item.event.seq}` : `r${item.number}`;

// 넓은 화면의 흐름 칸. 데스크톱에서는 칸을 누르면(펼침 단추는 빼고) 흐름 확대로 간다.
// onRead: 사람이 위로 올려 읽기 시작했다. 고르지 않은 작업이면 그 작업을 고른 것으로 둔다(읽던 자리를 빼앗지 않는다)
export function FlowPanel({ task, trace, loading, error, memory, onExpand, onOpenCall, onRead }: {
  task: WorkflowTask | undefined;
  trace: TaskTrace | undefined;
  loading: boolean;
  error: Error | null;
  memory: FlowMemory;
  onExpand?: () => void;
  onOpenCall?: (seq: number) => void;
  onRead?: () => void;
}) {
  const { events, items, props, held } = useLines(memory, trace, onOpenCall);
  const follow = useFollow(memory.scroll, events.length, held, onRead);
  const finished = trace ? isTaskFinished(trace.task.status) : false;
  const waiting = Boolean(trace && !finished && trace.task.waiting);

  const clickFlow = (event: MouseEvent) => {
    if (!onExpand) return;
    if ((event.target as Element).closest("button, a")) return;
    // 글을 고르려고 끈 것은 확대로 치지 않는다
    if (window.getSelection?.()?.toString()) return;
    onExpand();
  };

  return <section className="wf-panel wf-flow" aria-label="에이전트 흐름">
    <header className="wf-flow-head">
      <KanjiBox char={task?.target ?? null} />
      <div className="wf-flow-title">
        <h3>에이전트 흐름</h3>
        <span className="wf-flow-sub">Hermes Agent <span aria-hidden="true">·</span> {task?.kind ?? "–"}</span>
      </div>
      <span className="wf-flow-calls">도구 호출 {callCount(events)}회</span>
      {traceBadge(task, trace)}
      {onExpand && <button type="button" className="wf-button wf-button-soft" onClick={onExpand}>흐름 확대</button>}
    </header>
    <div className={`wf-flow-scroll${onExpand ? " is-expandable" : ""}`} ref={follow.ref} onScroll={follow.onScroll} onClick={clickFlow}>
      <FlowEmpty task={task} trace={trace} loading={loading} error={error} />
      {items.length > 0 && <ol className="wf-events">
        {items.map((item) => <FlowEntry key={itemKey(item)} item={item} {...props} />)}
      </ol>}
      {waiting && <Thinking />}
    </div>
    {follow.unseen > 0 && <button type="button" className="wf-unseen" onClick={follow.jump}>새 기록 {follow.unseen}개 ↓</button>}
  </section>;
}

const RECENT = 3;

// 좁은 화면의 흐름. 최근 항목(묶지 않은 줄이나 모델 응답 하나) 셋, 그 위에 이전 기록을 접어 둔다. 확대는 없다.
// onRead: 이전 기록을 펼쳐 읽기 시작했다(FlowPanel과 같다)
export function PhoneFlow({ task, trace, loading, error, memory, onOpenCall, onRead }: {
  task: WorkflowTask | undefined;
  trace: TaskTrace | undefined;
  loading: boolean;
  error: Error | null;
  memory: FlowMemory;
  onOpenCall: (seq: number) => void;
  onRead?: () => void;
}) {
  const { items, props } = useLines(memory, trace, onOpenCall, true);
  const [showAll, setShowAll] = useState(memory.showAll);
  const hidden = showAll ? 0 : Math.max(0, items.length - RECENT);
  const finished = trace ? isTaskFinished(trace.task.status) : false;
  const setAll = (value: boolean) => {
    if (value) onRead?.();
    memory.showAll = value;
    setShowAll(value);
  };

  return <section className="wf-panel wf-flow wf-flow-phone" aria-label="에이전트 흐름" tabIndex={-1}>
    <header className="wf-flow-head">
      <h3>에이전트 흐름</h3>
      {traceBadge(task, trace)}
    </header>
    <FlowEmpty task={task} trace={trace} loading={loading} error={error} />
    {hidden > 0 && <button type="button" className="wf-more" onClick={() => setAll(true)}>이전 기록 {hidden}개 보기 ›</button>}
    {showAll && items.length > RECENT && <button type="button" className="wf-more" onClick={() => setAll(false)}>이전 기록 접기</button>}
    {items.length > 0 && <ol className="wf-events">
      {items.slice(hidden).map((item) => <FlowEntry key={itemKey(item)} item={item} {...props} />)}
    </ol>}
    {trace && !finished && trace.task.waiting && <Thinking compact />}
  </section>;
}
