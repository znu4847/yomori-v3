// 자리표시. 워크플로 탭의 본문(머리, 단계 줄, 작업 목록, 에이전트 흐름, 완료 로그)은 다른 브랜치가 만든다.
// 머지할 때 그쪽 파일로 바꾼다. 관리 틀(RunTab)은 대기가 아닌 워크플로(진행, 끝남, 오류)에서 이것을 부른다.
export function WorkflowTab({ runId }: { runId: number }) {
  return <div className="admin-placeholder" role="status">워크플로 #{runId}</div>;
}
