// 관리 > 노트 넣기의 API. 노트 하나가 워크플로 하나다. 명세 "관리", API 약속 "노트 넣기"
// 넣기 목록, 워크플로(탭 이름, 대기 탭, 워크플로 탭이 같은 캐시를 쓴다), 작업 목록과 작업의 기록.
// 오류는 다른 화면과 같은 서버 error() 모양({code, message})을 fetchApi가 ApiError로 바꾼다.
// 값이 null이면 화면은 `–`로 적는다. 어림값을 만들지 않는다.
import { queryOptions, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, fetchApi } from "./fetch";
import type { TokenUsage } from "./usage";

// 넣기에 적힌 방식. 에이전트로 넣은 것은 정해진 워크플로(B: 카드 에이전트, C: 단어 에이전트)가 적힌다
export type RunMode = "v2" | "A" | "B" | "C";
// 넣을 때 고르는 방식. agent(에이전트)는 형식이 정해지면 서버가 B나 C로 적는다. B와 C를 직접 고르는 것은 관리자의 실험용이다
export type ImportMode = RunMode | "agent";
export type NoteFormat = "kanji_card" | "vocab" | "expression";
export type ImportStatus = "queued" | "running" | "done" | "error" | "canceled";
export type ImportSource = "file" | "paste" | "folder";

export type StepKey = "read" | "check" | "merge" | "provisional" | "relate" | "example";
// 읽기는 작업이 없고, 아직 넣지 않았으면 어느 단계가 있을지 몰라 done과 total이 null이다
export type ImportStep = { key: StepKey; label: string; done: number | null; total: number | null };

export type ImportItem = {
  id: number;
  note: string | null;
  source: ImportSource;
  format: NoteFormat | null;
  mode: RunMode | null;
  words: number | null;
  status: ImportStatus;
  // 대기 순서. 1이면 바로 다음에 시작한다
  position: number | null;
  step: ImportStep | null;
  started_at: string | null;
  elapsed_s: number | null;
  tokens: number | null;
  error: string | null;
  // 표기에 한자가 없어 뺀 항목의 수. 아직 읽지 않았으면 null
  excluded_count?: number | null;
};

// 단계: 읽기 → 검사 → 합치기 → 한자 정보 → 관련어 → 예문. state의 none은 그 노트에 없는 단계다
export type StepState = "done" | "current" | "todo" | "none";
export type WorkflowStep = ImportStep & { state: StepState };
// 끝난 워크플로 전체의 수. 끝나기 전에는 result가 null이다
export type WorkflowResult = {
  fixes: number | null;
  words_added: number | null;
  examples: number | null;
  relations: number | null;
};
// 표기에 한자가 없어 뺀 항목. items는 빼기 전에 읽은 단어 수, kept는 남은 처리 대상의 수다
export type Excluded = { count: number; surfaces: string[]; items: number; kept: number };
// 형식을 누가 정했나. 판별기의 확률이 선을 넘어 서버가 정했으면 auto, 사람이 골랐으면 person. 노트 폴더의 넣기는 null
export type FormatDecidedBy = "auto" | "person";
// 그 넣기가 간 길. 방식과 형식으로 정해진 표가 고른 에이전트와 올린 작업의 수다. 에이전트가 맡지 않는 방식(v2, A)은 null
// 작업을 올리기 전이거나 올리지 못하고 끝난 넣기는 수가 null이다.
// plain은 형식이 섞인 넣기에서 표에 없어 v2의 작업으로 가는 형식(B의 어휘와 표현)
export type RouteAgent = { kind: string; count: number | null };
export type Route = { agents: RouteAgent[]; plain?: NoteFormat[] };
export type Workflow = Omit<ImportItem, "step" | "excluded_count"> & {
  model: string | null;
  // 그 넣기의 작업들이 쓴 토큰의 종류와 정가(api/usage.ts). 이것을 주기 전의 서버면 없다
  usage?: TokenUsage | null;
  probabilities: Probabilities | null;
  format_decided_by?: FormatDecidedBy | null;
  // 형식을 정할 때의 선(YOMORI_FORMAT_THRESHOLD). 선이 없었거나 이 기록을 두기 전의 넣기는 null
  format_threshold?: number | null;
  excluded?: Excluded | null;
  // 후속 작업 없이 끝낸 까닭(모든 항목이 표기에 한자가 없을 때)
  ended?: string | null;
  route?: Route | null;
  steps: WorkflowStep[];
  result: WorkflowResult | null;
  // 에이전트가 한 일(서버 `import_queue.agent_work`). 단계가 나뉘지 않는 방식(B, C)이 단계 줄 대신 보인다.
  // 도는 중에도 오른다. 이것을 주기 전의 서버면 없다
  work?: AgentWork | null;
};

// words_checked는 끝난 작업의 마지막 답이 적은 수를 더한 것이고, 그런 답이 아직 없으면 null.
// 카드 에이전트(B)와 단어 에이전트(C)가 적는다. kanji_checked는 끝난 한자 에이전트 작업의 수(한자 하나에 작업 하나)이고,
// 한자 에이전트가 없는 넣기(B)는 null이다
export type AgentWork = {
  words_checked: number | null;
  kanji_checked?: number | null;
  fixes: number;
  reading_types: number;
  relations: number;
  examples: number;
  calls: number;
  refused: number;
  responses: number;
};

export type Queued = { id: number; status: ImportStatus; position: number | null; format: NoteFormat };
export type Probabilities = { vocab: number; expression: number; kanji_card: number; not_study: number };
export type Ask = { status: "ask"; draft: string; probabilities: Probabilities | null };
export type Submitted = Queued | Ask;

// 붙여넣은 글. name이 있으면(고른 샘플의 파일 이름) 그 이름의 파일로 보내 넣기 목록에 이름이 보이게 한다
export type NoteInput = { kind: "file"; file: File } | { kind: "paste"; text: string; name?: string };

export const importListKey = ["imports", "list"] as const;
export const workflowKey = (id: number) => ["imports", "workflow", id] as const;

// 대기나 진행이 남아 있으면 계속 다시 받는다
export function isActive(status: ImportStatus | undefined) {
  return status === "queued" || status === "running";
}

export const POLL_MS = 5000;
// 작업의 기록은 더 자주 묻는다. 몇 초마다 새 것만 받아 한 건씩 붙인다
export const EVENT_POLL_MS = 2000;

export function listInterval(items: ImportItem[] | undefined): number | false {
  return items?.some((item) => isActive(item.status)) ? POLL_MS : false;
}

export type ImportList = { items: ImportItem[] };

export const importListOptions = queryOptions({
  queryKey: importListKey,
  queryFn: ({ signal }) => fetchApi<ImportList>("/imports", { signal }),
  refetchInterval: (query) => listInterval(query.state.data?.items),
});

export function useImportList() {
  return useQuery(importListOptions);
}

// 탭 이름의 상태, 대기 탭, 워크플로 탭이 함께 쓴다. 대기나 진행 중이면 5초마다 다시 받는다
export function useWorkflow(id: number) {
  return useQuery({
    queryKey: workflowKey(id),
    queryFn: ({ signal }) => fetchApi<Workflow>(`/imports/${id}/workflow`, { signal }),
    refetchInterval: (query) => isActive(query.state.data?.status) ? POLL_MS : false,
  });
}

// requestKey: "실행" 한 번의 키(100자 안쪽). 같은 키로 다시 보내면 서버는 처음 만든 넣기나 초안을 200으로 준다
export function submitNote(input: NoteInput, mode: ImportMode, requestKey?: string): Promise<Submitted> {
  const body = new FormData();
  if (input.kind === "file") body.append("file", input.file);
  else if (input.name) body.append("file", new File([input.text], input.name, { type: "text/markdown" }));
  else body.append("text", input.text);
  body.append("mode", mode);
  if (requestKey) body.append("request_key", requestKey);
  return fetchApi<Submitted>("/imports/note", { method: "POST", body });
}

export function chooseFormat(draft: string, format: NoteFormat, mode: ImportMode): Promise<Queued> {
  return fetchApi<Queued>(`/imports/note/${encodeURIComponent(draft)}/format`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ format, mode }),
  });
}

export function cancelImport(id: number): Promise<{ id: number; status: "canceled" }> {
  return fetchApi(`/imports/${id}/cancel`, { method: "POST" });
}

// ---- 작업 목록과 작업의 기록(에이전트 흐름) ----

export type TaskStatus = "queued" | "running" | "done" | "failed";
export type WorkflowTask = {
  id: number;
  kind: string;
  target: string | null;
  status: TaskStatus;
  calls: number | null;
  tokens: number | null;
  started_at: string | null;
  elapsed_s: number | null;
  // 이 작업이 쓴 토큰의 종류와 정가. 쓴 기록이 없으면 null
  usage?: TokenUsage | null;
};
export type TaskList = { items: WorkflowTask[] };

export type EventType = "prompt" | "speech" | "call" | "result" | "refused" | "final" | "error";
export type TaskEvent = {
  seq: number;
  type: EventType;
  at: string | null;
  tokens: number | null;
  // 몇 번째 시도의 기록인가. 작업꾼이 작업을 다시 받아 가면 는다.
  attempt: number;
  text?: string | null;
  call_id?: string | null;
  tool?: string | null;
  // 보통 객체다. Hermes가 넘긴 인자가 JSON이 아니면 그 글이고, 객체가 아닌 JSON(목록, 수)일 수도 있다.
  arguments?: Record<string, unknown> | unknown[] | string | number | boolean | null;
  message?: string | null;
  // 이 줄이 든 모델 응답의 차례(작업 안에서 1부터). 서버가 Hermes의 메시지로 가른다. 가를 수 없는 줄(지시문,
  // 서버만의 호출, 예전 기록)과 이것을 주기 전의 서버면 null이거나 없다
  response?: number | null;
};
// waiting: 작업이 도는 중이고 작업꾼이 최근(20초 안)에 알렸다. attempt: 마지막 시도의 번호(없으면 null)
export type EventPage = {
  task: { id: number; status: TaskStatus; waiting: boolean; attempt: number | null };
  events: TaskEvent[];
  // 이 응답의 마지막 기록의 seq. 기록이 없으면 보낸 after
  next: number;
};
// 서버가 한 번에 주는 기록의 수. 이만큼 왔으면 뒤에 더 있을 수 있다.
export const EVENT_PAGE = 500;
// 화면이 쥐고 있는 한 작업의 기록. after는 다음에 물을 자리다.
// changedAt: 이 화면이 보는 동안 기록이 붙거나 작업의 상태가 바뀐 때(ms). 처음 받은 것은 치지 않는다.
export type TaskTrace = { task: EventPage["task"]; events: TaskEvent[]; after: number; changedAt: number | null };

// 끝난 작업도 마지막 변화(이 화면이 본 것이나 마지막 기록의 시각) 뒤 이만큼은 더 묻는다.
// 서버는 호출 수 한도에 닿으면 Hermes가 도는 중에 작업을 실패로 굳히고, 작업꾼은 그 뒤의 기록(마지막 답 포함)을 올린다.
// 서버의 응답에는 닫힌 시도의 작업꾼이 아직 올리는지 알 칸이 없어 시간으로 가른다.
export const TAIL_MS = 30_000;

export function isTaskFinished(status: TaskStatus) {
  return status === "done" || status === "failed";
}

// 받은 기록을 쥔 기록에 붙인다. seq는 바뀌지 않으므로 seq로 겹친 것을 버리고 seq 순서로 둔다.
// 다음에 물을 자리는 서버가 준 next, 없으면 지금 가진 가장 큰 seq다. 뒤로 물러서지 않는다.
export function mergeTrace(prior: TaskTrace | undefined, page: EventPage, now = Date.now()): TaskTrace {
  const events = prior ? [...prior.events] : [];
  const seen = new Set(events.map((event) => event.seq));
  let sorted = true;
  for (const event of page.events) {
    if (seen.has(event.seq)) continue;
    seen.add(event.seq);
    if (events.length && events[events.length - 1].seq > event.seq) sorted = false;
    events.push(event);
  }
  if (!sorted) events.sort((a, b) => a.seq - b.seq);
  const last = events.length ? events[events.length - 1].seq : 0;
  const after = Math.max(prior?.after ?? 0, page.next, last);
  const changed = prior !== undefined && (events.length > prior.events.length || prior.task.status !== page.task.status);
  return { task: page.task, events, after, changedAt: changed ? now : prior?.changedAt ?? null };
}

// 이 기록을 더 물을까. 끝나지 않은 작업은 늘, 끝난 작업은 마지막 변화 뒤 TAIL_MS 동안
export function traceLive(trace: TaskTrace, now = Date.now()) {
  if (!isTaskFinished(trace.task.status)) return true;
  const lastAt = Date.parse(trace.events[trace.events.length - 1]?.at ?? "");
  const last = Math.max(trace.changedAt ?? -Infinity, Number.isNaN(lastAt) ? -Infinity : lastAt);
  return now - last < TAIL_MS;
}

// 그런 작업이 없다(404)면 다시 묻지 않는다
export function traceMissing(error: unknown): error is ApiError {
  return error instanceof ApiError && error.status === 404;
}

export const tasksKey = (id: number) => ["imports", "tasks", id] as const;

export function useWorkflowTasks(id: number, live: boolean) {
  return useQuery({
    queryKey: tasksKey(id),
    queryFn: ({ signal }) => fetchApi<TaskList>(`/imports/${id}/tasks`, { signal }),
    refetchInterval: live ? POLL_MS : false,
  });
}

export function taskTraceKey(taskId: number) {
  return ["tasks", taskId, "events"] as const;
}

// 한 작업의 기록. 처음(새로고침 포함)에는 after=0으로 모두 받고, 그 뒤로는 가진 것 다음만 받는다.
// 한 번에 EVENT_PAGE건까지 오므로, 꽉 찬 응답이면 이어서 다음 자리를 바로 묻는다(끝난 작업의 긴 기록).
// 받다가 끊기면 쥔 기록과 자리를 그대로 두고 다음 간격에 같은 자리부터 다시 묻는다.
// running: 워크플로가 아직 돈다. 그동안은 끝난 작업의 기록도 계속 묻는다(작업꾼은 한 번에 작업 하나를 돌리므로,
// 실패로 굳은 작업의 Hermes가 아직 돌면 워크플로도 끝나지 않았다). 워크플로가 끝난 뒤는 traceLive의 꼬리만큼.
export function useTaskTrace(taskId: number | null, running = false) {
  const client = useQueryClient();
  return useQuery({
    queryKey: taskTraceKey(taskId ?? -1),
    queryFn: async ({ signal, queryKey }) => {
      const before = client.getQueryData<TaskTrace>(queryKey);
      let trace = before;
      for (;;) {
        const page = await fetchApi<EventPage>(`/tasks/${taskId}/events?after=${trace?.after ?? 0}`, { signal });
        trace = mergeTrace(trace, page);
        // 처음 받는 것은 여러 쪽에 걸쳐도 변화로 치지 않는다
        if (page.events.length < EVENT_PAGE) return before ? trace : { ...trace, changedAt: null };
      }
    },
    enabled: taskId !== null,
    // 대기 중인 작업은 시작할 때까지, 끝난 작업은 워크플로가 도는 동안과 늦게 붙는 기록이 그칠 때까지 묻는다.
    refetchInterval: (query) => {
      if (traceMissing(query.state.error)) return false;
      const trace = query.state.data;
      return !trace || running || traceLive(trace) ? EVENT_POLL_MS : false;
    },
    // 다른 작업을 보다 돌아와도 쥔 기록에서 이어 받는다.
    staleTime: 0,
    gcTime: 30 * 60 * 1000,
  });
}

// 에이전트의 도구마다 갈래(보기, 쓰기)와 한 줄 설명(`GET /api/tools`, 서버 `yomori/tools.py`). 표에 없는 도구는 이름만 보인다.
export type ToolInfo = { name: string; use: string | null; about: string | null };

export function useToolCatalog() {
  return useQuery({
    queryKey: ["tools"],
    queryFn: ({ signal }) => fetchApi<{ items: ToolInfo[] }>("/tools", { signal }),
    select: (body) => new Map(body.items.map((item) => [item.name, item])),
    staleTime: Infinity,
  });
}

// 방식의 화면 이름과 한 줄 설명(`GET /api/modes`, 서버 `yomori/values.py`의 MODE_NAMES). API와 데이터는 코드(v2, A, B …)이고,
// 화면은 이 이름을 쓴다. 여기에 없는 코드는 코드 그대로 보인다.
export type ModeInfo = { code: string; name: string; about: string | null };
export type ModeNames = Map<string, ModeInfo>;

export function useModeNames() {
  return useQuery({
    queryKey: ["modes"],
    queryFn: ({ signal }) => fetchApi<{ items: ModeInfo[] }>("/modes", { signal }),
    select: (body): ModeNames => new Map(body.items.map((item) => [item.code, item])),
    staleTime: Infinity,
  });
}
