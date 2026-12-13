// 넣기에서 확정하기의 주소(서버 `api/confirm.py`). 명세 "화면/v3 노트 넣기"의 "넣기에서 확정하기"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { workflowKey } from "./admin";
import { fetchApi } from "./fetch";
import type { Fix } from "./fixes";

export type ConfirmWord = { id: number; surface: string; reading: string };
export type ConfirmRelation = {
  id: number;
  a: ConfirmWord;
  b: ConfirmWord;
  kind: "동의" | "유의" | "반의";
  note: string | null;
  confirmed: boolean;
};
export type ConfirmExample = {
  id: number;
  word: ConfirmWord;
  sentence: string;
  reading: string;
  korean: string;
  form: string;
  unsure: boolean;
  confirmed: boolean;
};
export type ToConfirm = { fixes: Fix[]; relations: ConfirmRelation[]; examples: ConfirmExample[] };

// 키를 "fixes" 아래에 둔다. 확인 목록과 같은 고침·맞음(`api/fixes.ts`)이 "fixes"를 다시 받으므로 이 목록도 따라 받는다
export const toConfirmKey = (runId: number) => ["fixes", "to-confirm", runId] as const;

// 끝남과 멈춤(오류)인 넣기에서만 묻는다(enabled). 도는 동안 서버는 409로 답한다
export function useToConfirm(runId: number, enabled: boolean) {
  return useQuery({
    queryKey: toConfirmKey(runId),
    queryFn: ({ signal }) => fetchApi<ToConfirm>(`/imports/${runId}/to-confirm`, { signal }),
    enabled,
  });
}

export type ConfirmTarget = "relations" | "examples";
export type ConfirmAction = "confirm" | "delete";

// 관련어와 예문의 맞음(edited로 둔다)과 지우기. 다시 받는 것: 이 목록, 결과 요약의 수, 단어 상세(관련어와 예문)
export function useConfirmItem(runId: number, target: ConfirmTarget) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, action }: { id: number; action: ConfirmAction }) => action === "confirm"
      ? fetchApi<unknown>(`/${target}/${id}/confirm`, { method: "POST" })
      : fetchApi<unknown>(`/${target}/${id}`, { method: "DELETE" }),
    onSuccess: () => Promise.all([
      client.invalidateQueries({ queryKey: toConfirmKey(runId) }),
      client.invalidateQueries({ queryKey: workflowKey(runId) }),
      client.invalidateQueries({ queryKey: ["words"] }),
    ]),
  });
}
