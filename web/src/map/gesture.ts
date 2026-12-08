// 관계 지도의 손동작. 누르기(가운데 바꾸기), 두 번 누르기(열기), 끌기(옮기기), 두 손가락(넓히기와 좁히기)을 가른다.
// specs/screens/relation-map.md의 "손동작"에 있는 값을 쓴다.
import type { Layout } from "./layout";

// 화면의 자리 = 지도의 자리 × s + (x, y)
export type Camera = { x: number; y: number; s: number };

export const MIN_SCALE = 0.2;
export const MAX_SCALE = 3;
// 이만큼 움직이면 누르기가 아니라 끌기다.
export const MOVE_SLOP = 10;
// 이보다 오래 누르고 있으면 누르기로 치지 않는다.
export const TAP_TIME = 600;
// 두 번 누르기: 첫 누르기에서 이 시간과 거리 안에 다시 누르면 첫 누르기의 점을 연다.
export const DOUBLE_TAP_TIME = 350;
export const DOUBLE_TAP_DISTANCE = 30;
// 점의 누르는 자리는 화면에서 이보다 작아지지 않는다.
export const TOUCH_TARGET = 44;

const clamp = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value));

export function toWorld(camera: Camera, x: number, y: number) {
  return { x: (x - camera.x) / camera.s, y: (y - camera.y) / camera.s };
}

// 지도 전체가 화면에 들어오게 맞춘다. 너무 작아지면 min에서 멈추고 가운데의 점(0, 0)을 화면 가운데에 둔다.
export function fitCamera(box: { left: number; right: number; top: number; bottom: number },
  width: number, height: number, { min, max = 1.2, margin = 24, focus = { x: 0, y: 0 } }: {
    min: number; max?: number; margin?: number; focus?: { x: number; y: number };
  }): Camera {
  const boxWidth = box.right - box.left + margin * 2;
  const boxHeight = box.bottom - box.top + margin * 2;
  const fit = Math.min(width / boxWidth, height / boxHeight);
  const s = clamp(fit, min, max);
  const middle = s > fit
    ? focus
    : { x: (box.left + box.right) / 2, y: (box.top + box.bottom) / 2 };
  return { s, x: width / 2 - middle.x * s, y: height / 2 - middle.y * s };
}

// 누른 자리의 점. 화면에서 작아진 점도 44×44의 자리를 갖는다. 여럿이 걸리면 가운데가 가장 가까운 것이다.
export function hitTest(layout: Layout, camera: Camera, x: number, y: number): string | null {
  let best: string | null = null;
  let bestDistance = Infinity;
  for (const [id, box] of layout) {
    const cx = box.x * camera.s + camera.x;
    const cy = box.y * camera.s + camera.y;
    const halfW = Math.max(box.w * camera.s, TOUCH_TARGET) / 2;
    const halfH = Math.max(box.h * camera.s, TOUCH_TARGET) / 2;
    if (Math.abs(x - cx) > halfW || Math.abs(y - cy) > halfH) continue;
    const distance = Math.hypot(x - cx, y - cy);
    if (distance < bestDistance) {
      best = id;
      bestDistance = distance;
    }
  }
  return best;
}

type Point = { x: number; y: number };
export type GestureHandlers = {
  camera(): Camera;
  setCamera(camera: Camera): void;
  hit(x: number, y: number): string | null;
  tap(id: string): void;
  doubleTap(id: string): void;
  now(): number;
};

// 손가락의 자리를 받아 동작으로 바꾼다. 화면에 붙이는 것은 RelationMap이 한다.
export function createGestures(handlers: GestureHandlers) {
  const pointers = new Map<number, Point>();
  let mode: "idle" | "press" | "pan" | "pinch" = "idle";
  let press: { point: Point; time: number; id: string | null } | null = null;
  let last: Point | null = null;
  let pinch: { distance: number; world: Point; camera: Camera } | null = null;
  let lastTap: { point: Point; time: number; id: string | null } | null = null;

  const pair = () => [...pointers.values()].slice(0, 2);
  const middle = (a: Point, b: Point) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 });

  function startPinch() {
    const [a, b] = pair();
    const camera = handlers.camera();
    const center = middle(a, b);
    pinch = { distance: Math.max(Math.hypot(a.x - b.x, a.y - b.y), 1), world: toWorld(camera, center.x, center.y), camera };
    mode = "pinch";
    press = null;
    // 두 손가락이 닿으면 앞의 누르기와 이어서 두 번 누르기로 치지 않는다.
    lastTap = null;
  }

  // 두 손가락 가운데 하나가 떨어졌을 때. 한 손가락이 남으면 그 손가락으로 이어서 옮긴다. 누르기로 치지 않는다.
  function afterPinch() {
    if (pointers.size === 1) {
      mode = "pan";
      last = [...pointers.values()][0];
    } else if (pointers.size >= 2) {
      startPinch();
    } else {
      mode = "idle";
    }
  }

  return {
    down(pointer: number, x: number, y: number) {
      pointers.set(pointer, { x, y });
      if (pointers.size >= 2) {
        startPinch();
        return;
      }
      mode = "press";
      press = { point: { x, y }, time: handlers.now(), id: handlers.hit(x, y) };
      last = { x, y };
    },
    move(pointer: number, x: number, y: number) {
      if (!pointers.has(pointer)) return;
      pointers.set(pointer, { x, y });
      if (mode === "press" && press && Math.hypot(x - press.point.x, y - press.point.y) > MOVE_SLOP) {
        mode = "pan";
        press = null;
      }
      if (mode === "pan" && last) {
        const camera = handlers.camera();
        handlers.setCamera({ ...camera, x: camera.x + x - last.x, y: camera.y + y - last.y });
        last = { x, y };
      }
      if (mode === "pinch" && pinch && pointers.size >= 2) {
        const [a, b] = pair();
        const center = middle(a, b);
        const s = clamp(pinch.camera.s * Math.hypot(a.x - b.x, a.y - b.y) / pinch.distance, MIN_SCALE, MAX_SCALE);
        handlers.setCamera({ s, x: center.x - pinch.world.x * s, y: center.y - pinch.world.y * s });
      }
    },
    up(pointer: number, x: number, y: number) {
      if (!pointers.has(pointer)) return;
      pointers.delete(pointer);
      if (mode === "pinch") {
        afterPinch();
        return;
      }
      if (mode === "press" && press && handlers.now() - press.time <= TAP_TIME) {
        const time = handlers.now();
        const point = { x, y };
        if (lastTap && time - lastTap.time <= DOUBLE_TAP_TIME
          && Math.hypot(point.x - lastTap.point.x, point.y - lastTap.point.y) <= DOUBLE_TAP_DISTANCE) {
          const id = lastTap.id;
          lastTap = null;
          if (id) handlers.doubleTap(id);
        } else {
          lastTap = { point, time, id: press.id };
          if (press.id) handlers.tap(press.id);
        }
      }
      mode = pointers.size ? mode : "idle";
      press = null;
    },
    // 브라우저가 손가락을 거둔 것이다. 누르기로 치지 않는다.
    cancel(pointer: number) {
      if (!pointers.has(pointer)) return;
      pointers.delete(pointer);
      press = null;
      if (mode === "pinch") afterPinch();
      else if (!pointers.size) mode = "idle";
    },
  };
}
