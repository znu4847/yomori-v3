// 단어 추가의 창과, 창을 닫은 뒤 왼쪽 아래에 남는 진행 표시. specs/screens/add-word.md를 따른다.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { flushSync } from "react-dom";
import { fetchApi } from "../api/fetch";
import type { CategoryItem, WordCell } from "../api/types";
import { QueryError } from "../parts/Feedback";
import { PulseCount, StepDots } from "../parts/StepDots";
import type { MenuAction } from "../registry";
import { useNav } from "../state/app";
import {
  MISS_LIMIT, intakeKey, isJapanese, preselect, progressTitle, setAddWordOpen, skippedNote, stepLabel,
  useAddWordOpen, useIntakeStatus,
} from "../state/intake";
import type {
  FailedRow, IntakeRow, IntakeStatus, ReadingCandidate, RegisterBody, RegisterResult,
} from "../state/intake";
import { emptyExpression } from "../state/intake";
import type { ExpressionDraft } from "../state/intake";
import { ExpressionForm, focusExpression } from "./AddExpression";
import "../styles/add-word.css";

type Chosen = { id: number; name: string };
type Mode = "word" | "expression";
// 창을 닫았다가 다시 열어도 남는 것. 화면을 새로 고치면 비워진다. 카테고리는 단어와 표현이 함께 쓴다.
type Draft = { text: string; categories: Chosen[]; mode: Mode; expression: ExpressionDraft };
type Notice =
  | { kind: "none" }
  | { kind: "choose_reading"; candidates: ReadingCandidate[]; picked: string[] }
  | { kind: "not_in_dict" }
  | { kind: "exists"; word: WordCell };

const emptyDraft: Draft = { text: "", categories: [], mode: "word", expression: emptyExpression };
const NONE: Notice = { kind: "none" };
const BEFORE = "읽기와 뜻은 사전에서 찾아 채운다. 등록해도 창은 닫히지 않는다";
const COUNT_WORDS = ["", "하나", "둘", "셋", "넷", "다섯"];

let wordInput: HTMLInputElement | null = null;

// 누른 그 자리에서 창을 그리고 커서를 둔다. 그래야 아이패드의 자판이 올라온다.
function openWindow() {
  flushSync(() => setAddWordOpen(true));
  if (wordInput) wordInput.focus();
  else focusExpression();
}

// 메뉴의 "추가"
export const openAddWord: MenuAction = () => openWindow();

// 늘 떠 있다. 진행 상태를 받는 일은 창이 닫혀 있어도 여기서 계속한다.
export function AddWordHost() {
  const open = useAddWordOpen();
  const { status, misses } = useIntakeStatus();
  const [draft, setDraft] = useState(emptyDraft);
  return open
    ? <AddWordDialog draft={draft} setDraft={setDraft} status={status} misses={misses} close={() => setAddWordOpen(false)} />
    : <IntakeChip status={status} open={openWindow} />;
}

function ProgressLine({ row, pausedUntil, children }: {
  row: Pick<IntakeRow, "surface" | "reading" | "step" | "step_index">;
  pausedUntil: string | null;
  children?: ReactNode;
}) {
  const label = stepLabel(row, pausedUntil);
  return <span className="intake-line">
    <span className="intake-surface" lang="ja">{row.surface}</span>
    {row.reading && row.reading !== row.surface && <span className="intake-reading" lang="ja">{row.reading}</span>}
    <span className="intake-steps">
      <StepDots current={row.step_index} still={!!pausedUntil} />
      <span className={"intake-step" + (pausedUntil ? " waiting" : "")}>{label.text}</span>
      {label.count && <span className="intake-count">{label.count}</span>}
    </span>
    {children}
  </span>;
}

function IntakeChip({ status, open }: { status: IntakeStatus | undefined; open: () => void }) {
  if (!status || (!status.active.length && !status.failed.length)) return null;
  const [first, ...rest] = status.active;
  const failed = status.failed.length;
  const still = !!status.paused_until;
  return <button type="button" className="intake-chip" aria-label="단어 추가 열기" onClick={open}>
    <span className="chip-full">
      {first && <ProgressLine row={first} pausedUntil={status.paused_until}>
        {rest.length > 0 && <PulseCount count={rest.length} still={still} />}
      </ProgressLine>}
      {failed > 0 && <span className="chip-failed">불가 {failed} · 눌러서 확인</span>}
    </span>
    {/* 세로에서는 숫자만 둔다. 아래로 간 지나온 길을 가리지 않는다. */}
    <span className="chip-mini">
      {status.active.length > 0 && <PulseCount count={status.active.length} still={still} />}
      {failed > 0 && <span className="chip-failed-count" aria-label={"불가 " + failed}>{failed}</span>}
    </span>
  </button>;
}

function CategoryPicker({ chosen, toggle }: { chosen: Chosen[]; toggle: (category: Chosen) => void }) {
  const [filter, setFilter] = useState("");
  const query = useQuery({
    queryKey: ["categories", "list"],
    queryFn: ({ signal }) => fetchApi<{ items: CategoryItem[] }>("/categories", { signal }),
  });
  const needle = filter.trim();
  // 서버에 묻지 않고 받아 둔 목록에서 거른다.
  const items = (query.data?.items ?? []).filter(({ name }) => name.includes(needle));
  return <div className="category-picker">
    <input className="category-filter" type="search" placeholder="카테고리 찾기" aria-label="카테고리 찾기"
      value={filter} onChange={(event) => setFilter(event.target.value)} />
    {query.isError
      ? <QueryError error={query.error} retry={() => void query.refetch()} />
      : query.data && <>
        {items.length > 0
          ? <div className="category-options">
            {items.map(({ id, name }) => {
              const picked = chosen.some((category) => category.id === id);
              return <button type="button" key={id} aria-pressed={picked}
                className={"pill category-pill category-option" + (picked ? " filled" : "")}
                onClick={() => toggle({ id, name })}>{name}</button>;
            })}
          </div>
          : <p className="muted">맞는 카테고리가 없다</p>}
        <p className="picker-hint">고른 것은 채워서 보인다. 고르지 않으면 에이전트가 부여한다</p>
      </>}
  </div>;
}

function FailedLine({ row, error, retry, dismiss }: {
  row: FailedRow;
  error: boolean;
  retry: () => void;
  dismiss: () => void;
}) {
  return <div className="intake-failed">
    <div className="intake-failed-text">
      <p>
        <span className="intake-surface" lang="ja">{row.surface}</span>
        {row.reading && row.reading !== row.surface && <span className="intake-reading" lang="ja">{row.reading}</span>}
      </p>
      <p className="intake-reason">{row.reason}</p>
      {error && <p className="intake-reason">하지 못했다</p>}
    </div>
    {row.can_retry && <button type="button" className="solid-button" onClick={retry}>다시 시도</button>}
    <button type="button" className={row.can_retry ? "plain-button" : "solid-button"} onClick={dismiss}>닫기</button>
  </div>;
}

function AddWordDialog({ draft, setDraft, status, misses, close }: {
  draft: Draft;
  setDraft: (draft: Draft) => void;
  status: IntakeStatus | undefined;
  misses: number;
  close: () => void;
}) {
  const nav = useNav();
  const client = useQueryClient();
  const [notice, setNotice] = useState(NONE);
  const [problem, setProblem] = useState<"invalid" | "send" | null>(null);
  const [skipped, setSkipped] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [picking, setPicking] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [rowErrors, setRowErrors] = useState<Record<number, boolean>>({});
  const latest = useRef(draft);
  latest.current = draft;

  // 창이 열릴 때 진행 상태를 받는다.
  useEffect(() => {
    void client.invalidateQueries({ queryKey: intakeKey });
  }, [client]);

  const surface = draft.text.trim();
  const choosing = notice.kind === "choose_reading" ? notice : null;
  // 사전에 없거나 이미 있으면 글자를 고치기 전에는 다시 보내도 같은 답이다.
  const answered = notice.kind === "not_in_dict" || notice.kind === "exists";
  const canSend = surface !== "" && !pending && !answered && (!choosing || choosing.picked.length > 0);

  async function send(extra: Pick<RegisterBody, "readings" | "force"> = {}) {
    if (!surface || pending) return;
    if (!isJapanese(surface)) {
      setProblem("invalid");
      return;
    }
    const body: RegisterBody = { surface, categories: draft.categories.map(({ id }) => id), ...extra };
    setPending(true);
    setProblem(null);
    setSkipped(null);
    try {
      const result = await fetchApi<RegisterResult>("/intake", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      // 답을 기다리는 사이에 글자를 고쳤으면 그 답은 지금 적힌 글자의 것이 아니다.
      const same = latest.current.text.trim() === surface;
      if (result.result === "queued") {
        void client.invalidateQueries({ queryKey: intakeKey });
        if (!same) return;
        setDraft({ ...latest.current, text: "", categories: [] });
        setNotice(NONE);
        setSkipped(skippedNote(result.skipped));
        wordInput?.focus();
      } else if (!same) {
        return;
      } else if (result.result === "choose_reading") {
        setNotice({ kind: "choose_reading", candidates: result.candidates, picked: preselect(result.candidates) });
      } else if (result.result === "exists") {
        setNotice({ kind: "exists", word: result.word });
      } else {
        setNotice({ kind: "not_in_dict" });
      }
    } catch {
      setProblem("send");
    } finally {
      setPending(false);
    }
  }

  const submit = () => {
    if (canSend) void send(choosing ? { readings: choosing.picked } : {});
  };

  function toggleReading(reading: string) {
    if (!choosing) return;
    // 고른 순서가 아니라 사전의 순서대로 보낸다.
    const picked = choosing.candidates.map((candidate) => candidate.reading).filter((item) =>
      item === reading ? !choosing.picked.includes(item) : choosing.picked.includes(item));
    setNotice({ ...choosing, picked });
  }

  function toggleCategory(category: Chosen) {
    const has = draft.categories.some(({ id }) => id === category.id);
    setDraft({
      ...draft,
      categories: has ? draft.categories.filter(({ id }) => id !== category.id) : [...draft.categories, category],
    });
  }

  function openWord(id: number, label: string) {
    close();
    nav.openFromPicker("추가", { kind: "word", key: id, label });
  }

  async function act(id: number, path: string, method: "POST" | "DELETE") {
    setRowErrors((errors) => ({ ...errors, [id]: false }));
    try {
      await fetchApi<unknown>(path, { method });
      void client.invalidateQueries({ queryKey: intakeKey });
      // 닫으면 그 단어의 "처리 중"이 풀린다.
      void client.invalidateQueries({ queryKey: ["words"] });
    } catch {
      setRowErrors((errors) => ({ ...errors, [id]: true }));
      // 다른 기기에서 이미 처리한 줄일 수 있다. 지금의 상태를 다시 받는다.
      void client.invalidateQueries({ queryKey: intakeKey });
    }
  }

  const hint = problem === "invalid" ? "일본어 표기로 적는다"
    : problem === "send" ? "등록하지 못했다. 다시 눌러 주세요"
    : choosing ? "사전에 읽기가 여럿 있다"
    : notice.kind === "not_in_dict" ? "사전에서 찾지 못했다"
    : notice.kind === "exists" ? "이미 단어장에 있다"
    : skipped ?? BEFORE;
  const categoryField = <>
    <div className="add-word-categories">
      <span className="categories-label">카테고리</span>
      {draft.categories.map((category) => <span key={category.id} className="pill category-pill filled chosen-category">
        {category.name}
        <button type="button" aria-label={category.name + " 빼기"} onClick={() => toggleCategory(category)}>×</button>
      </span>)}
      <button type="button" className={"pick-category" + (picking ? " open" : "")} aria-expanded={picking}
        onClick={() => setPicking(!picking)}>＋ 고르기</button>
      {draft.categories.length === 0 && <span className="categories-hint">
        {draft.mode === "expression" ? "비워도 된다. 표현 목록에서 분류 없음에 든다" : "비워도 된다. 에이전트가 부여한다"}
      </span>}
    </div>
    {picking && <CategoryPicker chosen={draft.categories} toggle={toggleCategory} />}
  </>;
  const existsNotice = (word: WordCell, go: () => void) => <div className="add-word-notice exists-notice">
    <div>
      <p className="notice-title">{draft.mode === "expression" ? "이미 있는 표현이다" : "이미 있는 단어다"}. 새로 넣지 않는다</p>
      <p className="exists-word">
        <span className="intake-surface" lang="ja">{word.surface}</span>
        <span className="intake-reading" lang="ja">{word.readings.map(({ reading }) => reading).join("・")}</span>
        <span>{word.glosses.join(", ")}</span>
      </p>
    </div>
    {word.readings.length > 0 && <button type="button" className="solid-button" onClick={go}>보러 가기</button>}
  </div>;
  const [first, ...rest] = status?.active ?? [];
  const pausedUntil = status?.paused_until ?? null;
  const done = status?.recent_done ?? [];
  const failed = status?.failed ?? [];

  return <div className="overlay add-word-overlay">
    <button type="button" className="scrim" aria-label="단어 추가 닫기" onClick={close} />
    <section className={"add-word" + (draft.mode === "expression" ? " expression-mode" : "")} role="dialog" aria-modal="true" aria-labelledby="add-word-title">
      <div className="add-word-form">
        <header className="add-word-head">
          <h2 id="add-word-title">{draft.mode === "expression" ? "표현 추가" : "단어 추가"}</h2>
          <button type="button" className="text-button add-word-close" onClick={close}>닫기</button>
        </header>
        <div className="mode-switch" role="group" aria-label="넣을 것">
          {(["word", "expression"] as const).map((mode) => <button type="button" key={mode}
            aria-pressed={draft.mode === mode} onClick={() => {
              if (draft.mode === mode) return;
              flushSync(() => setDraft({ ...draft, mode }));
              if (mode === "word") wordInput?.focus();
              else focusExpression();
            }}>{mode === "word" ? "단어" : "표현"}</button>)}
        </div>
        {draft.mode === "expression"
          ? <ExpressionForm draft={draft.expression} setDraft={(expression) => setDraft({ ...latest.current, expression })}
            reset={() => setDraft({ ...latest.current, expression: emptyExpression, categories: [] })}
            categories={draft.categories.map(({ id }) => id)} categoryField={categoryField} openWord={openWord}
            exists={existsNotice} />
          : <>
        <label className="add-word-label" htmlFor="add-word-input">단어</label>
        <div className="add-word-entry">
          <input id="add-word-input" lang="ja" type="text" autoComplete="off" autoCapitalize="off" autoCorrect="off"
            spellCheck={false} enterKeyHint="done" placeholder="例: 勘案"
            className={"add-word-input" + (notice.kind === "not_in_dict" ? " missing" : "")}
            ref={(element) => { wordInput = element; }} autoFocus
            value={draft.text}
            onChange={(event) => {
              // 글자를 고치면 알림이 사라지고 등록 전으로 돌아간다.
              setDraft({ ...draft, text: event.target.value });
              setNotice(NONE);
              setProblem(null);
            }}
            onKeyDown={(event) => {
              // 변환을 확정하는 확인 키는 등록이 아니다.
              if (event.key !== "Enter" || event.nativeEvent.isComposing || event.keyCode === 229) return;
              event.preventDefault();
              submit();
            }} />
          <button type="button" className="add-word-submit" disabled={!canSend} onClick={submit}>
            {choosing ? `${choosing.picked.length}개 등록` : "등록"}
          </button>
        </div>
        <p className="add-word-hint" role="status">{hint}</p>

        {choosing && <div className="add-word-notice readings-notice">
          <p className="notice-title">
            읽기가 {COUNT_WORDS[choosing.candidates.length] ?? choosing.candidates.length + "개"}이다. 넣을 읽기를 고른다
          </p>
          <div className="reading-options">
            {choosing.candidates.map(({ reading, common }) => {
              const picked = choosing.picked.includes(reading);
              return <button type="button" key={reading} aria-pressed={picked}
                className={"reading-option" + (picked ? " picked" : "")} onClick={() => toggleReading(reading)}>
                <span lang="ja">{reading}</span>
                {common && <span className="reading-common">흔히 쓰임</span>}
              </button>;
            })}
          </div>
          <p className="notice-foot">사전이 흔히 쓰인다고 표시한 읽기를 먼저 골라 둔다</p>
        </div>}

        {notice.kind === "not_in_dict" && <div className="add-word-notice missing-notice">
          <div>
            <p className="notice-title">사전에 없는 단어다</p>
            <p>표기를 고쳐서 다시 넣는다</p>
            <p>사전에 없는 표현이면 그래도 등록한다. 에이전트가 웹에서 확인해 넣는다</p>
          </div>
          <button type="button" className="plain-button" disabled={pending} onClick={() => void send({ force: true })}>
            그래도 등록
          </button>
        </div>}

        {notice.kind === "exists" && existsNotice(notice.word, () => openWord(notice.word.readings[0].id, notice.word.surface))}

        {categoryField}
          </>}
      </div>


      <div className="add-word-progress">
        <h3>
          {progressTitle(status)}
          {misses >= MISS_LIMIT && <span className="progress-missing"> · 상태를 받지 못하고 있다</span>}
        </h3>
        {failed.map((row) => <FailedLine key={row.id} row={row} error={!!rowErrors[row.id]}
          retry={() => void act(row.id, `/intake/${row.id}/retry`, "POST")}
          dismiss={() => void act(row.id, `/intake/${row.id}`, "DELETE")} />)}
        {first && <ProgressLine row={first} pausedUntil={pausedUntil}>
          {rest.length > 0 && (expanded
            ? <button type="button" className="rest-toggle" onClick={() => setExpanded(false)}>
              <span className="rest-count">{rest.length}</span>접기
            </button>
            : <button type="button" className="rest-toggle" aria-label={`나머지 ${rest.length}개 펼치기`}
              onClick={() => setExpanded(true)}>
              <PulseCount count={rest.length} still={!!pausedUntil} />
            </button>)}
        </ProgressLine>}
        {expanded && rest.map((row) => <ProgressLine key={row.id} row={row} pausedUntil={pausedUntil} />)}
        {!first && failed.length === 0 && <p className="progress-empty">진행 중인 단어가 없다</p>}

        {done.length > 0 && <>
          <h3>방금 넣은 단어</h3>
          {done.map((row) => <button type="button" key={row.id} className="intake-done"
            onClick={() => openWord(row.word_id, row.surface)}>
            <span className="intake-surface" lang="ja">{row.surface}</span>
            {row.reading && row.reading !== row.surface && <span className="intake-reading" lang="ja">{row.reading}</span>}
            <span className="intake-glosses">{row.glosses.join(", ")}</span>
            {row.agent_glosses && <span className="small-tag">에이전트가 쓴 뜻</span>}
          </button>)}
        </>}
      </div>
    </section>
  </div>;
}
