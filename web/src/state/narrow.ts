import { useSyncExternalStore } from "react";

// 폭이 600보다 좁으면 좁은 화면의 틀(아이폰)을 쓴다. 아이패드는 세로(1024)에서도 넓은 틀이다.
const NARROW_QUERY = "(max-width: 599.98px)";

export function isNarrow() {
  return typeof matchMedia === "function" && matchMedia(NARROW_QUERY).matches;
}

function subscribe(update: () => void) {
  const media = matchMedia(NARROW_QUERY);
  media.addEventListener("change", update);
  return () => media.removeEventListener("change", update);
}

export function useNarrow() {
  // 서버에서 그릴 때(시험)도 지금의 폭을 따른다. matchMedia가 없으면 넓은 화면이다.
  return useSyncExternalStore(subscribe, isNarrow, isNarrow);
}
