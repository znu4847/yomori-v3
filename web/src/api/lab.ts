// v3 실험실의 허브 API. 피어(실험 서버, 넣기마다의 서버)의 넣기를 한 표로 받고, 표본과 판정은 허브가 피어로 넘긴다.
// specs/api.md의 "실험실 허브"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { withVerdict } from "../screens/agentPage";
import { withDefaults } from "../screens/labPage";
import type { ExperimentRun, Sample, Target, Verdict } from "./experiment";
import { fetchApi } from "./fetch";

export type PeerState = "켜짐" | "꺼짐";
// hidden: 확인용으로 돌려 숨긴 서버(`tools/experiment lab hide`). 예전 허브의 답에는 없다
export type LabPeer = {
  id: string; label: string; url: string; port: number; state: PeerState; message: string | null; hidden?: boolean;
};
export type LabRun = ExperimentRun & { peer: string; peer_label: string; port: number; hidden?: boolean };
export type LabRuns = { peers: LabPeer[]; runs: LabRun[] };
export type LabKey = { peer: string; runId: number };
export type LabJudgment = { peer: string; run_id: number; target: Target; target_id: number; verdict: Verdict };

// 도는 넣기가 있으면 5초마다, 없으면 30초마다 다시 받는다(꺼졌던 피어가 켜지거나 새 넣기가 생긴다)
export function useLabRuns() {
  return useQuery({
    queryKey: ["lab", "runs"],
    queryFn: async ({ signal }) => withDefaults(await fetchApi<LabRuns>("/lab/runs", { signal })),
    refetchInterval: (query) => query.state.data?.runs.some((run) => run.finished_at === null) ? 5000 : 30000,
  });
}

export function useLabSample(key: LabKey | null) {
  return useQuery({
    queryKey: ["lab", "sample", key?.peer, key?.runId],
    queryFn: ({ signal }) => fetchApi<Sample>(`/lab/${key!.peer}/runs/${key!.runId}/sample`, { signal }),
    enabled: key !== null,
  });
}

// 누른 판정은 표본에 바로 보이고, 실패하면 그 줄만 앞의 판정으로 되돌린다(useJudge와 같다)
export function useLabJudge() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ peer, ...judgment }: LabJudgment) => fetchApi(`/lab/${peer}/judgments`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(judgment),
    }),
    onMutate: async ({ peer, run_id, target, target_id, verdict }) => {
      const key = ["lab", "sample", peer, run_id];
      await client.cancelQueries({ queryKey: key });
      const sample = client.getQueryData<Sample>(key);
      const before = (sample?.[target] as { target_id: number; verdict: Verdict | null }[] | undefined)
        ?.find((row) => row.target_id === target_id)?.verdict ?? null;
      if (sample) client.setQueryData(key, withVerdict(sample, target, target_id, verdict));
      return { before };
    },
    onError: (_error, { peer, run_id, target, target_id }, context) => {
      const key = ["lab", "sample", peer, run_id];
      const sample = client.getQueryData<Sample>(key);
      if (sample) client.setQueryData(key, withVerdict(sample, target, target_id, context?.before ?? null));
    },
    onSettled: () => void client.invalidateQueries({ queryKey: ["lab", "runs"] }),
  });
}
