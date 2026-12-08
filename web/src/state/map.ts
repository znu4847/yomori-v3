// 관계 지도가 열려 있는가. 메뉴의 "지도"와 상세의 머리의 "지도"가 열고, 늘 떠 있는 MapHost가 읽는다.
import { useSyncExternalStore } from "react";
import type { MapCenter } from "../api/map";

// center가 null이면 지금 보는 항목을 가운데로 연다(메뉴에서 연 때).
export type MapRequest = { center: MapCenter | null; opened: number };

let current: MapRequest | null = null;
const listeners = new Set<() => void>();

function set(next: MapRequest | null) {
  current = next;
  for (const listener of listeners) listener();
}

export function openMap(center: MapCenter | null = null) {
  set({ center, opened: Date.now() });
}

export function closeMap() {
  set(null);
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function useMapRequest() {
  return useSyncExternalStore(subscribe, () => current, () => current);
}
