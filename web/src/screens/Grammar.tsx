// 문법 페이지(39, 예문은 40, 체크와 지금의 테마 띠와 후리가나 숨기기는 44). 문법 노트를 스크롤로 읽는 전체 화면
// 페이지다. 주소는 ?view=grammar이다. specs/screens/grammar.md
import { Fragment, memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { MouseEvent, ReactNode, RefObject } from "react";
import { ApiError } from "../api/fetch";
import { useConfirmExample, useDeleteExample, useGrammarNote, useGrammarNotes, useMarkItem } from "../api/grammar";
import type { GrammarExample, GrammarFurigana, GrammarItem, GrammarNote, RubyPieces } from "../api/grammar";
import { QueryError } from "../parts/Feedback";
import { JapaneseText } from "../parts/JapaneseText";
import { readLocal, writeLocal } from "../state/storage";
import { grammarBackUrl } from "../state/view";
import { GrammarScrollbar } from "./GrammarScrollbar";
import { chipScrollLeft } from "./grammarScroll";
import type { Place } from "./grammarScroll";
import "../styles/grammar.css";

export function Ruby({ pieces }: { pieces: RubyPieces }) {
  return pieces.map(([base, reading], index) =>
    reading ? <ruby key={index}>{base}<rt>{reading}</rt></ruby> : base);
}

export type MarkGroup = { mark: boolean; pieces: RubyPieces };

// 예문의 조각을 표시(42)한 곳과 아닌 곳으로 묶는다. 가나 조각은 표시의 경계에서 나누고, 한자 조각(읽기가 있는 것)은
// 나누면 후리가나를 달 수 없으므로 조금이라도 겹치면 통째로 표시한다. 표시마다 따로 묶는다.
export function markGroups(pieces: RubyPieces, highlights: [number, number][]): MarkGroup[] {
  const groups: (MarkGroup & { span: number })[] = [];
  function add(text: string, reading: string, span: number) {
    const last = groups[groups.length - 1];
    if (last && last.span === span) last.pieces.push([text, reading]);
    else groups.push({ mark: span >= 0, span, pieces: [[text, reading]] });
  }
  const spanAt = (start: number, end: number) =>
    highlights.findIndex(([from, to]) => from < end && start < to);
  let at = 0;
  for (const [text, reading] of pieces) {
    const end = at + text.length;
    if (reading) {
      add(text, reading, spanAt(at, end));
    } else {
      // 이 조각 안의 표시 경계에서 나눈다
      const cuts = [...new Set(highlights.flat().filter((cut) => cut > at && cut < end))].sort((a, b) => a - b);
      let from = at;
      for (const cut of [...cuts, end]) {
        add(text.slice(from - at, cut - at), "", spanAt(from, cut));
        from = cut;
      }
    }
    at = end;
  }
  return groups.map(({ mark, pieces }) => ({ mark, pieces }));
}

// 문형을 글과 후리가나 조각으로 나눈다. 같은 자리에 맞는 것이 여럿이면 긴 것을 단다.
export function rubySpans(pattern: string, furigana: GrammarFurigana[]): (string | RubyPieces)[] {
  const entries = [...furigana].sort((a, b) => b.text.length - a.text.length);
  const spans: (string | RubyPieces)[] = [];
  let plain = "";
  for (let at = 0; at < pattern.length;) {
    const entry = entries.find(({ text }) => text && pattern.startsWith(text, at));
    if (entry) {
      if (plain) spans.push(plain);
      plain = "";
      spans.push(entry.ruby);
      at += entry.text.length;
    } else {
      plain += pattern[at];
      at += 1;
    }
  }
  if (plain) spans.push(plain);
  return spans;
}

// 문형. 히라가나가 먼저이고 한자 표기는 뒤에 괄호로 덧붙인다. 같은 표기는 한 번만 적는다.
export function PatternText({ item }: { item: GrammarItem }) {
  const spellings = item.kanji.filter((form, index, all) =>
    all.findIndex((other) => other.spelling === form.spelling) === index);
  return <>
    {rubySpans(item.pattern, item.furigana).map((span, index) =>
      typeof span === "string" ? span : <Ruby key={index} pieces={span} />)}
    {spellings.length > 0 && <span className="grammar-kanji">（{spellings.map((form, index) =>
      <Fragment key={form.spelling}>{index > 0 && "・"}<span className={form.rare ? "rare" : undefined}
        title={form.rare ? "드물게 쓰는 표기" : undefined}><Ruby pieces={form.ruby} /></span></Fragment>)}）</span>}
  </>;
}

// 예문 하나. 문장에 후리가나, 아래 한국어. 에이전트가 쓴 것은 늘 "에이전트"로, 다시 보기가 의심한 것은 "확인 필요"와
// 까닭으로 보이고 "맞음"과 "지움"을 누를 수 있다.
export function ExampleRow({ example }: { example: GrammarExample }) {
  const confirm = useConfirmExample();
  const remove = useDeleteExample();
  const busy = confirm.isPending || remove.isPending;
  const error = confirm.error ?? remove.error;
  // 표시의 위치는 문장의 것이다. 관리 화면에서 문장만 고쳐 조각과 어긋나면 표시하지 않는다
  const marks = example.pieces.map(([text]) => text).join("") === example.sentence ? example.highlights : [];
  return <li className={"grammar-example" + (example.unsure ? " unsure" : "")}>
    <p className="grammar-sentence" lang="ja">{markGroups(example.pieces, marks).map((group, index) => group.mark
      ? <mark key={index} className="grammar-mark"><Ruby pieces={group.pieces} /></mark>
      : <Fragment key={index}><Ruby pieces={group.pieces} /></Fragment>)}</p>
    <p className="grammar-korean"><span className="grammar-mask">{example.korean}</span></p>
    {(example.written_by === "에이전트" || example.unsure) && <p className="grammar-example-tags">
      {example.written_by === "에이전트" && <span className="grammar-agent">에이전트</span>}
      {example.unsure && <span className="grammar-unsure">확인 필요</span>}
      {example.unsure && example.unsure_reason && <span className="grammar-unsure-reason">{example.unsure_reason}</span>}
    </p>}
    {example.unsure && <div className="grammar-example-actions">
      <button type="button" disabled={busy} aria-label={`${example.sentence} 맞음`}
        onClick={() => { remove.reset(); confirm.mutate(example.id); }}>맞음</button>
      <button type="button" disabled={busy} aria-label={`${example.sentence} 지움`}
        onClick={() => { confirm.reset(); remove.mutate(example.id); }}>지움</button>
    </div>}
    {error && <p className="grammar-example-error" role="alert">
      {error instanceof ApiError ? error.message : "하지 못했다"}</p>}
  </li>;
}

// 문형 줄 오른쪽의 체크 단추(44). 누르면 바로 바뀌고 실패하면 되돌아가 까닭이 보인다.
// 예문을 감췄을 때는 문형 칸을 누르면 그 문형의 예문만 펼친다(52). 단추, 가린 뜻(51), 펼친 예문을 누른 것은 빼다.
const ItemRow = memo(function ItemRow({ item, examples, onOpen }: {
  item: GrammarItem;
  examples: boolean;
  onOpen?: (id: number) => void;
}) {
  const mark = useMarkItem();
  // 예문이 없는 문형은 눌러도 펼칠 것이 없다
  const open = item.examples.length > 0 ? onOpen : undefined;
  function tap(event: MouseEvent) {
    if (!open || !(event.target instanceof Element)) return;
    // 글을 골랐거나 두 번 누른 것은 펼치기가 아니다(데스크톱에서 끌어 고르면 click이 온다)
    if (event.detail > 1 || !(window.getSelection()?.isCollapsed ?? true)) return;
    if (event.target.closest("button, a, .grammar-examples, .no-meaning .grammar-mask")) return;
    open(item.id);
  }
  return <li className={"grammar-item" + (open ? " can-open" : "")} id={"g" + item.id} onClick={open ? tap : undefined}>
    <div className="grammar-pattern-row">
      <p className="grammar-pattern" lang="ja"><PatternText item={item} /></p>
      <button type="button" className={"grammar-star" + (item.marked ? " on" : "")} aria-pressed={item.marked}
        aria-label={item.pattern + " 체크"} title={item.marked ? "체크 풀기" : "체크하기"}
        onClick={() => mark.mutate({ id: item.id, marked: !item.marked })}>{item.marked ? "★" : "☆"}</button>
    </div>
    {mark.error && <p className="grammar-example-error" role="alert">
      체크를 바꾸지 못했다: {mark.error instanceof ApiError ? mark.error.message : "알 수 없는 오류"}</p>}
    <p className="grammar-meaning">
      <span className="grammar-mask"><JapaneseText text={item.meaning} /></span>
      {item.open > 0 && <span className="grammar-item-open">확인 중</span>}
    </p>
    {examples && item.examples.length > 0 && <ul className="grammar-examples">
      {item.examples.map((example) => <ExampleRow key={example.id} example={example} />)}
    </ul>}
  </li>;
});

// "예문 숨기기", "후리가나 숨기기", "체크한 것만"은 이 브라우저에 기억한다. 예문을 감췄을 때 문형을 눌러 펼친 것(52)은 기억하지 않는다. 머리를 한 줄에 두려고 화면의 글은 "★ n", "예", "후리가나"로 줄였다(45). 체크 상자는 켜면 보이는 쪽이다(46). 기억하는 값은 예전 그대로 "숨김"이라 고른 것이 바뀌지 않는다.
const HIDE_EXAMPLES = "yomori.grammar.hideExamples";
const HIDE_FURIGANA = "yomori.grammar.hideFurigana";
// "뜻"(47). 끄면 문형의 뜻과 예문의 한국어를 검은 띠로 가린다. 자리는 그대로다. 띠를 누르면 잠깐 보인다(51)
const HIDE_MEANINGS = "yomori.grammar.hideMeanings";
const ONLY_MARKED = "yomori.grammar.onlyMarked";

function useRemembered(key: string): [boolean, (on: boolean) => void] {
  const [on, setOn] = useState(() => readLocal(key) === "1");
  return [on, (next: boolean) => {
    setOn(next);
    writeLocal(key, next ? "1" : "0");
  }];
}

// 머리가 휴대폰에서 한 줄에 들도록 화면에는 "테마별 문법 정리"를 "테마별"로 줄인다.
// 노트의 제목(파일 이름)은 그대로이고 전체 제목은 title로 남긴다.
export function shortTitle(title: string): string {
  return title.replace(/\s*문법\s*정리$/u, "") || title;
}

export function markedCount(note: GrammarNote): number {
  return note.themes.reduce((sum, theme) => sum + theme.items.filter((item) => item.marked).length, 0);
}

export function markedIds(note: GrammarNote): Set<number> {
  return new Set(note.themes.flatMap((theme) => theme.items.filter((item) => item.marked).map((item) => item.id)));
}

// 처음 열 때 잡아 둘 문형. 체크한 것과, 주소의 문형(#g12. 확인 목록에서 뛰어 왔다)이다. 거르는 중이어도 그 문형으로 간다.
function initialKept(note: GrammarNote): Set<number> {
  const ids = markedIds(note);
  const target = /^#g(\d+)$/.exec(typeof window === "undefined" ? "" : window.location?.hash ?? "");
  if (target) ids.add(Number(target[1]));
  return ids;
}

// "체크한 것만"을 켰을 때 보이는 테마와 문형. 켤 때 잡아 둔 문형(kept)은 체크를 풀어도 남는다. 손가락 밑에서
// 사라지지 않게 칩을 다시 누르거나 새로 열 때까지 둔다. 남은 문형이 없는 테마는 뺀다.
export function visibleThemes(themes: GrammarNote["themes"], only: boolean, kept: Set<number>): GrammarNote["themes"] {
  if (!only) return themes;
  return themes
    .map((theme) => ({ ...theme, items: theme.items.filter((item) => item.marked || kept.has(item.id)) }))
    .filter((theme) => theme.items.length > 0);
}

// 가로로 밀리는 목차(좁은 화면)에서 지금의 테마의 알약이 보이게 목차만 민다. 페이지는 움직이지 않는다.
// 내가 목차를 막 만졌으면(누르기, 밀기, 휠) 그 손짓과 다투지 않게 밀지 않는다.
const TOUCHED_TOC = 1500;

function useActiveChip(toc: RefObject<HTMLElement | null>, active: number) {
  const touched = useRef(0);
  // 코드가 민 것은 손짓으로 치지 않는다
  const moving = useRef(false);
  useEffect(() => {
    const strip = toc.current;
    if (!strip) return;
    // 아이폰은 밀기가 시작되면 pointermove를 멈춘다. 관성으로 밀리는 동안도 손짓으로 친다
    function scrolled() {
      if (moving.current) moving.current = false;
      else touched.current = Date.now();
    }
    strip.addEventListener("scroll", scrolled, { passive: true });
    return () => strip.removeEventListener("scroll", scrolled);
  }, [toc]);
  useEffect(() => {
    const strip = toc.current;
    const chip = strip?.children[active] as HTMLElement | undefined;
    if (!strip || !chip || strip.scrollWidth <= strip.clientWidth) return;
    if (Date.now() - touched.current < TOUCHED_TOC) return;
    const box = strip.getBoundingClientRect();
    const left = chipScrollLeft({ scrollLeft: strip.scrollLeft, left: box.left, right: box.right },
      chip.getBoundingClientRect(), 16);
    // 부드럽게 밀지 않는다. 미는 중에 테마가 또 바뀌면 중간의 자리로 재어 알약을 놓친다
    if (left !== null && Math.round(left) !== Math.round(strip.scrollLeft)) {
      moving.current = true;
      strip.scrollLeft = left;
    }
  }, [toc, active]);
  return () => { touched.current = Date.now(); };
}

// 뜻을 가렸을 때 누른 가림막의 다음 상태(51). 다른 가림막을 누르면 그것이 보이고, 보이는 것을 다시 누르면 다시 가린다.
export function nextPeek<T>(shown: T | null, tapped: T | null): T | null {
  return tapped === shown ? null : tapped;
}

// 예문을 감췄을 때 문형을 누른 뒤 펼쳐 둘 것(52). 다른 노트의 것은 없는 것으로 본다
export function nextOpened(now: { note: number; id: number } | null, note: number, id: number) {
  const next = nextPeek(now?.note === note ? now.id : null, id);
  return next === null ? null : { note, id: next };
}

function maskOf(target: EventTarget | null): HTMLElement | null {
  return target instanceof Element ? target.closest<HTMLElement>(".grammar-mask") : null;
}

// 뜻을 가렸을 때 가림막을 누르면 그것 하나만 보인다(51). 다른 곳을 건드리면(스크롤하려고 닿는 것도) 다시 가린다.
// 문형과 예문 수백 개를 다시 그리지 않도록 React 상태 대신 그 요소의 class("shown")만 바꾼다.
// 누르기는 스크롤 칸의 onClick으로 받는다. iOS 사파리는 누를 수 없는 요소의 click을 document까지 올려 주지 않을 때가 있다.
function useMaskPeek(active: boolean) {
  const shown = useRef<HTMLElement | null>(null);
  const show = useCallback((next: HTMLElement | null) => {
    shown.current?.classList.remove("shown");
    shown.current = next;
    next?.classList.add("shown");
  }, []);
  useEffect(() => {
    if (!active) {
      show(null);
      return;
    }
    function down(event: PointerEvent) {
      if (maskOf(event.target) !== shown.current) show(null);
    }
    document.addEventListener("pointerdown", down, true);
    return () => document.removeEventListener("pointerdown", down, true);
  }, [active, show]);
  return (event: MouseEvent) => {
    if (active) show(nextPeek(shown.current, maskOf(event.target)));
  };
}

// 페이지의 몸. 위(노트 고르기, 확인 중인 수, 테마 목차)는 붙어 있고 아래의 테마들이 스크롤된다.
// 스크롤 칸의 오른쪽 끝에 스크롤 위치 표시(43)를 둔다.
export function GrammarBody({ note, heading, scroller }: {
  note: GrammarNote;
  heading?: ReactNode;
  scroller?: RefObject<HTMLDivElement | null>;
}) {
  const [hidden, setHidden] = useRemembered(HIDE_EXAMPLES);
  const [noFurigana, setNoFurigana] = useRemembered(HIDE_FURIGANA);
  const [noMeaning, setNoMeaning] = useRemembered(HIDE_MEANINGS);
  const [only, setOnly] = useRemembered(ONLY_MARKED);
  const peek = useMaskPeek(noMeaning);
  // "체크한 것만"을 켤 때(새로 열 때, 노트를 바꿀 때도) 보일 문형을 잡아 둔다
  const [keep, setKeep] = useState(() => ({ note: note.id, ids: initialKept(note) }));
  if (keep.note !== note.id) setKeep({ note: note.id, ids: markedIds(note) });
  const themes = useMemo(() => visibleThemes(note.themes, only, keep.ids), [note.themes, only, keep.ids]);
  const count = markedCount(note);
  // 맨 위에 와 있는 테마와 그 제목이 사라졌는지. 스크롤 위치 표시가 같은 셈으로 알린다
  const [place, setPlace] = useState<Place>({ theme: 0, headingGone: false });
  const own = useRef<HTMLDivElement>(null);
  const scroll = scroller ?? own;
  // 예문을 감췄을 때 펼친 문형 하나(52). 기억하지 않는다
  const [opened, setOpened] = useState<{ note: number; id: number } | null>(null);
  // 노트를 바꾸면 펼친 것을 잊는다. 돌아와도 접혀 있다
  if (opened && opened.note !== note.id) setOpened(null);
  const openId = hidden && opened?.note === note.id ? opened.id : null;
  // 다른 문형으로 바꾸면 위의 예문이 접혀 누른 문형이 위로 밀린다. 누른 문형이 화면에서 같은 자리에 있게 스크롤을 고친다
  const anchor = useRef<{ id: number; top: number } | null>(null);
  const openItem = useCallback((id: number) => {
    const element = document.getElementById("g" + id);
    anchor.current = element ? { id, top: element.getBoundingClientRect().top } : null;
    setOpened((now) => nextOpened(now, note.id, id));
  }, [note.id]);
  useLayoutEffect(() => {
    const was = anchor.current;
    anchor.current = null;
    const element = was && document.getElementById("g" + was.id);
    if (was && element && scroll.current) scroll.current.scrollTop += element.getBoundingClientRect().top - was.top;
  }, [openId, scroll]);
  const toc = useRef<HTMLElement>(null);
  const touchToc = useActiveChip(toc, place.theme);
  function go(index: number) {
    document.getElementById("grammar-theme-" + index)?.scrollIntoView({ block: "start" });
  }
  function toggleOnly() {
    if (!only) setKeep({ note: note.id, ids: markedIds(note) });
    setOnly(!only);
    setOpened(null);
    // 보이는 것이 통째로 바뀌므로 맨 위부터 본다
    scroll.current?.scrollTo({ top: 0 });
  }
  const current = themes[place.theme]?.name;
  return <>
    <div className="grammar-top">
      <div className="grammar-heading">
        <div className="grammar-heading-name">
          {heading ?? <h1 className="grammar-title" title={note.title}>{shortTitle(note.title)}</h1>}
          {note.open > 0 && <span className="grammar-open">확인 중 {note.open}건</span>}
        </div>
        <button type="button" className="grammar-only" aria-pressed={only} onClick={toggleOnly}
          aria-label={`체크한 것만 (${count})`} title="체크한 것만">
          <span aria-hidden="true">★ {count}</span>
        </button>
        <label className="grammar-hide">
          <input type="checkbox" checked={!hidden} onChange={(event) => { setHidden(!event.target.checked); setOpened(null); }}
            aria-label="예문 표시" />
          예
        </label>
        <label className="grammar-hide">
          <input type="checkbox" checked={!noFurigana} onChange={(event) => setNoFurigana(!event.target.checked)}
            aria-label="후리가나 표시" />
          후리가나
        </label>
        <label className="grammar-hide">
          <input type="checkbox" checked={!noMeaning} onChange={(event) => setNoMeaning(!event.target.checked)}
            aria-label="뜻 표시" />
          뜻
        </label>
      </div>
      <nav className="grammar-toc" aria-label="테마 목차" ref={toc}
        onPointerDown={touchToc} onPointerMove={touchToc} onTouchStart={touchToc} onWheel={touchToc}>
        {themes.map((theme, index) => <button type="button" key={theme.name}
          className={"grammar-toc-entry" + (index === place.theme ? " active" : "")}
          aria-current={index === place.theme ? true : undefined} onClick={() => go(index)}>{theme.name}</button>)}
      </nav>
      <div className="grammar-current" aria-hidden="true">
        <span className={"grammar-current-name" + (place.headingGone ? "" : " off")}>{current}</span>
      </div>
    </div>
    <div className="grammar-scroll-area">
      <div className={"grammar-scroll" + (noFurigana ? " no-furigana" : "") + (noMeaning ? " no-meaning" : "")} ref={scroll}
        onClick={peek}>
        {only && themes.length === 0 && <p className="grammar-empty">체크한 문형이 없다. 문형 오른쪽의 ☆를 누르면 체크된다</p>}
        <ThemeSections themes={themes} examples={!hidden} openId={openId} onOpen={hidden ? openItem : undefined} />
      </div>
      <GrammarScrollbar scroller={scroll} themes={themes.map((theme) => theme.name)} onPlace={setPlace} />
    </div>
  </>;
}

// 테마들. 지금의 테마(place)가 바뀔 때마다 모든 문형과 예문을 다시 그리지 않게 따로 둔다.
export const ThemeSections = memo(function ThemeSections({ themes, examples, openId = null, onOpen }: {
  themes: GrammarNote["themes"];
  examples: boolean;
  openId?: number | null;
  onOpen?: (id: number) => void;
}) {
  return themes.map((theme, index) => <section className="grammar-theme" key={theme.name}
    aria-labelledby={"grammar-theme-" + index}>
    <h2 id={"grammar-theme-" + index}>{theme.name}</h2>
    <ol className="grammar-items">{theme.items.map((item) => <ItemRow key={item.id} item={item}
      examples={examples || item.id === openId} onOpen={onOpen} />)}</ol>
  </section>);
});

function initialNote() {
  const value = Number(new URLSearchParams(window.location.search).get("note"));
  return Number.isInteger(value) && value > 0 ? value : null;
}

export function GrammarPage() {
  const notes = useGrammarNotes();
  const [chosen, setChosen] = useState<number | null>(initialNote);
  const list = notes.data?.notes ?? [];
  const id = list.some((entry) => entry.id === chosen) ? chosen : list[0]?.id ?? null;
  const note = useGrammarNote(id);
  const scroller = useRef<HTMLDivElement>(null);
  // 주소의 문형(#g12)으로 한 번 간다. 확인 목록에서 문형을 눌러 왔을 때다.
  const jumped = useRef(false);

  useEffect(() => {
    document.title = "문법 · yomori";
  }, []);

  useLayoutEffect(() => {
    if (!note.data || jumped.current) return;
    jumped.current = true;
    const target = window.location.hash.slice(1);
    if (target) document.getElementById(target)?.scrollIntoView({ block: "start" });
  }, [note.data]);

  function choose(next: number) {
    setChosen(next);
    const url = new URL(window.location.href);
    url.searchParams.set("note", String(next));
    url.hash = "";
    window.history.replaceState(null, "", url.pathname + url.search);
    scroller.current?.scrollTo({ top: 0 });
  }

  const heading = list.length > 1
    ? <select className="grammar-picker" aria-label="문법 노트" value={id ?? ""}
        onChange={(event) => choose(Number(event.target.value))}>
        {list.map((entry) => <option key={entry.id} value={entry.id}>{shortTitle(entry.title)}</option>)}
      </select>
    : undefined;

  return <div className="grammar-page">
    <header className="grammar-bar">
      <a className="grammar-back" href={grammarBackUrl(window.location.href)}>
        <span aria-hidden="true">‹</span> 돌아가기
      </a>
      <span className="grammar-name">문법</span>
    </header>
    {notes.error ? <QueryError error={notes.error} retry={() => void notes.refetch()} />
      : notes.data && list.length === 0 ? <p className="grammar-empty">문법 노트가 없다</p>
      : note.error ? <QueryError error={note.error} retry={() => void note.refetch()} missing="그런 문법 노트가 없다" />
      : note.data ? <GrammarBody note={note.data} heading={heading} scroller={scroller} />
      : <p className="grammar-empty" role="status">불러오는 중</p>}
  </div>;
}
