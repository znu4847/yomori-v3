// 관리 > 노트 넣기의 API. 노트 하나가 워크플로 하나다. 명세 "관리", API 약속 "노트 넣기"
// 오류는 다른 화면과 같은 서버 error() 모양({code, message})을 fetchApi가 ApiError로 바꾼다.
import { queryOptions, useQuery } from "@tanstack/react-query";
import { fetchApi } from "./fetch";

export type ImportMode = "v2" | "A" | "B";
export type NoteFormat = "kanji_card" | "vocab" | "expression";
export type ImportStatus = "queued" | "running" | "done" | "error" | "canceled";
export type ImportSource = "file" | "paste" | "folder";

export type ImportStep = { key: string; label: string; done: number; total: number };

export type ImportItem = {
  id: number;
  note: string | null;
  source: ImportSource;
  format: NoteFormat | null;
  mode: ImportMode | null;
  words: number | null;
  status: ImportStatus;
  // 대기 순서. 1이면 바로 다음에 시작한다
  position: number | null;
  step: ImportStep | null;
  started_at: string | null;
  elapsed_s: number | null;
  tokens: number | null;
  error: string | null;
};

// 워크플로의 머리. steps와 result의 모양은 워크플로 탭(WorkflowTab)이 정한다
export type WorkflowHead = {
  note: string | null;
  source: ImportSource;
  format: NoteFormat | null;
  mode: ImportMode | null;
  model: string | null;
  status: ImportStatus;
  position: number | null;
  started_at: string | null;
  elapsed_s: number | null;
  tokens: number | null;
  error: string | null;
};
export type Workflow = WorkflowHead & { steps?: unknown; result?: unknown };

export type Queued = { id: number; status: ImportStatus; position: number | null; format: NoteFormat };
export type Probabilities = { vocab: number; expression: number; kanji_card: number; not_study: number };
export type Ask = { status: "ask"; draft: string; probabilities: Probabilities | null };
export type Submitted = Queued | Ask;

export type NoteInput = { kind: "file"; file: File } | { kind: "paste"; text: string };

export const importListKey = ["imports", "list"] as const;
export const workflowKey = (id: number) => ["imports", "workflow", id] as const;

// 대기나 진행이 남아 있으면 계속 다시 받는다
export function isActive(status: ImportStatus | undefined) {
  return status === "queued" || status === "running";
}

export const POLL_MS = 5000;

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

// 탭 이름의 상태와 대기 탭이 쓴다. 대기나 진행 중이면 5초마다 다시 받는다
export function useWorkflow(id: number) {
  return useQuery({
    queryKey: workflowKey(id),
    queryFn: ({ signal }) => fetchApi<Workflow>(`/imports/${id}/workflow`, { signal }),
    refetchInterval: (query) => isActive(query.state.data?.status) ? POLL_MS : false,
  });
}

export function submitNote(input: NoteInput, mode: ImportMode): Promise<Submitted> {
  const body = new FormData();
  if (input.kind === "file") body.append("file", input.file);
  else body.append("text", input.text);
  body.append("mode", mode);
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
