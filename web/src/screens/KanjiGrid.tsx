import { memo, useCallback, useLayoutEffect, useRef } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";
import { useKanjiList } from "../api/hooks";
import type { KanjiCell } from "../api/types";
import { QueryError } from "../parts/Feedback";
import { KanjiTile } from "../parts/KanjiTile";
import { reveal } from "../parts/reveal";
import { useApp, useNav } from "../state/app";
import { useNarrow } from "../state/narrow";
import type { PickerProps } from "../registry";

const GridCell = memo(function GridCell({ item, selected, select }: {
  item: KanjiCell;
  selected: boolean;
  select: (char: string) => void;
}) {
  return <KanjiTile char={item.char} status={item.status} hasReview={item.has_review} selected={selected}
    onClick={() => select(item.char)} />;
});

const GridCells = memo(function GridCells({ items, selected, select }: {
  items: KanjiCell[];
  selected?: string;
  select: (char: string) => void;
}) {
  return items.map((item) => <GridCell key={item.char} item={item} selected={item.char === selected} select={select} />);
});

function columnCount(grid: HTMLDivElement, size: number, gap: number) {
  return Math.max(1, Math.floor((grid.clientWidth + gap) / (size + gap)));
}

type Point = { x: number; y: number };

function distance(a: Point, b: Point) {
  return Math.hypot(a.x - b.x, a.y - b.y);
}

export function KanjiGrid({ compact, visible }: PickerProps) {
  const { gridSize, trail } = useApp();
  const nav = useNav();
  // 좁은 화면에서는 칸의 크기를 바꾸지 않는다. 두 손가락으로도 바뀌지 않게 한다.
  const narrow = useNarrow();
  const list = useKanjiList();
  const current = trail.current ? trail.nodes[trail.current] : null;
  const selected = current?.kind === "kanji" ? current.key : undefined;
  const scrollRef = useRef<HTMLDivElement>(null);
  const gridRef = useRef<HTMLDivElement>(null);
  const previous = useRef({ compact, selected });
  const pendingReveal = useRef<string | undefined>(undefined);
  const points = useRef(new Map<number, Point>());
  const pinch = useRef<{ size: number; distance: number } | null>(null);
  const suppressClick = useRef(false);

  const select = useCallback((char: string) => nav.openFromPicker("한자", { kind: "kanji", key: char, label: char }), [nav]);

  useLayoutEffect(() => {
    const scroller = scrollRef.current!;
    let size = gridSize.getSnapshot();
    scroller.style.setProperty("--grid-size", size + "px");
    return gridSize.subscribe(() => {
      const next = gridSize.getSnapshot();
      const grid = gridRef.current;
      if (!grid?.childElementCount || !scroller.clientHeight || scroller.scrollTop === 0) {
        scroller.style.setProperty("--grid-size", next + "px");
      } else {
        const gap = Number.parseFloat(getComputedStyle(grid).columnGap);
        const columns = columnCount(grid, size, gap);
        const middle = scroller.scrollTop + scroller.clientHeight / 2 - grid.offsetTop;
        const row = Math.max(0, Math.floor(middle / (size + gap)));
        const index = Math.min(grid.childElementCount - 1, row * columns + Math.floor(columns / 2));

        scroller.style.setProperty("--grid-size", next + "px");
        const nextRow = Math.floor(index / columnCount(grid, next, gap));
        scroller.scrollTop = grid.offsetTop + nextRow * (next + gap) + next / 2 - scroller.clientHeight / 2;
      }
      size = next;
    });
  }, [gridSize]);

  const items = list.data?.items;
  useLayoutEffect(() => {
    const before = previous.current;
    if (before.compact !== compact) pendingReveal.current = selected ?? before.selected;
    else if (before.selected !== selected) pendingReveal.current = selected;
    previous.current = { compact, selected };

    if (!visible || !items?.length) return;
    const scroller = scrollRef.current!;
    const grid = gridRef.current!;
    if (pendingReveal.current) {
      const index = items.findIndex((item) => item.char === pendingReveal.current);
      if (index >= 0) reveal(scroller, grid.children[index] as HTMLElement);
      pendingReveal.current = undefined;
    }
    const selectedIndex = selected ? items.findIndex((item) => item.char === selected) : -1;
    if (selectedIndex < 0) return;
    const cell = grid.children[selectedIndex] as HTMLElement;
    let width = scroller.clientWidth;
    let height = scroller.clientHeight;
    const observer = new ResizeObserver(() => {
      const nextWidth = scroller.clientWidth;
      const nextHeight = scroller.clientHeight;
      if (nextWidth && nextHeight && (nextWidth !== width || nextHeight !== height)) reveal(scroller, cell);
      width = nextWidth;
      height = nextHeight;
    });
    observer.observe(scroller);
    return () => observer.disconnect();
  }, [compact, items, selected, visible]);

  useLayoutEffect(() => {
    const scroller = scrollRef.current!;
    const preventZoom = (event: Event) => event.preventDefault();
    function keepPinchPointers(event: TouchEvent) {
      if (!event.cancelable || event.touches.length < 2) return;
      const touchesOnGrid = Array.from(event.touches).filter((touch) =>
        touch.target instanceof Node && scroller.contains(touch.target));
      if (touchesOnGrid.length >= 2) event.preventDefault();
    }
    scroller.addEventListener("gesturestart", preventZoom, { passive: false });
    scroller.addEventListener("gesturechange", preventZoom, { passive: false });
    scroller.addEventListener("touchmove", keepPinchPointers, { passive: false });
    return () => {
      scroller.removeEventListener("gesturestart", preventZoom);
      scroller.removeEventListener("gesturechange", preventZoom);
      scroller.removeEventListener("touchmove", keepPinchPointers);
    };
  }, []);

  function pointerDown(event: ReactPointerEvent<HTMLDivElement>) {
    if (!points.current.size) suppressClick.current = false;
    if (narrow || event.pointerType !== "touch" || points.current.size >= 2) return;
    points.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (points.current.size === 2) {
      const [first, second] = [...points.current.values()];
      pinch.current = { size: gridSize.getSnapshot(), distance: Math.max(1, distance(first, second)) };
      suppressClick.current = true;
      event.currentTarget.setPointerCapture(event.pointerId);
    }
  }

  function pointerMove(event: ReactPointerEvent<HTMLDivElement>) {
    if (!points.current.has(event.pointerId)) return;
    points.current.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (pinch.current) {
      const [first, second] = [...points.current.values()];
      gridSize.set(pinch.current.size * distance(first, second) / pinch.current.distance);
    }
  }

  function pointerEnd(event: ReactPointerEvent<HTMLDivElement>) {
    if (!points.current.delete(event.pointerId)) return;
    if (pinch.current) {
      gridSize.save();
      pinch.current = null;
    }
  }

  return <div ref={scrollRef} className={"grid-scroll" + (compact ? " compact" : "")}
    onPointerDown={pointerDown} onPointerMove={pointerMove} onPointerUp={pointerEnd}
    onPointerCancel={pointerEnd}
    onLostPointerCapture={(event) => { if (event.target === event.currentTarget) pointerEnd(event); }}
    onClickCapture={(event) => {
      if (suppressClick.current && event.detail > 0) {
        event.preventDefault();
        event.stopPropagation();
      }
    }}>
    {list.isError && <div className={items ? "grid-refresh-error" : "grid-placeholder"}>
      <QueryError error={list.error} retry={() => void list.refetch()} />
    </div>}
    {items?.length === 0 && <p className="grid-placeholder">아직 한자가 없다. 노트를 넣으면 여기에 나온다</p>}
    {!!items?.length && <div className="kanji-grid" ref={gridRef}>
      <GridCells items={items} selected={selected} select={select} />
    </div>}
  </div>;
}
