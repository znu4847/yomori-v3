// 공개 실습의 갈래 고르기: 메뉴 맨 위의 "데모 / 내 단어장". 관문이 없으면(관리자의 8790) 보이지 않는다.
// 내 단어장을 처음 고르면 안내(노트가 가는 곳, 실습 노트 안내)를 한 번 보이고 "시작"을 받은 뒤 id를 발급한다.
// 명세 "v3 개요"의 "공개 실습"
import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { ApiError } from "../api/fetch";
import { chooseSpace, fetchPractice, fetchSpace, insertPractice, startMine } from "../api/gateway";
import type { Practice, Space } from "../api/gateway";
import { MenuLabel } from "./Menu";

type Dialog = "start" | "practice";

function message(error: unknown): string {
  return error instanceof ApiError ? error.message : "하지 못했다. 잠시 뒤에 다시 한다";
}

// 쪽을 바꾸면 화면을 처음부터 다시 받는다(화면 기억도 그쪽의 것으로)
function reload(path = "/") {
  window.location.assign(path);
}

export function SpaceEntries({ close }: { close: () => void }) {
  const state = useQuery({ queryKey: ["gw", "space"], queryFn: ({ signal }) => fetchSpace(signal), staleTime: Infinity });
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  if (!state.data) return null;
  const { space, has_mine: hasMine, start } = state.data;
  const mineClosed = !hasMine && !start;

  const go = (next: Space) => {
    if (next === space) return close();
    if (next === "mine" && !hasMine) {
      if (start) setDialog("start");
      return;
    }
    setFailed(null);
    chooseSpace(next).then(() => reload(), (error) => setFailed(message(error)));
  };

  return <>
    <div className="space-switch" role="group" aria-label="단어장 고르기">
      <button type="button" className="menu-entry" aria-current={space === "demo" || undefined} onClick={() => go("demo")}>
        <MenuLabel name="데모" hint="읽기 전용" />
      </button>
      <button type="button" className="menu-entry" aria-current={space === "mine" || undefined}
        aria-disabled={mineClosed || undefined} onClick={() => go("mine")}>
        <MenuLabel name="내 단어장" hint={mineClosed ? "준비 중" : hasMine ? undefined : "처음이면 안내"} />
      </button>
      {space === "mine" && <button type="button" className="menu-entry" onClick={() => setDialog("practice")}>
        <MenuLabel name="연습 노트" hint="골라 넣기" />
      </button>}
    </div>
    {failed && <p className="space-error" role="alert">{failed}</p>}
    <hr />
    {dialog && <PracticeDialog kind={dialog} close={() => setDialog(null)} />}
  </>;
}

function PracticeDialog({ kind, close }: { kind: Dialog; close: () => void }) {
  const titleId = useId();
  const practice = useQuery({ queryKey: ["gw", "practice"], queryFn: ({ signal }) => fetchPractice(signal), staleTime: Infinity });
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  // 같은 창에서 두 번 눌러도 넣기는 하나다(관문과 인스턴스가 같은 키에 처음 것을 돌려준다)
  const [requestKey] = useState(() => globalThis.crypto?.randomUUID?.() ?? String(Math.random()).slice(2));

  const run = (work: () => Promise<unknown>) => {
    setBusy(true);
    setFailed(null);
    work().catch((error) => {
      setFailed(message(error));
      setBusy(false);
    });
  };
  const begin = () => run(() => startMine().then(() => reload()));
  const insert = (index: number) => run(() => insertPractice(index, `${requestKey}-${index}`).then(({ id }) =>
    reload(id === null ? "/?view=admin" : `/?view=admin&item=import&run=${id}`)));

  return <div className="overlay confirm-overlay space-overlay">
    <button type="button" className="scrim" aria-label="닫기" onClick={close} />
    <section className="space-dialog" role="dialog" aria-modal="true" aria-labelledby={titleId}>
      <h2 id={titleId}>{kind === "start" ? "내 단어장 시작" : "연습 노트"}</h2>
      <div className="space-dialog-body">
        {practice.isPending && <p className="space-muted">안내를 받는 중</p>}
        {practice.isError && <p className="space-error" role="alert">{message(practice.error)}</p>}
        {practice.data && (kind === "start"
          ? <StartText practice={practice.data} />
          : <NoteList practice={practice.data} busy={busy} insert={insert} />)}
        {failed && <p className="space-error" role="alert">{failed}</p>}
      </div>
      <div className="space-dialog-actions">
        <button type="button" onClick={close}>{kind === "start" ? "취소" : "닫기"}</button>
        {kind === "start" && <button type="button" className="space-primary" disabled={busy || !practice.data}
          onClick={begin}>{busy ? "시작하는 중" : "시작"}</button>}
      </div>
    </section>
  </div>;
}

// 관문이 안내 문서에서 만든 글(이스케이프한 HTML, http(s) 고리만 남긴다)
function Guide({ html }: { html: string }) {
  if (!html) return null;
  return <section className="space-guide" aria-label="실습 노트 안내" dangerouslySetInnerHTML={{ __html: html }} />;
}

function StartText({ practice }: { practice: Practice }) {
  return <>
    <p>{practice.seed
      ? "기본 한자 몇 자와 그 쉬운 단어로 된 시드 단어장에서 시작한다. 연습 노트를 넣으면 그 한자에 새 단어가 붙고, 에이전트가 검사하고 잇고 예문을 붙이는 흐름이 보인다."
      : "빈 단어장에서 시작한다. 노트를 넣으면 에이전트가 검사하고 잇고 예문을 붙이는 흐름이 보인다."}</p>
    <p className="space-notice"><strong>시작 전에</strong> {practice.notice}</p>
    <p className="space-muted">{practice.limits}</p>
    <p className="space-muted">이 브라우저의 쿠키로 내 단어장을 알아본다. 쿠키를 지우거나 다른 브라우저로 오면 이 단어장으로 돌아올 수 없다.</p>
    <Guide html={practice.guide_html} />
  </>;
}

function NoteList({ practice, busy, insert }: { practice: Practice; busy: boolean; insert: (index: number) => void }) {
  if (practice.notes.length === 0) return <p className="space-muted">고를 수 있는 연습 노트가 없다. 관리의 노트 넣기에서 직접 넣는다.</p>;
  return <>
    <p>노트 하나를 골라 넣는다. 넣은 뒤 관리 화면에서 에이전트가 부르는 도구와 그 입력·출력을 본다.</p>
    <ul className="space-notes">
      {practice.notes.map((note) => <li key={note.index}>
        <button type="button" className={note.first ? "space-primary" : undefined} disabled={busy}
          onClick={() => insert(note.index)}>{note.name} 넣기</button>
        {note.first && <strong className="space-first">먼저 이것부터</strong>}
        <details><summary>{note.name} 내용</summary><pre lang="ja">{note.text}</pre></details>
      </li>)}
    </ul>
    <Guide html={practice.guide_html} />
    <p className="space-muted">{practice.limits}</p>
  </>;
}
