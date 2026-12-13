// v3 비교 실험의 API. 카드 파일 올리기, 넣기마다의 숫자, 판정 표본과 판정. 명세 "API"의 "비교 실험"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { withVerdict } from "../screens/agentPage";
import { fetchApi } from "./fetch";

// 이 페이지(카드 파일 올리기)에서 고르는 방식. B는 카드 에이전트다
export type Mode = "v2" | "A" | "B";
// 넣기에 적힌 방식. 같은 단어장의 다른 넣기(노트 넣기, 실험실)에는 단어 에이전트(C)도 있다
export type RunMode = Mode | "C";
export type Target = "fix" | "relation" | "example";
// 애매: 맞다 틀리다 가르기 어려운 것. 성공률에 들지 않고 따로 센다
export type Verdict = "맞음" | "틀림" | "애매";

export type ExperimentRun = {
  run_id: number;
  mode: RunMode;
  // 넣을 때 정한 모델과 공급자. null이면 작업꾼의 기본값이다
  model: string | null;
  provider: string | null;
  // 작업꾼이 실제로 부른 모델
  models_used: string[];
  // 작업이 부를 때 쓴 지시문의 판(A-1, B-2, v2). 아직 부른 작업이 없으면 null
  prompt_version: string | null;
  memo: string | null;
  started_at: string;
  // 예문까지 그 넣기의 작업이 모두 끝난 때. 남아 있으면 null
  finished_at: string | null;
  active_tasks: number;
  error: string | null;
  cards: number;
  tokens: number;
  seconds: number;
  tool_calls: number;
  tool_refused: number;
  fixes: number;
  examples: number;
  examples_rejected: number;
  relations: number;
  // [맞음, 맞음과 틀림, 애매]. 예전 서버는 애매 없이 둘만 준다
  judged: Record<Target, [number, number, number?]>;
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
  run_id: number; mode: RunMode; finished: boolean;
  fix: FixRow[]; relation: RelationRow[]; example: ExampleRow[];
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

export function useUploadImport() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ file, mode, model, memo }: { file: File; mode: Mode; model: string; memo: string }) => {
      const body = new FormData();
      body.append("file", file);
      body.append("mode", mode);
      // 비워 두면 서버가 null로 둔다(작업꾼의 기본 모델)
      body.append("model", model.trim());
      body.append("memo", memo.trim());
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
