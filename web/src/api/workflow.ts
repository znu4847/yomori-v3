// 관리 > 노트 넣기의 워크플로 탭이 받는 주소. 모양은 명세 "API"의 워크플로, 작업 목록, 작업의 기록이다.
// 값이 null이면 화면은 `–`로 적는다. 어림값을 만들지 않는다.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { fetchApi } from "./fetch";

export type WorkflowStatus = "queued" | "running" | "done" | "error" | "canceled";
export type StepKey = "read" | "check" | "merge" | "provisional" | "relate" | "example";
export type StepState = "done" | "current" | "todo" | "none";
export type WorkflowStep = { key: StepKey; label: string; state: StepState; done: number | null; total: number | null };
export type WorkflowResult = {
  fixes: number | null;
  words_added: number | null;
  examples: number | null;
  relations: number | null;
};
export type Workflow = {
  id: number;
  note: string;
  source: string | null;
  format: string | null;
  mode: string | null;
  model: string | null;
  status: WorkflowStatus;
  position: number | null;
  started_at: string | null;
  elapsed_s: number | null;
  tokens: number | null;
  error: string | null;
  steps: WorkflowStep[];
  result: WorkflowResult | null;
};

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
};
export type TaskList = { items: WorkflowTask[] };

export type EventType = "prompt" | "speech" | "call" | "result" | "refused" | "final" | "error";
export type TaskEvent = {
  seq: number;
  type: EventType;
  at: string | null;
  tokens: number | null;
  text?: string | null;
  call_id?: string | null;
  tool?: string | null;
  arguments?: Record<string, unknown> | null;
  message?: string | null;
};
export type EventPage = {
  task: { id: number; status: TaskStatus; waiting: boolean };
  events: TaskEvent[];
  next: number | null;
};
// 화면이 쥐고 있는 한 작업의 기록. after는 다음에 물을 자리다.
export type TaskTrace = { task: EventPage["task"]; events: TaskEvent[]; after: number };

// 기록과 작업 목록, 워크플로를 다시 묻는 간격(밀리초). 몇 초마다 새 것만 받아 한 건씩 붙인다.
export const EVENT_POLL_MS = 2000;
export const WORKFLOW_POLL_MS = 3000;

export function isTaskFinished(status: TaskStatus) {
  return status === "done" || status === "failed";
}

export function isWorkflowLive(status: WorkflowStatus | undefined) {
  return status === "queued" || status === "running";
}

// 받은 기록을 쥔 기록에 붙인다. seq는 바뀌지 않으므로 seq로 겹친 것을 버리고 seq 순서로 둔다.
// 다음에 물을 자리는 서버가 준 next, 없으면 지금 가진 가장 큰 seq다. 뒤로 물러서지 않는다.
export function mergeTrace(prior: TaskTrace | undefined, page: EventPage): TaskTrace {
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
  const after = Math.max(prior?.after ?? 0, page.next ?? last, last);
  return { task: page.task, events, after };
}

export function useWorkflow(runId: number) {
  return useQuery({
    queryKey: ["imports", runId, "workflow"],
    queryFn: ({ signal }) => fetchApi<Workflow>(`/imports/${runId}/workflow`, { signal }),
    refetchInterval: (query) => (isWorkflowLive(query.state.data?.status) ? WORKFLOW_POLL_MS : false),
  });
}

export function useWorkflowTasks(runId: number, live: boolean) {
  return useQuery({
    queryKey: ["imports", runId, "tasks"],
    queryFn: ({ signal }) => fetchApi<TaskList>(`/imports/${runId}/tasks`, { signal }),
    refetchInterval: live ? WORKFLOW_POLL_MS : false,
  });
}

export function taskTraceKey(taskId: number) {
  return ["tasks", taskId, "events"] as const;
}

// 한 작업의 기록. 처음(새로고침 포함)에는 after=0으로 모두 받고, 그 뒤로는 가진 것 다음만 받는다.
// 받다가 끊기면 쥔 기록과 자리를 그대로 두고 다음 간격에 같은 자리부터 다시 묻는다.
export function useTaskTrace(taskId: number | null) {
  const client = useQueryClient();
  return useQuery({
    queryKey: taskTraceKey(taskId ?? -1),
    queryFn: async ({ signal, queryKey }) => {
      const prior = client.getQueryData<TaskTrace>(queryKey);
      const page = await fetchApi<EventPage>(`/tasks/${taskId}/events?after=${prior?.after ?? 0}`, { signal });
      return mergeTrace(client.getQueryData<TaskTrace>(queryKey), page);
    },
    enabled: taskId !== null,
    // 끝난 작업의 기록은 더 붙지 않는다. 대기 중인 작업은 시작할 때까지 묻는다.
    refetchInterval: (query) => {
      const task = query.state.data?.task;
      return task && isTaskFinished(task.status) ? false : EVENT_POLL_MS;
    },
    // 다른 작업을 보다 돌아와도 쥔 기록에서 이어 받는다.
    staleTime: 0,
    gcTime: 30 * 60 * 1000,
  });
}
