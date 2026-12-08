import { useState } from "react";
import type { FormEvent } from "react";
import { ApiError } from "../api/fetch";
import { fixRows, fixTarget, useApplyFix, useConfirmFix } from "../api/fixes";
import type { Fix, FixRow } from "../api/fixes";
import { grammarUrl, openGrammar } from "../state/view";
import { JapaneseText } from "./JapaneseText";
import "../styles/review.css";

function messageOf(error: Error) {
  return error instanceof ApiError ? error.message : "하지 못했다";
}

function targetLabel(fix: Fix) {
  if (fix.word) return `${fix.word.surface} ${fix.word.reading}`;
  return fix.grammar?.pattern ?? fix.grammar_note?.title ?? fix.kanji?.char ?? "";
}

// 문형과 문법 노트의 줄은 문법 페이지의 그 문형(노트)으로 간다(39).
function grammarTarget(fix: Fix) {
  return fix.grammar ? { note: fix.grammar.note_id, item: fix.grammar.id } : { note: fix.grammar_note?.id };
}

// 새 탭이나 길게 눌러 열어도 "돌아가기"가 이 틀로 오게 `from`을 싣는다. 화면 시험(브라우저 밖)에서는 구체로 본다.
function grammarHref(fix: Fix) {
  const here = typeof window === "undefined" ? "http://localhost/" : window.location.href;
  return grammarUrl(here, grammarTarget(fix));
}

// 목록의 줄 머리. 단어는 표기와 읽기, 문형은 문형과 그 문형이 든 노트와 테마, 노트는 제목이다.
function Target({ fix }: { fix: Fix }) {
  if (fix.word) return <><span className="fix-surface">{fix.word.surface}</span>
    <span className="fix-reading">{fix.word.reading}</span></>;
  if (fix.grammar) return <><span className="fix-surface" lang="ja">{fix.grammar.pattern}</span>
    <span className="fix-source">{fix.grammar.note} · {fix.grammar.theme}</span></>;
  if (fix.grammar_note) return <span className="fix-surface fix-note">{fix.grammar_note.title}</span>;
  return <span className="fix-surface">{fix.kanji?.char ?? ""}</span>;
}

// 후보 한 줄. 지금 값, 제안 값을 적는 칸, "고침"과 "맞음"이다. 값을 고칠 수 없는 후보(줄 옮기기 등)는 "맞음"만 있다.
// 띠(단어 상세, 한자 상세)와 확인 목록이 함께 쓴다.
export function FixLine({ row, onOpen, listed = false, selected = false }: {
  row: FixRow;
  // 목록에서는 줄의 단어를 눌러 상세를 연다. 띠에서는 주지 않는다.
  onOpen?: (fix: Fix) => void;
  // 목록의 줄이다. 문형과 문법 노트는 상세가 아니라 문법 페이지로 간다. 무엇의 후보인지 줄 머리에 적는다.
  listed?: boolean;
  selected?: boolean;
}) {
  const { fix, reasons, suggestion } = row;
  const apply = useApplyFix();
  const confirm = useConfirmFix();
  const [value, setValue] = useState(suggestion);
  const busy = apply.isPending || confirm.isPending;
  const cleaned = value.trim().split(/\s+/).join(" ");
  const japanese = fix.field === "읽기" || fix.field === "표기" || fix.field === "문형";
  const grammar = fix.kind === "grammar" || fix.kind === "grammar_note";
  const label = targetLabel(fix);
  const error = apply.error ?? confirm.error;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!cleaned || busy) return;
    confirm.reset();
    apply.mutate({ id: fix.id, value: cleaned, wordId: fix.word?.id });
  }

  return <li className={"fix-line" + (selected ? " selected" : "")} data-fix={fix.id}>
    {onOpen ? <button type="button" className="fix-target" lang="ja" aria-current={selected || undefined}
      onClick={() => onOpen(fix)}><Target fix={fix} /></button>
      : listed && grammar && <a className="fix-target" href={grammarHref(fix)}
        onClick={(event) => {
          // 어느 틀에서 왔는지를 실어 "돌아가기"가 이 틀로 오게 한다.
          event.preventDefault();
          openGrammar(grammarTarget(fix));
        }}><Target fix={fix} /></a>}
    <form className="fix-body" onSubmit={submit}>
      <div className="fix-values">
        <span className="fix-field">{fix.field}</span>
        {fix.fixable
          ? <>
              <span className="fix-current" lang={japanese ? "ja" : undefined}>
                {fix.current || <span className="muted">없음</span>}
              </span>
              <span className="fix-arrow" aria-hidden="true">→</span>
              <input type="text" className="fix-input" lang={japanese ? "ja" : undefined}
                aria-label={`${label}의 ${fix.field}을 고칠 값`} placeholder="고칠 값"
                autoCapitalize="none" autoCorrect="off" autoComplete="off" spellCheck={false} enterKeyHint="done"
                value={value} disabled={busy}
                onChange={(event) => { setValue(event.target.value); apply.reset(); confirm.reset(); }} />
            </>
          : grammar
            // 문형으로 읽지 못한 줄, 한 줄에 든 두 문형, 빠진 제목은 값 하나를 고쳐서 될 일이 아니다.
            ? <span className="fix-current">{fix.current && <><span lang="ja">{fix.current}</span>{" · "}</>}
                <span className="muted">노트에서 직접 고친다</span></span>
            : fix.field === "줄" && <span className="fix-current">{fix.current} → {fix.suggestion}
                <span className="muted"> · 노트에서 줄을 옮긴다</span></span>}
      </div>
      <ul className="fix-reasons">
        {reasons.map((reason) => <li key={reason}><JapaneseText text={reason} /></li>)}
      </ul>
      {error && <p className="fix-error" role="alert">{messageOf(error)}</p>}
      <div className="fix-actions">
        {fix.fixable && <button type="submit" className="review-confirm" aria-label={`${label}의 ${fix.field} 고침`}
          disabled={busy || !cleaned || cleaned === (fix.current ?? "")}><span>고침</span></button>}
        <button type="button" className="review-confirm" aria-label={`${label}의 ${fix.field} 맞음`} disabled={busy}
          onClick={() => { apply.reset(); confirm.mutate(fix.id); }}><span>맞음</span></button>
      </div>
    </form>
  </li>;
}

// 확인 필요 띠. 단어 상세와 한자 상세가 함께 쓴다. 후보마다 한 줄이다.
export function ReviewBand({ fixes }: { fixes: Fix[] }) {
  const rows = fixRows(fixes);
  return <section className="review-area" aria-label="확인 필요">
    <div className="review-band">
      <p className="review-heading"><span className="review-dot" aria-hidden="true" />확인 필요 {rows.length}</p>
      <ul className="fix-lines">
        {rows.map((row) => <FixLine key={fixTarget(row.fix) + row.fix.id} row={row} />)}
      </ul>
    </div>
  </section>;
}
