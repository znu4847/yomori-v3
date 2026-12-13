// 워크플로 탭의 작은 조각: 상태 표, 한자 상자, 시각·토큰, 화면 폭, 지금 시각, 맨 아래 따라가기
import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import type { ReactNode } from "react";
import type { TaskEvent } from "../../../api/admin";
import { useNarrow } from "../../../state/narrow";
import { clock, tokensLabel } from "./trace";
import type { Tone } from "./trace";

export function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <span className={`wf-badge wf-tone-${tone}`}><span className="wf-badge-dot" aria-hidden="true" />{children}</span>;
}

// 작업의 대상. 방식 B의 card_agent와 kanji_agent는 한자 한 자이고, word_agent와 그 밖의 작업은 "積雪 外 5" 같은 글이라
// 상자를 글 폭으로 늘린다
export function isOneChar(text: string | null) {
  return text === null || Array.from(text).length <= 1;
}

export function KanjiBox({ char, selected = false, size = "md" }: { char: string | null; selected?: boolean; size?: "md" | "sm" }) {
  const wide = isOneChar(char) ? "" : " is-text";
  return <span className={`wf-kanji wf-kanji-${size}${wide}${selected ? " is-selected" : ""}`} lang="ja">{char ?? "–"}</span>;
}

export function TimeTokens({ event, inline = false }: { event: Pick<TaskEvent, "at" | "tokens">; inline?: boolean }) {
  return <span className={inline ? "wf-tt wf-tt-inline" : "wf-tt"}>
    <span>{clock(event.at)}</span>
    {inline && <span aria-hidden="true"> · </span>}
    <span>{tokensLabel(event.tokens)}</span>
  </span>;
}

// 화면 폭. 600px 미만은 좁은 화면(휴대폰). 넓은 화면 가운데 마우스로 쓰는 곳은 데스크톱(흐름 확대가 있다),
// 손으로 누르는 곳은 태블릿이다.
export type Layout = "desktop" | "tablet" | "phone";
const FINE_QUERY = "(hover: hover) and (pointer: fine)";

function isFine() {
  return typeof matchMedia !== "function" || matchMedia(FINE_QUERY).matches;
}

function subscribeFine(update: () => void) {
  if (typeof matchMedia !== "function") return () => {};
  const media = matchMedia(FINE_QUERY);
  media.addEventListener("change", update);
  return () => media.removeEventListener("change", update);
}

export function useLayout(): Layout {
  const narrow = useNarrow();
  const fine = useSyncExternalStore(subscribeFine, isFine, isFine);
  if (narrow) return "phone";
  return fine ? "desktop" : "tablet";
}

// "19분 전"을 고쳐 적기 위한 지금 시각
export function useNow(every = 30000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), every);
    return () => clearInterval(timer);
  }, [every]);
  return now;
}

// 스크롤하는 칸이 맨 아래에 붙어 있을 때만 새 기록을 따라 내려간다. 사람이 위로 올려 읽거나(stuck=false)
// 펼친 것이 있으면(hold) 자리를 두고 새 기록의 수만 센다. 칸이 다시 그려져도 자리를 잇도록 memory에 적는다.
export type ScrollMemory = { top: number | null; bottom: boolean; seen: number };

export function newScrollMemory(): ScrollMemory {
  return { top: null, bottom: true, seen: 0 };
}

const BOTTOM_SLACK = 24;

// onLeave: 사람이 맨 아래를 떠나 위로 올렸다(읽기 시작했다)
export function useFollow(memory: ScrollMemory, total: number, hold: boolean, onLeave?: () => void) {
  const ref = useRef<HTMLDivElement>(null);
  const [stuck, setStuck] = useState(memory.bottom);
  const [seen, setSeen] = useState(memory.top === null ? total : memory.seen);
  const following = stuck && !hold;

  useLayoutEffect(() => {
    const box = ref.current;
    if (!box) return;
    if (memory.top !== null && !memory.bottom) box.scrollTop = memory.top;
    else box.scrollTop = box.scrollHeight;
    // 처음 한 번만 되살린다
  }, []);

  useLayoutEffect(() => {
    const box = ref.current;
    if (!box || !following) return;
    box.scrollTop = box.scrollHeight;
    setSeen(total);
    memory.seen = total;
    // 새 기록이 붙거나, 맨 아래에서 펼친 것을 다 접어 다시 따라갈 수 있게 되면 내려간다
  }, [total, following]);

  const onScroll = () => {
    const box = ref.current;
    if (!box) return;
    const bottom = box.scrollHeight - box.scrollTop - box.clientHeight <= BOTTOM_SLACK;
    memory.top = box.scrollTop;
    memory.bottom = bottom;
    setStuck(bottom);
    if (bottom) {
      setSeen(total);
      memory.seen = total;
    } else onLeave?.();
  };

  const jump = () => {
    const box = ref.current;
    if (!box) return;
    box.scrollTop = box.scrollHeight;
    memory.top = box.scrollTop;
    memory.bottom = true;
    setStuck(true);
    setSeen(total);
    memory.seen = total;
  };

  return { ref, onScroll, jump, unseen: Math.max(0, total - seen) };
}
