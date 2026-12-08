// 실험실 허브(?view=lab)의 순수 함수. 피어마다의 넣기를 한 표의 줄로 만든다. specs/screens/lab.md
import type { LabKey, LabPeer, LabRun, LabRuns } from "../api/lab";
import { COLUMNS, compareCells } from "./agentPage";
import type { Cell } from "./agentPage";

// 첫 칸은 어느 서버의 넣기인가(이름과 포트). 그 뒤는 에이전트 페이지의 비교 표와 같다
export const LAB_COLUMNS: { key: string; label: string; title?: string }[] = [
  { key: "peer", label: "서버" },
  ...COLUMNS,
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

export type LabRow =
  | { kind: "run"; key: string; cells: Cell[] }
  | { kind: "note"; key: string; peer: string; text: string };

// 피어 파일의 차례대로, 피어 안에서는 최근 넣기가 위. 꺼진 피어와 넣기가 없는 피어도 한 줄로 보인다
export function labRows(data: LabRuns): LabRow[] {
  const rows: LabRow[] = [];
  for (const peer of data.peers) {
    if (peer.state === "꺼짐") {
      rows.push({ kind: "note", key: peer.id, peer: peerName(peer), text: "꺼짐" });
      continue;
    }
    const runs = data.runs.filter((run) => run.peer === peer.id);
    if (runs.length === 0) rows.push({ kind: "note", key: peer.id, peer: peerName(peer), text: "넣기가 없다" });
    for (const run of runs) {
      rows.push({
        kind: "run", key: runKey(run),
        cells: [{ key: "peer", label: "서버", value: peerName(peer) }, ...compareCells(run)],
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

// 판정할 넣기의 이름. 서버, 넣기 번호, 방식, 모델
export function labRunLabel(run: LabRun): string {
  return `${run.peer_label} · #${run.run_id} ${run.mode}` + (run.model ? ` ${run.model}` : "");
}

// 판정할 넣기. 고른 것이 목록에 없으면 맨 위 것
export function chosenLabRun(runs: LabRun[], chosen: string | null): string | null {
  return runs.some((run) => runKey(run) === chosen) ? chosen : runs[0] ? runKey(runs[0]) : null;
}

export function downPeers(peers: LabPeer[]): number {
  return peers.filter((peer) => peer.state === "꺼짐").length;
}
