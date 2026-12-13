// 결과 요약 아래의 "확정할 것". 명세 "화면/v3 노트 넣기"의 "넣기에서 확정하기".
// 이 넣기가 만든 고칠 후보, 관련어, 예문을 세 묶음으로 보이고, 묶음의 제목에 남은 수를 적는다.
// - 고칠 후보: 확인 목록의 줄(FixLine)을 그대로 쓴다. 정한 줄은 서버가 더 주지 않아 사라진다
// - 관련어, 예문: "맞음"은 사람이 확정한 것으로 두고(줄은 "확정됨"으로 흐려져 남는다), "지우기"는 그 줄에서 한 번 더 묻는다
// 끝남과 멈춤인 넣기에서만 꽂는다(WorkflowTab). 공개 데모(읽기 전용)에서는 단추가 없다
import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { ApiError } from "../../../api/fetch";
import { useConfirmItem, useToConfirm } from "../../../api/confirm";
import type { ConfirmAction, ConfirmExample, ConfirmRelation, ConfirmTarget, ConfirmWord } from "../../../api/confirm";
import { fixRows } from "../../../api/fixes";
import { QueryError } from "../../../parts/Feedback";
import { FixLine } from "../../../parts/ReviewBand";
import { useReadOnly } from "../../../state/readOnly";
import "../../../styles/admin-confirm.css";

function messageOf(error: Error) {
  return error instanceof ApiError ? error.message : "하지 못했습니다";
}

function wordText(word: ConfirmWord) {
  return `${word.surface} ${word.reading}`;
}

// 줄 오른쪽의 단추. 확정된 줄은 "확정됨"만 적는다. "지우기"를 누르면 그 자리에서 "지우기 · 취소"로 한 번 더 묻는다
function Actions({ runId, target, id, label, confirmed }: {
  runId: number;
  target: ConfirmTarget;
  id: number;
  label: string;
  confirmed: boolean;
}) {
  const readOnly = useReadOnly();
  const mutation = useConfirmItem(runId, target);
  const [asking, setAsking] = useState(false);
  // 누른 단추가 사라지면 초점을 이어 갈 곳: 묻기의 "지우기", 돌아온 "지우기", 확정됨
  const next = useRef<"ask" | "back" | "done" | null>(null);
  const askButton = useRef<HTMLButtonElement>(null);
  const deleteButton = useRef<HTMLButtonElement>(null);
  const doneMark = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const where = next.current;
    next.current = null;
    if (where === "ask") askButton.current?.focus();
    else if (where === "back") deleteButton.current?.focus();
    else if (where === "done") doneMark.current?.focus();
  }, [asking, confirmed]);
  if (confirmed) return <span className="wf-confirm-done" ref={doneMark} tabIndex={-1}>확정됨</span>;
  if (readOnly) return null;
  const send = (action: ConfirmAction) => mutation.mutate({ id, action }, {
    onError: () => { next.current = null; },
    onSettled: () => setAsking(false),
  });
  const busy = mutation.isPending;
  return <div className="wf-confirm-actions">
    {asking
      ? <>
        <button type="button" className="wf-confirm-button danger" ref={askButton} disabled={busy}
          aria-label={`${label} 지우기 확인`} onClick={() => send("delete")}>지우기</button>
        <button type="button" className="wf-confirm-button" disabled={busy} aria-label={`${label} 지우기 취소`}
          onClick={() => { next.current = "back"; setAsking(false); }}>취소</button>
      </>
      : <>
        <button type="button" className="wf-confirm-button" disabled={busy} aria-label={`${label} 맞음`}
          onClick={() => { next.current = "done"; send("confirm"); }}>맞음</button>
        <button type="button" className="wf-confirm-button" ref={deleteButton} disabled={busy} aria-label={`${label} 지우기`}
          onClick={() => { mutation.reset(); next.current = "ask"; setAsking(true); }}>지우기</button>
      </>}
    {mutation.error && <p className="wf-confirm-error" role="alert">{messageOf(mutation.error)}</p>}
  </div>;
}

function Group({ title, left, children, empty }: { title: string; left: number; children: ReactNode; empty: boolean }) {
  return <div className="wf-confirm-group">
    <h4>{title} <span className="wf-confirm-count">{left}</span></h4>
    {empty ? <p className="wf-confirm-empty">확정할 것이 없습니다</p> : children}
  </div>;
}

function RelationRow({ runId, relation }: { runId: number; relation: ConfirmRelation }) {
  const label = `${relation.a.surface} — ${relation.b.surface} ${relation.kind}`;
  return <li className={"wf-confirm-row" + (relation.confirmed ? " confirmed" : "")}>
    <div className="wf-confirm-text">
      <p className="wf-confirm-head"><span lang="ja">{relation.a.surface}</span> — <span lang="ja">{relation.b.surface}</span>
        <span className="wf-confirm-kind"> · {relation.kind}</span></p>
      {relation.note && <p className="wf-confirm-note">{relation.note}</p>}
    </div>
    <Actions runId={runId} target="relations" id={relation.id} label={label} confirmed={relation.confirmed} />
  </li>;
}

function ExampleRow({ runId, example }: { runId: number; example: ConfirmExample }) {
  return <li className={"wf-confirm-row" + (example.confirmed ? " confirmed" : "")}>
    <div className="wf-confirm-text">
      <p className="wf-confirm-sentence" lang="ja">{example.sentence}</p>
      <p className="wf-confirm-reading" lang="ja">{example.reading}</p>
      <p className="wf-confirm-note">{example.korean}</p>
    </div>
    <Actions runId={runId} target="examples" id={example.id} label={`예문 ${example.sentence}`}
      confirmed={example.confirmed} />
  </li>;
}

// 예문은 단어마다 묶는다. 순서는 서버가 준 차례(id 순)에서 단어가 처음 나온 차례다
function byWord(examples: ConfirmExample[]) {
  const groups = new Map<number, { word: ConfirmWord; items: ConfirmExample[] }>();
  for (const example of examples) {
    const group = groups.get(example.word.id) ?? { word: example.word, items: [] };
    group.items.push(example);
    groups.set(example.word.id, group);
  }
  return [...groups.values()];
}

export function ConfirmSection({ runId }: { runId: number }) {
  const query = useToConfirm(runId, true);
  if (query.isPending) return <section className="wf-confirm" aria-label="확정할 것"><h3>확정할 것</h3>
    <p className="wf-confirm-empty">불러오는 중</p></section>;
  if (query.isError && !query.data) return <section className="wf-confirm" aria-label="확정할 것"><h3>확정할 것</h3>
    <QueryError error={query.error} retry={() => void query.refetch()} /></section>;
  const { fixes, relations, examples } = query.data;
  const rows = fixRows(fixes);
  return <section className="wf-confirm" aria-label="확정할 것">
    <h3>확정할 것</h3>
    <Group title="고칠 후보" left={rows.length} empty={rows.length === 0}>
      <ul className="wf-confirm-fixes">
        {rows.map((row) => <li key={row.fix.id} className="wf-confirm-fix">
          <p className="wf-confirm-target" lang="ja">{row.fix.word ? wordText(row.fix.word) : row.fix.kanji?.char}</p>
          <ul className="fix-lines"><FixLine row={row} /></ul>
        </li>)}
      </ul>
    </Group>
    <Group title="관련어" left={relations.filter((item) => !item.confirmed).length} empty={relations.length === 0}>
      <ul className="wf-confirm-rows">
        {relations.map((relation) => <RelationRow key={relation.id} runId={runId} relation={relation} />)}
      </ul>
    </Group>
    <Group title="예문" left={examples.filter((item) => !item.confirmed).length} empty={examples.length === 0}>
      {byWord(examples).map(({ word, items }) => <div key={word.id} className="wf-confirm-word">
        <p className="wf-confirm-target" lang="ja">{wordText(word)}</p>
        <ul className="wf-confirm-rows">
          {items.map((example) => <ExampleRow key={example.id} runId={runId} example={example} />)}
        </ul>
      </div>)}
    </Group>
  </section>;
}
