// 구체를 다 가리는 화면(퀴즈, 관계 지도)이 떠 있는가. 구체 화면은 그동안 구체를 그리지 않는다(그래픽 가속이 없는 기기에서 아깝다).
// 가리는 화면은 useCoverSphere를 부르고, 구체 화면은 useSphereCovered로 본다. 지금 화면(바둑판)에서는 아무도 보지 않는다.
import { useEffect, useSyncExternalStore } from "react";

let covers = 0;
const listeners = new Set<() => void>();

function emit() {
  for (const listener of listeners) listener();
}

// 가린다. 돌려받은 것을 부르면 걷는다. 두 번 불러도 한 번만 걷는다.
export function coverSphere(): () => void {
  covers++;
  emit();
  let lifted = false;
  return () => {
    if (lifted) return;
    lifted = true;
    covers--;
    emit();
  };
}

export function useCoverSphere(active = true) {
  useEffect(() => (active ? coverSphere() : undefined), [active]);
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

export function isSphereCovered(): boolean {
  return covers > 0;
}

export function useSphereCovered(): boolean {
  return useSyncExternalStore(subscribe, isSphereCovered, () => false);
}
