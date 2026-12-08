// 아래에 뜬 카드에 가려진 칸을 카드 위로 올려 보이게 한다. 카드가 닫히면 settle로 되돌린다.
const GAP = 8;

let padded: { scroller: HTMLElement; before: string } | null = null;

function scrollerOf(element: HTMLElement) {
  for (let node = element.parentElement; node; node = node.parentElement) {
    const overflow = getComputedStyle(node).overflowY;
    if (overflow === "auto" || overflow === "scroll") return node;
  }
  return null;
}

type Box = { left: number; right: number; top: number; bottom: number };

// 칸이 카드에 가려졌으면 얼마나 올려야 카드 위로 나오는가. 가려지지 않았으면 0.
// floor는 목록의 위 끝이다. 카드가 높아(휴대폰의 관계 영역) 칸이 들어갈 틈이 없어도 칸을 그 위로 밀어 올려 숨기지 않는다.
export function liftNeed(cell: Box, card: Box, floor = -Infinity) {
  if (cell.right <= card.left || cell.left >= card.right) return 0;
  return Math.max(0, Math.min(cell.bottom - (card.top - GAP), cell.top - floor));
}

export function liftAbove(cell: HTMLElement, card: DOMRect) {
  if (!cell.isConnected) return;
  const scroller = scrollerOf(cell);
  if (!scroller) return;
  const need = liftNeed(cell.getBoundingClientRect(), card, scroller.getBoundingClientRect().top);
  if (!need) return;
  // 목록의 끝에 있는 칸은 올릴 곳이 없다. 카드가 떠 있는 동안만 아래를 비워 준다.
  const room = scroller.scrollHeight - scroller.clientHeight - scroller.scrollTop;
  if (need > room) {
    if (padded && padded.scroller !== scroller) settle();
    padded ??= { scroller, before: scroller.style.paddingBottom };
    scroller.style.paddingBottom = parseFloat(getComputedStyle(scroller).paddingBottom) + need - room + "px";
  }
  scroller.scrollBy({ top: need, behavior: "smooth" });
}

export function settle() {
  if (!padded) return;
  padded.scroller.style.paddingBottom = padded.before;
  padded = null;
}
