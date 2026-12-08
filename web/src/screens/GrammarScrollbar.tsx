// 문법 페이지의 스크롤 위치 표시(43). 아이폰 사파리는 스크롤하는 동안만 막대를 보여서 직접 그린다.
// 스크롤 칸 오른쪽의 얇은 길과 손잡이, 테마마다의 눈금. 손잡이를 끌거나 길을 누르면 그 자리로 간다.
// 끄는 동안 손잡이 옆에 지금의 테마 이름. 셈은 grammarScroll.ts에 있다. specs/screens/grammar.md
// 지금의 테마와 그 제목이 사라졌는지(44)는 같은 셈에서 onPlace로 알린다. 머리의 띠와 목차가 쓴다.
import { useEffect, useRef, useState } from "react";
import type { PointerEvent as ReactPointerEvent, RefObject, WheelEvent as ReactWheelEvent } from "react";
import { placeAt, scrollTopForThumb, thumbGeometry, tickOffsets } from "./grammarScroll";
import type { Place, ScrollMetrics, Thumb } from "./grammarScroll";

type View = Thumb & { ticks: number[]; theme: number };

const HIDDEN: View = { visible: false, size: 0, offset: 0, ticks: [], theme: -1 };

function sameView(a: View, b: View) {
  return a.visible === b.visible && a.size === b.size && a.offset === b.offset && a.theme === b.theme
    && a.ticks.length === b.ticks.length && a.ticks.every((tick, index) => tick === b.ticks[index]);
}

function metricsOf(element: HTMLElement): ScrollMetrics {
  return { scrollTop: element.scrollTop, scrollHeight: element.scrollHeight, clientHeight: element.clientHeight };
}

export function GrammarScrollbar({ scroller, themes, onPlace }: {
  scroller: RefObject<HTMLDivElement | null>;
  themes: string[];
  onPlace?: (place: Place) => void;
}) {
  const track = useRef<HTMLDivElement>(null);
  const [view, setView] = useState<View>(HIDDEN);
  // 테마의 시작 자리. 스크롤 칸의 내용 안에서 잰다(크기가 바뀔 때만 다시 잰다)
  const starts = useRef<number[]>([]);
  // 테마마다 제목의 아래끝 자리. 지금의 테마의 제목이 위로 사라졌는지 본다(44)
  const heads = useRef<number[]>([]);
  const report = useRef(onPlace);
  report.current = onPlace;
  // 끄는 중이면 손가락이 손잡이의 어디를 잡았는지. 끄는 손가락 하나만 따른다
  const [grab, setGrab] = useState<number | null>(null);
  const pointer = useRef<number | null>(null);
  const key = themes.join("\n");

  useEffect(() => {
    const element = scroller.current;
    const bar = track.current;
    if (!element || !bar) return;
    let frame = 0;
    let last: Place | null = null;
    const sections = () => [...element.querySelectorAll<HTMLElement>(":scope > .grammar-theme")];
    function update() {
      frame = 0;
      const metrics = metricsOf(element!);
      const length = bar!.clientHeight;
      const thumb = thumbGeometry(metrics, length);
      // 말풍선과 머리의 띠는 같은 셈의 테마를 쓴다
      const place = placeAt(starts.current, heads.current, metrics.scrollTop);
      const next: View = thumb.visible
        ? { ...thumb, ticks: themes.length > 1 ? tickOffsets(starts.current, metrics, length, thumb.size) : [],
          theme: place.theme }
        : HIDDEN;
      setView((previous) => sameView(previous, next) ? previous : next);
      if (!last || last.theme !== place.theme || last.headingGone !== place.headingGone) {
        last = place;
        report.current?.(place);
      }
    }
    // 스크롤은 프레임마다 한 번만 읽는다. 리스너는 passive라 스크롤을 막지 않는다
    function schedule() {
      if (!frame) frame = requestAnimationFrame(update);
    }
    function measure() {
      // .grammar-scroll이 position: relative라 offsetTop이 내용 안의 자리다
      const all = sections();
      starts.current = all.map((section) => section.offsetTop);
      // 제목(h2)의 offsetParent도 스크롤 칸이다
      heads.current = all.map((section) => {
        const heading = section.querySelector<HTMLElement>(":scope > h2");
        return heading ? heading.offsetTop + heading.offsetHeight : section.offsetTop;
      });
      schedule();
    }
    measure();
    element.addEventListener("scroll", schedule, { passive: true });
    // 화면 크기, 글꼴, "예문 숨기기"로 내용의 높이가 바뀌면 다시 잰다
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(element);
    observer?.observe(bar);
    sections().forEach((section) => observer?.observe(section));
    return () => {
      element.style.overflowY = "";
      element.removeEventListener("scroll", schedule);
      observer?.disconnect();
      if (frame) cancelAnimationFrame(frame);
    };
    // themes는 key로 본다. 노트를 바꾸면 테마의 칸이 새로 생긴다
  }, [scroller, key]);

  function pointerY(event: ReactPointerEvent<HTMLDivElement>) {
    return event.clientY - event.currentTarget.getBoundingClientRect().top;
  }

  // 손잡이의 윗끝을 길 위의 offset에 두는 자리로 스크롤한다
  function scrollTo(offset: number) {
    const element = scroller.current;
    const bar = track.current;
    if (!element || !bar) return;
    const metrics = metricsOf(element);
    const length = bar.clientHeight;
    const { size } = thumbGeometry(metrics, length);
    element.scrollTop = scrollTopForThumb(offset, size, length, metrics);
  }

  function down(event: ReactPointerEvent<HTMLDivElement>) {
    if (!view.visible || pointer.current !== null || !event.isPrimary
      || (event.pointerType === "mouse" && event.button !== 0)) return;
    event.preventDefault();
    const y = pointerY(event);
    // 손잡이를 잡았으면 잡은 자리를 지키고, 길을 눌렀으면 손잡이의 가운데를 그 자리로 옮긴다
    const at = y >= view.offset && y <= view.offset + view.size ? y - view.offset : view.size / 2;
    event.currentTarget.setPointerCapture?.(event.pointerId);
    pointer.current = event.pointerId;
    // 아이폰에서 밀어 둔 관성 스크롤이 끌기와 다투지 않게 끄는 동안 스크롤 칸의 스크롤을 멈춘다(코드의 scrollTop은 된다)
    if (scroller.current) scroller.current.style.overflowY = "hidden";
    setGrab(at);
    scrollTo(y - at);
  }

  function move(event: ReactPointerEvent<HTMLDivElement>) {
    if (grab === null || event.pointerId !== pointer.current) return;
    scrollTo(pointerY(event) - grab);
  }

  function up(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.pointerId !== pointer.current) return;
    pointer.current = null;
    if (scroller.current) scroller.current.style.overflowY = "";
    setGrab(null);
  }

  // 띠 위의 휠도 스크롤 칸으로 보낸다. 띠는 스크롤 칸 밖에 있어서 그냥 두면 휠이 사라진다
  function wheel(event: ReactWheelEvent<HTMLDivElement>) {
    const line = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? (scroller.current?.clientHeight ?? 0) : 1;
    scroller.current?.scrollBy({ top: event.deltaY * line });
  }

  const dragging = grab !== null;
  return <div ref={track} aria-hidden="true"
    className={"grammar-scrollbar" + (view.visible ? "" : " off") + (dragging ? " dragging" : "")}
    onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up} onLostPointerCapture={up} onWheel={wheel}>
    {view.ticks.map((tick, index) => <span key={index} className="grammar-scrollbar-tick"
      style={{ transform: `translateY(${tick}px)` }} />)}
    <span className="grammar-scrollbar-thumb"
      style={{ height: view.size, transform: `translateY(${view.offset}px)` }} />
    {dragging && view.theme >= 0 && <span className="grammar-scrollbar-bubble"
      style={{ top: view.offset + view.size / 2 }}>{themes[view.theme]}</span>}
  </div>;
}
