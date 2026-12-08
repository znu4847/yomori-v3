// 한자 카드. 단어의 표기에서 한자를 누르면 화면 아래에서 올라온다. specs/screens/kanji-peek.md를 따른다.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { PointerEvent, RefObject } from "react";
import { useKanjiDetail } from "../api/hooks";
import type { KanjiDetail } from "../api/types";
import { QueryError } from "../parts/Feedback";
import { AllRelations, RadicalLine } from "../parts/KanjiRelations";
import { KanjiTile } from "../parts/KanjiTile";
import { Readings, readingsFilledTag } from "../parts/Readings";
import { kanjiItem } from "../parts/WordList";
import { liftAbove, settle } from "../parts/lift";
import type { OpenKanji } from "../parts/openKanji";
import { useApp, useNav } from "../state/app";
import { useNarrow } from "../state/narrow";
import { closePeek, usePeek } from "../state/peek";
import type { Peek } from "../state/peek";
import "../styles/peek.css";

// 쓸어내리기. 이만큼 움직여야 끌기로 본다.
const SLOP = 8;

// 빠르기는 손을 떼기 전 이만큼(밀리초) 사이의 움직임으로 잰다. 누르고 머문 시간은 치지 않는다.
const RECENT = 100;

type Sample = { time: number; y: number };

// 손을 떼기 전 RECENT 사이에 움직인 빠르기(1밀리초에 몇). 그 사이에 움직임이 없으면 0이다.
export function recentSpeed(samples: Sample[]) {
  const last = samples[samples.length - 1];
  if (!last) return 0;
  // 창 안의 가장 이른 것. 창 안에 마지막 하나뿐이면 그 바로 앞의 것과 잰다(멈춰 있었다면 0이 된다).
  let from = samples.findIndex((sample) => sample.time >= last.time - RECENT);
  if (from === samples.length - 1) from = Math.max(0, from - 1);
  const first = samples[from];
  return (last.y - first.y) / Math.max(last.time - first.time, 1);
}

// 손을 뗐을 때 닫을 것인가. 56 넘게 내렸거나, 16 넘게 빠르게(1밀리초에 0.5) 내렸을 때다.
export function swipeCloses(down: number, speed: number) {
  return down >= 56 || (down >= 16 && speed >= 0.5);
}

// 한자, 뜻, ID, 단어의 수, 음과 훈, 부수. 임시 한자는 ID와 단어의 수 대신 임시라는 표시를 단다.
// 35에서 채운 음훈이 있으면 그것도 보이고 "임시" 옆에 어디서 채웠는지 단다(37).
export function PeekBody({ char, data, error, retry }: {
  char: string;
  data: KanjiDetail | undefined;
  error: Error | null;
  retry: () => void;
}) {
  const provisional = data?.status === "임시";
  const filledTag = provisional ? readingsFilledTag(data.readings_filled_by) : null;
  return <div className="kanji-peek-body">
    <KanjiTile char={char} status={data?.status ?? "등록"} hasReview={data?.needs_review} />
    <div className="kanji-peek-info">
      {error
        ? <QueryError error={error} retry={retry} missing="없는 한자다" />
        : data && <>
          <div className="kanji-title">
            <p className="kanji-meaning">{data.meaning || (provisional ? "처리 중" : null)}</p>
            {provisional
              ? <>
                <span className="small-tag">임시</span>
                {filledTag && <span className="small-tag">{filledTag}</span>}
              </>
              : <>
                {data.book_id && <span className="kanji-id">ID {data.book_id}</span>}
                <span className="kanji-id">단어 {data.word_count}</span>
              </>}
          </div>
          {(!provisional || data.on.length > 0 || data.kun.length > 0) && <Readings on={data.on} kun={data.kun} small />}
          <RadicalLine radical={data.radical} small />
        </>}
    </div>
  </div>;
}

// 좁은 화면(휴대폰)에서는 카드 안에 한자 상세의 관계 영역을 둔다. 하나도 없으면 그리지 않는다.
export function hasRelations(data: KanjiDetail) {
  return data.same_on.length + data.similar.length + data.same_part.length + data.same_sound.length > 0;
}

// 지난 움직임을 적어 둔다. 빠르기를 재는 데 쓰는 것과 그 바로 앞의 것만 남긴다.
function remember(samples: Sample[], event: { timeStamp: number; clientY: number }) {
  samples.push({ time: event.timeStamp, y: event.clientY });
  while (samples.length > 2 && samples[1].time < event.timeStamp - RECENT) samples.shift();
}

function PeekCard({ peek, leaving, gone, place }: {
  peek: Peek;
  leaving: boolean;
  gone: () => void;
  // 카드가 놓이는 자리. 여기서 달아야 아래의 효과가 돌 때 이미 붙어 있다.
  place: RefObject<HTMLDivElement | null>;
}) {
  const query = useKanjiDetail(peek.char);
  const narrow = useNarrow();
  const nav = useNav();
  // 카드의 관계 한자를 누르면 "한자 상세"를 누른 뒤 상세에서 그 한자를 누른 것과 같다. 지나온 길에 둘 다 남는다.
  const openRelated: OpenKanji = (char, via) => {
    closePeek();
    peek.go();
    nav.step(kanjiItem(char), via);
  };
  const drag = useRef<{ pointer: number; y: number; samples: Sample[]; dragging: boolean } | null>(null);
  const dragged = useRef(false);
  const [offset, setOffset] = useState(0);
  const [dragging, setDragging] = useState(false);

  useEffect(() => setOffset(0), [peek]);

  // 누른 칸이 카드에 가려지면 목록을 올린다. 카드가 내려가면 되돌린다.
  useLayoutEffect(() => {
    if (leaving) {
      settle();
      return;
    }
    if (!place.current) return;
    const cell = peek.anchor.closest<HTMLElement>(".word-entry")
      ?? peek.anchor.closest<HTMLElement>("[data-kanji-zone]") ?? peek.anchor;
    liftAbove(cell, place.current.getBoundingClientRect());
  }, [leaving, peek, place, query.data]);
  useEffect(() => settle, []);

  function start(event: PointerEvent<HTMLElement>) {
    dragged.current = false;
    if (!event.isPrimary || event.button !== 0) return;
    // 관계 영역은 안에서 스크롤한다. 끌어 닫는 것은 그 밖(손잡이, 한자, 뜻, 읽기)에서만 한다.
    if (event.target instanceof Element && event.target.closest(".kanji-peek-scroll")) return;
    drag.current = { pointer: event.pointerId, y: event.clientY, samples: [{ time: event.timeStamp, y: event.clientY }], dragging: false };
  }

  function move(event: PointerEvent<HTMLElement>) {
    const state = drag.current;
    if (!state || state.pointer !== event.pointerId) return;
    // 마우스를 카드 밖에서 뗐으면 끌던 것이 아니다.
    if (event.pointerType === "mouse" && event.buttons === 0) {
      drag.current = null;
      return;
    }
    const down = event.clientY - state.y;
    remember(state.samples, event);
    if (!state.dragging) {
      if (down < SLOP) return;
      state.dragging = true;
      setDragging(true);
      event.currentTarget.setPointerCapture(event.pointerId);
    }
    setOffset(Math.max(0, down));
  }

  function end(event: PointerEvent<HTMLElement>, cancelled = false) {
    const state = drag.current;
    if (!state || state.pointer !== event.pointerId) return;
    drag.current = null;
    if (!state.dragging) return;
    dragged.current = true;
    setDragging(false);
    remember(state.samples, event);
    if (!cancelled && swipeCloses(event.clientY - state.y, recentSpeed(state.samples))) closePeek();
    else setOffset(0);
  }

  return <div className="kanji-peek" ref={place}><section role="dialog" aria-label={peek.char + " 한자 카드"}
    className={"kanji-peek-card" + (leaving ? " leaving" : "") + (dragging ? " dragging" : "")}
    style={offset ? { transform: `translateY(${offset}px)` } : undefined}
    onPointerDown={start} onPointerMove={move} onPointerUp={end} onPointerCancel={(event) => end(event, true)}
    // 끌다가 버튼 위에서 손을 떼도 버튼이 눌리지 않게 한다.
    onClickCapture={(event) => { if (dragged.current) event.stopPropagation(); }}
    onAnimationEnd={(event) => { if (leaving && event.target === event.currentTarget) gone(); }}>
    <span className="sheet-grip" aria-hidden="true" />
    <PeekBody char={peek.char} data={query.data} error={query.isError ? query.error : null}
      retry={() => void query.refetch()} />
    {narrow && query.data && hasRelations(query.data) && <div className="kanji-peek-scroll">
      <AllRelations data={query.data} open={openRelated} />
    </div>}
    <button type="button" className="kanji-peek-close" aria-label="카드 닫기" onClick={closePeek}>
      <svg viewBox="0 0 20 20" aria-hidden="true"><path d="m5 5 10 10m0-10L5 15" /></svg>
    </button>
    <button type="button" className="kanji-peek-go" onClick={() => {
      closePeek();
      peek.go();
    }}><span>한자 상세</span></button>
  </section></div>;
}

// 늘 떠 있다. 카드가 떠 있는 동안 카드 밖을 누른 것은 닫기만 하고 뒤의 것을 누르지 않는다.
export function KanjiPeekHost() {
  const peek = usePeek();
  const { trail } = useApp();
  // 내려가는 동안에도 그리려고 마지막에 뜬 것을 들고 있는다.
  const [shown, setShown] = useState(peek);
  const place = useRef<HTMLDivElement>(null);
  if (peek && peek !== shown) setShown(peek);

  // 가운데의 화면이 바뀌면 닫는다.
  const center = trail.current;
  useEffect(() => closePeek(), [center]);

  const open = peek !== null;
  useEffect(() => {
    if (!open) return;
    // 표기의 자리는 지나가게 둔다. 다른 한자를 누르면 카드의 내용이 바뀐다.
    const outside = ({ target }: Event) => !(target instanceof Element
      && (place.current?.contains(target) || target.closest("[data-kanji-zone]")));
    function click(event: MouseEvent) {
      if (!outside(event)) return;
      event.preventDefault();
      event.stopPropagation();
      closePeek();
    }
    // 입력 칸을 눌러도 커서가 들어가지 않게 한다. 스크롤은 막지 않는다.
    function down(event: MouseEvent) {
      if (outside(event) && event.target instanceof Element && event.target.closest("input, textarea")) event.preventDefault();
    }
    function key(event: KeyboardEvent) {
      if (event.key === "Escape") closePeek();
    }
    document.addEventListener("click", click, true);
    document.addEventListener("mousedown", down, true);
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("click", click, true);
      document.removeEventListener("mousedown", down, true);
      document.removeEventListener("keydown", key);
    };
  }, [open]);

  return shown && <PeekCard peek={shown} leaving={!open} gone={() => setShown(null)} place={place} />;
}
