// 서버의 워크플로 API를 흉내 낸 가짜 응답. 시험과 하네스(workflow-harness.html)만 쓴다.
// 값은 시안의 예(#15 0364~0370.md, 雪 카드의 read_card, propose_fix 除雪→제설, check_examples 積雪 거절,
// add_example 積雪)다. 앱은 이것을 싣지 않는다.
import { EVENT_PAGE } from "../../../api/admin";
import type {
  EventPage, ModeInfo, TaskEvent, TaskList, TaskStatus, ToolInfo, Workflow, WorkflowStep, WorkflowTask,
} from "../../../api/admin";

// 서버의 방식 이름표(`GET /api/modes`). C는 없는 것으로 둔다(코드 그대로 보이는지 본다)
export const FAKE_MODES: ModeInfo[] = [
  { code: "v2", name: "워크플로", about: "코드가 정한 흐름대로 단계마다 프롬프트를 한 번씩 보냅니다. 모델은 도구 없이 답만 냅니다" },
  { code: "A", name: "워크플로 + 에이전트", about: "흐름은 코드가 정하고, 단계마다 에이전트를 부릅니다. 에이전트는 사전과 단어장 도구로 찾아보며 답합니다" },
  { code: "B", name: "에이전트 주도 · 카드", about: "책에서 옮긴 한자 카드 한 장을 에이전트 하나가 맡습니다. 차례와 도구는 에이전트가 정합니다" },
];

// 서버 이름표 전체(`server/yomori/values.py`의 MODE_NAMES와 같다). 에이전트와 워크플로를 고르는 화면의 시험이 쓴다
export const SERVER_MODES: ModeInfo[] = [
  ...FAKE_MODES,
  { code: "C", name: "에이전트 주도 · 단어", about: "단어장에 없는 한자는 한자마다 에이전트가 도구로 조사하고, 단어는 몇 개씩 묶어 에이전트가 검사, 관련어, 예문을 맡습니다. 차례와 도구는 에이전트가 정합니다" },
  { code: "agent", name: "에이전트 주도", about: "흐름 없이 에이전트가 노트를 맡아 무엇을 찾고, 무엇을 수정 제안하고, 어떤 도구를 쓸지 스스로 정합니다" },
  { code: "agent_waiting", name: "에이전트 주도(형식 대기)", about: "형식을 고르면 워크플로가 정해집니다" },
];
export const serverModes = () => new Map(SERVER_MODES.map((item) => [item.code, item]));

// 서버의 도구 표(`GET /api/tools`) 가운데 시안의 기록에 나오는 것. check_examples는 표에 없는 도구(이름만 보인다)다
export const FAKE_TOOLS: ToolInfo[] = [
  { name: "read_card", use: "보기", about: "맡은 카드의 한자, 뜻, 적힌 단어를 꺼내 봅니다" },
  { name: "check_example", use: "보기", about: "쓴 예문에 그 단어가 그 읽기로 들었는지 검사합니다. 넣지는 않습니다" },
  { name: "propose_fix", use: "쓰기", about: "읽기, 뜻, 표기(표현은 붙는 꼴도)가 틀려 보이면 고칠 후보로 올립니다. 값은 바꾸지 않고 사람이 확인에서 판정합니다" },
  { name: "add_example", use: "쓰기", about: "예문(문장, 읽기, 한국어 뜻)을 넣습니다" },
];

export const FAKE_RUN = 15;
export const SNOW_TASK = 35;
const CARDS = ["冷", "蔵", "庫", "雪", "氷", "凍", "霜"];

function event(seq: number, type: TaskEvent["type"], extra: Partial<TaskEvent> = {}): TaskEvent {
  return { seq, type, at: null, tokens: null, attempt: 1, ...extra };
}

// 雪 카드의 기록. 시안 10~13의 순서다. 마지막 add_example은 답을 기다린다.
export function snowEvents(): TaskEvent[] {
  return [
    event(1, "prompt", { text: "카드 한 장을 처음부터 끝까지 맡는다.\nread_card로 카드를 읽고 …" }),
    event(2, "call", { call_id: "c1", tool: "read_card", arguments: { task_id: SNOW_TASK } }),
    event(3, "result", { call_id: "c1", text: "雪 눈 설 · 단어 6개\n積雪, 除雪, 新雪, 雪, 大雪, 雪国" }),
    event(4, "speech", { text: "除雪의 뜻이 「재설」로 적혀 있다. 「제설」의 오타로 보인다." }),
    event(5, "call", { call_id: "c2", tool: "propose_fix", arguments: { word: "除雪", field: "뜻", value: "제설" } }),
    event(6, "result", { call_id: "c2", text: "고칠 후보 #41을 올렸다" }),
    event(7, "call", {
      call_id: "c3", tool: "check_examples",
      arguments: { word: "積雪", examples: ["昨夜の積雪で道が…", "積雪が一メートルを超えた"] },
    }),
    event(8, "refused", { call_id: "c3", message: "「昨夜の積雪で道が…」 읽기가 맞지 않는다" }),
    event(9, "call", { call_id: "c4", tool: "add_example", arguments: { word: "積雪", text: "積雪が一メートルを超えた" } }),
  ];
}

export const SNOW_FINAL = event(10, "final", {
  text: "단어 여섯 개를 확인해 除雪의 뜻을 고칠 후보 하나를 올리고, 예문 18개를 검사 후 넣었다.",
});

function steps(done: boolean): WorkflowStep[] {
  const step = (key: WorkflowStep["key"], label: string, state: WorkflowStep["state"], d: number | null, t: number | null) =>
    ({ key, label, state, done: d, total: t });
  if (done) {
    return [
      step("read", "읽기", "done", 1, 1), step("check", "검사", "done", 7, 7), step("merge", "합치기", "done", 1, 1),
      step("provisional", "한자 정보", "none", null, null), step("relate", "관련어", "done", 1, 1),
      step("example", "예문", "done", 1, 1),
    ];
  }
  return [
    step("read", "읽기", "done", 1, 1), step("check", "검사", "current", 3, 7), step("merge", "합치기", "todo", 0, 1),
    step("provisional", "한자 정보", "none", null, null), step("relate", "관련어", "todo", 0, 1),
    step("example", "예문", "todo", 0, 1),
  ];
}

export type FakeScene = "running" | "done";

// 요청을 받아 가짜 응답을 내는 서버. 시험은 값을 바꾸고 기록을 붙여 가며 화면을 본다.
export class FakeServer {
  // 방식 이름표. 시험이 서버 이름표 전체(SERVER_MODES)로 바꿀 수 있다
  modes: ModeInfo[] = FAKE_MODES;
  workflow: Workflow;
  tasks: WorkflowTask[];
  events = new Map<number, TaskEvent[]>();
  waiting = new Map<number, boolean>();
  // 작업의 마지막 시도 번호. 없으면 대기 중인 작업은 null, 그 밖은 1. null을 넣으면 시도의 기록이 없는 작업(흐름 기록 전)
  attempts = new Map<number, number | null>();
  // 기록을 물으면 404를 주는 작업
  missingTasks = new Set<number>();
  requests: string[] = [];
  // 기록 요청 n개를 연결 실패로 돌려준다(끊김 시험)
  eventFailures = 0;

  constructor(scene: FakeScene = "running", now = Date.now()) {
    const done = scene === "done";
    this.workflow = {
      id: FAKE_RUN, note: "0364~0370.md", source: "file", format: "kanji_card", mode: "B", model: "gpt-5.6-luna",
      words: null, probabilities: null, route: { agents: [{ kind: "card_agent", count: CARDS.length }] },
      status: done ? "done" : "running", position: null,
      started_at: new Date(now - 19 * 60 * 1000).toISOString(),
      elapsed_s: 19 * 60, tokens: 380000, error: null, steps: steps(done),
      result: done ? { fixes: 1, words_added: null, examples: 18, relations: null } : null,
      work: done
        ? { words_checked: 42, fixes: 1, reading_types: 3, relations: 0, examples: 18, calls: 61, refused: 1, responses: 20 }
        : { words_checked: 18, fixes: 1, reading_types: 1, relations: 0, examples: 9, calls: 30, refused: 1, responses: 11 },
    };
    this.tasks = CARDS.map((target, index) => {
      const id = 32 + index;
      const status: TaskStatus = done || index < 3 ? "done" : index === 3 ? "running" : "queued";
      return {
        id, kind: "card_agent", target, status, calls: id === SNOW_TASK ? 4 : null,
        tokens: null, started_at: null, elapsed_s: null,
      };
    });
    this.events.set(SNOW_TASK, done ? [...snowEvents(), SNOW_FINAL] : snowEvents());
    this.waiting.set(SNOW_TASK, !done);
  }

  task(id: number) {
    return this.tasks.find((task) => task.id === id);
  }

  setTask(id: number, status: TaskStatus) {
    const task = this.task(id);
    if (task) task.status = status;
    if (status !== "running") this.waiting.set(id, false);
  }

  push(taskId: number, ...added: (Omit<TaskEvent, "seq" | "attempt"> & { attempt?: number })[]) {
    const list = this.events.get(taskId) ?? [];
    for (const item of added) {
      const seq = (list[list.length - 1]?.seq ?? 0) + 1;
      list.push({ attempt: this.attempts.get(taskId) ?? 1, ...item, seq } as TaskEvent);
    }
    this.events.set(taskId, list);
  }

  respond(path: string): unknown {
    const url = new URL(path, "http://fake");
    if (url.pathname === "/api/tools") return { items: structuredClone(FAKE_TOOLS) };
    if (url.pathname === "/api/modes") return { items: structuredClone(this.modes) };
    const run = url.pathname.match(/^\/api\/imports\/(\d+)\/(workflow|tasks)$/);
    if (run && Number(run[1]) === this.workflow.id) {
      return run[2] === "workflow" ? structuredClone(this.workflow) : { items: structuredClone(this.tasks) } satisfies TaskList;
    }
    const trace = url.pathname.match(/^\/api\/tasks\/(\d+)\/events$/);
    if (trace) {
      const id = Number(trace[1]);
      const task = this.task(id);
      if (!task || this.missingTasks.has(id)) return null;
      const after = Number(url.searchParams.get("after") ?? "0");
      const events = (this.events.get(id) ?? []).filter((item) => item.seq > after).slice(0, EVENT_PAGE);
      const last = events[events.length - 1]?.seq ?? after;
      const attempt = this.attempts.has(id) ? this.attempts.get(id) ?? null : task.status === "queued" ? null : 1;
      return {
        task: { id, status: task.status, waiting: this.waiting.get(id) ?? false, attempt },
        events: structuredClone(events),
        next: last,
      } satisfies EventPage;
    }
    return null;
  }

  fetch = async (input: RequestInfo | URL): Promise<Response> => {
    const path = typeof input === "string" ? input : input instanceof URL ? input.pathname + input.search : input.url;
    this.requests.push(path);
    if (this.eventFailures > 0 && path.includes("/events")) {
      this.eventFailures -= 1;
      throw new TypeError("network");
    }
    const body = this.respond(path);
    // fetchApi가 쓰는 것(ok, status, json)만 갖춘 응답. 시험의 가짜 시계에 묶이지 않는다.
    const reply = body === null
      ? { ok: false, status: 404, json: async () => ({ code: "not_found", message: "없다" }) }
      : { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(body)) };
    return reply as unknown as Response;
  };
}
