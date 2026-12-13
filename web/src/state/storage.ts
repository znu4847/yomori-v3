// 공개 실습(관문)에서는 데모와 내 단어장이 한 주소에 있다. 관문이 화면에 `window.yomoriSpace`를 적어 주면
// 화면 기억(지나온 길, 고른 목록, 관리의 탭)을 쪽마다 따로 둔다. 한쪽에서 보던 한자가 다른 쪽에서 "없는 단어"로 열리지 않게.
// 관문이 없으면(관리자의 8790) 키는 그대로다. 명세 "v3 개요"의 "공개 실습"
declare global {
  interface Window {
    yomoriSpace?: unknown;
  }
}

export function scopedKey(key: string): string {
  const space = typeof window === "undefined" ? undefined : window.yomoriSpace;
  if (space !== "demo" && space !== "mine") return key;
  return key.startsWith("yomori.") ? `yomori.${space}.${key.slice("yomori.".length)}` : `yomori.${space}.${key}`;
}

export function readLocal(key: string): string | null {
  try {
    return localStorage.getItem(scopedKey(key));
  } catch {
    return null;
  }
}

export function writeLocal(key: string, value: string) {
  try {
    localStorage.setItem(scopedKey(key), value);
  } catch {
    // 저장할 수 없는 탭에서도 현재 화면은 유지한다.
  }
}
