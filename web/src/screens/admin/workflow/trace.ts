// 워크플로 탭의 값 만들기. 화면과 따로 두어 시험한다. 명세 "관리 > 노트 넣기"의 워크플로와 에이전트 흐름
import type { NoteFormat, TaskEvent, TaskStatus, TaskTrace, Workflow, WorkflowStep, WorkflowTask } from "../../../api/admin";
import { isTaskFinished } from "../../../api/admin";
import { elapsedText, FORMAT_NAMES, modeText, startedText, statusText, tokenText } from "../importList";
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

// 화면에는 방식의 이름을 쓴다(단계별 · 도구 없음, 카드 에이전트 …). 코드는 API와 데이터에만 쓴다
export function modeName(mode: string | null) {
  return modeText(mode) ?? `방식 ${DASH}`;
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

// 단계 막대의 채움(0~1). 모르면 0
export function stepFill(step: WorkflowStep) {
  if (step.state === "done") return 1;
  if (step.state !== "current" || !step.done || !step.total) return 0;
  return Math.min(1, step.done / step.total);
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

// 확대 표의 한 줄. 결과와 거절은 그 호출의 줄에 들어간다. 잇지 못한 결과와 거절은 따로 한 줄이다.
export type TableRow =
  | { kind: "call"; number: number; view: CallView }
  | { kind: "span"; number: number; event: TaskEvent };

// 작업의 마지막 답: 마지막 시도의 것. 다시 시도하는 중이면 앞 시도의 답을 쓰지 않는다(그 답은 기록의 한 줄로 남는다).
export function finalOf(trace: TaskTrace): TaskEvent | null {
  const finals = trace.events.filter((event) => event.type === "final"
    && (trace.task.attempt === null || event.attempt === trace.task.attempt));
  return finals[finals.length - 1] ?? null;
}

export function tableRows(trace: TaskTrace): { rows: TableRow[]; final: TaskEvent | null } {
  const replies = replyMap(trace.events);
  const linked = new Set([...replies.values()].map((event) => event.seq));
  const rows: TableRow[] = [];
  const final = finalOf(trace);
  for (const event of trace.events) {
    if (event === final) continue;
    if (linked.has(event.seq)) continue;
    const number = rows.length + 1;
    if (event.type === "call") rows.push({ kind: "call", number, view: viewOf(event, replies.get(event.seq) ?? null, trace.task) });
    else rows.push({ kind: "span", number, event });
  }
  return { rows, final };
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
// 결과: 서버에 닿지 않은 호출(MCP 층이 인자를 받지 않음)이면 "서버에 이 호출의 기록이 없다"이고, 그때 글은 Hermes가 받은 것(대개 오류)이다.
// 호출: Hermes의 기록과 잇지 못해 서버의 기록만으로 붙인 호출이면 "Hermes의 기록에서 이 호출을 찾지 못했다"이다.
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
