// 실험실 허브(?view=lab)의 순수 함수. 피어마다의 넣기를 한 표의 줄로 만든다. specs/screens/lab.md
import type { LabKey, LabPeer, LabRun, LabRuns } from "../api/lab";
import { COLUMNS, compareCells } from "./agentPage";
import type { Cell } from "./agentPage";

// 첫 칸은 어느 서버의 넣기인가(이름과 포트). 그 뒤는 에이전트 페이지의 비교 표에서 넣기 번호를 뺀 것이다.
// 서버마다 단어장이 따로라 넣기 번호는 거의 #1이어서 줄을 가리지 못한다. 한 서버에 넣기가 여럿일 때만 서버 칸에 붙인다
export const LAB_COLUMNS: { key: string; label: string; title?: string }[] = [
  { key: "peer", label: "서버" },
  ...COLUMNS.filter((column) => column.key !== "run"),
];

// 예전 코드로 도는 서버(실험 #1의 8751~8753)의 넣기에는 모델, 프롬프트 버전, 메모가 없다. 없는 칸을 비워 채운다
export function withDefaults(data: LabRuns): LabRuns {
  return {
    peers: data.peers,
    runs: data.runs.map((run) => ({
      ...run, model: run.model ?? null, provider: run.provider ?? null, models_used: run.models_used ?? [],
      prompt_version: run.prompt_version ?? null, memo: run.memo ?? null,
    })),
  };
}

export function peerName(peer: { label: string; port: number }): string {
  return `${peer.label} · ${peer.port}`;
}

function runState(run: LabRun): string {
  return run.error ? " (오류)" : run.finished_at ? "" : " (진행 중)";
}

// 서버마다 넣기 몇 개인가. 둘 이상인 서버의 넣기에만 번호를 붙인다
export function runsPerPeer(runs: LabRun[]): Map<string, number> {
  const counts = new Map<string, number>();
  for (const run of runs) counts.set(run.peer, (counts.get(run.peer) ?? 0) + 1);
  return counts;
}

// 숨긴 서버(확인용)의 넣기는 기본으로 빠진다
export function visibleRuns(runs: LabRun[], showHidden: boolean): LabRun[] {
  return showHidden ? runs : runs.filter((run) => !run.hidden);
}

export function hiddenPeers(peers: LabPeer[]): number {
  return peers.filter((peer) => peer.hidden).length;
}

export type LabRow =
  | { kind: "run"; key: string; cells: Cell[] }
  | { kind: "note"; key: string; peer: string; text: string };

// 피어 파일의 차례대로, 피어 안에서는 최근 넣기가 위. 꺼진 피어와 넣기가 없는 피어도 한 줄로 보인다.
// 숨긴 피어는 showHidden일 때만 보인다
export function labRows(data: LabRuns, showHidden = false): LabRow[] {
  const rows: LabRow[] = [];
  const counts = runsPerPeer(data.runs);
  for (const peer of data.peers) {
    if (peer.hidden && !showHidden) continue;
    if (peer.state === "꺼짐") {
      rows.push({ kind: "note", key: peer.id, peer: peerName(peer), text: "꺼짐" });
      continue;
    }
    const runs = data.runs.filter((run) => run.peer === peer.id);
    if (runs.length === 0) rows.push({ kind: "note", key: peer.id, peer: peerName(peer), text: "넣기가 없다" });
    for (const run of runs) {
      rows.push({
        kind: "run", key: runKey(run),
        cells: [
          { key: "peer", label: "서버", value: peerName(peer) + ((counts.get(peer.id) ?? 0) > 1 ? ` · 넣기 #${run.run_id}` : "")
            + runState(run) },
          ...compareCells(run).filter((cell) => cell.key !== "run"),
        ],
      });
    }
  }
  return rows;
}

export function runKey(run: { peer: string; run_id: number }): string {
  return `${run.peer}:${run.run_id}`;
}

export function parseKey(value: string): LabKey | null {
  const at = value.lastIndexOf(":");
  const runId = Number(value.slice(at + 1));
  return at > 0 && Number.isInteger(runId) ? { peer: value.slice(0, at), runId } : null;
}

// 판정할 넣기의 이름. 서버, (한 서버에 넣기가 여럿이면) 넣기 번호, 방식, 모델
export function labRunLabel(run: LabRun, several = false): string {
  return run.peer_label + (several ? ` 넣기 #${run.run_id}` : "") + ` · ${run.mode} ${run.model ?? "기본값"}`;
}

// 판정할 넣기. 고른 것이 목록에 없으면 맨 위 것
export function chosenLabRun(runs: LabRun[], chosen: string | null): string | null {
  return runs.some((run) => runKey(run) === chosen) ? chosen : runs[0] ? runKey(runs[0]) : null;
}

export function downPeers(peers: LabPeer[]): number {
  return peers.filter((peer) => peer.state === "꺼짐").length;
}
