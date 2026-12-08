import { useRef } from "react";
import type { PointerEvent } from "react";
import { GRID_STEP, MAX_GRID_SIZE, MIN_GRID_SIZE, useGridSize } from "../state/grid-size";
import type { GridSizeStore } from "../state/grid-size";

export function GridZoom({ store }: { store: GridSizeStore }) {
  const size = useGridSize(store);
  const drag = useRef<number | null>(null);
  const control = useRef<HTMLDivElement>(null);

  function setAndSave(next: number) {
    store.set(next);
    store.save();
  }

  function track(event: PointerEvent<HTMLInputElement>) {
    const rect = control.current!.getBoundingClientRect();
    const ratio = (event.clientY - rect.top) / rect.height;
    store.set(MAX_GRID_SIZE - ratio * (MAX_GRID_SIZE - MIN_GRID_SIZE));
  }

  function finish(event: PointerEvent<HTMLInputElement>) {
    if (event.pointerId !== drag.current) return;
    drag.current = null;
    store.save();
  }

  return <div className="grid-zoom">
    <button type="button" className="zoom-button" aria-label="한자 칸 확대" disabled={size === MAX_GRID_SIZE}
      onClick={() => setAndSave(store.getSnapshot() + GRID_STEP)}>＋</button>
    <div className="zoom-control" ref={control}>
      <div className="zoom-track" aria-hidden="true">
        <span className="zoom-thumb" style={{ top: ((MAX_GRID_SIZE - size) / (MAX_GRID_SIZE - MIN_GRID_SIZE)) * 100 + "%" }} />
      </div>
      <input className="zoom-input" type="range" min={MIN_GRID_SIZE} max={MAX_GRID_SIZE} step={GRID_STEP}
        value={size} aria-label="한자 칸 크기" aria-orientation="vertical"
        onChange={(event) => setAndSave(event.currentTarget.valueAsNumber)}
        onPointerDown={(event) => {
          if (drag.current !== null || event.button !== 0) return;
          event.preventDefault();
          event.currentTarget.focus({ preventScroll: true });
          event.currentTarget.setPointerCapture(event.pointerId);
          drag.current = event.pointerId;
          track(event);
        }}
        onPointerMove={(event) => { if (event.pointerId === drag.current) track(event); }}
        onPointerUp={finish} onPointerCancel={finish} onLostPointerCapture={finish} />
    </div>
    <button type="button" className="zoom-button" aria-label="한자 칸 축소" disabled={size === MIN_GRID_SIZE}
      onClick={() => setAndSave(store.getSnapshot() - GRID_STEP)}>－</button>
    <output className="zoom-value">{size}</output>
  </div>;
}
