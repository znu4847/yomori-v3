// 스크롤 영역 밖에 있는 칸을 가운데로 데려온다. 보이고 있으면 그대로 둔다.
export function reveal(scroller: HTMLElement, cell: HTMLElement) {
  const top = scroller.getBoundingClientRect().top + scroller.clientTop;
  const height = scroller.clientHeight;
  const rect = cell.getBoundingClientRect();
  if (rect.top < top || rect.bottom > top + height) {
    scroller.scrollTop += rect.top + rect.height / 2 - (top + height / 2);
  }
}
