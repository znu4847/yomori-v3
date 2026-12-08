// v3 비교 실험의 API. 카드 파일 올리기, 넣기마다의 숫자, 판정 표본과 판정. specs/api.md의 "비교 실험"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { withVerdict } from "../screens/agentPage";
import { fetchApi } from "./fetch";

export type Mode = "v2" | "A" | "B";
export type Target = "fix" | "relation" | "example";
export type Verdict = "맞음" | "틀림";

export type ExperimentRun = {
  run_id: number;
  mode: Mode;
  started_at: string;
  finished_at: string | null;
  cards: number;
  tokens: number;
  seconds: number;
  tool_calls: number;
  tool_refused: number;
  fixes: number;
  examples: number;
  examples_rejected: number;
  relations: number;
  judged: Record<Target, [number, number]>;
};

export type FixRow = {
  target_id: number; label: string; field: string; current: string | null; suggestion: string | null;
  reason: string; found_by: string; verdict: Verdict | null;
};
export type RelationRow = { target_id: number; label: string; kind: string; note: string | null; verdict: Verdict | null };
export type ExampleRow = {
  target_id: number; label: string; sentence: string; reading: string; korean: string; unsure: boolean;
  verdict: Verdict | null;
};
export type Sample = {
  run_id: number; mode: Mode; finished: boolean;
  fix: FixRow[]; relation: RelationRow[]; example: ExampleRow[];
};

// 넣기의 실행 기록(GET /api/imports/{id}). 진행을 보여 주는 데 쓰는 것만
export type ImportDetails = {
  id: number;
  started_at: string;
  finished_at: string | null;
  queued_tasks: number;
  tokens: number;
  report: { error?: string } | null;
};
export type ImportStarted = { id: number; queued_tasks: number };

export type Judgment = { run_id: number; target: Target; target_id: number; verdict: Verdict };

// 안 끝난 넣기가 있으면 5초마다 다시 받는다
export function useExperimentRuns() {
  return useQuery({
    queryKey: ["experiment", "runs"],
    queryFn: ({ signal }) => fetchApi<{ runs: ExperimentRun[] }>("/experiment/runs", { signal }),
    refetchInterval: (query) => query.state.data?.runs.some((run) => run.finished_at === null) ? 5000 : false,
  });
}

export function useRunSample(runId: number | null) {
  return useQuery({
    queryKey: ["experiment", "sample", runId],
    queryFn: ({ signal }) => fetchApi<Sample>(`/experiment/runs/${runId}/sample`, { signal }),
    enabled: runId !== null,
  });
}

// 지금 넣기의 진행. 끝날 때까지 3초마다 다시 받는다
export function useImportProgress(id: number | null) {
  return useQuery({
    queryKey: ["imports", id],
    queryFn: ({ signal }) => fetchApi<ImportDetails>(`/imports/${id}`, { signal }),
    enabled: id !== null,
    refetchInterval: (query) => query.state.data && query.state.data.finished_at === null ? 3000 : false,
  });
}

export function useUploadImport() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ file, mode }: { file: File; mode: Mode }) => {
      const body = new FormData();
      body.append("file", file);
      body.append("mode", mode);
      // Content-Type은 브라우저가 경계와 함께 정한다
      return fetchApi<ImportStarted>("/imports/upload", { method: "POST", body });
    },
    onSuccess: () => void client.invalidateQueries({ queryKey: ["experiment", "runs"] }),
  });
}

// 누른 판정은 표본에 바로 보이고, 실패하면 그 줄만 앞의 판정으로 되돌린다
export function useJudge() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (judgment: Judgment) => fetchApi<Judgment>("/experiment/judgments", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(judgment),
    }),
    onMutate: async ({ run_id, target, target_id, verdict }) => {
      const key = ["experiment", "sample", run_id];
      await client.cancelQueries({ queryKey: key });
      const sample = client.getQueryData<Sample>(key);
      const before = (sample?.[target] as { target_id: number; verdict: Verdict | null }[] | undefined)
        ?.find((row) => row.target_id === target_id)?.verdict ?? null;
      if (sample) client.setQueryData(key, withVerdict(sample, target, target_id, verdict));
      return { before };
    },
    onError: (_error, { run_id, target, target_id }, context) => {
      const key = ["experiment", "sample", run_id];
      const sample = client.getQueryData<Sample>(key);
      if (sample) client.setQueryData(key, withVerdict(sample, target, target_id, context?.before ?? null));
    },
    onSettled: () => void client.invalidateQueries({ queryKey: ["experiment", "runs"] }),
  });
}
