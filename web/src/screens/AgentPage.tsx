// 에이전트 페이지(v3, ?view=agent). 카드 파일을 방식(v2/A/B)을 골라 넣고, 넣기마다의 숫자를 견주고, 결과의 표본을
// "맞음"/"애매"/"틀림"으로 판정한다. 문법 페이지처럼 따로 여는 전체 화면 페이지다. 명세 "에이전트 비교"
import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { ApiError } from "../api/fetch";
import { useModeNames } from "../api/admin";
import type { ModeNames } from "../api/admin";
import { useExperimentRuns, useJudge, useRunSample, useUploadImport } from "../api/experiment";
import type { ExperimentRun, Mode, Sample, Target, Verdict } from "../api/experiment";
import { QueryError } from "../parts/Feedback";
import { useReadOnly } from "../state/readOnly";
import { viewUrl } from "../state/view";
import {
  blockedBy, chosenRun, COLUMNS, compareCells, fileProblem, judgedCount, knownModels, MODE_NOTES, MODEL_NAMES,
  modeLabel, modelProblem, MODES, progressText, runLabel, TARGET_NAMES, TARGETS,
} from "./agentPage";
import "../styles/agent.css";

const VERDICTS: Verdict[] = ["맞음", "애매", "틀림"];
const VERDICT_CLASS: Record<Verdict, string> = { 맞음: " right", 애매: " unsure", 틀림: " wrong" };

function messageOf(error: unknown): string {
  return error instanceof ApiError ? error.message : "하지 못했습니다";
}

// importer가 null이면(공개 데모) 가져오기 칸을 두지 않는다
export function AgentLayout({ importer, compare, judge, back = "/" }: {
  importer: ReactNode | null;
  compare: ReactNode;
  judge: ReactNode;
  back?: string;
}) {
  return <div className="agent-page">
    <header className="agent-bar">
      <a className="agent-back" href={back}><span aria-hidden="true">‹</span> 돌아가기</a>
      <span className="agent-name">에이전트 비교</span>
    </header>
    <main className="agent-body">
      {importer !== null && <section className="agent-section"><h2>가져오기</h2>{importer}</section>}
      <section className="agent-section"><h2>비교</h2>{compare}</section>
      <section className="agent-section"><h2>판정</h2>{judge}</section>
    </main>
  </div>;
}

// 가져오기: 파일, 방식, 모델, 메모, "분석 시작", 지금 넣기의 진행. 앞 넣기가 남아 있으면(blocked) 시작하지 못한다
export function ImportForm({
  file, mode, model = "", memo = "", models = MODEL_NAMES, busy, blocked, error, progress,
  onFile, onMode, onModel = () => {}, onMemo = () => {}, onStart, modes,
}: {
  file: File | null;
  // 방식의 화면 이름표(`useModeNames`). 없으면(받기 전) 코드 그대로다
  modes?: ModeNames;
  mode: Mode;
  model?: string;
  memo?: string;
  models?: string[];
  busy: boolean;
  blocked: string | null;
  error: string | null;
  progress: { label: string; text: string } | null;
  onFile: (file: File | null) => void;
  onMode: (mode: Mode) => void;
  onModel?: (model: string) => void;
  onMemo?: (memo: string) => void;
  onStart: () => void;
}) {
  const problem = fileProblem(file?.name ?? null) ?? modelProblem(model);
  return <div className="agent-import">
    {blocked && <p className="agent-busy" role="status">{blocked}</p>}
    <label className="agent-file">
      <input type="file" accept=".md,.txt" onChange={(event) => onFile(event.target.files?.[0] ?? null)} />
      <span className="agent-file-name">{file ? file.name : "카드 파일(.md, .txt) 고르기"}</span>
    </label>
    {file && problem && <p className="agent-hint">{problem}</p>}
    <div className="agent-modes" role="group" aria-label="방식">
      {MODES.map((option) => <button key={option} type="button" aria-pressed={option === mode}
        className={"agent-mode" + (option === mode ? " on" : "")} onClick={() => onMode(option)}>{modeLabel(option, modes)}</button>)}
    </div>
    <p className="agent-hint">{MODE_NOTES[mode]}</p>
    <label className="agent-field">
      <span className="agent-field-name">모델</span>
      <input type="text" list="agent-models" value={model} placeholder="기본값" autoComplete="off"
        autoCapitalize="off" spellCheck={false} onChange={(event) => onModel(event.target.value)} />
    </label>
    <datalist id="agent-models">{models.map((name) => <option key={name} value={name} />)}</datalist>
    {modelProblem(model) && <p className="agent-hint">{modelProblem(model)}</p>}
    <label className="agent-field">
      <span className="agent-field-name">메모</span>
      <input type="text" value={memo} maxLength={200} placeholder="없어도 됩니다"
        onChange={(event) => onMemo(event.target.value)} />
    </label>
    <button type="button" className="agent-start" disabled={busy || blocked !== null || problem !== null}
      onClick={onStart}>{busy ? "올리는 중" : "분석 시작"}</button>
    {error && <p className="agent-error" role="alert">{error}</p>}
    {progress && <p className="agent-progress" role="status">
      <span className="agent-progress-run">{progress.label}</span> {progress.text}</p>}
  </div>;
}

// 비교 표. 좁은 화면에서는 옆으로 스크롤하고 첫 칸(넣기)은 붙어 있다
export function CompareTable({ runs, modes }: { runs: ExperimentRun[]; modes?: ModeNames }) {
  if (runs.length === 0) return <p className="agent-empty">아직 넣기가 없습니다</p>;
  return <div className="agent-table-scroll">
    <table className="agent-table">
      <thead><tr>{COLUMNS.map(({ key, label, title }) =>
        <th key={key} scope="col" title={title} className={"agent-cell-" + key}>{label}</th>)}</tr></thead>
      <tbody>{runs.map((run) => <tr key={run.run_id}>
        {compareCells(run, modes).map((cell, index) => index === 0
          ? <th key={cell.key} scope="row">{cell.value}</th>
          : <td key={cell.key} className={"agent-cell-" + cell.key}>{cell.value}</td>)}
      </tr>)}</tbody>
    </table>
  </div>;
}

type Pending = { target: Target; id: number } | null;

function VerdictButtons({ target, id, verdict, pending, onJudge }: {
  target: Target;
  id: number;
  verdict: Verdict | null;
  pending: Pending;
  onJudge: (target: Target, id: number, verdict: Verdict) => void;
}) {
  const readOnly = useReadOnly();
  const busy = pending?.target === target && pending.id === id;
  // 공개 데모: 판정은 하지 않고 이미 한 판정만 보인다
  if (readOnly) return <p className="agent-verdict-read">{verdict ?? "판정 안 함"}</p>;
  return <div className="agent-verdicts">
    {VERDICTS.map((option) => <button key={option} type="button" disabled={busy} aria-pressed={verdict === option}
      className={"agent-verdict" + (verdict === option ? VERDICT_CLASS[option] : "")}
      onClick={() => onJudge(target, id, option)}>{option}</button>)}
  </div>;
}

function rowBody(target: Target, sample: Sample, index: number): ReactNode {
  if (target === "fix") {
    const fix = sample.fix[index];
    return <>
      <p className="agent-row-head"><span lang="ja">{fix.label}</span> <span className="agent-tag">{fix.field}</span></p>
      <p lang="ja">{fix.current ?? "(없음)"} → {fix.suggestion ?? "(제안 없음)"}</p>
      <p className="agent-row-note">{fix.reason}</p>
    </>;
  }
  if (target === "relation") {
    const relation = sample.relation[index];
    return <>
      <p className="agent-row-head"><span lang="ja">{relation.label}</span> <span className="agent-tag">{relation.kind}</span></p>
      {relation.note && <p className="agent-row-note">{relation.note}</p>}
    </>;
  }
  const example = sample.example[index];
  return <>
    <p className="agent-row-head"><span lang="ja">{example.label}</span>
      {example.unsure && <span className="agent-tag">확인 필요</span>}</p>
    <p lang="ja" className="agent-sentence">{example.sentence}</p>
    <p lang="ja" className="agent-row-note">{example.reading}</p>
    <p>{example.korean}</p>
  </>;
}

// 판정할 표본. 종류마다 판정한 수를 머리에 적는다
export function SampleList({ sample, pending, error, onJudge }: {
  sample: Sample;
  pending: Pending;
  error: string | null;
  onJudge: (target: Target, id: number, verdict: Verdict) => void;
}) {
  return <div className="agent-sample">
    {!sample.finished && <p className="agent-hint">넣기가 끝난 뒤에 판정합니다. 지금은 결과가 늘면 표본이 바뀝니다</p>}
    {error && <p className="agent-error" role="alert">{error}</p>}
    {TARGETS.map((target) => {
      const rows = sample[target];
      const { done, total } = judgedCount(rows);
      return <div key={target} className="agent-group">
        <h3>{TARGET_NAMES[target]} <span className="agent-count">{done}/{total}</span></h3>
        {rows.length === 0 ? <p className="agent-empty">없습니다</p> : <ul className="agent-rows">
          {rows.map((row, index) => <li key={row.target_id} className="agent-row">
            <div className="agent-row-body">{rowBody(target, sample, index)}</div>
            <VerdictButtons target={target} id={row.target_id} verdict={row.verdict} pending={pending} onJudge={onJudge} />
          </li>)}
        </ul>}
      </div>;
    })}
  </div>;
}

function ImportSection({ runs, modes }: { runs: ExperimentRun[]; modes?: ModeNames }) {
  const [file, setFile] = useState<File | null>(null);
  const [mode, setMode] = useState<Mode>("A");
  const [model, setModel] = useState("");
  const [memo, setMemo] = useState("");
  const [started, setStarted] = useState<number | null>(null);
  const upload = useUploadImport();
  // 이 페이지에서 시작한 넣기, 없으면 아직 도는 넣기의 진행을 보인다. 넣기 목록은 도는 동안 5초마다 다시 받는다
  const watched = runs.find((run) => run.run_id === started) ?? runs.find((run) => run.finished_at === null);

  function start() {
    if (!file) return;
    upload.mutate({ file, mode, model, memo }, { onSuccess: (result) => { setStarted(result.id); setMemo(""); } });
  }

  return <ImportForm file={file} mode={mode} model={model} memo={memo} models={knownModels(runs)}
    busy={upload.isPending} blocked={blockedBy(runs, modes)} modes={modes}
    error={upload.error ? messageOf(upload.error) : null}
    progress={watched ? { label: runLabel(watched, modes), text: progressText(watched) } : null}
    onFile={(next) => { upload.reset(); setFile(next); }}
    onMode={setMode} onModel={(next) => { upload.reset(); setModel(next); }} onMemo={setMemo} onStart={start} />;
}

function JudgeSection({ runs, modes }: { runs: ExperimentRun[]; modes?: ModeNames }) {
  const [chosen, setChosen] = useState<number | null>(null);
  const id = chosenRun(runs, chosen);
  const sample = useRunSample(id);
  const judge = useJudge();
  const [pending, setPending] = useState<Pending>(null);

  if (id === null) return <p className="agent-empty">판정할 넣기가 없습니다</p>;
  return <div className="agent-judge">
    <select className="agent-picker" aria-label="판정할 넣기" value={id}
      onChange={(event) => { judge.reset(); setChosen(Number(event.target.value)); }}>
      {runs.map((run) => <option key={run.run_id} value={run.run_id}>{runLabel(run, modes)}</option>)}
    </select>
    {sample.error ? <QueryError error={sample.error} retry={() => void sample.refetch()} missing="그런 넣기가 없습니다" />
      : sample.data ? <SampleList sample={sample.data} pending={pending}
          error={judge.error ? messageOf(judge.error) : null}
          onJudge={(target, targetId, verdict) => {
            setPending({ target, id: targetId });
            judge.mutate({ run_id: id, target, target_id: targetId, verdict }, { onSettled: () => setPending(null) });
          }} />
      : <p className="agent-empty" role="status">불러오는 중</p>}
  </div>;
}

export function AgentPage() {
  const runs = useExperimentRuns();
  const modes = useModeNames().data;
  const back = useRef(viewUrl(window.location.href, "sphere"));
  const readOnly = useReadOnly();

  useEffect(() => {
    document.title = "에이전트 · yomori";
  }, []);

  const list = runs.data?.runs ?? [];
  const failed = runs.error ? <QueryError error={runs.error} retry={() => void runs.refetch()} /> : null;
  const loading = !runs.data && !runs.error ? <p className="agent-empty" role="status">불러오는 중</p> : null;
  return <AgentLayout back={back.current}
    importer={readOnly ? null : <ImportSection runs={list} modes={modes} />}
    compare={failed ?? loading ?? <CompareTable runs={list} modes={modes} />}
    judge={failed ?? loading ?? <JudgeSection runs={list} modes={modes} />} />;
}
