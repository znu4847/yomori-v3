import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import type { PointerEvent } from "react";
import { JapaneseText } from "../parts/JapaneseText";
import { useApp, useNav } from "../state/app";
import { currentTree, flattenTree, portraitPath } from "../state/trail";
import type { Trail, TrailNode } from "../state/trail";

const portraitQuery = "(orientation: portrait)";
const portrait = () => matchMedia(portraitQuery).matches;
function subscribeOrientation(update: () => void) {
  const media = matchMedia(portraitQuery);
  media.addEventListener("change", update);
  return () => media.removeEventListener("change", update);
}

function nodeHint(node: TrailNode, isCurrent: boolean) {
  if (!node.via_text) return isCurrent ? "지금" : "";
  return "← " + node.via_text + (isCurrent ? " · 지금" : "");
}

function NodeLabel({ node }: { node: TrailNode }) {
  return <span className="trail-label" lang={node.kind === "category" ? undefined : "ja"}>{node.label}</span>;
}

function TrailHeader({ onClear, onExpand }: { onClear: () => void; onExpand?: () => void }) {
  return <header className="trail-heading">
    <h2>지나온 길</h2>
    <div className="trail-actions">
      {onExpand && <button type="button" className="text-button trail-expand" onClick={onExpand}>나무 전체</button>}
      <button type="button" className="text-button trail-clear" onClick={onClear}>비우기</button>
    </div>
  </header>;
}

type Row = ReturnType<typeof flattenTree>[number];

function TrailRow({ row, node, currentTreeRow, select, showDelete, currentRef }: {
  row: Row;
  node: TrailNode;
  currentTreeRow: boolean;
  select: () => void;
  showDelete?: () => void;
  currentRef: React.RefObject<HTMLButtonElement | null>;
}) {
  const press = useRef<{ x: number; y: number; pointer: number; timer: number } | null>(null);
  const held = useRef(false);

  function cancel() {
    if (!press.current) return;
    window.clearTimeout(press.current.timer);
    press.current = null;
  }

  useEffect(() => () => {
    if (press.current) window.clearTimeout(press.current.timer);
  }, []);

  function start(event: PointerEvent<HTMLButtonElement>) {
    if (!showDelete || event.button !== 0 || !event.isPrimary) return;
    cancel();
    held.current = false;
    press.current = {
      x: event.clientX,
      y: event.clientY,
      pointer: event.pointerId,
      timer: window.setTimeout(() => {
        held.current = true;
        showDelete();
      }, 500),
    };
  }

  function move(event: PointerEvent<HTMLButtonElement>) {
    const old = press.current;
    if (old && old.pointer === event.pointerId && Math.hypot(event.clientX - old.x, event.clientY - old.y) > 10) cancel();
  }

  const hint = nodeHint(node, row.isCurrent);
  return <button type="button" ref={row.isCurrent ? currentRef : undefined}
    className={"trail-row" + (!row.onPath && currentTreeRow ? " off-path" : "") + (row.isCurrent ? " current" : "")}
    aria-current={row.isCurrent || undefined} onPointerDown={start} onPointerMove={move}
    onPointerUp={cancel} onPointerLeave={cancel} onPointerCancel={cancel}
    onContextMenu={showDelete ? (event) => event.preventDefault() : undefined}
    onClick={(event) => {
      if (held.current && event.detail > 0) {
        held.current = false;
        return;
      }
      select();
    }}>
    {row.symbols.map((symbol, index) => <span className="trail-symbol" aria-hidden="true" key={index}>{symbol}</span>)}
    <NodeLabel node={node} />
    {hint && <span className="trail-hint"><JapaneseText text={hint} /></span>}
  </button>;
}

function TrailTrees({ onClear, onSelect }: { onClear: () => void; onSelect: (id: string) => void }) {
  const { trail } = useApp();
  const nav = useNav();
  const [deleteId, setDeleteId] = useState<string | null>(null);
  const currentRow = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const deleteArea = useRef<HTMLDivElement>(null);
  const activeTree = currentTree(trail);
  const trees = useMemo(() => trail.trees.map((tree) => ({
    tree, rows: flattenTree(trail, tree),
  })), [trail]);

  useLayoutEffect(() => {
    const row = currentRow.current;
    const scroller = list.current;
    if (!row || !scroller) return;
    const rect = row.getBoundingClientRect();
    const pane = scroller.getBoundingClientRect();
    if (rect.bottom > pane.bottom) scroller.scrollTop += rect.bottom - pane.bottom;
    else if (rect.top < pane.top) scroller.scrollTop += rect.top - pane.top;
  }, [trail.current]);

  useEffect(() => {
    if (deleteId === null) return;
    function dismiss(event: globalThis.PointerEvent) {
      if (event.target instanceof Node && !deleteArea.current?.contains(event.target)) setDeleteId(null);
    }
    document.addEventListener("pointerdown", dismiss);
    return () => document.removeEventListener("pointerdown", dismiss);
  }, [deleteId]);

  return <div className="trail-trees">
    <TrailHeader onClear={onClear} />
    <div className="trail-tree-list" ref={list}>
      {trees.map(({ tree, rows }) => <div className="trail-tree" key={tree.id}>
        {rows.map((row) => <Fragment key={row.nodeId}>
          <TrailRow row={row} node={trail.nodes[row.nodeId]} currentTreeRow={tree === activeTree}
            currentRef={currentRow} select={() => onSelect(row.nodeId)}
            showDelete={row.nodeId === tree.root ? () => setDeleteId(tree.id) : undefined} />
          {row.nodeId === tree.root && deleteId === tree.id && <div className="trail-remove" ref={deleteArea}>
            <button type="button" onClick={() => {
              nav.removeTree(tree.id);
              setDeleteId(null);
            }}>이 나무 지우기</button>
          </div>}
        </Fragment>)}
      </div>)}
    </div>
  </div>;
}

export function TrailStripPath({ trail, open, arrow = "→" }: { trail: Trail; open: () => void; arrow?: string }) {
  return <button type="button" className="trail-strip-path" onClick={open} aria-label="지나온 길 나무 전체 열기">
    {portraitPath(trail).map(({ nodeId, branchCount, isCurrent }, index) => {
      const node = trail.nodes[nodeId];
      return <Fragment key={nodeId}>
        {index > 0 && <span className="trail-arrow" aria-hidden="true">{arrow}</span>}
        <span className={"trail-chip" + (isCurrent ? " current" : "")}>
          <NodeLabel node={node} />
          {branchCount > 1 && <span className="trail-branches">가지 {branchCount}</span>}
          {isCurrent && <span className="trail-hint"><JapaneseText text={nodeHint(node, true)} /></span>}
        </span>
      </Fragment>;
    })}
  </button>;
}

// oneLine은 좁은 화면의 줄이다. 머리 없이 길과 "나무 전체"만 한 줄에 놓는다. 비우기는 올라온 나무에 있다.
function TrailStrip({ open, clear, oneLine }: { open: () => void; clear: () => void; oneLine: boolean }) {
  const { trail } = useApp();
  const strip = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    if (strip.current) strip.current.scrollLeft = strip.current.scrollWidth;
  }, [trail.current, trail.nodes, oneLine]);

  if (oneLine) {
    return <div className="trail-strip one-line">
      <div className="trail-strip-scroll" ref={strip}>
        <TrailStripPath trail={trail} open={open} arrow="›" />
      </div>
      <button type="button" className="text-button trail-expand" onClick={open}>
        나무 전체 <span aria-hidden="true">⌃</span>
      </button>
    </div>;
  }

  return <div className="trail-strip">
    <TrailHeader onClear={clear} onExpand={open} />
    <div className="trail-strip-scroll" ref={strip}>
      <TrailStripPath trail={trail} open={open} />
    </div>
  </div>;
}

// narrow는 좁은 화면의 틀이다. 세로 방향의 줄과 올라오는 나무를 다시 쓰고, 줄만 한 줄로 낮춘다.
export function TrailPane({ narrow = false }: { narrow?: boolean }) {
  const nav = useNav();
  const isPortrait = useSyncExternalStore(subscribeOrientation, portrait);
  const strip = narrow || isPortrait;
  const [sheet, setSheet] = useState(false);
  const [confirm, setConfirm] = useState(false);
  useEffect(() => { if (!strip) setSheet(false); }, [strip]);
  const askClear = () => setConfirm(true);

  return <>
    <aside className="trail-pane" aria-label="지나온 길">
      {strip
        ? <TrailStrip open={() => setSheet(true)} clear={askClear} oneLine={narrow} />
        : <TrailTrees onClear={askClear} onSelect={nav.goTo} />}
    </aside>
    {strip && sheet && <div className="overlay sheet-overlay">
      <button type="button" className="scrim" aria-label="나무 닫기" onClick={() => setSheet(false)} />
      <section className="trail-sheet" role="dialog" aria-modal="true" aria-label="지나온 길">
        <span className="sheet-grip" aria-hidden="true" />
        <TrailTrees onClear={askClear} onSelect={(id) => {
          nav.goTo(id);
          setSheet(false);
        }} />
      </section>
    </div>}
    {confirm && <div className="overlay confirm-overlay">
      <button type="button" className="scrim" aria-label="취소" onClick={() => setConfirm(false)} />
      <section className="confirm-dialog" role="alertdialog" aria-modal="true" aria-labelledby="clear-trail-title">
        <h2 id="clear-trail-title">지나온 길을 모두 지운다</h2>
        <div>
          <button type="button" onClick={() => setConfirm(false)}>취소</button>
          <button type="button" className="delete-confirm" onClick={() => {
            nav.clearAll();
            setConfirm(false);
          }}>지우기</button>
        </div>
      </section>
    </div>}
  </>;
}
