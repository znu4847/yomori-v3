import { useLayoutEffect, useRef } from "react";
import { fixRows, fixTarget, useFixList } from "../api/fixes";
import type { Fix } from "../api/fixes";
import { QueryError } from "../parts/Feedback";
import { FixLine } from "../parts/ReviewBand";
import { reveal } from "../parts/reveal";
import type { PickerProps } from "../registry";
import { useApp, useNav } from "../state/app";

// 고르는 곳의 확인 목록. 검사가 남긴 후보를 모아 보고 그 자리에서 고치거나 닫는다. 줄의 단어를 누르면 상세가 가운데에 열린다.
// 문형과 문법 노트의 후보는 아직 열 곳이 없어 줄 머리에 글로만 적는다.
export function ReviewList({ compact, visible, canOpen }: PickerProps) {
  const { trail } = useApp();
  const nav = useNav();
  const list = useFixList();
  const root = useRef<HTMLDivElement>(null);
  const current = trail.current ? trail.nodes[trail.current] : null;
  const rows = list.data ? fixRows(list.data.items) : undefined;
  const loaded = rows !== undefined;

  function isCurrent(fix: Fix) {
    if (!current) return false;
    return fix.word ? current.kind === "word" && current.key === fix.word.id
      : current.kind === "kanji" && current.key === fix.kanji?.char;
  }

  function open(fix: Fix) {
    if (fix.word) nav.openFromPicker("확인", { kind: "word", key: fix.word.id, label: fix.word.surface });
    else if (fix.kanji) nav.openFromPicker("확인", { kind: "kanji", key: fix.kanji.char, label: fix.kanji.char });
  }

  // 좁아지거나 다시 보일 때 가운데에 열린 것의 줄이 가려져 있으면 데려온다.
  useLayoutEffect(() => {
    const scroller = root.current?.closest<HTMLElement>(".picker-view");
    const row = root.current?.querySelector<HTMLElement>(".fix-line.selected");
    if (visible && scroller && row) reveal(scroller, row);
  }, [compact, visible, current?.kind, current?.key, loaded]);

  return <div ref={root} className={"review-list" + (compact ? " compact" : "")}>
    <h1>확인{rows && <span className="review-count">{rows.length}</span>}</h1>
    {list.isError && <QueryError error={list.error} retry={() => void list.refetch()} />}
    {rows && (rows.length
      ? <ul className="fix-lines">
          {rows.map(({ fix }, index) => <FixLine key={fixTarget(fix) + fix.id} row={rows[index]} listed
            selected={isCurrent(fix)}
            onOpen={(fix.kind === "word" || fix.kind === "kanji") && canOpen(fix.kind) ? open : undefined} />)}
        </ul>
      : <p className="review-empty">확인할 것이 없다</p>)}
  </div>;
}
