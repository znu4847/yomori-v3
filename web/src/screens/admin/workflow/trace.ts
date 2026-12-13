// 워크플로 탭의 값 만들기. 화면과 따로 두어 시험한다. 명세 "관리 > 노트 넣기"의 워크플로와 에이전트 흐름
import type { NoteFormat, TaskEvent, TaskStatus, TaskTrace, Workflow, WorkflowStep, WorkflowTask } from "../../../api/admin";
import { isTaskFinished } from "../../../api/admin";
import { elapsedText, FORMAT_NAMES, startedText, statusText, tokenText } from "../importList";
import { STATUS_WORDS } from "../tabs";

// 수와 시각의 글은 넣기 목록과 같은 것을 쓴다
export { tokenText };
export const duration = (seconds: number | null | undefined) => elapsedText(seconds ?? null);
export const ago = (at: string | null | undefined, now: number) => startedText(at ?? null, now);

export const DASH = "–";
export const NO_TIME = "–:–:–";

// ---- 수와 시각 ----

export function count(value: number | null | undefined, unit = "") {
  return value === null || value === undefined ? DASH : value.toLocaleString("ko-KR") + unit;
}

export function tokensLabel(value: number | null | undefined) {
  return `${tokenText(value ?? null)} 토큰`;
}

export function clock(at: string | null | undefined) {
  if (!at) return NO_TIME;
  const time = new Date(at);
  if (Number.isNaN(time.getTime())) return NO_TIME;
  return [time.getHours(), time.getMinutes(), time.getSeconds()].map((n) => String(n).padStart(2, "0")).join(":");
}

// ---- 머리와 단계 ----

export function formatName(format: NoteFormat | null) {
  return format ? FORMAT_NAMES[format] ?? format : DASH;
}

export type Tone = "running" | "done" | "waiting" | "error" | "muted";

export function currentStep(steps: WorkflowStep[]) {
  return steps.find((step) => step.state === "current") ?? null;
}

export function fraction(done: number | null, total: number | null) {
  return done === null || total === null ? DASH : `${done}/${total}`;
}

// 머리의 상태 표. 도는 중이면 넣기 목록의 상태 칸과 같은 글(지금 단계와 그 단계의 끝난 작업/전체 작업),
// 오류의 까닭은 머리 아래에 따로 적는다
const BADGE_TONE: Record<Workflow["status"], Tone> = {
  running: "running", queued: "waiting", done: "done", error: "error", canceled: "muted",
};

export function workflowBadge(workflow: Workflow): { tone: Tone; text: string } {
  const tone = BADGE_TONE[workflow.status];
  if (workflow.status !== "running") return { tone, text: STATUS_WORDS[workflow.status] };
  return { tone, text: statusText({ ...workflow, step: currentStep(workflow.steps) }) };
}

// ---- 작업 목록 ----

export const TASK_STATUS: Record<TaskStatus, { tone: Tone; text: string }> = {
  done: { tone: "done", text: "끝남" },
  running: { tone: "running", text: "도는 중" },
  queued: { tone: "waiting", text: "대기" },
  failed: { tone: "error", text: "실패" },
};

export function finishedCount(tasks: WorkflowTask[]) {
  return tasks.filter((task) => isTaskFinished(task.status)).length;
}

// 사람이 고르지 않았을 때 볼 작업: 도는 작업, 없으면(작업 사이의 틈) 앞서 보던 작업, 없으면 첫 작업
export function autoTask(tasks: WorkflowTask[], previous: number | null): number | null {
  const running = tasks.find((task) => task.status === "running");
  if (running) return running.id;
  if (previous !== null && tasks.some((task) => task.id === previous)) return previous;
  return tasks[0]?.id ?? null;
}

// ---- 기록 ----

export type CallState = "received" | "refused" | "waiting" | "missing";

export const CALL_STATE: Record<CallState, { tone: Tone; text: string }> = {
  received: { tone: "done", text: "결과 수신" },
  refused: { tone: "error", text: "서버 거절" },
  waiting: { tone: "running", text: "응답 대기" },
  missing: { tone: "muted", text: "기록 없음" },
};

// 호출의 응답 상태(서버와 같은 규칙):
// 그 호출의 result가 있으면 결과 수신, refused가 있으면 서버 거절,
// 답이 없고 그 호출이 마지막 시도의 것이며 작업꾼이 지금 알리고 있으면(waiting) 응답 대기, 그 밖은 기록 없음.
export type CallView = {
  call: TaskEvent;
  reply: TaskEvent | null;
  state: CallState;
};

type TraceTask = TaskTrace["task"];

const isReply = (event: TaskEvent) => event.type === "result" || event.type === "refused";

// 호출의 seq → 그 답. 답은 같은 시도, 같은 call_id의 호출 가운데 그 답보다 앞선 가장 늦은 호출의 것이다.
// 공급자가 call_id를 다시 쓰거나 다시 시도한 작업이 같은 call_id를 써도 앞 호출의 답으로 보지 않는다.
export function replyMap(events: TaskEvent[]): Map<number, TaskEvent> {
  const lastCall = new Map<string, TaskEvent>();
  const replies = new Map<number, TaskEvent>();
  for (const event of events) {
    if (!event.call_id) continue;
    const key = `${event.attempt}\u0000${event.call_id}`;
    if (event.type === "call") lastCall.set(key, event);
    else if (isReply(event)) {
      const call = lastCall.get(key);
      if (call && !replies.has(call.seq)) replies.set(call.seq, event);
    }
  }
  return replies;
}

function viewOf(call: TaskEvent, reply: TaskEvent | null, task: TraceTask): CallView {
  if (reply) return { call, reply, state: reply.type === "refused" ? "refused" : "received" };
  const live = !isTaskFinished(task.status) && task.waiting && task.attempt !== null && call.attempt === task.attempt;
  return { call, reply: null, state: live ? "waiting" : "missing" };
}

export function callView(call: TaskEvent, events: TaskEvent[], task: TraceTask): CallView {
  return viewOf(call, replyMap(events).get(call.seq) ?? null, task);
}

// 작업의 마지막 답: 마지막 시도의 것. 다시 시도하는 중이면 앞 시도의 답을 쓰지 않는다(그 답은 기록의 한 줄로 남는다).
export function finalOf(trace: TaskTrace): TaskEvent | null {
  const finals = trace.events.filter((event) => event.type === "final"
    && (trace.task.attempt === null || event.attempt === trace.task.attempt));
  return finals[finals.length - 1] ?? null;
}

export function callCount(events: TaskEvent[]) {
  return events.filter((event) => event.type === "call").length;
}

// 같은 작업에서 이 호출 다음에 부른 호출로 이어진 일 한 줄을 만든다. 없으면 null
export function followUp(call: TaskEvent, events: TaskEvent[]): string | null {
  const next = events.find((event) => event.type === "call" && event.seq > call.seq);
  if (!next?.tool) return null;
  const word = argumentEntries(call.arguments).find(([name]) => name === "word")?.[1];
  const nextWord = argumentEntries(next.arguments).find(([name]) => name === "word")?.[1];
  const same = typeof word === "string" && word !== "" && nextWord === word;
  return `이후 ${same ? "같은 단어로 " : ""}${next.tool} 호출이 이어졌습니다.`;
}

// ---- 글 ----

export type Arguments = TaskEvent["arguments"];

// 인자의 이름과 값. 인자가 객체가 아니면(글, 목록, 수) 없다(그 값은 argumentsJson이 그대로 보인다).
export function argumentEntries(args: Arguments): [string, unknown][] {
  return args !== null && typeof args === "object" && !Array.isArray(args) ? Object.entries(args) : [];
}

// 인자 JSON 한 줄. 원문 그대로 적되 읽기 쉽게 띄운다. JSON이 아닌 인자는 받은 글 그대로다.
export function argumentsJson(args: Arguments) {
  if (typeof args === "string") return args;
  return oneLineJson(args ?? {});
}

function oneLineJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(oneLineJson).join(", ")}]`;
  if (value !== null && typeof value === "object") {
    return `{${Object.entries(value).map(([key, item]) => `${JSON.stringify(key)}: ${oneLineJson(item)}`).join(", ")}}`;
  }
  return JSON.stringify(value) ?? "null";
}

// 인자 한 칸의 짧은 값(확대 표). 글과 수는 그대로, 목록은 n개, 그 밖은 JSON
export function shortValue(value: unknown): string {
  if (value === null || value === undefined) return DASH;
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) return `${value.length}개`;
  return JSON.stringify(value);
}

// 인자 한 칸의 원문 값(상세 창). 목록은 한 항목에 한 줄
export function fullValue(value: unknown): string {
  if (Array.isArray(value)) return value.map((item) => (typeof item === "string" ? item : JSON.stringify(item))).join("\n");
  if (value !== null && typeof value === "object") return JSON.stringify(value, null, 2);
  return shortValue(value);
}

// 호출과 결과에 붙은 서버의 말.
// 결과: 서버에 닿지 않은 호출(MCP 층이 인자를 받지 않음)이면 "서버에 이 호출의 기록이 없습니다"이고, 그때 글은 Hermes가 받은 것(대개 오류)이다.
// 호출: Hermes의 기록과 잇지 못해 서버의 기록만으로 붙인 호출이면 "Hermes의 기록에서 이 호출을 찾지 못했습니다"이다.
export function eventNote(event: TaskEvent | null) {
  return (event?.type === "result" || event?.type === "call") && event.message ? event.message : null;
}

export function eventText(event: TaskEvent) {
  if (event.type === "refused" || event.type === "error") return event.message ?? event.text ?? "";
  return event.text ?? event.message ?? "";
}

// 한 줄로 접은 글: 첫 줄만, 뒤에 더 있으면 …
export function firstLine(text: string) {
  const trimmed = text.trim();
  const line = trimmed.split("\n")[0];
  return line.length < trimmed.length ? `${line} …` : line;
}

export function isFoldable(event: TaskEvent) {
  return event.type === "prompt" || event.type === "result";
}

export const EVENT_TAG: Record<TaskEvent["type"], string> = {
  prompt: "지시문",
  call: "호출",
  result: "결과",
  speech: "말",
  refused: "서버 거절",
  final: "마지막 답",
  error: "오류",
};

// ---- 모델 응답별 묶음 ----
// 명세 "워크플로 탭": 에이전트 흐름은 모델 응답별로 묶는다. 응답의 경계는 서버가 Hermes의 메시지로 가른 `response`다
// (서버 `trace.response_numbers`). 가를 수 없는 줄(지시문, 서버만의 호출, 예전 기록)은 묶지 않고 한 줄씩 보인다.
// 토큰은 도구 호출이 아니라 모델 응답 한 번의 것이라 묶음 머리에만 적는다(작업꾼은 그 응답의 첫 줄에만 둔다).

// 묶음 안의 한 칸. 호출은 그 답과 함께, 한 응답에서 같은 도구를 여러 번 불렀으면 한 칸(fold)으로 접는다
export type ResponsePart =
  | { kind: "event"; event: TaskEvent }
  | { kind: "call"; view: CallView }
  | { kind: "fold"; tool: string; views: CallView[] };

export type FlowItem =
  // 묶지 않은 한 줄(지금까지처럼 받은 차례대로). 호출이면 그 답(view), 호출에 이은 답이면 linked
  // (흐름은 답을 따로 한 줄로, 확대 표는 호출의 줄에 넣는다)
  | { kind: "event"; event: TaskEvent; view?: CallView; linked?: boolean }
  | { kind: "response"; number: number; attempt: number; at: string | null; tokens: number | null; calls: number;
    first: number; parts: ResponsePart[] };

export function flowItems(events: TaskEvent[], task: TraceTask): FlowItem[] {
  const replies = replyMap(events);
  const linked = new Set([...replies.values()].map((event) => event.seq));
  const items: FlowItem[] = [];
  const groups = new Map<number, Extract<FlowItem, { kind: "response" }>>();
  const folds = new Map<string, Extract<ResponsePart, { kind: "fold" }>>();
  const toolKey = (event: TaskEvent) => `${event.response}\u0000${event.tool ?? ""}`;
  const toolCalls = new Map<string, number>();
  for (const event of events) {
    if (event.type === "call" && event.tool && event.response != null) {
      toolCalls.set(toolKey(event), (toolCalls.get(toolKey(event)) ?? 0) + 1);
    }
  }
  for (const event of events) {
    const number = event.response ?? null;
    if (number === null) {
      if (event.type === "call") items.push({ kind: "event", event, view: viewOf(event, replies.get(event.seq) ?? null, task) });
      else items.push({ kind: "event", event, linked: linked.has(event.seq) });
      continue;
    }
    let group = groups.get(number);
    if (!group) {
      group = { kind: "response", number, attempt: event.attempt, at: event.at, tokens: null, calls: 0, first: event.seq, parts: [] };
      groups.set(number, group);
      items.push(group);
    }
    if (event.tokens !== null && group.tokens === null) group.tokens = event.tokens;
    if (event.type === "call") {
      group.calls += 1;
      const view = viewOf(event, replies.get(event.seq) ?? null, task);
      const fold = folds.get(toolKey(event));
      if (fold) fold.views.push(view);
      else if (event.tool && (toolCalls.get(toolKey(event)) ?? 0) > 1) {
        const part = { kind: "fold" as const, tool: event.tool, views: [view] };
        folds.set(toolKey(event), part);
        group.parts.push(part);
      } else group.parts.push({ kind: "call", view });
      continue;
    }
    if (linked.has(event.seq)) continue;
    group.parts.push({ kind: "event", event });
  }
  return items;
}

// 확대 표의 항목. 마지막 답은 표 아래 띠에 따로 두고, 호출에 이은 답은 그 호출의 줄에 들어가 따로 한 줄이 아니다.
// 잇지 못한 답은 한 줄로 남는다.
export function tableItems(trace: TaskTrace): { items: FlowItem[]; final: TaskEvent | null } {
  const final = finalOf(trace);
  const items = flowItems(trace.events.filter((event) => event !== final), trace.task)
    .filter((item) => !(item.kind === "event" && item.linked));
  return { items, final };
}

// 접은 호출의 요약. 서버의 거절과 도구의 판정을 나눈다(명세 "워크플로 탭", 2026-12-14).
// - 도구의 판정은 결과에 있는 것만 읽는다: check_example은 passes로 "통과 7 · 불통과 2", add_example은 넣은 예문의
//   번호(example_id)가 있으면 "넣음 3". 판정이 없는 결과(그 밖의 도구, 읽지 못한 결과)는 "결과 9"다
// - 거절이 있으면 "거절 1"을 더한다(화면은 빨갛게). 없으면 적지 않는다
// - 답이 아직 없는 호출은 "응답 대기 n", 기록이 없는 호출은 "기록 없음 n"
export type FoldPart = { text: string; refused?: boolean };

function resultOf(view: CallView): Record<string, unknown> | null {
  if (view.state !== "received" || !view.reply?.text) return null;
  try {
    const value: unknown = JSON.parse(view.reply.text);
    return value !== null && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : null;
  } catch {
    return null;
  }
}

type Verdict = "통과" | "불통과" | "넣음" | "결과";

function verdictOf(tool: string, view: CallView): Verdict {
  const result = resultOf(view);
  if (tool === "check_example" && typeof result?.passes === "boolean") return result.passes ? "통과" : "불통과";
  if (tool === "add_example" && result && typeof result.example_id === "number") return "넣음";
  return "결과";
}

export function foldParts(tool: string, views: CallView[]): FoldPart[] {
  const verdicts = new Map<Verdict, number>();
  for (const view of views) {
    if (view.state !== "received") continue;
    const verdict = verdictOf(tool, view);
    verdicts.set(verdict, (verdicts.get(verdict) ?? 0) + 1);
  }
  const parts: FoldPart[] = (["통과", "불통과", "넣음", "결과"] as const)
    .filter((verdict) => verdicts.has(verdict)).map((verdict) => ({ text: `${verdict} ${verdicts.get(verdict)}` }));
  const counted = (state: CallState) => views.filter((view) => view.state === state).length;
  if (counted("waiting")) parts.push({ text: `응답 대기 ${counted("waiting")}` });
  if (counted("missing")) parts.push({ text: `기록 없음 ${counted("missing")}` });
  if (counted("refused")) parts.push({ text: `거절 ${counted("refused")}`, refused: true });
  return parts;
}

export function foldSummary(tool: string, views: CallView[]) {
  return foldParts(tool, views).map((part) => part.text).join(" · ");
}

// 묶음 머리: "응답 3 · 12:01:02 · 도구 9개 · 5,215 토큰". 응답마다의 입력·출력·캐시는 기록에 없어 총만 적는다.
// 응답의 차례는 작업 안에서 이어지므로 다시 시도한 작업은 몇 번째 시도의 응답인지 앞에 적는다
export function responseHead(group: Extract<FlowItem, { kind: "response" }>) {
  const name = group.attempt > 1 ? `시도 ${group.attempt} · 응답 ${group.number}` : `응답 ${group.number}`;
  return [name, clock(group.at), `도구 ${group.calls}개`, tokensLabel(group.tokens)];
}

// 도구의 갈래 표: 보기, 쓰기. 표에 없는 도구(다른 방식이 더한 도구)는 없다
export function toolUse(use: string | null | undefined): "read" | "write" | null {
  return use === "보기" ? "read" : use === "쓰기" ? "write" : null;
}
