// 한자 카드(화면 아래에서 올라오는 것)에 지금 무엇이 떠 있는가. specs/screens/kanji-peek.md를 따른다.
import { useSyncExternalStore } from "react";

export type Peek = {
  char: string;
  // 누른 한자의 자리. 같은 한자가 여러 칸에 있어도 누른 것 하나만 가리킨다.
  source: string;
  // 누른 한자의 글자. 카드에 가려지면 이것이 든 칸을 올려 보이게 한다.
  anchor: HTMLElement;
  // "한자 상세"를 눌렀을 때 할 일. 지나온 길에 남는 말은 누른 곳이 정한다.
  go: () => void;
};

let current: Peek | null = null;
const listeners = new Set<() => void>();

function set(next: Peek | null) {
  if (next === current) return;
  current = next;
  for (const listener of listeners) listener();
}

// 카드가 떠 있는 한자를 다시 누르면 닫는다. 다른 한자를 누르면 내용이 바뀐다.
export function pressPeek(peek: Peek) {
  set(current?.source === peek.source ? null : peek);
}

export function closePeek() {
  set(null);
}

export function currentPeek() {
  return current;
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function usePeek() {
  return useSyncExternalStore(subscribe, currentPeek, currentPeek);
}
