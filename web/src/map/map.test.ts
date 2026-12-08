import { describe, expect, it } from "vitest";
import type { MapData, MapEdge, MapNode } from "../api/map";
import { defaultCenter, itemOf } from "../screens/RelationMap";
import { createTrail, openFromPicker, step } from "../state/trail";
import { createGestures, fitCamera, hitTest } from "./gesture";
import type { Camera } from "./gesture";
import { bounds, countHiddenEdges, countOverlaps, layoutMap, textWidth } from "./layout";
import type { Layout } from "./layout";
import { trailOverlay } from "./trail";
import { DARK } from "../graph/draw";
import { HEAT_FLOOR, stepForce } from "../graph/force";
import { HUB_COLORS, buildModel, emptyModel, modelBounds, restyle, roughMeasure, settled, stepModel } from "./scene";
import type { Model } from "./scene";

const kanji = (char: string, ring: number, focus = false): MapNode =>
  ({ id: "k:" + char, kind: "kanji", key: char, label: char, ring, focus, gloss: "뜻 " + char, status: "등록" });
const word = (id: number, surface: string, ring: number, ids = [id]): MapNode =>
  ({ id: "w:" + id, kind: "word", key: id, label: surface, ring, focus: false, reading: "よみ", gloss: "뜻", ids });
const category = (id: number, name: string, ring: number, focus = false): MapNode =>
  ({ id: "c:" + id, kind: "category", key: id, label: name, ring, focus, count: 3 });
const edge = (a: string, b: string, kind: MapEdge["kind"] = "kanji_word"): MapEdge => ({ a, b, kind });

// 가운데 한자에 단어 n개, 단어마다 다른 한자 하나, 음독이 같은 한자 셋.
function bigKanji(n: number): MapData {
  const nodes: MapNode[] = [kanji("大", 0, true)];
  const edges: MapEdge[] = [];
  for (let index = 0; index < n; index += 1) {
    nodes.push(word(index + 1, "大" + "語".repeat(index % 3 + 1), 1));
    edges.push(edge("k:大", "w:" + (index + 1)));
  }
  for (let index = 0; index < Math.min(n, 20); index += 1) {
    const char = String.fromCharCode(0x4e00 + index * 7);
    nodes.push(kanji(char, 2));
    edges.push(edge("w:" + (index + 1), "k:" + char));
  }
  for (const char of ["代", "台", "題"]) {
    nodes.push(kanji(char, 2));
    edges.push(edge("k:大", "k:" + char, "same_on"));
  }
  return { view: "kanji", center: "k:大", nodes, edges, hidden: 0 };
}

function wordCenter(): MapData {
  const nodes: MapNode[] = [word(1, "説明", 0), kanji("説", 1), kanji("明", 1), word(2, "解説", 1)];
  const edges: MapEdge[] = [edge("w:1", "k:説"), edge("w:1", "k:明"), edge("w:1", "w:2", "유의"), edge("k:説", "w:2")];
  for (let index = 0; index < 18; index += 1) {
    nodes.push(word(10 + index, "明" + index, 2));
    edges.push(edge("k:明", "w:" + (10 + index)));
  }
  return { view: "kanji", center: "w:1", nodes, edges, hidden: 0 };
}

function clusters(): MapData {
  const nodes: MapNode[] = [category(1, "학교", 0, true), category(2, "직업", 1)];
  const edges: MapEdge[] = [];
  for (let index = 0; index < 30; index += 1) {
    nodes.push(word(100 + index, "学" + index, 1));
    edges.push(edge("c:1", "w:" + (100 + index), "category_word"));
  }
  for (let index = 0; index < 10; index += 1) {
    nodes.push(word(200 + index, "職" + index, 2));
    edges.push(edge("c:2", "w:" + (200 + index), "category_word"));
  }
  nodes.push(word(300, "校長", 1));
  edges.push(edge("c:1", "w:300", "category_word"), edge("c:2", "w:300", "category_word"));
  edges.push(edge("w:100", "w:120", "반의"));
  return { view: "category", center: "c:1", nodes, edges, hidden: 0 };
}

describe("놓기", () => {
  it("글자의 폭을 어림한다", () => {
    expect(textWidth("明日", 20)).toBe(40);
    expect(textWidth("a b", 10)).toBeCloseTo(5.6 + 3 + 5.6);
  });

  it.each([
    ["단어가 적은 한자", bigKanji(3)],
    ["단어가 많은 한자", bigKanji(56)],
    ["가운데가 단어", wordCenter()],
    ["카테고리 관점", clusters()],
  ])("%s: 모든 점을 겹치지 않게 놓고 가운데는 (0, 0)이다", (_, data) => {
    for (const aspect of [1.4, 0.75, 0.45]) {
      const placed = layoutMap(data, aspect);
      expect(placed.size).toBe(data.nodes.length);
      expect(countOverlaps(placed)).toBe(0);
      if (data.view === "kanji") expect(placed.get(data.center)).toMatchObject({ x: 0, y: 0 });
    }
  });

  it("같은 자료는 늘 같은 자리에 놓는다", () => {
    const one = [...layoutMap(bigKanji(30), 1.4)];
    const two = [...layoutMap(bigKanji(30), 1.4)];
    expect(one).toEqual(two);
  });

  it("한자 관점: 둘째 고리의 한자는 제 단어보다 바깥에 있다", () => {
    const placed = layoutMap(bigKanji(12), 1);
    const distance = (id: string) => Math.hypot(placed.get(id)!.x, placed.get(id)!.y);
    expect(distance("k:" + String.fromCharCode(0x4e00))).toBeGreaterThan(distance("w:1"));
  });

  it("가운데가 단어: 단어가 많이 매달린 한자는 제 단어를 둘레에 모으고 가운데를 가로지르지 않는다", () => {
    const data = wordCenter();
    const placed = layoutMap(data, 1.4);
    const hub = placed.get("k:明")!;
    // 가로가 넓으면 왼쪽에 놓인다.
    expect(hub.x).toBeLessThan(0);
    // 매달린 단어는 모두 그 한자 쪽(왼쪽)에 있다.
    for (let index = 0; index < 18; index += 1) {
      const kid = placed.get("w:" + (10 + index))!;
      expect(kid.x).toBeLessThan(-placed.get("w:1")!.w / 2);
    }
    expect(countHiddenEdges(data, placed)).toBeLessThanOrEqual(1);
    // 세로가 길면 위에 놓인다.
    expect(layoutMap(data, 0.5).get("k:明")!.y).toBeLessThan(0);
  });

  it("카테고리 관점: 두 카테고리에 든 단어는 그 사이에 놓고, 가로가 넓으면 무리를 옆으로 늘어놓는다", () => {
    const placed = layoutMap(clusters(), 1.4);
    const a = placed.get("c:1")!;
    const b = placed.get("c:2")!;
    const shared = placed.get("w:300")!;
    expect(Math.abs(b.x - a.x)).toBeGreaterThan(Math.abs(b.y - a.y));
    expect(Math.hypot(shared.x - a.x, shared.y - a.y)).toBeLessThan(Math.hypot(b.x - a.x, b.y - a.y));
    expect(Math.hypot(shared.x - b.x, shared.y - b.y)).toBeLessThan(Math.hypot(b.x - a.x, b.y - a.y));
    const tall = layoutMap(clusters(), 0.5);
    expect(Math.abs(tall.get("c:2")!.y - tall.get("c:1")!.y)).toBeGreaterThan(Math.abs(tall.get("c:2")!.x - tall.get("c:1")!.x));
  });

  it("빈 지도", () => {
    expect(layoutMap({ view: "category", center: "w:1", nodes: [], edges: [], hidden: 0 }).size).toBe(0);
  });
});

describe("화면에 맞추기와 누르는 자리", () => {
  const layout: Layout = new Map([
    ["a", { x: 0, y: 0, w: 100, h: 100 }],
    ["b", { x: 200, y: 0, w: 20, h: 20 }],
  ]);

  it("지도 전체를 화면에 맞추고, 너무 작아지면 가운데를 화면 가운데에 둔다", () => {
    const camera = fitCamera(bounds(layout), 1000, 500, { min: 0.5, margin: 0 });
    expect(camera.s).toBe(1.2);
    const small = fitCamera({ left: -2000, right: 2000, top: -10, bottom: 10 }, 400, 800, { min: 0.5, margin: 0 });
    expect(small).toEqual({ s: 0.5, x: 200, y: 400 });
  });

  it("작은 점도 44의 자리로 눌리고, 겹치면 가운데가 가까운 점이다", () => {
    const camera: Camera = { x: 100, y: 100, s: 0.5 };
    // b는 화면에서 10×10이다. 가운데(200, 100)에서 20 떨어져도 눌린다.
    expect(hitTest(layout, camera, 220, 100)).toBe("b");
    expect(hitTest(layout, camera, 223, 100)).toBeNull();
    expect(hitTest(layout, camera, 100, 100)).toBe("a");
    expect(hitTest(layout, camera, 400, 400)).toBeNull();
  });
});

describe("손동작", () => {
  function setup(hit: string | null = "n1") {
    let time = 0;
    let camera: Camera = { x: 0, y: 0, s: 1 };
    const taps: string[] = [];
    const opens: string[] = [];
    const gestures = createGestures({
      camera: () => camera,
      setCamera: (next) => { camera = next; },
      hit: () => hit,
      tap: (id) => taps.push(id),
      doubleTap: (id) => opens.push(id),
      now: () => time,
    });
    return {
      gestures, taps, opens,
      camera: () => camera,
      later: (ms: number) => { time += ms; },
    };
  }

  it("누르면 가운데를 바꾸고, 곧바로 다시 누르면 첫 점을 연다", () => {
    const t = setup();
    t.gestures.down(1, 10, 10);
    t.later(50);
    t.gestures.up(1, 10, 10);
    expect(t.taps).toEqual(["n1"]);
    t.later(200);
    t.gestures.down(1, 14, 12);
    t.later(50);
    t.gestures.up(1, 14, 12);
    expect(t.opens).toEqual(["n1"]);
    expect(t.taps).toEqual(["n1"]);
  });

  it("늦게 다시 누르거나 멀리 누르면 두 번 누르기가 아니다", () => {
    const t = setup();
    t.gestures.down(1, 10, 10);
    t.gestures.up(1, 10, 10);
    t.later(400);
    t.gestures.down(1, 10, 10);
    t.gestures.up(1, 10, 10);
    t.later(100);
    t.gestures.down(1, 80, 10);
    t.gestures.up(1, 80, 10);
    expect(t.opens).toEqual([]);
    expect(t.taps).toEqual(["n1", "n1", "n1"]);
  });

  it("끌면 옮기기만 하고 누르기로 치지 않는다", () => {
    const t = setup();
    t.gestures.down(1, 10, 10);
    t.gestures.move(1, 15, 10);
    expect(t.camera().x).toBe(0);
    t.gestures.move(1, 40, 30);
    t.gestures.move(1, 50, 50);
    t.gestures.up(1, 50, 50);
    // 처음 누른 자리부터 손가락을 그대로 따라간다.
    expect(t.camera()).toEqual({ x: 40, y: 40, s: 1 });
    expect(t.taps).toEqual([]);
  });

  it("오래 누르면 누르기가 아니다", () => {
    const t = setup();
    t.gestures.down(1, 10, 10);
    t.later(700);
    t.gestures.up(1, 10, 10);
    expect(t.taps).toEqual([]);
  });

  it("두 손가락으로 넓히면 두 손가락 사이의 자리가 그대로 있고, 누르기로 치지 않는다", () => {
    const t = setup();
    t.gestures.down(1, 100, 100);
    t.gestures.down(2, 200, 100);
    t.gestures.move(2, 300, 100);
    expect(t.camera().s).toBe(2);
    // (150, 100)이던 지도의 자리가 두 손가락의 가운데(200, 100)에 온다.
    expect(t.camera()).toEqual({ s: 2, x: 200 - 150 * 2, y: 100 - 100 * 2 });
    t.gestures.up(2, 300, 100);
    // 남은 손가락으로 이어서 옮긴다.
    t.gestures.move(1, 110, 100);
    expect(t.camera().x).toBe(200 - 300 + 10);
    t.gestures.up(1, 110, 100);
    expect(t.taps).toEqual([]);
  });

  it("넓히기와 좁히기는 정한 배율 안에서 멈춘다", () => {
    const t = setup();
    t.gestures.down(1, 100, 100);
    t.gestures.down(2, 110, 100);
    t.gestures.move(2, 1000, 100);
    expect(t.camera().s).toBe(3);
    t.gestures.move(2, 100.5, 100);
    expect(t.camera().s).toBe(0.2);
  });

  it("두 손가락 가운데 하나를 브라우저가 거두면 남은 손가락으로 옮긴다", () => {
    const t = setup();
    t.gestures.down(1, 100, 100);
    t.gestures.down(2, 200, 100);
    t.gestures.cancel(2);
    t.gestures.move(1, 130, 120);
    expect(t.camera()).toEqual({ x: 30, y: 20, s: 1 });
    t.gestures.up(1, 130, 120);
    expect(t.taps).toEqual([]);
  });

  it("빈 곳을 누르면 아무 일도 없다", () => {
    const t = setup(null);
    t.gestures.down(1, 10, 10);
    t.gestures.up(1, 10, 10);
    t.gestures.down(1, 10, 10);
    t.gestures.up(1, 10, 10);
    expect([...t.taps, ...t.opens]).toEqual([]);
  });
});

describe("지나온 길 겹치기와 가운데", () => {
  const time = "2026-11-29T21:00:00+09:00";
  const nodes = [kanji("明", 0, true), word(950, "説明", 1, [950]), kanji("説", 2), word(3, "明日", 1, [3, 4])];

  it("지금 나무의 자리에 지나온 길의 차례로 번호를 달고 이어진 자리를 잇는다", () => {
    let trail = openFromPicker(createTrail(), "한자", { kind: "kanji", key: "説", label: "説" }, time);
    trail = step(trail, { kind: "word", key: 950, label: "説明" }, "kanji_word");
    trail = step(trail, { kind: "kanji", key: "明", label: "明" }, "word_kanji");
    trail = step(trail, { kind: "word", key: 4, label: "明日" }, "kanji_word");
    trail = step(trail, { kind: "memo", key: "あける", label: "あける" }, "word_memo");
    const overlay = trailOverlay(trail, nodes);
    expect([...overlay.numbers]).toEqual([["k:説", [1]], ["w:950", [2]], ["k:明", [3]], ["w:3", [4]]]);
    expect(overlay.lines).toEqual([{ a: "k:説", b: "w:950" }, { a: "w:950", b: "k:明" }, { a: "k:明", b: "w:3" }]);
    expect(overlay.total).toBe(5);
    // 다른 나무의 자리는 겹치지 않는다.
    const other = openFromPicker(trail, "검색", { kind: "word", key: 950, label: "説明" }, time);
    expect([...trailOverlay(other, nodes).numbers]).toEqual([["w:950", [1]]]);
    expect(trailOverlay(createTrail(), nodes)).toEqual({ numbers: new Map(), lines: [], total: 0 });
  });

  it("메뉴에서 열 때의 가운데: 지금 자리, 메모이면 그 위, 없으면 마지막에 본 한자, 그것도 없으면 첫 한자", () => {
    let trail = openFromPicker(createTrail(), "한자", { kind: "kanji", key: "説", label: "説" }, time);
    trail = step(trail, { kind: "word", key: 950, label: "説明" }, "kanji_word");
    expect(defaultCenter(trail, "一")).toEqual({ kind: "word", key: 950, label: "説明" });
    trail = step(trail, { kind: "memo", key: "せつ", label: "せつ" }, "word_memo");
    expect(defaultCenter(trail, "一")).toEqual({ kind: "word", key: 950, label: "説明" });
    expect(defaultCenter({ ...trail, current: null }, "一")).toEqual({ kind: "kanji", key: "説", label: "説" });
    expect(defaultCenter(createTrail(), "一")).toEqual({ kind: "kanji", key: "一", label: "一" });
    expect(defaultCenter(createTrail(), null)).toBeNull();
  });

  it("지도의 점을 지나온 길의 항목으로 바꾼다. 합친 단어는 첫 단어다", () => {
    expect(itemOf(nodes[3])).toEqual({ kind: "word", key: 3, label: "明日" });
    expect(itemOf(category(5, "학교", 0))).toEqual({ kind: "category", key: 5, label: "학교" });
  });
});

describe("펼쳐지는 배치(scene)", () => {
  const options = { aspect: 1.4, colors: DARK, overlay: null, measure: roughMeasure };
  const run = (model: Model, stretch = 1.4) => {
    let steps = 0;
    while (!settled(model) && steps < 2000) {
      stepModel(model, stretch);
      steps += 1;
    }
    return steps;
  };
  const overlapping = (model: Model) => {
    const pairs: string[] = [];
    model.points.forEach((a, i) => model.points.slice(i + 1).forEach((b) => {
      if (Math.abs(a.x - b.x) < (a.w + b.w) / 2 - 1 && Math.abs(a.y - b.y) < (a.h + b.h) / 2 - 1) pairs.push(a.id + "/" + b.id);
    }));
    return pairs;
  };

  it("처음에는 가운데 둘레에 모여 있다가 펼쳐지고, 식으면 멈춘다. 점은 겹치지 않고 가운데는 한가운데다", () => {
    const { model } = buildModel(bigKanji(21), emptyModel(), options);
    const start = modelBounds(model);
    expect(start.right - start.left).toBeLessThan(160);
    const steps = run(model);
    expect(steps).toBeLessThan(1000);
    const end = modelBounds(model);
    expect(end.right - end.left).toBeGreaterThan((start.right - start.left) * 2.5);
    expect(overlapping(model)).toEqual([]);
    const center = model.points[model.center];
    expect(Math.hypot(center.x, center.y)).toBeLessThan(3);
  });

  it("같은 자료는 늘 같은 그림이다", () => {
    const a = buildModel(bigKanji(10), emptyModel(), options).model;
    const b = buildModel(bigKanji(10), emptyModel(), options).model;
    run(a);
    run(b);
    expect(a.points.map((p) => [p.x, p.y])).toEqual(b.points.map((p) => [p.x, p.y]));
  });

  it("세로가 긴 화면이면 세로로, 가로가 넓으면 가로로 늘어놓는다", () => {
    const tall = buildModel(bigKanji(21), emptyModel(), { ...options, aspect: 0.5 }).model;
    const wide = buildModel(bigKanji(21), emptyModel(), { ...options, aspect: 1.6 }).model;
    run(tall, 0.5);
    run(wide, 1.6);
    const t = modelBounds(tall), w = modelBounds(wide);
    expect((t.bottom - t.top) / (t.right - t.left)).toBeGreaterThan(1.2);
    expect((w.right - w.left) / (w.bottom - w.top)).toBeGreaterThan(1.2);
  });

  it("가운데를 바꾸면 남는 점은 제자리에서 이어 가고, 새 점은 이어진 점의 자리에서 나오며, 없어진 점을 알린다", () => {
    const before = buildModel(wordCenter(), emptyModel(), options).model;
    run(before);
    const next: MapData = {
      view: "kanji", center: "k:明",
      nodes: [kanji("明", 0), word(1, "説明", 1), word(10, "明0", 1), word(99, "明日", 1)],
      edges: [edge("k:明", "w:1"), edge("k:明", "w:10"), edge("k:明", "w:99")],
      hidden: 0,
    };
    const { model, gone } = buildModel(next, before, options);
    for (const id of ["k:明", "w:1", "w:10"]) {
      const was = before.points[before.index.get(id)!];
      const now = model.points[model.index.get(id)!];
      expect([now.x, now.y]).toEqual([was.x, was.y]);
    }
    // 明日은 이어진 점 가운데 가운데(明)의 자리에서 나온다
    const born = model.points[model.index.get("w:99")!];
    const from = before.points[before.index.get("k:明")!];
    expect(Math.hypot(born.x - from.x, born.y - from.y)).toBeLessThan(12);
    expect(gone.map((p) => p.id)).toContain("k:説");
    expect(model.heat).toBeGreaterThanOrEqual(0.85);
    // 새 가운데는 한가운데로 옮겨 간다
    run(model);
    expect(Math.hypot(model.points[model.center].x, model.points[model.center].y)).toBeLessThan(3);
  });

  it("점의 모습: 가운데는 크고 뜻을 달고, 임시 한자는 점선, 음독이 같은 한자는 주황, 지나온 길은 파란 테두리와 번호", () => {
    const data = bigKanji(3);
    data.nodes.push({ ...kanji("乙", 2), status: "임시" } as MapNode);
    data.edges.push(edge("w:1", "k:乙"));
    const overlay = { numbers: new Map([["w:2", [1, 3]]]), lines: [{ a: "k:大", b: "w:2" }], total: 3 };
    const { model } = buildModel(data, emptyModel(), { ...options, overlay });
    const look = (id: string) => model.points[model.index.get(id)!].look;
    expect(look("k:大")).toMatchObject({ caption: "뜻 大", stroke: DARK.blue, radius: 32 });
    expect(look("k:乙")).toMatchObject({ dashed: true, text: DARK.prov });
    expect(look("k:代").stroke).toMatch(/240, 162, 75/);
    expect(look("w:2")).toMatchObject({ badge: "1·3", stroke: DARK.blue });
    expect(model.trail).toEqual([[model.index.get("k:大"), model.index.get("w:2")]]);
    // 겹치기를 끄면 모습만 바뀌고 자리는 그대로다
    const plain = restyle(model, data, { colors: DARK, overlay: null, measure: roughMeasure });
    expect(plain.points.map((p) => [p.x, p.y])).toEqual(model.points.map((p) => [p.x, p.y]));
    expect(plain.points.some((p) => p.look.badge)).toBe(false);
    expect(plain.trail).toEqual([]);
  });

  it("카테고리는 받은 차례대로 색을 돌아가며 쓰고, 그 카테고리의 줄도 그 색이다", () => {
    const { model } = buildModel(clusters(), emptyModel(), options);
    const hub = (id: string) => model.points[model.index.get(id)!].look.stroke;
    expect([hub("c:1"), hub("c:2")]).toEqual([HUB_COLORS[0], HUB_COLORS[1]]);
    expect(model.lines.some((group) => group.style.color.startsWith("rgba(122, 162, 255"))).toBe(true);
    run(model);
    expect(overlapping(model)).toEqual([]);
  });

  it("힘: 겹친 상자는 떼어 놓고, 가운데로 끄는 점은 제자리로 온다", () => {
    const bodies = [
      { x: 0, y: 0, vx: 0, vy: 0, w: 40, h: 40 },
      { x: 5, y: 0, vx: 0, vy: 0, w: 40, h: 40 },
      { x: 200, y: 0, vx: 0, vy: 0, w: 40, h: 40 },
    ];
    let heat = 1;
    for (let i = 0; i < 600; i += 1) heat = stepForce(bodies, [[0, 2]], heat, { rest: () => 60, anchor: 2, gap: 6 });
    expect(Math.abs(bodies[0].x - bodies[1].x) >= 45 || Math.abs(bodies[0].y - bodies[1].y) >= 45).toBe(true);
    expect(Math.hypot(bodies[2].x, bodies[2].y)).toBeLessThan(2);
    expect(heat).toBe(HEAT_FLOOR);
  });
});
