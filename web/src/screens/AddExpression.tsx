// 단어 추가 창의 "표현". 칸은 표현 노트의 블록과 같다. specs/screens/add-word.md의 "표현"을 따른다.
import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import type { KeyboardEvent, ReactNode } from "react";
import { ApiError, fetchApi } from "../api/fetch";
import type { WordCell } from "../api/types";
import { canSendExpression, emptyExpression, expressionBody, intakeKey } from "../state/intake";
import type { ExpressionDraft, ExpressionExample, ExpressionResult, ReadingCandidate } from "../state/intake";
import { expressionListKey } from "./ExpressionList";

type Notice =
  | { kind: "none" }
  | { kind: "choose_reading"; candidates: ReadingCandidate[] }
  | { kind: "need_reading" }
  | { kind: "exists"; word: WordCell };

const NONE: Notice = { kind: "none" };
const BEFORE = "뜻은 적은 대로 넣는다. 노트에는 적지 않는다. 등록해도 창은 닫히지 않는다";

let surfaceInput: HTMLInputElement | null = null;
let readingInput: HTMLInputElement | null = null;

// 창을 열 때 커서를 둔다. 표현으로 바꿔 둔 창이면 표제다.
export function focusExpression() {
  surfaceInput?.focus();
}

const japaneseProps = {
  lang: "ja", type: "text", autoComplete: "off", autoCapitalize: "off", autoCorrect: "off", spellCheck: false,
} as const;

export function ExpressionForm({ draft, setDraft, reset, categories, categoryField, openWord, exists }: {
  draft: ExpressionDraft;
  setDraft: (draft: ExpressionDraft) => void;
  // 넣은 뒤에 칸과 고른 카테고리를 비운다(단어와 같다).
  reset: () => void;
  categories: number[];
  categoryField: ReactNode;
  openWord: (id: number, label: string) => void;
  // 이미 있을 때 보이는 칸. 단어의 것과 같다.
  exists: (word: WordCell, go: () => void) => ReactNode;
}) {
  const client = useQueryClient();
  const [notice, setNotice] = useState<Notice>(NONE);
  const [problem, setProblem] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const latest = useRef(draft);
  latest.current = draft;

  const canSend = canSendExpression(draft) && !pending && notice.kind !== "exists";

  function edit(change: Partial<ExpressionDraft>) {
    // 고치면 알림이 사라지고 등록 전으로 돌아간다.
    setDraft({ ...latest.current, ...change });
    setNotice(NONE);
    setProblem(null);
    setDone(null);
  }

  function editExample(index: number, change: Partial<ExpressionExample>) {
    edit({ examples: latest.current.examples.map((row, at) => (at === index ? { ...row, ...change } : row)) });
  }

  async function send() {
    if (!canSend) return;
    const sent = draft;
    const body = expressionBody(sent, categories);
    setPending(true);
    setProblem(null);
    setDone(null);
    try {
      const result = await fetchApi<ExpressionResult>("/intake/expression", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      // 답을 기다리는 사이에 칸을 고쳤으면 그 답은 지금 적힌 것의 것이 아니다.
      const same = latest.current === sent;
      if (result.result === "queued") {
        void client.invalidateQueries({ queryKey: intakeKey });
        void client.invalidateQueries({ queryKey: expressionListKey });
        if (!same) return;
        reset();
        setNotice(NONE);
        // 서버가 맞춘 표기(물결은 〜)로 알린다.
        setDone(`${result.items[0]?.surface ?? body.surface}를 넣었다. 이어서 적는다`);
        surfaceInput?.focus();
      } else if (!same) {
        return;
      } else if (result.result === "choose_reading") {
        setNotice({ kind: "choose_reading", candidates: result.candidates });
      } else if (result.result === "need_reading") {
        setNotice({ kind: "need_reading" });
        readingInput?.focus();
      } else {
        setNotice({ kind: "exists", word: result.word });
      }
    } catch (error) {
      // 형식이 틀렸으면 서버의 까닭을 그대로 보인다.
      setProblem(error instanceof ApiError && error.status === 400 ? error.message : "등록하지 못했다. 다시 눌러 주세요");
    } finally {
      setPending(false);
    }
  }

  const hint = problem
    ?? (notice.kind === "choose_reading" ? "사전에 읽기가 여럿 있다. 하나를 고르고 등록한다"
      : notice.kind === "need_reading" ? "사전에 없는 표현이다. 읽기를 적는다"
      : notice.kind === "exists" ? "이미 단어장에 있다"
      : done ?? BEFORE);

  // 확인 키는 다음 칸으로 간다. 마지막 칸(비슷한 것)에서는 등록이다. 변환을 확정하는 확인 키는 넘긴다.
  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key !== "Enter" || event.nativeEvent.isComposing || event.keyCode === 229) return;
    const target = event.target;
    if (!(target instanceof HTMLInputElement) || !target.closest(".expression-field")) return;
    event.preventDefault();
    if (target.id === "expression-similar") return void send();
    const fields = [...event.currentTarget.querySelectorAll<HTMLInputElement>(".expression-field input")];
    fields[fields.indexOf(target) + 1]?.focus();
  }

  return <div className="expression-form" onKeyDown={onKeyDown}>
    <div className="expression-field">
      <label htmlFor="expression-surface">표제</label>
      <input id="expression-surface" {...japaneseProps} className="expression-input expression-surface"
        enterKeyHint="next" placeholder="例: 〜ざるを得ない" ref={(element) => { surfaceInput = element; }}
        value={draft.surface} onChange={(event) => edit({ surface: event.target.value })} />
      <p className="field-hint">빈자리는 〜로 적는다. ~로 적어도 된다</p>
    </div>
    <div className="expression-field">
      <label htmlFor="expression-reading">읽기</label>
      <input id="expression-reading" {...japaneseProps} enterKeyHint="next" placeholder="ざるをえない"
        className={"expression-input" + (notice.kind === "need_reading" ? " missing" : "")}
        ref={(element) => { readingInput = element; }}
        value={draft.reading} onChange={(event) => edit({ reading: event.target.value })} />
      <p className="field-hint">가나만인 표현과 사전에 있는 표현은 비워도 된다</p>
      {notice.kind === "choose_reading" && <div className="reading-options expression-readings">
        {notice.candidates.map(({ reading, common }) => <button type="button" key={reading} className="reading-option"
          onClick={() => { edit({ reading }); readingInput?.focus(); }}>
          <span lang="ja">{reading}</span>
          {common && <span className="reading-common">흔히 쓰임</span>}
        </button>)}
      </div>}
    </div>
    <div className="expression-field">
      <label htmlFor="expression-glosses">뜻</label>
      <input id="expression-glosses" type="text" autoComplete="off" enterKeyHint="next" className="expression-input"
        placeholder="하지 않을 수 없다, 해야만 한다"
        value={draft.glosses} onChange={(event) => edit({ glosses: event.target.value })} />
      <p className="field-hint">쉼표로 나눈다</p>
    </div>
    <div className="expression-field">
      <label htmlFor="expression-pattern">붙는 꼴</label>
      <input id="expression-pattern" type="text" autoComplete="off" enterKeyHint="next" className="expression-input"
        placeholder="동사 ない형 (する → せざる)"
        value={draft.pattern} onChange={(event) => edit({ pattern: event.target.value })} />
    </div>
    <fieldset className="expression-field expression-examples">
      <legend>예문</legend>
      {draft.examples.map((row, index) => <div className="example-row" key={index}>
        <input {...japaneseProps} className="expression-input" aria-label={`예문 ${index + 1}의 일본어`}
          placeholder="雨なので、中止せざるを得ない。" enterKeyHint="next"
          value={row.sentence} onChange={(event) => editExample(index, { sentence: event.target.value })} />
        <input type="text" autoComplete="off" className="expression-input" aria-label={`예문 ${index + 1}의 한국어`}
          placeholder="비가 와서 중지하지 않을 수 없다." enterKeyHint="next"
          value={row.korean} onChange={(event) => editExample(index, { korean: event.target.value })} />
        <button type="button" className="example-remove" aria-label={`예문 ${index + 1} 빼기`}
          disabled={draft.examples.length === 1 && !row.sentence && !row.korean}
          onClick={() => {
            const rest = draft.examples.filter((_, at) => at !== index);
            edit({ examples: rest.length ? rest : emptyExpression.examples });
          }}>×</button>
      </div>)}
      <button type="button" className="pick-category add-example"
        onClick={() => edit({ examples: [...draft.examples, { sentence: "", korean: "" }] })}>＋ 예문</button>
    </fieldset>
    <div className="expression-field">
      <label htmlFor="expression-similar">비슷한 것</label>
      <input id="expression-similar" {...japaneseProps} enterKeyHint="done" className="expression-input"
        placeholder="〜ないわけにはいかない, 〜しかない"
        value={draft.similar} onChange={(event) => edit({ similar: event.target.value })} />
      <p className="field-hint">쉼표로 나눈다. 단어장에 있는 것은 유의어로 잇는다</p>
    </div>
    {categoryField}
    <div className="expression-send">
      <p className={"add-word-hint" + (problem ? " problem" : "")} role="status">{hint}</p>
      <button type="button" className="add-word-submit" disabled={!canSend} onClick={() => void send()}>등록</button>
    </div>
    {notice.kind === "exists" && exists(notice.word, () => {
      const first = notice.word.readings[0];
      if (first) openWord(first.id, notice.word.surface);
    })}
  </div>;
}
