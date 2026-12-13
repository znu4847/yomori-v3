// 워크플로 탭의 값 만들기. 화면과 따로 두어 시험한다. 명세 "관리 > 노트 넣기"의 워크플로와 에이전트 흐름
import type {
  TaskEvent, TaskStatus, TaskTrace, Workflow, WorkflowStatus, WorkflowStep, WorkflowTask,
} from "../../../api/workflow";
import { isTaskFinished } from "../../../api/workflow";

export const DASH = "–";
export const NO_TIME = "–:–:–";

// ---- 수와 시각 ----

export function count(value: number | null | undefined, unit = "") {
  return value === null || value === undefined ? DASH : value.toLocaleString("ko-KR") + unit;
}

// 토큰 수. 만 단위로 줄인다(380000 → 38만). 모르면 –
export function tokenText(value: number | null | undefined) {
  if (value === null || value === undefined) return DASH;
  if (value < 10000) return value.toLocaleString("ko-KR");
  const man = value / 10000;
  return (man >= 100 ? Math.round(man).toLocaleString("ko-KR") : String(Math.round(man * 10) / 10)) + "만";
}

export function tokensLabel(value: number | null | undefined) {
  return `${tokenText(value)} 토큰`;
}

export function duration(seconds: number | null | undefined) {
  if (seconds === null || seconds === undefined) return DASH;
  if (seconds < 60) return `${Math.max(0, Math.round(seconds))}초`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}분`;
  const hours = Math.floor(minutes / 60);
  return minutes % 60 ? `${hours}시간 ${minutes % 60}분` : `${hours}시간`;
}

// 시작 시각을 지금에서 얼마 전으로. 모르면 –
export function ago(at: string | null | undefined, now: number) {
  if (!at) return DASH;
  const time = Date.parse(at);
  if (Number.isNaN(time)) return DASH;
  const seconds = Math.max(0, (now - time) / 1000);
  if (seconds < 60) return "방금";
  return `${duration(seconds)} 전`;
}

export function clock(at: string | null | undefined) {
  if (!at) return NO_TIME;
  const time = new Date(at);
  if (Number.isNaN(time.getTime())) return NO_TIME;
  return [time.getHours(), time.getMinutes(), time.getSeconds()].map((n) => String(n).padStart(2, "0")).join(":");
}

// ---- 머리와 단계 ----

const FORMAT_NAMES: Record<string, string> = { kanji_card: "한자 카드", card: "한자 카드" };

export function formatName(format: string | null) {
  return format ? FORMAT_NAMES[format] ?? format : DASH;
}

export function modeName(mode: string | null) {
  return mode ? `방식 ${mode}` : `방식 ${DASH}`;
}

export type Tone = "running" | "done" | "waiting" | "error" | "muted";

export function currentStep(steps: WorkflowStep[]) {
  return steps.find((step) => step.state === "current") ?? null;
}

export function fraction(done: number | null, total: number | null) {
  return done === null || total === null ? DASH : `${done}/${total}`;
}

// 머리의 상태 표. 도는 중이면 지금 단계와 그 단계의 끝난 작업/전체 작업
export function workflowBadge(workflow: Workflow): { tone: Tone; text: string } {
  const status: WorkflowStatus = workflow.status;
  if (status === "done") return { tone: "done", text: "끝남" };
  if (status === "error") return { tone: "error", text: "오류" };
  if (status === "canceled") return { tone: "muted", text: "취소됨" };
  if (status === "queued") return { tone: "waiting", text: "대기" };
  const step = currentStep(workflow.steps);
  return { tone: "running", text: step ? `${step.label} 중 ${fraction(step.done, step.total)}` : "진행 중" };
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

// call에 result가 있으면 결과 수신, refused가 있으면 서버 거절, 둘 다 없고 작업이 도는 중이면 응답 대기,
// 작업이 끝났으면 기록 없음. 같은 도구를 여러 번 불러도 call_id로 잇는다.
export type CallView = {
  call: TaskEvent;
  reply: TaskEvent | null;
  state: CallState;
};

export function replyOf(call: TaskEvent, events: TaskEvent[]) {
  if (!call.call_id) return null;
  return events.find((event) =>
    (event.type === "result" || event.type === "refused") && event.call_id === call.call_id) ?? null;
}

export function callView(call: TaskEvent, events: TaskEvent[], taskStatus: TaskStatus): CallView {
  const reply = replyOf(call, events);
  if (reply) return { call, reply, state: reply.type === "refused" ? "refused" : "received" };
  return { call, reply: null, state: isTaskFinished(taskStatus) ? "missing" : "waiting" };
}

// 확대 표의 한 줄. 결과와 거절은 그 호출의 줄에 들어간다. 잇지 못한 결과와 거절은 따로 한 줄이다.
export type TableRow =
  | { kind: "call"; number: number; view: CallView }
  | { kind: "span"; number: number; event: TaskEvent };

export function tableRows(trace: TaskTrace): { rows: TableRow[]; final: TaskEvent | null } {
  const callIds = new Set(trace.events.filter((event) => event.type === "call" && event.call_id)
    .map((event) => event.call_id));
  const rows: TableRow[] = [];
  let final: TaskEvent | null = null;
  for (const event of trace.events) {
    if (event.type === "final") { final = event; continue; }
    if ((event.type === "result" || event.type === "refused") && event.call_id && callIds.has(event.call_id)) continue;
    const number = rows.length + 1;
    if (event.type === "call") rows.push({ kind: "call", number, view: callView(event, trace.events, trace.task.status) });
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
  const word = call.arguments?.word;
  const same = typeof word === "string" && word !== "" && next.arguments?.word === word;
  return `이후 ${same ? "같은 단어로 " : ""}${next.tool} 호출이 이어졌습니다.`;
}

// ---- 글 ----

// 인자 JSON 한 줄. 원문 그대로 적되 읽기 쉽게 띄운다.
export function argumentsJson(args: Record<string, unknown> | null | undefined) {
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
