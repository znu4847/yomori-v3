// 관계 지도를 캔버스에 그리고 손가락을 받는다. specs/screens/relation-map.md의 "놓는 방법"과 "손동작".
// 점은 가운데에서 펼쳐져 힘으로 자리를 잡는다(graph/force.ts). 모습은 구체의 되돌아보기와 같다(graph/draw.ts).
// 매 프레임의 일은 React 상태를 거치지 않는다(requestAnimationFrame과 이 객체의 필드).
// React 쪽(screens/RelationMap.tsx)은 지도, 지나온 길 겹치기, 화면의 모양이 바뀔 때만 이 객체의 메서드를 부른다.
import type { MapData, MapEdgeKind, MapNode } from "../api/map";
import { DARK, drawLines, drawNode, drawTrail, kanjiLook, lookBox, pillLook } from "../graph/draw";
import type { GraphColors, LineStyle, NodeLook } from "../graph/draw";
import { HEAT_FLOOR, maxSpeed, stepForce } from "../graph/force";
import type { Body } from "../graph/force";
import { MAX_SCALE, MIN_SCALE, createGestures, fitCamera, hitTest } from "./gesture";
import type { Camera } from "./gesture";
import { layoutMap, textWidth } from "./layout";
import type { Layout } from "./layout";
import type { TrailOverlay } from "./trail";

// 카테고리의 색. 받은 차례대로 돌아가며 쓴다. 어두운 바탕에 맞춘 밝은 색이다
export const HUB_COLORS = ["#7aa2ff", "#f0a24b", "#ff6b6f", "#4cc38a", "#b58cff", "#4fc3d9"];

// 처음 열 때 고리 배치(layout.ts)를 이만큼 줄인 자리에서 출발한다. 가운데에서 차례대로 펼쳐진다
const SEED = 0.05;
// 점과 점 사이에 비워 두는 거리
const GAP = 6;
// 사라지는 점이 흐려지는 시간
const FADE = 320;
// 가운데의 뜻(점 아래의 작은 글)이 차지하는 높이
const CAPTION = 22;
const CAPTION_CHARS = 18;
// 화면에 맞추는 배율의 위 끝. 점이 적을 때 너무 커지지 않게 한다
const FIT_MAX = 1.2;
const FIT_MARGIN = 20;
// 화면에 맞추는 빠르기(한 걸음에 남은 거리의 몫)
const FIT_FOLLOW = 0.08;
// 이보다 느리고 다 식었으면 멈춘 것으로 보고 그리지 않는다
const REST_SPEED = 0.05;
const CALM_STEPS = 180;
// 지나온 길의 점선만 흐를 때는 초당 30번만 그린다
const DASH_FRAME = 31;

export type MapPoint = Body & { id: string; node: MapNode; look: NodeLook; w: number; h: number };
type Ghost = { x: number; y: number; look: NodeLook; since: number };

export type Measure = (look: NodeLook) => { w: number; h: number };

// 캔버스 없이 상자를 어림한다(시험). 화면은 글자를 재어 쓴다
export const roughMeasure: Measure = (look) => {
  if (look.shape === "circle") return { w: look.radius * 2, h: look.radius * 2 };
  const note = look.note ? 6 + textWidth(look.note, look.size * 0.85) : 0;
  return { w: Math.max(textWidth(look.label, look.size) + note + 14, look.radius * 2), h: look.radius * 2 };
};

function hexAlpha(hex: string, alpha: number) {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${n >> 16}, ${n >> 8 & 255}, ${n & 255}, ${alpha})`;
}

// 카테고리의 알약 바탕. 그 색을 어두운 바탕에 조금 섞은 것이다(아래의 줄이 비치지 않게 불투명하다)
function hubFill(hex: string) {
  const n = parseInt(hex.slice(1), 16);
  const mix = (c: number, base: number) => Math.round(base + (c - base) * 0.24);
  return `rgb(${mix(n >> 16, 16)}, ${mix(n >> 8 & 255, 20)}, ${mix(n & 255, 34)})`;
}

// 줄의 모습. 옅은 흰 줄이 바탕이고, 종류는 색과 점선으로 가르되 시끄럽지 않게 옅게 둔다
function edgeStyle(kind: MapEdgeKind, colors: GraphColors, hub?: string): LineStyle {
  switch (kind) {
    case "same_on": return { color: "rgba(240, 162, 75, 0.55)", dash: [5, 4] };
    case "similar": return { color: "rgba(76, 195, 138, 0.6)", dash: [2, 4] };
    case "동의": case "유의": return { color: "rgba(255, 255, 255, 0.36)", dash: [2, 4] };
    case "반의": return { color: "rgba(255, 107, 111, 0.55)", dash: [6, 4] };
    case "category_word": return { color: hub ? hexAlpha(hub, 0.34) : colors.line };
    default: return { color: colors.line };
  }
}

export type Model = {
  points: MapPoint[];
  index: Map<string, number>;
  edges: [number, number][];
  // 줄의 모습마다 묶은 것
  lines: { style: LineStyle; pairs: [number, number][] }[];
  // 지나온 길의 선
  trail: [number, number][];
  center: number;
  heat: number;
  // 다 식은 뒤의 걸음 수. 아주 느리게 떠도는 점이 남아도 이만큼 지나면 멈춘다
  calm: number;
};

export function emptyModel(): Model {
  return { points: [], index: new Map(), edges: [], lines: [], trail: [], center: -1, heat: HEAT_FLOOR, calm: 0 };
}

// 가운데의 뜻은 한 줄로 짧게 둔다
const clip = (text: string) => [...text].length > CAPTION_CHARS ? [...text].slice(0, CAPTION_CHARS - 1).join("") + "…" : text;

// 점의 모습. 가운데와 지나온 길의 자리는 파란 테두리와 파란 글자다
export function lookOf(node: MapNode, data: MapData, colors: GraphColors, overlay: TrailOverlay | null,
  hub: Map<string, string>, related: Map<string, MapEdgeKind>): NodeLook {
  const center = node.id === data.center;
  const numbers = overlay?.numbers.get(node.id);
  const main = !!numbers;
  let look: NodeLook;
  if (node.kind === "kanji") {
    look = kanjiLook(colors, node.label, { main, center });
    if (center && node.gloss) look.caption = clip(node.gloss);
    if (!center && !main) {
      const kind = related.get(node.id);
      if (kind === "same_on") look.stroke = "rgba(240, 162, 75, 0.85)";
      if (kind === "similar") look.stroke = "rgba(76, 195, 138, 0.85)";
      if (node.status === "임시") {
        look.dashed = true;
        look.text = colors.prov;
      }
    }
  } else if (node.kind === "word") {
    look = pillLook(colors, node.label, { main, center });
    if (center && node.gloss) look.caption = clip(node.gloss);
    // 카테고리 관점에서 가운데에 해당하는 단어
    if (!center && !main && node.focus) {
      look.stroke = "rgba(255, 255, 255, 0.6)";
      look.strokeWidth = 1.5;
      look.alpha = 1;
    }
  } else {
    const color = hub.get(node.id) ?? colors.blue;
    look = {
      shape: "pill", label: node.label, note: String(node.count), radius: node.focus ? 18 : 15, size: node.focus ? 16 : 14,
      bold: true, fill: hubFill(color), stroke: color, strokeWidth: node.focus || main ? 2.5 : 1.5,
      halo: node.focus ? hexAlpha(color, 0.2) : undefined,
    };
    if (main) look.stroke = colors.blue;
  }
  if (numbers) look.badge = numbers.join("·");
  return look;
}

// 줄의 쉬는 길이. 큰 점끼리는 그만큼 길다
function restOf(a: MapPoint, b: MapPoint) {
  return 30 + (Math.max(a.w, a.h) + Math.max(b.w, b.h)) * 0.32;
}

// 받은 지도로 점을 만든다. 앞의 지도에 있던 점은 제자리에서 이어 가고, 새 점은 이어진 점(먼저 가운데)의 자리에서 나온다.
// 앞의 지도가 없으면 고리 배치를 작게 줄인 자리, 곧 가운데 둘레에서 출발한다.
export function buildModel(data: MapData, before: Model, { aspect, colors, overlay, measure }: {
  aspect: number; colors: GraphColors; overlay: TrailOverlay | null; measure: Measure;
}): { model: Model; gone: MapPoint[] } {
  const hub = new Map<string, string>();
  for (const node of data.nodes) if (node.kind === "category") hub.set(node.id, HUB_COLORS[hub.size % HUB_COLORS.length]);
  const related = new Map<string, MapEdgeKind>();
  for (const edge of data.edges) {
    if ((edge.kind === "same_on" || edge.kind === "similar") && (edge.a === data.center || edge.b === data.center)) {
      related.set(edge.a === data.center ? edge.b : edge.a, edge.kind);
    }
  }
  const fresh = !before.points.length;
  const seeds = fresh ? layoutMap(data, aspect || 1) : null;
  const old = (id: string) => {
    const at = before.index.get(id);
    return at === undefined ? null : before.points[at];
  };
  const neighbors = new Map<string, string[]>();
  for (const edge of data.edges) {
    neighbors.set(edge.a, [...neighbors.get(edge.a) ?? [], edge.b]);
    neighbors.set(edge.b, [...neighbors.get(edge.b) ?? [], edge.a]);
  }
  const points: MapPoint[] = [];
  const index = new Map<string, number>();
  for (const node of data.nodes) {
    const look = lookOf(node, data, colors, overlay, hub, related);
    const box = measure(look);
    if (look.shape === "pill") look.width = box.w;
    // 가운데의 뜻은 점 아래에 붙는다. 다른 점이 그 글을 덮지 않게 상자를 위아래로 그만큼 키운다
    if (look.caption) box.h += CAPTION * 2;
    const kept = old(node.id);
    let at: { x: number; y: number; vx: number; vy: number };
    if (kept) at = { x: kept.x, y: kept.y, vx: kept.vx, vy: kept.vy };
    else if (seeds) {
      const seed = seeds.get(node.id) ?? { x: 0, y: 0 };
      at = { x: seed.x * SEED + jitter(node.id, 1) * 4, y: seed.y * SEED + jitter(node.id, 2) * 4, vx: 0, vy: 0 };
    } else {
      // 새 점은 이어진 점 가운데 앞의 지도에 있던 것(가운데가 먼저)의 자리에서 나온다
      const links = neighbors.get(node.id) ?? [];
      const from = old(links.includes(data.center) ? data.center : "") ?? links.map(old).find(Boolean) ?? old(data.center);
      const base = from ?? { x: 0, y: 0 };
      at = { x: base.x + jitter(node.id, 1) * 16, y: base.y + jitter(node.id, 2) * 16, vx: 0, vy: 0 };
    }
    index.set(node.id, points.length);
    points.push({ id: node.id, node, look, ...at, w: box.w, h: box.h });
  }
  const edges: [number, number][] = [];
  const groups = new Map<string, { style: LineStyle; pairs: [number, number][] }>();
  for (const edge of data.edges) {
    const a = index.get(edge.a), b = index.get(edge.b);
    if (a === undefined || b === undefined || a === b) continue;
    edges.push([a, b]);
    const hubId = edge.kind === "category_word" ? (points[a].node.kind === "category" ? edge.a : edge.b) : undefined;
    const style = edgeStyle(edge.kind, colors, hubId ? hub.get(hubId) : undefined);
    const key = style.color + (style.dash ?? []).join(",");
    if (!groups.has(key)) groups.set(key, { style, pairs: [] });
    groups.get(key)!.pairs.push([a, b]);
  }
  const trail: [number, number][] = [];
  for (const line of overlay?.lines ?? []) {
    const a = index.get(line.a), b = index.get(line.b);
    if (a !== undefined && b !== undefined) trail.push([a, b]);
  }
  const gone = before.points.filter((point) => !index.has(point.id));
  const added = points.some((point) => !before.index.has(point.id));
  // 처음과 새 점이 생겼을 때는 다시 달군다. 같은 점뿐이면(관점의 차례만 바뀜 등) 조금만 달군다
  const heat = fresh ? 1 : added ? Math.max(before.heat, 0.85) : Math.max(before.heat, 0.3);
  return {
    model: { points, index, edges, lines: [...groups.values()], trail, center: index.get(data.center) ?? -1, heat, calm: 0 },
    gone,
  };
}

// 지나온 길 겹치기가 바뀌면 점의 모습과 길의 선만 바꾼다. 자리는 그대로다
export function restyle(model: Model, data: MapData, { colors, overlay, measure }: {
  colors: GraphColors; overlay: TrailOverlay | null; measure: Measure;
}) {
  const { model: next } = buildModel(data, model, { aspect: 1, colors, overlay, measure });
  return { ...next, heat: Math.max(model.heat, 0.2), calm: 0 };
}

// 한 걸음(1/60초). stretch는 맞춰 넣을 자리의 가로 ÷ 세로다
export function stepModel(model: Model, stretch: number) {
  const points = model.points;
  model.heat = stepForce(points, model.edges, model.heat, {
    rest: (i, j) => restOf(points[i], points[j]),
    stretch,
    anchor: model.center,
    gap: GAP,
  });
  model.calm = model.heat <= HEAT_FLOOR + 1e-6 ? model.calm + 1 : 0;
}

export function settled(model: Model) {
  return model.heat <= HEAT_FLOOR + 1e-6 && (maxSpeed(model.points) < REST_SPEED || model.calm > CALM_STEPS);
}

// 점의 상자를 모은 것
export function modelLayout(model: Model): Layout {
  const layout: Layout = new Map();
  for (const point of model.points) layout.set(point.id, { x: point.x, y: point.y, w: point.w, h: point.h });
  return layout;
}

export function modelBounds(model: Model) {
  let left = Infinity, right = -Infinity, top = Infinity, bottom = -Infinity;
  for (const p of model.points) {
    left = Math.min(left, p.x - p.w / 2);
    right = Math.max(right, p.x + p.w / 2);
    top = Math.min(top, p.y - p.h / 2);
    bottom = Math.max(bottom, p.y + p.h / 2);
  }
  if (left === Infinity) return { left: -1, right: 1, top: -1, bottom: 1 };
  return { left, right, top, bottom };
}

// 같은 입력이면 같은 그림이 나오게 하는 흔들림(-0.5~0.5)
function jitter(key: string, salt: number) {
  let h = 2166136261 ^ salt;
  for (let i = 0; i < key.length; i++) h = Math.imul(h ^ key.charCodeAt(i), 16777619);
  return ((h >>> 0) % 1000) / 1000 - 0.5;
}

export type SceneEvents = {
  tap(id: string): void;
  doubleTap(id: string): void;
};

export class MapScene {
  private ctx: CanvasRenderingContext2D;
  private colors: GraphColors = DARK;
  private model: Model = emptyModel();
  private data: MapData | null = null;
  private overlay: TrailOverlay | null = null;
  private ghosts: Ghost[] = [];
  private camera: Camera = { x: 0, y: 0, s: 1 };
  // 펼쳐지는 동안 화면에 들게 맞춘다. 손을 대면 그만둔다
  private fitting = true;
  private alpha = 0;
  private w = 0;
  private h = 0;
  private dpr = 1;
  private foot = 0;
  private minFit = 0.55;
  private reduced = false;
  private raf = 0;
  private last = 0;
  private clock = 0;
  private moving = false;
  private stats = { frames: 0, steps: 0, ms: 0 };
  private gestures;
  private pointers = new Set<number>();
  private fitLater = false;
  private pinchFrom: { s: number; x: number; y: number } | null = null;
  private disposers: (() => void)[] = [];
  private measure: Measure;

  constructor(private root: HTMLElement, private canvas: HTMLCanvasElement, events: SceneEvents) {
    this.ctx = canvas.getContext("2d")!;
    this.measure = (look) => lookBox(this.ctx, look, this.colors);
    this.reduced = !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    this.readColors();
    this.gestures = createGestures({
      camera: () => this.camera,
      setCamera: (camera) => this.setCamera(camera),
      hit: (x, y) => hitTest(modelLayout(this.model), this.camera, x, y),
      tap: (id) => events.tap(id),
      doubleTap: (id) => events.doubleTap(id),
      now: () => performance.now(),
    });
    this.listen();
    this.resize();
  }

  destroy() {
    cancelAnimationFrame(this.raf);
    this.raf = 0;
    for (const dispose of this.disposers) dispose();
    this.disposers = [];
  }

  // ---------- React 쪽에서 부르는 것 ----------

  // 아래의 가운데 카드가 차지하는 높이와 화면에 맞추는 배율의 아래 끝
  setFrame(foot: number, minFit: number) {
    if (foot === this.foot && minFit === this.minFit) return;
    this.foot = foot;
    this.minFit = minFit;
    this.refit();
    this.wake();
  }

  // 지도와 지나온 길 겹치기를 함께 받는다. 지도가 바뀌면 다시 펼치고, 겹치기만 바뀌면 모습만 바꾼다
  update(data: MapData, overlay: TrailOverlay | null) {
    if (data !== this.data) {
      const first = !this.model.points.length;
      this.data = data;
      this.overlay = overlay;
      const { model, gone } = buildModel(data, this.model, {
        aspect: this.stretch, colors: this.colors, overlay, measure: this.measure,
      });
      this.model = model;
      const now = performance.now();
      this.ghosts = this.reduced ? [] : [...this.ghosts, ...gone.map((p) => ({ x: p.x, y: p.y, look: p.look, since: now }))];
      if (first) this.camera = { x: this.w / 2, y: this.areaHeight / 2, s: FIT_MAX };
      this.refit();
      if (this.reduced) this.settleNow();
    } else if (overlay !== this.overlay) {
      this.overlay = overlay;
      if (this.model.points.length) {
        this.model = restyle(this.model, data, { colors: this.colors, overlay, measure: this.measure });
        if (this.reduced) this.settleNow();
      }
    } else return;
    this.wake();
  }

  // 다시 화면에 맞춘다. 손가락이 닿아 있으면(새 지도가 끄는 중에 왔을 때 등) 뗀 뒤에 맞춘다. 손동작과 다투지 않게 한다
  private refit() {
    if (this.pointers.size) this.fitLater = true;
    else this.fitting = true;
  }

  // 확인용(?fps). 점의 화면 자리와 크기, 움직임의 상태
  debug() {
    const { s, x, y } = this.camera;
    return {
      center: this.model.points[this.model.center]?.id ?? null, heat: this.model.heat, moving: this.moving, fitting: this.fitting, camera: { ...this.camera }, stats: { ...this.stats },
      size: { w: this.w, h: this.h, area: this.areaHeight }, trail: this.model.trail.length, ghosts: this.ghosts.length,
      nodes: this.model.points.map((p) => ({
        id: p.id, label: p.node.label, kind: p.node.kind,
        x: p.x * s + x, y: p.y * s + y, w: p.w * s, h: p.h * s, caption: p.look.caption ?? null, badge: p.look.badge ?? null,
        stroke: p.look.stroke ?? null,
      })),
    };
  }

  // ---------- 손가락 ----------

  private setCamera(camera: Camera) {
    this.camera = camera;
    this.fitting = false;
    this.wake();
  }

  private zoomAt(x: number, y: number, s: number) {
    const next = Math.min(MAX_SCALE, Math.max(MIN_SCALE, s));
    const c = this.camera;
    const wx = (x - c.x) / c.s, wy = (y - c.y) / c.s;
    this.setCamera({ s: next, x: x - wx * next, y: y - wy * next });
  }

  private release(pointer: number) {
    this.pointers.delete(pointer);
    if (!this.pointers.size && this.fitLater) {
      this.fitLater = false;
      this.fitting = true;
      this.wake();
    }
  }

  private local(e: { clientX: number; clientY: number }) {
    const rect = this.canvas.getBoundingClientRect();
    return [e.clientX - rect.left, e.clientY - rect.top] as const;
  }

  private listen() {
    const on = <K extends string>(target: EventTarget, type: K, handler: (e: never) => void, options?: AddEventListenerOptions) => {
      target.addEventListener(type, handler as EventListener, options);
      this.disposers.push(() => target.removeEventListener(type, handler as EventListener, options));
    };
    const cv = this.canvas;
    on(cv, "pointerdown", (e: PointerEvent) => {
      // 마우스는 왼쪽 단추만 받는다
      if (e.pointerType === "mouse" && e.button !== 0) return;
      cv.setPointerCapture?.(e.pointerId);
      this.pointers.add(e.pointerId);
      this.fitting = false;
      this.fitLater = false;
      this.gestures.down(e.pointerId, ...this.local(e));
    });
    on(cv, "pointermove", (e: PointerEvent) => this.gestures.move(e.pointerId, ...this.local(e)));
    on(cv, "pointerup", (e: PointerEvent) => {
      this.gestures.up(e.pointerId, ...this.local(e));
      this.release(e.pointerId);
    });
    on(cv, "pointercancel", (e: PointerEvent) => {
      this.gestures.cancel(e.pointerId);
      this.release(e.pointerId);
    });
    // 손가락을 놓쳤으면(맥에서 ctrl+클릭으로 메뉴가 뜰 때 등) 거둔 것과 같다. 그러지 않으면 사파리의 집기가 막힌 채로 남는다
    on(cv, "lostpointercapture", (e: PointerEvent) => {
      if (!this.pointers.has(e.pointerId)) return;
      this.gestures.cancel(e.pointerId);
      this.release(e.pointerId);
    });
    // 휠은 확대다. 트랙패드 집기는 Chrome에서 ctrlKey가 붙은 wheel로 온다. 작은 값이라 더 세게 받는다
    on(cv, "wheel", (e: WheelEvent) => {
      e.preventDefault();
      const k = e.ctrlKey ? 0.01 : 0.0015;
      // Firefox의 마우스 휠은 줄 단위(deltaMode 1)로 온다. 픽셀로 바꾼다
      const delta = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? this.h : 1);
      this.zoomAt(...this.local(e), this.camera.s * Math.exp(-delta * k));
    }, { passive: false });
    // 맥 사파리의 트랙패드 집기는 gesture 이벤트로 온다. 막지 않으면 사파리가 페이지 전체를 키운다.
    // 손가락 두 개(아이패드)는 pointer 쪽이 맡는다
    on(cv, "gesturestart", (e: Event & { clientX?: number; clientY?: number }) => {
      e.preventDefault();
      const [x, y] = e.clientX === undefined ? [this.w / 2, this.areaHeight / 2] : this.local(e as { clientX: number; clientY: number });
      this.pinchFrom = { s: this.camera.s, x, y };
    }, { passive: false });
    on(cv, "gesturechange", (e: Event & { scale: number }) => {
      e.preventDefault();
      if (!this.pinchFrom || this.pointers.size) return;
      this.zoomAt(this.pinchFrom.x, this.pinchFrom.y, this.pinchFrom.s * e.scale);
    }, { passive: false });
    on(cv, "gestureend", (e: Event) => {
      e.preventDefault();
      this.pinchFrom = null;
    }, { passive: false });
    const observer = new ResizeObserver(() => this.resize());
    observer.observe(this.root);
    this.disposers.push(() => observer.disconnect());
    // 맥의 창을 화소 밀도가 다른 화면으로 옮기면 크기는 그대로여도 다시 맞춘다
    let media: MediaQueryList | null = null;
    const watchDpr = () => {
      media?.removeEventListener("change", watchDpr);
      if (media) this.resize();
      media = window.matchMedia?.(`(resolution: ${window.devicePixelRatio || 1}dppx)`) ?? null;
      media?.addEventListener("change", watchDpr);
    };
    watchDpr();
    this.disposers.push(() => media?.removeEventListener("change", watchDpr));
  }

  // ---------- 준비 ----------

  private readColors() {
    const s = getComputedStyle(this.root);
    const get = (name: string, fallback: string) => s.getPropertyValue(name).trim() || fallback;
    this.colors = {
      ink: get("--graph-ink", DARK.ink),
      sub: get("--graph-sub", DARK.sub),
      prov: get("--graph-prov", DARK.prov),
      blue: get("--graph-blue", DARK.blue),
      line: get("--graph-line", DARK.line),
      panel: get("--graph-node", DARK.panel),
      glow: get("--graph-glow", DARK.glow),
      font: get("--font-ja", DARK.font),
    };
  }

  private get areaHeight() {
    return Math.max(1, this.h - this.foot);
  }

  // 맞춰 넣을 자리의 가로 ÷ 세로. 힘이 점을 그 모양으로 늘어놓는다
  private get stretch() {
    return this.w && this.areaHeight > 1 ? Math.min(2.2, Math.max(0.4, this.w / this.areaHeight)) : 1;
  }

  // 화면을 돌리거나 크기가 바뀌면 다시 놓고(조금 달구어 새 모양으로) 다시 맞춘다
  private resize() {
    const w = this.root.clientWidth, h = this.root.clientHeight;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    if (w === this.w && h === this.h && dpr === this.dpr) return;
    const before = this.w;
    const sized = w !== this.w || h !== this.h;
    this.w = w;
    this.h = h;
    this.dpr = dpr;
    this.canvas.width = Math.round(w * dpr);
    this.canvas.height = Math.round(h * dpr);
    this.canvas.style.width = w + "px";
    this.canvas.style.height = h + "px";
    if (before && sized && this.model.points.length) {
      this.model.heat = Math.max(this.model.heat, 0.3);
      this.model.calm = 0;
      this.refit();
      if (this.reduced) this.settleNow();
    }
    this.wake();
  }

  // 움직임을 줄이는 설정: 바로 끝 자리로 보낸다
  private settleNow() {
    for (let i = 0; i < 900 && !settled(this.model); i++) stepModel(this.model, this.stretch);
    const target = this.fitTarget();
    if (target) this.camera = target;
    this.alpha = 1;
  }

  private fitTarget() {
    if (!this.model.points.length || !this.w) return null;
    const center = this.model.points[this.model.center];
    return fitCamera(modelBounds(this.model), this.w, this.areaHeight, {
      min: this.minFit, max: FIT_MAX, margin: FIT_MARGIN, focus: center ? { x: center.x, y: center.y } : undefined,
    });
  }

  // ---------- 그리기 ----------

  private wake() {
    this.moving = true;
    if (!this.raf) this.raf = requestAnimationFrame(this.frame);
  }

  private frame = (now: number) => {
    this.raf = 0;
    const gap = now - this.last;
    const dashOnly = !this.moving && this.model.trail.length > 0 && !this.reduced;
    // 점선만 흐를 때는 초당 30번이면 된다(그래픽 가속이 없는 브라우저의 CPU를 아낀다)
    if (dashOnly && gap < DASH_FRAME && this.last) {
      this.raf = requestAnimationFrame(this.frame);
      return;
    }
    // 움직임은 지난 그림부터의 시간에 맞춘다(120Hz 아이패드에서도 같은 빠르기). 쉬다가 다시 그리면 한 프레임으로 친다
    const k = !this.last || gap > 100 ? 1 : gap / (1000 / 60);
    this.last = now;
    const t0 = performance.now();
    const model = this.model;
    let busy = false;
    if (!this.reduced && model.points.length && !settled(model)) {
      this.clock = Math.min(this.clock + k, 4);
      while (this.clock >= 1) {
        stepModel(model, this.stretch);
        this.stats.steps++;
        this.clock -= 1;
      }
      busy = true;
    }
    if (this.fitting) {
      const target = this.fitTarget();
      if (target) {
        const c = this.camera;
        const follow = this.reduced ? 1 : 1 - Math.pow(1 - FIT_FOLLOW, k);
        const next = { x: c.x + (target.x - c.x) * follow, y: c.y + (target.y - c.y) * follow, s: c.s + (target.s - c.s) * follow };
        if (Math.abs(next.x - target.x) + Math.abs(next.y - target.y) > 0.3 || Math.abs(next.s - target.s) > 0.001) busy = true;
        else Object.assign(next, target);
        this.camera = next;
      }
    }
    if (this.alpha < 1) {
      this.alpha = Math.min(1, this.alpha + 0.06 * k);
      busy = true;
    }
    this.ghosts = this.ghosts.filter((ghost) => now - ghost.since < FADE);
    if (this.ghosts.length) busy = true;
    this.draw(now);
    this.moving = busy;
    this.stats.frames++;
    this.stats.ms = this.stats.ms * 0.9 + (performance.now() - t0) * 0.1;
    // 움직이는 것이 없으면 그리지 않는다. 지나온 길의 점선은 흐른다
    if (busy || (model.trail.length && !this.reduced)) this.raf = requestAnimationFrame(this.frame);
    else this.last = 0;
  };

  private draw(now: number) {
    const { ctx, colors, model, camera, dpr } = this;
    const { s } = camera;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, this.w, this.h);
    const points = model.points;
    const X = (p: { x: number }) => camera.x + p.x * s;
    const Y = (p: { y: number }) => camera.y + p.y * s;
    const a = this.alpha;
    // 줄은 점 아래에 그린다
    ctx.globalAlpha = a * 0.9;
    for (const { style, pairs } of model.lines) {
      drawLines(ctx, style, pairs.map(([i, j]) => [X(points[i]), Y(points[i]), X(points[j]), Y(points[j])] as const));
    }
    if (model.trail.length) {
      ctx.globalAlpha = a;
      drawTrail(ctx, colors, this.reduced ? 0 : now, model.trail.map(([i, j]) => [[X(points[i]), Y(points[i])], [X(points[j]), Y(points[j])]] as const));
    }
    for (const ghost of this.ghosts) {
      drawNode(ctx, colors, ghost.look, X(ghost), Y(ghost), s, a * Math.max(0, 1 - (now - ghost.since) / FADE));
    }
    // 가운데를 맨 위에 그린다
    points.forEach((p, i) => { if (i !== model.center) drawNode(ctx, colors, p.look, X(p), Y(p), s, a); });
    const center = points[model.center];
    if (center) drawNode(ctx, colors, center.look, X(center), Y(center), s, a);
    ctx.globalAlpha = 1;
  }
}
