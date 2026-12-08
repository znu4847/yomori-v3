// 표기의 자리. 읽기까지 든 자리 전체가 한자의 것이고, 누르면 가장 가까운 한자의 카드가 뜬다.
// 가나와 읽기, 빈 곳은 가장 가까운 한자의 자리에 든다.
// 단어 칸과 단어 상세 맨 위의 표기가 함께 쓴다. specs/screens/kanji-peek.md의 "누르는 자리"를 따른다.
import { useId } from "react";
import type { MouseEvent } from "react";
import { pressPeek, usePeek } from "../state/peek";

type Box = { left: number; right: number; top: number; bottom: number };

// 누른 점의 주인인 글자. 줄을 먼저 고르고(표기가 두 줄로 넘어갔을 때) 그 줄에서 옆으로 가장 가까운 글자를 고른다.
// 위아래의 거리는 따지지 않으므로 글자마다의 자리는 반듯한 세로 띠다. 거리가 같으면 앞의 글자다. 글자가 없으면 -1.
export function nearestBox(boxes: readonly Box[], x: number, y: number) {
  const lines: { top: number; bottom: number; items: number[] }[] = [];
  boxes.forEach((box, index) => {
    const middle = (box.top + box.bottom) / 2;
    const line = lines.find(({ top, bottom }) => middle > top && middle < bottom);
    if (!line) return void lines.push({ top: box.top, bottom: box.bottom, items: [index] });
    line.top = Math.min(line.top, box.top);
    line.bottom = Math.max(line.bottom, box.bottom);
    line.items.push(index);
  });
  const least = <T,>(items: readonly T[], distance: (item: T) => number) =>
    items.reduce<T | undefined>((best, item) => (best === undefined || distance(item) < distance(best) ? item : best), undefined);
  const line = least(lines, ({ top, bottom }) => Math.max(top - y, 0, y - bottom));
  return least(line?.items ?? [], (index) => Math.max(boxes[index].left - x, 0, x - boxes[index].right)) ?? -1;
}

export function useKanjiZone({ surface, kanji, exclude, go }: {
  surface: string;
  // 표기에 든 한자
  kanji: readonly string[];
  // 지금 보고 있는 한자. 눌러도 카드가 뜨지 않는다.
  exclude?: string;
  // 카드의 "한자 상세"가 할 일
  go: (char: string) => void;
}) {
  const id = useId();
  const peek = usePeek();
  const chars = Array.from(surface);
  const pressable = (char: string) => char !== exclude && kanji.includes(char);

  function press(event: MouseEvent<HTMLElement>) {
    // 자판으로 누른 것은 그 글자다. 손가락과 마우스는 어디를 눌렀든 누른 점에서 가장 가까운 한자다.
    // 가장 가까운 것이 지금 보고 있는 한자이면 아무 일도 일어나지 않는다.
    const owners = Array.from(event.currentTarget.querySelectorAll<HTMLElement>(".word-kanji, .word-kanji-self"));
    const focused = event.detail === 0 && event.target instanceof Element
      ? event.target.closest<HTMLElement>(".word-kanji") : null;
    const owner = focused
      ?? owners[nearestBox(owners.map((item) => item.getBoundingClientRect()), event.clientX, event.clientY)];
    if (!(owner instanceof HTMLButtonElement)) return;
    const char = owner.textContent ?? "";
    pressPeek({ char, source: id + ":" + owner.dataset.at, anchor: owner, go: () => go(char) });
  }

  const glyphs = chars.map((char, index) => pressable(char)
    ? <button type="button" key={index} className="word-kanji" data-at={index} aria-haspopup="dialog"
        aria-expanded={peek?.source === id + ":" + index}>{char}</button>
    : <span key={index} className={char === exclude && kanji.includes(char) ? "word-kanji-self" : undefined}>{char}</span>);
  // 누를 한자가 없어도 누름은 여기서 받는다. 아무 일도 일어나지 않는다.
  // 받는 것이 없으면 아이패드가 손가락 가까이의 누를 것(뜻의 자리)을 대신 누를 수 있다.
  const zone = chars.some(pressable) ? { onClick: press, "data-kanji-zone": "" } : { onClick: press };
  return { zone, glyphs };
}
