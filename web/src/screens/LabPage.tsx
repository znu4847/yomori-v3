// 실험실 허브(v3, ?view=lab). 피어 파일의 서버들(실험 서버, 넣기마다의 실험실 서버)의 넣기를 한 표로 견주고,
// 고른 넣기의 표본을 판정한다. 판정은 허브가 그 서버로 넘긴다. 명세 "실험실"
import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { ApiError } from "../api/fetch";
import { useLabJudge, useLabRuns, useLabSample } from "../api/lab";
import type { LabRun, LabRuns } from "../api/lab";
import type { Target } from "../api/experiment";
import { QueryError } from "../parts/Feedback";
import { viewUrl } from "../state/view";
import { SampleList } from "./AgentPage";
import {
  chosenLabRun, downPeers, hiddenPeers, LAB_COLUMNS, labRows, labRunLabel, parseKey, runKey, runsPerPeer, visibleRuns,
} from "./labPage";
import "../styles/agent.css";

function messageOf(error: unknown): string {
  return error instanceof ApiError ? error.message : "하지 못했습니다";
}

export function LabLayout({ compare, judge, back = "/" }: { compare: ReactNode; judge: ReactNode; back?: string }) {
  return <div className="agent-page">
    <header className="agent-bar">
      <a className="agent-back" href={back}><span aria-hidden="true">‹</span> 돌아가기</a>
      <span className="agent-name">실험실</span>
    </header>
    <main className="agent-body">
      <section className="agent-section"><h2>비교</h2>
        <p className="agent-hint">넣기는 <code>tools/experiment lab new</code>로 시작합니다. 넣기마다 서버가 따로 뜨고 여기에 모입니다</p>
        {compare}
      </section>
      <section className="agent-section"><h2>판정</h2>{judge}</section>
    </main>
  </div>;
}

// 비교 표. 첫 칸(서버)은 왼쪽에 붙어 있고 좁은 화면에서는 표가 옆으로 스크롤된다.
// 숨긴 서버(확인용)는 기본으로 빠지고 표 위의 단추로 보였다 감춘다
export function LabTable({ data, showHidden = false, onToggleHidden }:
  { data: LabRuns; showHidden?: boolean; onToggleHidden?: () => void }) {
  const rows = labRows(data, showHidden);
  const hidden = hiddenPeers(data.peers);
  const down = downPeers(data.peers.filter((peer) => showHidden || !peer.hidden));
  const toggle = hidden > 0 && <p className="agent-hint">
    확인용으로 숨긴 서버 {hidden}개{showHidden ? "가 보입니다" : ""}
    {onToggleHidden && <button type="button" className="agent-hint-button" aria-pressed={showHidden}
      onClick={onToggleHidden}>{showHidden ? "감추기" : "보이기"}</button>}
  </p>;
  if (rows.length === 0) return <>{toggle}<p className="agent-empty">피어가 없습니다. 피어 파일을 확인해야 합니다</p></>;
  return <>
    {toggle}
    {down > 0 && <p className="agent-hint" role="status">꺼진 서버 {down}개. 켜면 다시 보입니다</p>}
    <div className="agent-table-scroll">
      <table className="agent-table">
        <thead><tr>{LAB_COLUMNS.map(({ key, label, title }) =>
          <th key={key} scope="col" title={title} className={"agent-cell-" + key}>{label}</th>)}</tr></thead>
        <tbody>{rows.map((row) => row.kind === "note"
          ? <tr key={row.key} className="agent-note-row">
              <th scope="row">{row.peer}</th>
              <td colSpan={LAB_COLUMNS.length - 1} className="agent-cell-note">{row.text}</td>
            </tr>
          : <tr key={row.key}>{row.cells.map((cell, index) => index === 0
              ? <th key={cell.key} scope="row">{cell.value}</th>
              : <td key={cell.key} className={"agent-cell-" + cell.key}>{cell.value}</td>)}
            </tr>)}
        </tbody>
      </table>
    </div>
  </>;
}

type Pending = { target: Target; id: number } | null;

function JudgeSection({ runs }: { runs: LabRun[] }) {
  const counts = runsPerPeer(runs);
  const [chosen, setChosen] = useState<string | null>(null);
  const value = chosenLabRun(runs, chosen);
  const key = value ? parseKey(value) : null;
  const sample = useLabSample(key);
  const judge = useLabJudge();
  const [pending, setPending] = useState<Pending>(null);

  if (key === null || value === null) return <p className="agent-empty">판정할 넣기가 없습니다</p>;
  return <div className="agent-judge">
    <select className="agent-picker" aria-label="판정할 넣기" value={value}
      onChange={(event) => { judge.reset(); setChosen(event.target.value); }}>
      {runs.map((run) => <option key={runKey(run)} value={runKey(run)}>
        {labRunLabel(run, (counts.get(run.peer) ?? 0) > 1)}</option>)}
    </select>
    {sample.error ? <QueryError error={sample.error} retry={() => void sample.refetch()} missing="그런 넣기가 없습니다" />
      : sample.data ? <SampleList sample={sample.data} pending={pending}
          error={judge.error ? messageOf(judge.error) : null}
          onJudge={(target, targetId, verdict) => {
            setPending({ target, id: targetId });
            judge.mutate({ peer: key.peer, run_id: key.runId, target, target_id: targetId, verdict },
              { onSettled: () => setPending(null) });
          }} />
      : <p className="agent-empty" role="status">불러오는 중</p>}
  </div>;
}

export function LabPage() {
  const runs = useLabRuns();
  const back = useRef(viewUrl(window.location.href, "sphere"));
  const [showHidden, setShowHidden] = useState(false);

  useEffect(() => {
    document.title = "실험실 · yomori";
  }, []);

  const failed = runs.error ? <QueryError error={runs.error} retry={() => void runs.refetch()} /> : null;
  const loading = !runs.data && !runs.error ? <p className="agent-empty" role="status">불러오는 중</p> : null;
  return <LabLayout back={back.current}
    compare={failed ?? loading ?? <LabTable data={runs.data!} showHidden={showHidden}
      onToggleHidden={() => setShowHidden((shown) => !shown)} />}
    judge={failed ?? loading ?? <JudgeSection runs={visibleRuns(runs.data!.runs, showHidden)} />} />;
}
