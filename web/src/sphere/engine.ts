// 구체를 그리고 손가락을 받는다. 매 프레임의 일은 React 상태를 거치지 않는다(requestAnimationFrame과 이 객체의 필드).
// React 쪽(frame/SphereFrame.tsx)은 한자, 고른 한자, 모드, 그래프가 바뀔 때만 이 객체의 메서드를 부른다.
import { createRenderer, hexColor } from "./gl";
import type { GlRenderer, Rgb } from "./gl";
import { hitNode, stepGraph } from "./graph";
import type { Graph, GraphNode } from "./graph";
import { drawLines, drawNode, drawTrail, kanjiLook, lookBox, pillLook } from "../graph/draw";
import type { NodeLook } from "../graph/draw";
import {
  CRISP_ZOOM, DISTANCE, GLYPH, RIM_FROM, TAP_FROM, ZOOM_MAX, ZOOM_MIN,
  dragRotation, ease, glyphBase, isSide, placement, qaxis, qmat, qmul, qnorm, rimAlpha, slerp, spherePoints, turnTo,
} from "./math";
import type { Mode, Place, Quat } from "./math";

export type EngineEvents = {
  tapKanji(index: number): void;
  tapEmpty(): void;
  tapGraph(node: GraphNode): void;
};

type Colors = { ink: string; prov: string; blue: string; line: string; panel: string; sub: string; glow: string; font: string };

// 손을 떼고 이만큼 지나면 혼자 돈다
const IDLE_SPIN = 2500;
// 2D 판의 한 칸
const CELL = 64;
const GRAPH_MIN = 0.4;
const GRAPH_MAX = 3;

// 그래프를 맞춰 넣을 빈 곳. 넓은 가로 화면은 왼쪽의 단추와 왼쪽 아래의 작은 구를 비키고, 그 밖은 위의 단추 줄을 비킨다
function fitArea(w: number, h: number) {
  return isSide(w, h) ? { l: 130, r: w - 24, t: 70, b: h - 24 } : { l: 16, r: w - 16, t: 136, b: h - 24 };
}

export type EngineOptions = { webgl: boolean; meter: HTMLElement | null };

export class SphereEngine {
  private ctx: CanvasRenderingContext2D;
  private gl: GlRenderer | null = null;
  private colors: Colors = { ink: "#fff", prov: "#888", blue: "#7aa2ff", line: "#444", panel: "#111", sub: "#999", glow: "transparent", font: "sans-serif" };
  private chars: string[] = [];
  private registered: boolean[] = [];
  private points = new Float32Array(0);
  private PX = new Float32Array(0);
  private PY = new Float32Array(0);
  private PZ = new Float32Array(0);
  private PS = new Float32Array(0);
  private order: number[] = [];
  private atlas: { ink: HTMLCanvasElement; prov: HTMLCanvasElement; cols: number } | null = null;
  private w = 0;
  private h = 0;
  private dpr = 1;
  private q: Quat = qnorm(qaxis(1, 0, 0, -0.35));
  private spin: { ax: number; ay: number; rate: number } | null = null;
  private turn: { from: Quat; to: Quat; t0: number; dur: number } | null = null;
  private zoom = 1;
  private mode: Mode = "home";
  private sel: number | null = null;
  private related = new Set<number>();
  private L: Place = { cx: 0, cy: 0, R: 100, a: 1 };
  private T: Place = { cx: 0, cy: 0, R: 100, a: 1 };
  private dirty = true;
  private lastTouch = performance.now();
  private graph: Graph | null = null;
  private graphAlpha = 0;
  private view = { ox: 0, oy: 0, s: 1 };
  // 그래프가 펼쳐지는 동안 화면에 들게 맞춘다. 손을 대면 그만둔다
  private fitting = false;
  private pts = new Map<number, { x: number; y: number }>();
  private drag: { x: number; y: number } | null = null;
  private pinch: { d: number; z: number } | null = null;
  private down: { x: number; y: number; t: number } | null = null;
  private lastMove: { dx: number; dy: number; t: number; prev: number | null } | null = null;
  private gestureFrom: number | null = null;
  private raf = 0;
  private perf = { ms: 0, fps: 0, frames: 0, t: performance.now(), last: 0, drawn: 0, painted: 0 };
  // 그래프의 힘 계산을 한 번 더 할 만큼 쌓인 시간(밀리초)
  private graphClock = 0;
  private disposers: (() => void)[] = [];
  private destroyed = false;
  // 화면에서 그림판의 왼쪽 위. 보통 0이고, 공개 데모의 알림 줄이 있으면 그 높이만큼 내려온다
  private left = 0;
  private top = 0;

  constructor(
    private root: HTMLElement,
    private glCanvas: HTMLCanvasElement,
    private cv: HTMLCanvasElement,
    private glow: HTMLElement,
    private events: EngineEvents,
    private options: EngineOptions,
  ) {
    this.ctx = cv.getContext("2d")!;
    if (options.webgl) {
      try {
        this.gl = createRenderer(glCanvas);
      } catch (error) {
        console.warn("WebGL을 쓰지 못해 2D로 그린다", error);
        this.gl = null;
      }
    }
    this.readColors();
    this.resize();
    this.L = { ...this.T };
    this.listen();
    this.raf = requestAnimationFrame(this.frame);
  }

  get usingGL() {
    return this.gl !== null;
  }


  destroy() {
    this.destroyed = true;
    cancelAnimationFrame(this.raf);
    for (const dispose of this.disposers) dispose();
    this.disposers = [];
  }

  // ---------- React 쪽에서 부르는 것 ----------

  setKanji(chars: readonly string[], registered: readonly boolean[]) {
    const same = chars.length === this.chars.length && chars.every((c, i) => c === this.chars[i])
      && registered.every((r, i) => r === this.registered[i]);
    if (same) return;
    this.chars = [...chars];
    this.registered = [...registered];
    const n = chars.length;
    this.points = spherePoints(n);
    this.PX = new Float32Array(n);
    this.PY = new Float32Array(n);
    this.PZ = new Float32Array(n);
    this.PS = new Float32Array(n);
    this.order = Array.from({ length: n }, (_, i) => i);
    this.buildGlyphs();
  }

  // 고른 한자와 그 한자와 단어를 함께 쓰는 한자. roll이면 그 한자를 정면으로 굴려 온다
  setSelection(index: number | null, related: ReadonlySet<number>, roll: boolean) {
    this.sel = index;
    this.related = new Set(related);
    if (index !== null) this.related.delete(index);
    this.paintColors();
    if (roll && index !== null && index < this.chars.length) {
      const p = this.points;
      const { to, duration } = turnTo(this.q, [p[index * 3], p[index * 3 + 1], p[index * 3 + 2]]);
      this.turn = { from: [...this.q] as Quat, to, t0: performance.now(), dur: duration };
      this.spin = null;
    }
    this.dirty = true;
  }

  setMode(mode: Mode) {
    if (mode === this.mode) return;
    this.mode = mode;
    if (mode === "graph") {
      this.view = { ox: 0, oy: 0, s: 1 };
      this.fitting = true;
    }
    this.layout();
    this.dirty = true;
  }

  // 그래프를 바꾼다. 같은 점은 있던 자리를 지킨다. 새 점이 생기면 조금 다시 달군다
  setGraph(graph: Graph | null) {
    if (graph && this.graph) {
      const before = new Map(this.graph.nodes.map((node) => [node.key, node]));
      let fresh = 0;
      for (const node of graph.nodes) {
        const old = before.get(node.key);
        if (old) Object.assign(node, { x: old.x, y: old.y, vx: old.vx, vy: old.vy });
        else fresh += 1;
      }
      graph.heat = fresh ? Math.max(this.graph.heat, 0.6) : this.graph.heat;
    }
    this.graph = graph;
    this.dirty = true;
  }

  // 한자가 지금 화면에서 보이는 자리(화면 가운데가 0). 뒤쪽에 있으면 null
  offsetOf(index: number) {
    if (index < 0 || index >= this.chars.length || this.PZ[index] <= 0) return null;
    return { x: this.PX[index] - this.w / 2, y: this.PY[index] - this.h / 2 };
  }

  // 확인용(?fps). 한자 하나의 화면 자리와 크기
  probe(index: number) {
    return { x: this.PX[index], y: this.PY[index], z: this.PZ[index], size: this.PS[index] };
  }

  graphPoint(node: GraphNode) {
    return { x: this.w / 2 + this.view.ox + node.x * this.view.s, y: this.h / 2 + this.view.oy + node.y * this.view.s };
  }

  get state() {
    return {
      mode: this.mode, zoom: this.zoom, sel: this.sel, gl: this.usingGL, fps: this.perf.fps, ms: this.perf.ms,
      painted: this.perf.painted, place: { ...this.L }, drawn: this.perf.drawn, q: [...this.q], turning: !!this.turn, spinning: !!this.spin, related: this.related.size,
      graph: this.graph && { nodes: this.graph.nodes.length, edges: this.graph.edges.length, path: this.graph.path.length },
    };
  }

  // 확인용(?fps). 그래프의 점과 그 화면 자리
  graphNodes() {
    return (this.graph?.nodes ?? []).map((node) => ({ key: node.key, label: node.label, main: node.main, current: node.current, ...this.graphPoint(node) }));
  }

  // ---------- 준비 ----------

  private readColors() {
    const s = getComputedStyle(this.root);
    const get = (name: string, fallback: string) => s.getPropertyValue(name).trim() || fallback;
    this.colors = {
      ink: get("--sphere-ink", "#eef1f8"),
      prov: get("--sphere-prov", "#7d8bab"),
      blue: get("--sphere-blue", "#7aa2ff"),
      line: get("--sphere-line", "rgba(255,255,255,.14)"),
      panel: get("--sphere-node", "rgba(16,20,34,.94)"),
      sub: get("--sphere-sub", "#9aa3b8"),
      glow: get("--sphere-glow", "rgba(122,162,255,.16)"),
      font: get("--font-ja", "sans-serif"),
    };
  }

  private buildGlyphs() {
    if (this.gl) {
      this.gl.setGlyphs(this.points, this.chars, this.colors.font);
      this.paintColors();
    } else {
      this.atlas = this.chars.length ? {
        ink: this.buildAtlas(this.colors.ink),
        prov: this.buildAtlas(this.colors.prov),
        cols: Math.ceil(Math.sqrt(this.chars.length)),
      } : null;
    }
    this.dirty = true;
  }

  // 2D 한자 판: 모든 한자를 한 번만 그려 둔 그림. 색마다 하나다(등록, 임시).
  private buildAtlas(color: string) {
    const cols = Math.ceil(Math.sqrt(this.chars.length));
    const c = document.createElement("canvas");
    c.width = c.height = cols * CELL;
    const x = c.getContext("2d")!;
    x.fillStyle = color;
    x.textAlign = "center";
    x.textBaseline = "middle";
    x.font = `${CELL * GLYPH}px ${this.colors.font}`;
    this.chars.forEach((ch, i) => x.fillText(ch, (i % cols) * CELL + CELL / 2, Math.floor(i / cols) * CELL + CELL / 2));
    return c;
  }

  private paintColors() {
    if (!this.gl) return;
    const ink = hexColor(this.colors.ink), prov = hexColor(this.colors.prov), blue = hexColor(this.colors.blue);
    this.gl.setColors((i): { rgb: Rgb; strong: boolean } => {
      const strong = i === this.sel || this.related.has(i);
      return { rgb: strong ? blue : this.registered[i] ? ink : prov, strong };
    });
  }

  private layout() {
    this.T = placement(this.mode, this.w, this.h);
  }

  private resize = () => {
    this.dpr = Math.min(window.devicePixelRatio || 1, 2);
    // 그림판의 크기다. 보통 창과 같고, 공개 데모에서는 알림 줄 아래를 채운다. 아직 놓이지 않았으면 창의 크기다
    const box = this.cv.getBoundingClientRect();
    this.left = box.left;
    this.top = box.top;
    this.w = box.width || window.innerWidth;
    this.h = box.height || window.innerHeight;
    for (const canvas of [this.cv, this.glCanvas]) {
      canvas.width = Math.round(this.w * this.dpr);
      canvas.height = Math.round(this.h * this.dpr);
    }
    this.layout();
    this.dirty = true;
  };

  // ---------- 손가락 ----------

  private listen() {
    const on = (target: EventTarget, type: string, handler: (event: never) => void, options?: AddEventListenerOptions) => {
      target.addEventListener(type, handler as EventListener, options);
      this.disposers.push(() => target.removeEventListener(type, handler as EventListener, options));
    };
    on(window, "resize", this.resize);
    // 창은 그대로인데 그림판이 줄 때(공개 데모의 알림 줄이 나중에 붙을 때)
    if (typeof ResizeObserver !== "undefined") {
      const observer = new ResizeObserver(() => this.resize());
      observer.observe(this.cv);
      this.disposers.push(() => observer.disconnect());
    }
    on(this.cv, "pointerdown", this.pointerDown);
    on(this.cv, "pointermove", this.pointerMove);
    on(this.cv, "pointerup", this.pointerUp);
    // 취소된 손가락(시스템 손동작 등)은 누른 것으로 치지 않는다
    on(this.cv, "pointercancel", (e: PointerEvent) => {
      this.down = null;
      this.pointerUp(e);
    });
    on(this.cv, "wheel", this.wheel, { passive: false });
    // 맥 사파리의 트랙패드 집기는 gesture 이벤트로 온다. 막지 않으면 사파리가 페이지 전체를 사진처럼 키워 흐려진다
    on(window, "gesturestart", this.gestureStart, { passive: false });
    on(window, "gesturechange", this.gestureChange, { passive: false });
    on(window, "gestureend", this.gestureEnd, { passive: false });
    // 그림판을 잃으면(백그라운드에 오래 있었을 때 등) 2D로 바꿔 그린다
    on(this.glCanvas, "webglcontextlost", (event: Event) => {
      event.preventDefault();
      this.gl = null;
      this.buildGlyphs();
    });
    // 글꼴이 늦게 오면 판을 다시 그린다
    if (document.fonts) void document.fonts.ready.then(() => { if (!this.destroyed) this.buildGlyphs(); });
  }

  private zoomTo(value: number) {
    this.fitting = false;
    if (this.mode === "graph") this.view.s = Math.max(GRAPH_MIN, Math.min(GRAPH_MAX, value));
    else this.zoom = Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, value));
    this.dirty = true;
  }

  private get scale() {
    return this.mode === "graph" ? this.view.s : this.zoom;
  }

  private pointerDown = (e: PointerEvent) => {
    // 마우스는 왼쪽 단추만 받는다
    if (e.pointerType === "mouse" && e.button !== 0) return;
    this.cv.setPointerCapture?.(e.pointerId);
    this.pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    this.lastTouch = performance.now();
    if (this.mode === "graph") this.fitting = false;
    if (this.pts.size === 1) {
      this.down = { x: e.clientX, y: e.clientY, t: performance.now() };
      this.drag = { x: e.clientX, y: e.clientY };
      this.spin = null;
      this.lastMove = null;
    } else if (this.pts.size === 2) {
      this.startPinch();
    }
  };

  // 두 손가락의 거리를 기준으로 삼는다
  private startPinch() {
    const [a, b] = [...this.pts.values()];
    this.pinch = { d: Math.hypot(a.x - b.x, a.y - b.y) || 1, z: this.scale };
    this.drag = null;
    this.down = null;
  }

  private pointerMove = (e: PointerEvent) => {
    if (!this.pts.has(e.pointerId)) return;
    this.pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    this.lastTouch = performance.now();
    if (this.pinch && this.pts.size >= 2) {
      const [a, b] = [...this.pts.values()];
      this.zoomTo(this.pinch.z * Math.hypot(a.x - b.x, a.y - b.y) / this.pinch.d);
      return;
    }
    if (!this.drag) return;
    const dx = e.clientX - this.drag.x, dy = e.clientY - this.drag.y;
    if (this.down && Math.hypot(e.clientX - this.down.x, e.clientY - this.down.y) > 8) this.down = null;
    if (!this.down) {
      if (this.mode === "graph") {
        this.view.ox += dx;
        this.view.oy += dy;
      } else {
        this.turn = null;
        this.q = dragRotation(this.q, dx, dy, this.L.R * this.zoom);
        this.lastMove = { dx, dy, t: performance.now(), prev: this.lastMove?.t ?? null };
      }
      this.dirty = true;
    }
    this.drag = { x: e.clientX, y: e.clientY };
  };

  private pointerUp = (e: PointerEvent) => {
    if (!this.pts.has(e.pointerId)) return;
    this.pts.delete(e.pointerId);
    if (this.down && this.pts.size === 0 && performance.now() - this.down.t < 400) this.tap(e.clientX - this.left, e.clientY - this.top);
    if (this.pts.size === 0) {
      // 손을 뗀 빠르기로 관성을 준다
      const move = this.lastMove;
      if (move && this.mode !== "graph" && performance.now() - move.t < 60) {
        const dt = Math.max(8, move.t - (move.prev ?? move.t - 16));
        const len = Math.hypot(move.dx, move.dy);
        if (len > 0) this.spin = { ax: -move.dy / len, ay: move.dx / len, rate: len / (this.L.R * this.zoom) / dt };
      }
      this.drag = null;
      this.pinch = null;
      this.down = null;
    } else if (this.pts.size === 1) {
      const [p] = [...this.pts.values()];
      this.drag = { x: p.x, y: p.y };
      this.pinch = null;
    } else {
      // 세 손가락에서 하나를 떼면 남은 둘로 다시 잰다(확대가 튀지 않게)
      this.startPinch();
    }
  };

  private wheel = (e: WheelEvent) => {
    e.preventDefault();
    this.lastTouch = performance.now();
    // 트랙패드 집기는 Chrome에서 ctrlKey가 붙은 wheel로 온다. 작은 값이라 더 세게 받는다
    const k = e.ctrlKey ? 0.01 : 0.0015;
    this.zoomTo(this.scale * Math.exp(-e.deltaY * k));
  };

  // 모달 위에서 집으면 구체를 키우지 않는다. 페이지가 커지는 것은 어디서나 막는다
  private gestureStart = (e: Event) => {
    e.preventDefault();
    this.gestureFrom = e.target === this.cv ? this.scale : null;
  };

  private gestureChange = (e: Event) => {
    e.preventDefault();
    // 손가락 두 개(아이패드)는 pointer 쪽이 맡는다
    if (this.gestureFrom === null || this.pts.size) return;
    this.lastTouch = performance.now();
    this.zoomTo(this.gestureFrom * (e as Event & { scale: number }).scale);
  };

  private gestureEnd = (e: Event) => {
    e.preventDefault();
    this.gestureFrom = null;
  };

  private tap(x: number, y: number) {
    if (this.mode === "graph") {
      if (!this.graph) return;
      const gx = (x - this.w / 2 - this.view.ox) / this.view.s, gy = (y - this.h / 2 - this.view.oy) / this.view.s;
      const node = hitNode(this.graph, gx, gy, this.view.s);
      if (node) this.events.tapGraph(node);
      return;
    }
    // 손가락에서 가장 가까운 한자. 한자가 작은 아이폰에서도 손가락으로 누를 수 있게 22까지는 받는다
    let best = -1, bestDistance = Infinity;
    for (let i = 0; i < this.chars.length; i++) {
      // 흐려진 가장자리는 누르지 않는다
      if (this.PZ[i] < TAP_FROM) continue;
      const d = Math.hypot(this.PX[i] - x, this.PY[i] - y);
      if (d < Math.max(this.PS[i] * 0.8, 22) && d < bestDistance) {
        bestDistance = d;
        best = i;
      }
    }
    if (best >= 0) this.events.tapKanji(best);
    else this.events.tapEmpty();
  }

  // ---------- 그리기 ----------

  private frame = (now: number) => {
    this.raf = requestAnimationFrame(this.frame);
    const { L, T } = this;
    // 움직이는 것이 없으면 그리지 않는다(배터리와 열)
    const settling = Math.abs(T.cx - L.cx) + Math.abs(T.cy - L.cy) + Math.abs(T.R - L.R) + Math.abs(T.a - L.a) * 100 > 0.3;
    const idle = this.mode === "home" && now - this.lastTouch > IDLE_SPIN;
    const auto = idle || this.mode === "graph";
    const busy = this.dirty || settling || this.turn || this.spin || this.drag || this.pinch;
    if (!(busy || auto || this.graphAlpha > 0)) return;
    // WebGL이 없어 CPU로 그리는 브라우저에서는 혼자 도는 동안 초당 30번만 그린다(CPU가 달아올라 점점 느려지는 것을 막는다)
    if (!this.gl && !busy && now - this.perf.last < 31) return;
    // 움직임은 지난 그림부터의 시간에 맞춘다(120Hz 아이패드에서도 같은 빠르기). 쉬다가 다시 그리면 한 프레임으로 친다
    const gap = now - this.perf.last;
    const dt = gap > 100 ? 1000 / 60 : gap;
    const k = dt / (1000 / 60);
    this.perf.last = now;
    this.dirty = false;
    const t0 = performance.now();
    const follow = 1 - Math.pow(0.9, k);
    for (const key of ["cx", "cy", "R", "a"] as const) L[key] += (T[key] - L[key]) * follow;
    if (!settling) Object.assign(L, T);
    if (this.turn) {
      const t = Math.min(1, (now - this.turn.t0) / this.turn.dur);
      this.q = slerp(this.turn.from, this.turn.to, ease(t));
      if (t >= 1) this.turn = null;
    } else if (this.spin && !this.drag) {
      this.q = qnorm(qmul(qaxis(this.spin.ax, this.spin.ay, 0, this.spin.rate * dt), this.q));
      this.spin.rate *= Math.pow(0.95, k);
      if (this.spin.rate < 1e-5) this.spin = null;
    } else if (idle && !this.drag) {
      this.q = qnorm(qmul(qaxis(0, 1, 0, 0.0016 * k), this.q));
    } else if (this.mode === "graph") {
      this.q = qnorm(qmul(qaxis(0, 1, 0, 0.003 * k), this.q));
    }
    this.draw(now, k);
    const ms = performance.now() - t0;
    this.perf.ms = this.perf.ms * 0.9 + ms * 0.1;
    this.perf.frames++;
    this.perf.painted++;
    if (now - this.perf.t > 1000) {
      this.perf.fps = this.perf.frames * 1000 / (now - this.perf.t);
      this.perf.frames = 0;
      this.perf.t = now;
      const meter = this.options.meter;
      if (meter) {
        const how = this.perf.drawn ? `확대: 글자 ${this.perf.drawn}자` : this.gl ? `WebGL ${this.gl.cell}px` : "한자 판(WebGL 없음)";
        meter.textContent = `${this.perf.fps.toFixed(0)} fps · 그리기 ${this.perf.ms.toFixed(1)}ms · ${how} · 확대 ${this.zoom.toFixed(1)}`;
      }
    }
  };

  private draw(now: number, k: number) {
    const { ctx, dpr, w, h, L, colors } = this;
    const n = this.chars.length;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const m = qmat(this.q), R = L.R * this.zoom;
    const base = glyphBase(R, n);
    const P = this.points;
    for (let i = 0; i < n; i++) {
      const x = P[i * 3], y = P[i * 3 + 1], z = P[i * 3 + 2];
      const vx = m[0] * x + m[1] * y + m[2] * z, vy = m[3] * x + m[4] * y + m[5] * z, vz = m[6] * x + m[7] * y + m[8] * z;
      const s = DISTANCE / (DISTANCE - vz);
      this.PX[i] = L.cx + vx * R * s;
      this.PY[i] = L.cy + vy * R * s;
      this.PZ[i] = vz;
      this.PS[i] = base * s;
    }
    const dim = this.sel !== null && this.mode === "detail";
    const strongOf = (i: number) => i === this.sel || this.related.has(i);
    const placeGlow = (show: boolean) => {
      this.glow.style.transform = `translate(${L.cx - R * 1.3}px,${L.cy - R * 1.3}px)`;
      this.glow.style.width = this.glow.style.height = `${R * 2.6}px`;
      this.glow.style.opacity = show ? String(L.a) : "0";
    };
    this.perf.drawn = 0;
    const crisp = this.zoom >= CRISP_ZOOM && this.mode !== "graph";
    if (crisp) {
      // 확대한 때: 화면에 들어온 한자만 2D 글자(벡터)로 그린다. 확대하면 보이는 수가 줄어 감당할 만하다
      this.gl?.clear();
      placeGlow(false);
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.font = `20px ${colors.font}`;
      for (let i = 0; i < n; i++) {
        const z = this.PZ[i];
        if (z < RIM_FROM) continue;
        const half = this.PS[i];
        if (this.PX[i] < -half || this.PX[i] > w + half || this.PY[i] < -half || this.PY[i] > h + half) continue;
        const strong = strongOf(i);
        const a = rimAlpha(z) * (dim && !strong ? 0.55 : 1) * L.a;
        if (a < 0.004) continue;
        const k = this.PS[i] / 20;
        ctx.globalAlpha = a;
        ctx.fillStyle = strong ? colors.blue : this.registered[i] ? colors.ink : colors.prov;
        ctx.setTransform(dpr * k, 0, 0, dpr * k, dpr * this.PX[i], dpr * this.PY[i]);
        ctx.fillText(this.chars[i], 0, 0);
        this.perf.drawn++;
      }
    } else if (this.gl) {
      if (this.glCanvas.width !== this.cv.width || this.glCanvas.height !== this.cv.height) {
        this.glCanvas.width = this.cv.width;
        this.glCanvas.height = this.cv.height;
      }
      this.gl.draw({ m, cx: L.cx, cy: L.cy, R, base, alpha: L.a, dim: dim ? 0.55 : 1, w, h });
      placeGlow(true);
    } else if (this.atlas) {
      // 구의 빛은 CSS 층으로 둔다. 캔버스에 매번 그라데이션을 칠하면 소프트웨어로 그리는 브라우저에서 무겁다
      placeGlow(true);
      this.order.sort((a, b) => this.PZ[a] - this.PZ[b]);
      const blue: number[] = [];
      const { cols } = this.atlas;
      for (const i of this.order) {
        const z = this.PZ[i];
        if (z < RIM_FROM) continue;
        let a = rimAlpha(z);
        if (dim && !strongOf(i)) a *= 0.55;
        a *= L.a;
        if (a < 0.03) continue;
        if (this.related.has(i)) {
          blue.push(i, a);
          continue;
        }
        ctx.globalAlpha = a;
        // 미리 그려 둔 한자 판에서 한 칸을 떼어 붙인다. 글자를 매번 새로 그리는 것보다 훨씬 싸다
        const size = this.PS[i] / GLYPH;
        ctx.drawImage(this.registered[i] ? this.atlas.ink : this.atlas.prov, (i % cols) * CELL, Math.floor(i / cols) * CELL,
          CELL, CELL, this.PX[i] - size / 2, this.PY[i] - size / 2, size, size);
      }
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.font = `20px ${colors.font}`;
      ctx.fillStyle = colors.blue;
      for (let k = 0; k < blue.length; k += 2) {
        const i = blue[k], s = this.PS[i] / 20;
        ctx.globalAlpha = blue[k + 1];
        ctx.setTransform(dpr * s, 0, 0, dpr * s, dpr * this.PX[i], dpr * this.PY[i]);
        ctx.fillText(this.chars[i], 0, 0);
      }
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const sel = this.sel;
    if (sel !== null && sel < n && this.mode !== "graph") {
      const r = this.PS[sel] * 0.9;
      // 뒤쪽에 있는 동안은 보이지 않다가 굴러 나오며 나타난다
      ctx.globalAlpha = L.a * Math.max(0, Math.min(1, (this.PZ[sel] - 0.1) / 0.3));
      ctx.fillStyle = colors.glow;
      ctx.strokeStyle = colors.blue;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(this.PX[sel], this.PY[sel], r, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      // WebGL로 그릴 때는 위의 2D 글자 정렬을 거치지 않으므로 여기서 다시 정한다(빠지면 글자가 오른쪽 위로 떠 보인다)
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillStyle = colors.blue;
      ctx.font = `700 ${this.PS[sel] * 1.05}px ${colors.font}`;
      ctx.fillText(this.chars[sel], this.PX[sel], this.PY[sel]);
    }
    if (this.mode === "graph") this.graphAlpha = Math.min(1, this.graphAlpha + 0.05 * k);
    else this.graphAlpha = Math.max(0, this.graphAlpha - 0.08 * k);
    if (this.graph && this.graphAlpha > 0) this.drawGraph(this.graph, now, k);
    ctx.globalAlpha = 1;
  }

  // 그래프가 화면의 빈 곳에 들게 배율과 자리를 조금씩 맞춘다. 글자가 너무 작아지지 않게 0.55배까지만 줄인다
  private fitGraph(graph: Graph) {
    if (!graph.nodes.length) return;
    const area = fitArea(this.w, this.h);
    let l = Infinity, r = -Infinity, t = Infinity, b = -Infinity;
    for (const o of graph.nodes) {
      l = Math.min(l, o.x - 40); r = Math.max(r, o.x + 40);
      t = Math.min(t, o.y - 26); b = Math.max(b, o.y + 26);
    }
    const fit = Math.max(0.55, Math.min(1, (area.r - area.l) / (r - l), (area.b - area.t) / (b - t)));
    const view = this.view;
    view.s += (fit - view.s) * 0.08;
    const ox = (area.l + area.r) / 2 - this.w / 2 - (l + r) / 2 * view.s;
    const oy = (area.t + area.b) / 2 - this.h / 2 - (t + b) / 2 * view.s;
    view.ox += (ox - view.ox) * 0.08;
    view.oy += (oy - view.oy) * 0.08;
  }

  // 점의 모습. 관계 지도와 같은 모습이다(graph/draw.ts). 한 번 재어 두고 그 상자로 겹치지 않게 한다
  private looks = new WeakMap<GraphNode, NodeLook>();
  private lookOf(o: GraphNode) {
    let look = this.looks.get(o);
    if (!look) {
      const flags = { main: o.main, current: o.current };
      look = o.kind === "kanji" ? kanjiLook(this.colors, o.label, flags)
        : pillLook(this.colors, o.label, { ...flags, quiet: o.kind !== "word" });
      const box = lookBox(this.ctx, look, this.colors);
      if (look.shape === "pill") look.width = box.w;
      o.w = box.w;
      o.h = box.h;
      this.looks.set(o, look);
    }
    return look;
  }

  private drawGraph(graph: Graph, now: number, k: number) {
    const { ctx, colors, view } = this;
    if (this.mode === "graph") {
      // 힘 계산은 1/60초마다 한 번이다(늦은 화면에서는 몇 번을 몰아서 한다)
      this.graphClock = Math.min(this.graphClock + k, 4);
      for (const o of graph.nodes) this.lookOf(o);
      while (this.graphClock >= 1) {
        stepGraph(graph);
        if (this.fitting) this.fitGraph(graph);
        this.graphClock -= 1;
      }
    }
    const s = view.s;
    const X = (o: GraphNode) => this.w / 2 + view.ox + o.x * s;
    const Y = (o: GraphNode) => this.h / 2 + view.oy + o.y * s;
    const a = this.graphAlpha;
    ctx.globalAlpha = a * 0.9;
    drawLines(ctx, { color: colors.line }, graph.edges.map(([i, j]) => {
      const p = graph.nodes[i], q = graph.nodes[j];
      return [X(p), Y(p), X(q), Y(q)] as const;
    }));
    // 걸어온 차례. 움직이는 파란 점선
    if (graph.path.length > 1) {
      ctx.globalAlpha = a;
      drawTrail(ctx, colors, now, [graph.path.map((id) => [X(graph.nodes[id]), Y(graph.nodes[id])] as const)]);
    }
    for (const o of graph.nodes) drawNode(ctx, colors, this.lookOf(o), X(o), Y(o), s, a);
    ctx.globalAlpha = 1;
  }
}
