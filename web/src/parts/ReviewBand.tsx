import { useState } from "react";
import type { FormEvent } from "react";
import { ApiError } from "../api/fetch";
import { fixRows, fixTarget, useApplyFix, useConfirmFix } from "../api/fixes";
import type { Fix, FixRow } from "../api/fixes";
import { useReadOnly } from "../state/readOnly";
import { JapaneseText } from "./JapaneseText";
import "../styles/review.css";

function messageOf(error: Error) {
  return error instanceof ApiError ? error.message : "하지 못했습니다";
}

function targetLabel(fix: Fix) {
  if (fix.word) return `${fix.word.surface} ${fix.word.reading}`;
  return fix.kanji?.char ?? "";
}

// 목록의 줄 머리. 단어는 표기와 읽기, 한자는 그 글자다.
function Target({ fix }: { fix: Fix }) {
  if (fix.word) return <><span className="fix-surface">{fix.word.surface}</span>
    <span className="fix-reading">{fix.word.reading}</span></>;
  return <span className="fix-surface">{fix.kanji?.char ?? ""}</span>;
}

// 후보 한 줄. 지금 값, 제안 값을 적는 칸, "고침"과 "맞음"이다. 값을 고칠 수 없는 후보(줄 옮기기 등)는 "맞음"만 있다.
// 띠(단어 상세, 한자 상세)와 확인 목록이 함께 쓴다.
export function FixLine({ row, onOpen, selected = false }: {
  row: FixRow;
  // 목록에서는 줄의 단어를 눌러 상세를 연다. 띠에서는 주지 않는다.
  onOpen?: (fix: Fix) => void;
  selected?: boolean;
}) {
  const { fix, reasons, suggestion } = row;
  const readOnly = useReadOnly();
  const apply = useApplyFix();
  const confirm = useConfirmFix();
  const [value, setValue] = useState(suggestion);
  const busy = apply.isPending || confirm.isPending;
  const cleaned = value.trim().split(/\s+/).join(" ");
  const japanese = fix.field === "읽기" || fix.field === "표기";
  const label = targetLabel(fix);
  const error = apply.error ?? confirm.error;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!cleaned || busy) return;
    confirm.reset();
    apply.mutate({ id: fix.id, value: cleaned, wordId: fix.word?.id });
  }

  return <li className={"fix-line" + (selected ? " selected" : "")} data-fix={fix.id}>
    {onOpen && <button type="button" className="fix-target" lang="ja" aria-current={selected || undefined}
      onClick={() => onOpen(fix)}><Target fix={fix} /></button>}
    <form className="fix-body" onSubmit={submit}>
      <div className="fix-values">
        <span className="fix-field">{fix.field}</span>
        {fix.fixable && readOnly
          // 공개 데모: 고칠 값을 적는 칸 대신 제안을 글로 보인다
          ? <span className="fix-current" lang={japanese ? "ja" : undefined}>
              {fix.current || <span className="muted">없음</span>}
              <span className="fix-arrow" aria-hidden="true"> → </span>{suggestion || <span className="muted">없음</span>}
            </span>
          : fix.fixable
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
          : fix.field === "줄" && <span className="fix-current">{fix.current} → {fix.suggestion}
                <span className="muted"> · 노트에서 줄을 옮겨야 합니다</span></span>}
      </div>
      <ul className="fix-reasons">
        {reasons.map((reason) => <li key={reason}><JapaneseText text={reason} /></li>)}
      </ul>
      {error && <p className="fix-error" role="alert">{messageOf(error)}</p>}
      {!readOnly && <div className="fix-actions">
        {fix.fixable && <button type="submit" className="review-confirm" aria-label={`${label}의 ${fix.field} 고침`}
          disabled={busy || !cleaned || cleaned === (fix.current ?? "")}><span>고침</span></button>}
        <button type="button" className="review-confirm" aria-label={`${label}의 ${fix.field} 맞음`} disabled={busy}
          onClick={() => { apply.reset(); confirm.mutate(fix.id); }}><span>맞음</span></button>
      </div>}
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
