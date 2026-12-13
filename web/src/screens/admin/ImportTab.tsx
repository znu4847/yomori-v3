// "넣기" 탭: 새로 넣기(펼치고 접는다)와 넣기 목록. 명세 "관리"의 "넣기 목록", "새로 넣기"
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import type { Dispatch } from "react";
import { chooseFormat, importListKey, submitNote, useImportList, useModeNames } from "../../api/admin";
import type { ImportItem, ImportMode, ModeNames, NoteFormat } from "../../api/admin";
import { ApiError } from "../../api/fetch";
import { fetchSamples } from "../../api/gateway";
import type { Practice, Sample } from "../../api/gateway";
import { QueryError } from "../../parts/Feedback";
import { useNarrow } from "../../state/narrow";
import { useAdmin } from "../../state/admin";
import { useReadOnly } from "../../state/readOnly";
import {
  cellText, COLUMN_NAMES, modeText, NARROW_COLUMNS, newestFirst, statusText, statusTone, WIDE_COLUMNS,
} from "./importList";
import type { ColumnKey } from "./importList";
import {
  AGENT_WAITING, canRun, DIRECT_MODES, FILE_HINT, fileProblem, KANJI_ONLY, FORMATS, inputLocked, isRejection, MODES, modeBlocked,
  newRequestKey, noteInput, pasteProblem, unanswered, unfitText,
  probabilityText, REJECT_TAGS,
  willRegister,
} from "./newImport";
import type { Form, FormAction } from "./newImport";
import { FORMAT_NAMES, WORKFLOWS } from "./importList";

const messageOf = (error: unknown) => error instanceof ApiError ? error.message : "보내지 못했습니다.";

export function StatusPill({ item }: { item: Pick<ImportItem, "status" | "position" | "step" | "error"> }) {
  const text = statusText(item);
  return <span className={"admin-pill tone-" + statusTone(item.status)} title={item.status === "error" ? text : undefined}>
    <span className="admin-dot" aria-hidden="true" /><span className="admin-pill-text">{text}</span>
  </span>;
}

// modes: 방식의 화면 이름표(`useModeNames`). 없으면(받기 전) 코드 그대로다
export function ImportTable({ items, narrow, now, onOpen, modes }: {
  items: ImportItem[];
  narrow: boolean;
  now: number;
  onOpen: (id: number) => void;
  modes?: ModeNames;
}) {
  const columns: ColumnKey[] = narrow ? NARROW_COLUMNS : WIDE_COLUMNS;
  return <div className="admin-table-scroll">
    <table className="admin-table">
      <thead><tr>{columns.map((key) => <th key={key} scope="col" className={"col-" + key}>{COLUMN_NAMES[key]}</th>)}</tr></thead>
      <tbody>{newestFirst(items).map((item) => <tr key={item.id}
        className={item.status === "running" ? "is-running" : undefined} onClick={() => onOpen(item.id)}>
        {columns.map((key) => {
          if (key === "status") return <td key={key} className="col-status"><StatusPill item={item} /></td>;
          if (key === "note") return <th key={key} scope="row" className="col-note">
            <button type="button" className="admin-note-button" onClick={(event) => { event.stopPropagation(); onOpen(item.id); }}>
              {cellText(item, key, now)}</button>
          </th>;
          if (key === "mode") {
            // 방식의 한 줄 설명은 마우스를 올리면 보인다(넣기를 열면 워크플로 머리에도 있다)
            return <td key={key} className="col-mode" title={(item.mode && modes?.get(item.mode)?.about) || undefined}>
              {cellText(item, key, now, modes)}</td>;
          }
          return <td key={key} className={"col-" + key}>{cellText(item, key, now)}</td>;
        })}
      </tr>)}</tbody>
    </table>
  </div>;
}

function FormatAsk({ form, onChoose, modes }: { form: Form; onChoose: (format: NoteFormat) => void; modes?: ModeNames }) {
  if (form.phase.kind !== "ask") return null;
  const { probabilities, choosing, error } = form.phase;
  // 에이전트를 고른 넣기는 형식을 고를 때 워크플로가 함께 정해진다. 그때까지는 "에이전트(형식 대기)"다
  const agent = form.mode === "agent";
  const waiting = modes?.get(AGENT_WAITING);
  return <div className="admin-ask">
    <div className="admin-ask-text">
      <p className="admin-ask-title">이 노트를 무엇으로 읽을지 골라 주십시오</p>
      {/* 방식이 아닌 이름이라 이름표를 받은 뒤에만 보인다(코드 agent_waiting을 그대로 보이지 않는다) */}
      {agent && waiting && <p className="admin-ask-mode"><span className="admin-ask-mode-tag">{waiting.name}</span>{waiting.about}</p>}
      <p className="admin-ask-note">{probabilities ? "jev가 예측한 확률입니다. " : ""}형식을 고르면 대기열에 넣습니다.</p>
      {error && <p className="admin-error-text" role="alert">{error}</p>}
    </div>
    <div className="admin-ask-choices" role="group" aria-label="형식">
      {FORMATS.map((format) => {
        const chance = probabilityText(probabilities?.[format]);
        return <button key={format} type="button" className="admin-choice" disabled={choosing !== null}
          aria-busy={choosing === format || undefined} onClick={() => onChoose(format)}>
          <span className="admin-choice-name">{FORMAT_NAMES[format]}</span>
          {chance && <span className="admin-choice-chance">{chance}</span>}
          {agent && <span className="admin-choice-workflow">→ {modeText(WORKFLOWS[format], modes)}</span>}
        </button>;
      })}
    </div>
  </div>;
}

type Samples = Pick<Practice, "samples" | "check_samples" | "source" | "guide">;

// 테스터 샘플 고르기(공개 실습의 관문이 샘플을 줄 때만). 노트 이름만 보이고, 고르면 그 글이 붙여넣기 상자에 들어간다.
// 출처 한 줄(이용 조건이 출처 표시를 요구한다)과 안내 문서 고리만 작게 둔다. 명세 "v3 노트 넣기"의 "새로 넣기"
export function SamplePicker({ samples, open, onPick }: { samples: Samples; open: boolean; onPick: (file: string, text: string) => void }) {
  if (!open) return null;
  const checks = samples.check_samples;
  const buttons = (list: Sample[], check: boolean) => list.map((sample) => <button key={sample.file} type="button"
    className={"admin-sample" + (check ? " check" : "")} onClick={() => onPick(sample.file, sample.text)}>
    {sample.name}{check && <span className="admin-sample-mark">일부러 틀린 곳이 있습니다</span>}</button>);
  // 검수 샘플이 있으면 "샘플"과 "검수 샘플(오류 포함)" 두 묶음. 정답표와 오류 위치는 보이지 않는다
  return <div className="admin-samples" id="admin-sample-list">
    {checks.length === 0
      ? <div className="admin-sample-list" role="group" aria-label="샘플 노트">{buttons(samples.samples, false)}</div>
      : <>
        {samples.samples.length > 0 && <div className="admin-sample-group">
          <p className="admin-sample-title" id="admin-sample-plain">샘플</p>
          <div className="admin-sample-list" role="group" aria-labelledby="admin-sample-plain">{buttons(samples.samples, false)}</div>
        </div>}
        <div className="admin-sample-group">
          <p className="admin-sample-title" id="admin-sample-check">검수 샘플(오류 포함)</p>
          <div className="admin-sample-list" role="group" aria-labelledby="admin-sample-check">{buttons(checks, true)}</div>
        </div>
      </>}
    {samples.source && <p className="admin-sample-source">{samples.source}
      {samples.guide && <> · <a href={samples.guide} target="_blank" rel="noopener noreferrer">안내 문서</a></>}</p>}
  </div>;
}

export function NewImportPanel({ form, dispatch, onRun, onChoose, admin = false, modes, samples = null }: {
  form: Form;
  dispatch: Dispatch<FormAction>;
  onRun: () => void;
  onChoose: (format: NoteFormat) => void;
  // 관리자에게만 워크플로를 직접 고르는 단추(카드 에이전트, 단어 에이전트)를 보인다
  admin?: boolean;
  modes?: ModeNames;
  // 관문이 주는 테스터 샘플. 없으면(8790) "샘플" 단추가 없다
  samples?: Samples | null;
}) {
  const [picking, setPicking] = useState(false);
  const pasteBox = useRef<HTMLTextAreaElement>(null);
  const { phase } = form;
  const locked = inputLocked(form);
  const listOpen = picking && !locked;
  // 거절이나 오류 뒤에는 "다시 실행"이다
  const again = phase.kind === "reject" || phase.kind === "error";
  const pasteReason = form.path === "paste" ? pasteProblem(form.text) : null;
  const unfit = unfitText(form, modes);
  const about = modes?.get(form.mode)?.about;
  const modeButton = (mode: ImportMode) => <button key={mode} type="button" aria-pressed={form.mode === mode}
    disabled={locked || mode === form.unfit}
    className={"admin-mode" + (form.mode === mode ? " on" : "") + (mode === form.unfit && modeBlocked(form) ? " blocked" : "")}
    onClick={() => dispatch({ type: "mode", mode })}>{modeText(mode, modes)}</button>;
  return <div className="admin-new">
    <p className="admin-hint admin-kanji-only">{KANJI_ONLY}</p>
    <div className="admin-paths">
      <label className={"admin-segment" + (form.path === "file" ? " on" : "")} aria-disabled={locked || undefined}>
        <input type="file" className="admin-file-input" disabled={locked} accept=".md,.txt,text/markdown,text/plain"
          onClick={() => dispatch({ type: "path", path: "file" })}
          onChange={(event) => {
            const file = event.target.files?.[0] ?? null;
            event.target.value = "";
            if (file) dispatch({ type: "file", file });
          }} />
        파일 고르기
      </label>
      <button type="button" className={"admin-segment" + (form.path === "paste" ? " on" : "")} disabled={locked}
        aria-pressed={form.path === "paste"} onClick={() => dispatch({ type: "path", path: "paste" })}>글 붙여넣기</button>
      {samples && <button type="button" className={"admin-segment admin-sample-toggle" + (listOpen ? " open" : "")}
        disabled={locked} aria-expanded={listOpen} aria-controls="admin-sample-list"
        onClick={() => setPicking(!picking)}>샘플</button>}
      <span className="admin-hint">{FILE_HINT}</span>
    </div>
    {samples && <SamplePicker samples={samples} open={listOpen} onPick={(file, text) => {
      dispatch({ type: "sample", file, text });
      setPicking(false);
      // 고른 단추가 목록과 함께 사라지므로 글이 들어간 상자로 초점을 옮긴다
      // 글의 처음이 보이게 커서를 맨 앞에 둔다
      requestAnimationFrame(() => {
        const box = pasteBox.current;
        if (!box) return;
        box.focus({ preventScroll: true });
        box.setSelectionRange(0, 0);
        box.scrollTop = 0;
      });
    }} />}
    {form.path === "paste" && form.sample && <p className="admin-hint">샘플 {form.sample.replace(/\.md$/, "")}</p>}
    {form.path === "paste"
      ? <textarea ref={pasteBox} className="admin-note-input" lang="ja" aria-label="붙여넣을 글" value={form.text} readOnly={locked}
          placeholder="일본어 학습 노트를 붙여넣어 주십시오." onChange={(event) => dispatch({ type: "text", text: event.target.value })} />
      : <div className="admin-file-box">
          {form.file
            ? <><p className="admin-file-name">{form.file.name}</p>
                {form.checking && <p className="admin-hint" role="status">파일을 읽는 중입니다</p>}
                {form.fileProblem && <p className="admin-error-text" role="alert">{form.fileProblem}</p>}</>
            : <p className="admin-hint">"파일 고르기"를 눌러 노트 파일을 골라 주십시오.</p>}
        </div>}
    {pasteReason && <p className="admin-error-text" role="alert">{pasteReason}</p>}
    <div className="admin-mode-row">
      <span className="admin-mode-label" id="admin-mode-label">방식</span>
      <div className="admin-modes" role="group" aria-labelledby="admin-mode-label"
        aria-describedby={about ? "admin-mode-about" : undefined}>
        {MODES.map(modeButton)}
      </div>
      {admin && <div className="admin-modes admin-modes-direct" role="group" aria-label="워크플로 직접 고르기(실험용)">
        <span className="admin-mode-direct-label">실험용</span>
        {DIRECT_MODES.map(modeButton)}
      </div>}
      {unfit && <span className={"admin-hint" + (modeBlocked(form) ? " admin-error-text" : "")}
        role={modeBlocked(form) ? "alert" : undefined}>{unfit}</span>}
      {phase.kind !== "ask" && <button type="button" disabled={!canRun(form)} onClick={onRun}
        className={"admin-run" + (again ? " again" : "")}>
        {phase.kind === "sending" ? "보내는 중" : again ? "다시 실행" : "실행"}</button>}
    </div>
    {about && <p className="admin-hint admin-mode-about" id="admin-mode-about">{about}</p>}
    <FormatAsk form={form} onChoose={onChoose} modes={modes} />
    {phase.kind === "reject" && <div className="admin-reject" role="alert">
      <span className="admin-reject-tag">{REJECT_TAGS[phase.code]}</span><span>넣지 않았습니다: {phase.message}</span>
    </div>}
    {phase.kind === "error" && <div className="admin-reject" role="alert"><span>{phase.message}</span></div>}
  </div>;
}

export type Sender = { run(): Promise<void>; choose(format: NoteFormat): Promise<void> };

// 실행과 형식 고르기. 누르는 동안 한 번만 보낸다(다시 그리기 전에 두 번 눌러도)
export function makeSender(current: () => Form, dispatch: Dispatch<FormAction>, queued: (id: number) => Promise<void>): Sender {
  let busy = false;

  async function run() {
    const form = current();
    const input = noteInput(form);
    if (busy || !input || !canRun(form)) return;
    busy = true;
    // 답을 받지 못한 앞의 실행을 다시 보내면 같은 키, 아니면 새 키
    const key = form.requestKey ?? newRequestKey();
    dispatch({ type: "send", key });
    try {
      const result = await submitNote(input, form.mode, key);
      if (result.status === "ask") dispatch({ type: "ask", draft: result.draft, probabilities: result.probabilities });
      else {
        dispatch({ type: "queued" });
        await queued(result.id);
      }
    } catch (error) {
      if (error instanceof ApiError && isRejection(error.code)) dispatch({ type: "reject", code: error.code, message: error.message });
      else dispatch({
        type: "failed", code: error instanceof ApiError ? error.code : "", message: messageOf(error),
        retry: unanswered(error instanceof ApiError ? error.status : 0),
      });
    } finally {
      busy = false;
    }
  }

  async function choose(format: NoteFormat) {
    const form = current();
    if (busy || form.phase.kind !== "ask") return;
    dispatch({ type: "choose", format });
    if (!willRegister(form, format)) return;
    busy = true;
    try {
      const result = await chooseFormat(form.phase.draft, format, form.mode);
      dispatch({ type: "queued" });
      await queued(result.id);
    } catch (error) {
      if (error instanceof ApiError && error.status === 404 && error.code === "not_found") dispatch({ type: "draftGone" });
      else dispatch({ type: "chooseFailed", message: messageOf(error), unfit: error instanceof ApiError && error.code === "mode_not_allowed" });
    } finally {
      busy = false;
    }
  }

  return { run, choose };
}

function useNoteSender(form: Form, dispatch: Dispatch<FormAction>, onQueued: (id: number) => void) {
  const client = useQueryClient();
  const latest = useRef(form);
  latest.current = form;
  const opened = useRef(onQueued);
  opened.current = onQueued;
  const sender = useRef<Sender | null>(null);
  sender.current ??= makeSender(() => latest.current, dispatch, async (id) => {
    await client.invalidateQueries({ queryKey: importListKey });
    opened.current(id);
  });
  return sender.current;
}

// 시작한 때("19분 전")가 목록을 다시 받지 않아도 흐르게 1분마다 다시 그린다
function useNow() {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 60_000);
    return () => clearInterval(timer);
  }, []);
  return now;
}

export function ImportTab({ form, dispatch, onOpen }: {
  form: Form;
  dispatch: Dispatch<FormAction>;
  onOpen: (id: number) => void;
}) {
  const list = useImportList();
  const narrow = useNarrow();
  const now = useNow();
  const sender = useNoteSender(form, dispatch, onOpen);
  const readOnly = useReadOnly();
  const admin = useAdmin();
  const modes = useModeNames().data;

  // 파일을 고르면 확장자, 크기, UTF-8을 본다
  useEffect(() => {
    const file = form.file;
    if (!file || !form.checking) return;
    let live = true;
    void fileProblem(file).then((problem) => { if (live) dispatch({ type: "fileChecked", file, problem }); });
    return () => { live = false; };
  }, [dispatch, form.checking, form.file]);

  const samples = useQuery({ queryKey: ["gw", "samples"], queryFn: ({ signal }) => fetchSamples(signal), staleTime: Infinity, retry: false });
  const items = list.data?.items ?? [];
  const count = list.data ? <span className="admin-count">{items.length}</span> : null;
  const body = list.error ? <QueryError error={list.error} retry={() => void list.refetch()} />
    : !list.data ? <p className="admin-empty" role="status">불러오는 중</p>
    : items.length === 0 ? <p className="admin-empty">아직 넣은 노트가 없어요.</p>
    : <ImportTable items={items} narrow={narrow} now={now} onOpen={onOpen} modes={modes} />;

  return <div className="admin-import">
    {readOnly ? <div className="admin-heading"><h1>넣기 목록 {count}</h1></div>
    : form.open ? <>
      <div className="admin-heading">
        <h1>새로 넣기</h1>
        <button type="button" className="admin-button" onClick={() => dispatch({ type: "toggle", open: false })}>접기</button>
      </div>
      <NewImportPanel form={form} dispatch={dispatch} onRun={() => void sender.run()} onChoose={(format) => void sender.choose(format)}
        admin={admin} modes={modes} samples={samples.data ?? null} />
      <h2 className="admin-subheading">넣기 목록 {count}</h2>
    </> : <div className="admin-heading">
      <h1>넣기 목록 {count}</h1>
      <button type="button" className="admin-primary" onClick={() => dispatch({ type: "toggle", open: true })}>
        <span aria-hidden="true">+</span> 새로 넣기</button>
    </div>}
    {body}
    {list.data && items.length > 0 && <div className="admin-foot">
      {narrow ? <p>옆으로 밀면 형식, 시간, 토큰을 볼 수 있어요.</p>
        : <><p>노트를 누르면 작업 과정과 로그가 열립니다.</p><p>한 번에 하나씩, 대기 순서대로 시작합니다.</p></>}
    </div>}
  </div>;
}
