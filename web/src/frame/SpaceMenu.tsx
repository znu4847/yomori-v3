// 공개 실습의 갈래 고르기: 메뉴 맨 위의 "데모 / 내 단어장". 관문이 없으면(관리자의 8790) 보이지 않는다.
// 내 단어장을 처음 고르면 안내(노트가 가는 곳, 한도, 쿠키)를 한 번 보이고 "시작"을 받은 뒤 id를 발급한다.
// 테스터 샘플은 관리 > 노트 넣기 > 새로 넣기의 "샘플"에서 고른다.
// 명세 "v3 개요"의 "공개 실습"
import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { ApiError } from "../api/fetch";
import { chooseSpace, fetchPractice, fetchSpace, startMine } from "../api/gateway";
import type { Practice, Space } from "../api/gateway";
import { MenuLabel } from "./Menu";

function message(error: unknown): string {
  return error instanceof ApiError ? error.message : "하지 못했습니다. 잠시 뒤에 다시 해 주십시오";
}

// 쪽을 바꾸면 화면을 처음부터 다시 받는다(화면 기억도 그쪽의 것으로)
function reload(path = "/") {
  window.location.assign(path);
}

export function SpaceEntries({ close }: { close: () => void }) {
  const state = useQuery({ queryKey: ["gw", "space"], queryFn: ({ signal }) => fetchSpace(signal), staleTime: Infinity });
  const [dialog, setDialog] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  if (!state.data) return null;
  const { space, has_mine: hasMine, start } = state.data;
  const mineClosed = !hasMine && !start;

  const go = (next: Space) => {
    if (next === space) return close();
    if (next === "mine" && !hasMine) {
      if (start) setDialog(true);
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
    </div>
    {failed && <p className="space-error" role="alert">{failed}</p>}
    <hr />
    {dialog && <StartDialog close={() => setDialog(false)} />}
  </>;
}

function StartDialog({ close }: { close: () => void }) {
  const titleId = useId();
  const practice = useQuery({ queryKey: ["gw", "practice"], queryFn: ({ signal }) => fetchPractice(signal), staleTime: Infinity });
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);

  const begin = () => {
    setBusy(true);
    setFailed(null);
    startMine().then(() => reload(), (error) => {
      setFailed(message(error));
      setBusy(false);
    });
  };

  return <div className="overlay confirm-overlay space-overlay">
    <button type="button" className="scrim" aria-label="닫기" onClick={close} />
    <section className="space-dialog" role="dialog" aria-modal="true" aria-labelledby={titleId}>
      <h2 id={titleId}>내 단어장 시작</h2>
      <div className="space-dialog-body">
        {practice.isPending && <p className="space-muted">안내를 받는 중입니다</p>}
        {practice.isError && <p className="space-error" role="alert">{message(practice.error)}</p>}
        {practice.data && <StartText practice={practice.data} />}
        {failed && <p className="space-error" role="alert">{failed}</p>}
      </div>
      <div className="space-dialog-actions">
        <button type="button" onClick={close}>취소</button>
        <button type="button" className="space-primary" disabled={busy || !practice.data}
          onClick={begin}>{busy ? "시작하는 중" : "시작"}</button>
      </div>
    </section>
  </div>;
}

function StartText({ practice }: { practice: Practice }) {
  return <>
    <p>{practice.seed
      ? "기본 한자 몇 자와 그 쉬운 단어로 된 시드 단어장에서 시작합니다. 관리 > 노트 넣기에서 노트를 넣으면 에이전트가 검사하고 잇고 예문을 붙이는 흐름이 보입니다."
      : "빈 단어장에서 시작합니다. 관리 > 노트 넣기에서 노트를 넣으면 에이전트가 검사하고 잇고 예문을 붙이는 흐름이 보입니다."}</p>
    <p className="space-notice"><strong>시작 전에</strong> {practice.notice}</p>
    <p className="space-muted">{practice.limits}</p>
    <p className="space-muted">이 브라우저의 쿠키로 내 단어장을 알아봅니다. 쿠키를 지우거나 다른 브라우저로 오면 이 단어장으로 돌아올 수 없습니다.</p>
  </>;
}
