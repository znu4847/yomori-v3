// 워크플로 탭. 대기 중이면 대기 본문(순서와 취소), 진행이 되면 워크플로 본문(WorkflowTab)으로 넘어간다.
// 명세 "관리"의 "대기 중인 워크플로 탭"
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "../../api/fetch";
import { cancelImport, importListKey, useWorkflow, workflowKey } from "../../api/admin";
import type { Workflow } from "../../api/admin";
import { QueryError } from "../../parts/Feedback";
import { useReadOnly } from "../../state/readOnly";
import { WorkflowTab } from "./workflow/WorkflowTab";

export function cancelMessage(error: unknown): string {
  if (error instanceof ApiError && error.status === 409) return "이미 시작해서 취소하지 못했습니다.";
  return error instanceof ApiError ? error.message : "취소하지 못했습니다.";
}

export function WaitingView({ position, canceled, pending, error, onCancel }: {
  position: number | null;
  canceled: boolean;
  pending: boolean;
  error: string | null;
  onCancel: () => void;
}) {
  const readOnly = useReadOnly();
  if (canceled) {
    return <div className="admin-waiting">
      <p className="admin-waiting-title tone-canceled"><span className="admin-dot" aria-hidden="true" />취소</p>
      <p className="admin-waiting-note">대기 중에 취소해서 시작하지 않았습니다.</p>
    </div>;
  }
  return <div className="admin-waiting">
    <p className="admin-waiting-title tone-waiting"><span className="admin-dot" aria-hidden="true" />
      {position ? `대기 ${position}번째` : "대기"}</p>
    <p className="admin-waiting-note">앞의 워크플로가 끝나면 시작합니다.</p>
    {!readOnly && <button type="button" className="admin-button" disabled={pending} onClick={onCancel}>
      {pending ? "취소하는 중" : "취소"}</button>}
    {error && <p className="admin-error-text" role="alert">{error}</p>}
  </div>;
}

export function RunTab({ runId }: { runId: number }) {
  const workflow = useWorkflow(runId);
  const client = useQueryClient();
  const cancel = useMutation({
    mutationFn: () => cancelImport(runId),
    onSuccess: () => {
      client.setQueryData<Workflow>(workflowKey(runId), (prior) => prior && { ...prior, status: "canceled", position: null });
    },
    onSettled: () => Promise.all([
      client.invalidateQueries({ queryKey: workflowKey(runId) }),
      client.invalidateQueries({ queryKey: importListKey }),
    ]),
  });

  // 다시 받다가 한 번 실패해도 가진 워크플로는 그대로 보인다(워크플로 탭과 열린 창이 닫히지 않게)
  if (workflow.error && !workflow.data) {
    return <div className="admin-message">
      <QueryError error={workflow.error} retry={() => void workflow.refetch()} missing="그런 워크플로가 없습니다" />
    </div>;
  }
  if (!workflow.data) return <p className="admin-message" role="status">불러오는 중</p>;
  const { status, position } = workflow.data;
  if (status === "queued" || status === "canceled") {
    return <WaitingView position={position} canceled={status === "canceled"} pending={cancel.isPending}
      error={cancel.error ? cancelMessage(cancel.error) : null} onCancel={() => cancel.mutate()} />;
  }
  return <div className="admin-run-body"><WorkflowTab runId={runId} /></div>;
}
