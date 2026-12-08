import { useSyncExternalStore } from "react";
import { readLocal, writeLocal } from "./storage";

export const MIN_GRID_SIZE = 48;
export const MAX_GRID_SIZE = 96;
export const GRID_STEP = 8;
const DEFAULT_GRID_SIZE = 64;
const GRID_SIZE_KEY = "yomori.gridSize";

export function snapGridSize(size: number) {
  return Math.min(MAX_GRID_SIZE, Math.max(MIN_GRID_SIZE, Math.round(size / GRID_STEP) * GRID_STEP));
}

export function createGridSizeStore() {
  const stored = Number(readLocal(GRID_SIZE_KEY));
  let size = stored >= MIN_GRID_SIZE && stored <= MAX_GRID_SIZE && stored % GRID_STEP === 0
    ? stored : DEFAULT_GRID_SIZE;
  const listeners = new Set<() => void>();

  return {
    getSnapshot: () => size,
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => { listeners.delete(listener); };
    },
    set(next: number) {
      const snapped = snapGridSize(next);
      if (snapped === size) return;
      size = snapped;
      for (const listener of listeners) listener();
    },
    save() { writeLocal(GRID_SIZE_KEY, String(size)); },
  };
}

export type GridSizeStore = ReturnType<typeof createGridSizeStore>;

export function useGridSize(store: GridSizeStore) {
  return useSyncExternalStore(store.subscribe, store.getSnapshot);
}
