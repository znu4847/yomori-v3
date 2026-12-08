import { describe, expect, it } from "vitest";
import type { WordCell } from "../api/types";
import { createTrail, goTo, openFromPicker, step } from "../state/trail";
import type { Trail } from "../state/trail";
import { viewOf, viewUrl } from "../state/view";
import { BRANCH_WORDS, NODE_LIMIT, buildGraph, branchKanji, hitNode, stepGraph } from "./graph";
import {
  atlasGrid, dragRotation, isSide, placement, qaxis, qmat, rimAlpha, rotate, sidePanelWidth, spherePoints, turnTo,
} from "./math";
import type { Quat, Vec3 } from "./math";
import { relatedChars, selectionTarget } from "./select";

const at = "2026-11-30T09:00:00+09:00";
const kanji = (char: string) => ({ kind: "kanji", key: char, label: char } as const);
const word = (id: number, label: string) => ({ kind: "word", key: id, label } as const);
const cell = (id: number, surface: string, chars: string[]): WordCell => ({
  surface, readings: [{ id, reading: surface }], glosses: [], kanji: chars.map((char) => ({ char, status: "등록" })),
  needs_review: false, processing: false,
});

describe("구체의 계산", () => {
  it("한자마다 구 위의 자리가 하나씩 있고 모두 반지름 1이다", () => {
    const points = spherePoints(1258);
    expect(points.length).toBe(1258 * 3);
    for (let i = 0; i < 1258; i++) {
      expect(Math.hypot(points[i * 3], points[i * 3 + 1], points[i * 3 + 2])).toBeCloseTo(1, 5);
    }
    // 위아래로 고르게 퍼진다(맨 위와 맨 아래가 극 가까이에 있다)
    expect(points[1]).toBeGreaterThan(0.99);
    expect(points[1257 * 3 + 1]).toBeLessThan(-0.99);
  });

  it("고른 한자를 정면(z=1)으로 굴려 온다. 멀수록 오래 굴러간다", () => {
    const q: Quat = qaxis(1, 0, 0, -0.35);
    const back: Vec3 = [0, 0, -1];
    const side: Vec3 = [1, 0, 0];
    const far = turnTo(q, back), near = turnTo(q, side);
    expect(rotate(qmat(far.to), back)[2]).toBeCloseTo(1, 5);
    expect(rotate(qmat(near.to), side)[2]).toBeCloseTo(1, 5);
    expect(far.duration).toBeGreaterThan(near.duration);
  });

  it("끌면 손가락이 간 쪽으로 겉이 따라온다", () => {
    const q: Quat = [0, 0, 0, 1];
    const front: Vec3 = [0, 0, 1];
    // 오른쪽으로 끌면 정면의 점이 오른쪽(x+)으로 간다
    const moved = rotate(qmat(dragRotation(q, 50, 0, 100)), front);
    expect(moved[0]).toBeGreaterThan(0.4);
    expect(dragRotation(q, 0, 0, 100)).toBe(q);
  });

  it("가장자리는 z=1/4부터 흐려진다", () => {
    expect(rimAlpha(0.2)).toBe(0);
    expect(rimAlpha(1)).toBe(1);
    expect(rimAlpha(0.6)).toBeGreaterThan(0);
    expect(rimAlpha(0.6)).toBeLessThan(1);
  });

  it("넓은 가로 화면은 구체가 왼쪽, 모달이 오른쪽이다. 그 밖은 구체가 위다", () => {
    expect(isSide(1366, 1024)).toBe(true);
    expect(isSide(1024, 1366)).toBe(false);
    expect(isSide(393, 852)).toBe(false);
    expect(isSide(852, 393)).toBe(false);

    const home = placement("home", 1366, 1024);
    expect(home).toMatchObject({ cx: 683, cy: 512, a: 1 });
    // 왼쪽: 구가 모달(오른쪽 620과 여백)에 닿지 않는다
    const left = placement("detail", 1366, 1024);
    expect(sidePanelWidth(1366)).toBe(620);
    expect(left.cx + left.R).toBeLessThan(1366 - 620 - 16);
    // 위: 구가 아래의 모달(58%)에 닿지 않는다
    for (const [w, h] of [[1024, 1366], [393, 852]]) {
      const top = placement("detail", w, h);
      expect(top.cx).toBe(w / 2);
      expect(top.cy + top.R).toBeLessThan(h * 0.42);
    }
    // 되돌아보기: 구석에서 작아지고 흐려진다
    const graph = placement("graph", 393, 852);
    expect(graph.R).toBeLessThan(50);
    expect(graph.a).toBeLessThan(1);
  });

  it("한자 판은 4096 판에 112 칸이고, 넘치면 칸을 줄인다", () => {
    expect(atlasGrid(1258, 16384)).toEqual({ size: 4096, cell: 112, cols: 36 });
    const big = atlasGrid(2000, 16384);
    expect(big.cols * big.cols).toBeGreaterThanOrEqual(2000);
    expect(atlasGrid(1258, 2048)).toMatchObject({ size: 2048, cell: 56 });
  });
});

describe("고른 한자", () => {
  it("한자면 그 한자, 단어면 그 단어의 첫 한자, 그 밖은 그대로 둔다", () => {
    expect(selectionTarget({ kind: "kanji", key: "山" }, undefined)).toBe("山");
    expect(selectionTarget({ kind: "word", key: 1 }, [{ char: "矛" }, { char: "盾" }])).toBe("矛");
    expect(selectionTarget({ kind: "word", key: 1 }, undefined)).toBeNull();
    expect(selectionTarget({ kind: "word", key: 1 }, [])).toBeNull();
    expect(selectionTarget({ kind: "category", key: 3 }, undefined)).toBeNull();
    expect(selectionTarget(null, undefined)).toBeNull();
  });

  it("그 한자와 단어를 함께 쓰는 한자를 모은다", () => {
    const detail = { char: "盾", groups: [{ reading_type: "음독" as const, words: [cell(1, "矛盾", ["矛", "盾"]), cell(2, "後盾", ["後", "盾"])] }] };
    expect(relatedChars(detail).sort()).toEqual(["後", "矛"].sort());
    expect(relatedChars(undefined)).toEqual([]);
  });
});

describe("되돌아보기 그래프", () => {
  function walk(): Trail {
    let trail = openFromPicker(createTrail(), "한자", kanji("盾"), at);
    trail = step(trail, word(1, "矛盾"), "kanji_word");
    trail = step(trail, kanji("矛"), "word_kanji");
    return trail;
  }
  const words = new Map<string, WordCell[]>([
    ["盾", [cell(1, "矛盾", ["矛", "盾"])]],
    ["矛", [cell(1, "矛盾", ["矛", "盾"]), cell(3, "矛先", ["矛", "先"])]],
  ]);
  const nowhere = () => null;

  it("지나온 길의 자리가 점이 되고 걸어온 차례가 길이 된다", () => {
    const graph = buildGraph({ trail: walk(), words: new Map(), seed: null, at: nowhere });
    expect(graph.nodes.map((node) => node.key)).toEqual(["kanji:盾", "word:1", "kanji:矛"]);
    expect(graph.nodes.every((node) => node.main)).toBe(true);
    expect(graph.nodes.filter((node) => node.current).map((node) => node.key)).toEqual(["kanji:矛"]);
    expect(graph.path).toEqual([0, 1, 2]);
    expect(graph.edges).toEqual([[0, 1], [1, 2]]);
  });

  it("한자 점에 단어를 가지로 단다. 이미 있는 점은 다시 만들지 않고 잇는다", () => {
    const graph = buildGraph({ trail: walk(), words, seed: null, at: nowhere });
    const keys = graph.nodes.map((node) => node.key);
    expect(keys).toEqual(["kanji:盾", "word:1", "kanji:矛", "word:3", "kanji:先"]);
    const branch = graph.nodes[3];
    expect(branch.main).toBe(false);
    // 누르면 矛의 자리로 가서 단어를 밟는다
    expect(branch.anchor).toBe(graph.nodes[2].trailId);
    expect(branch.steps).toEqual([{ item: word(3, "矛先"), via: "kanji_word" }]);
    // 그 단어의 다른 한자는 한 걸음 더
    expect(graph.nodes[4].steps.map(({ via }) => via)).toEqual(["kanji_word", "word_kanji"]);
  });

  it("같은 항목이 나무에 두 번 있으면 한 점이다. 누르면 걸어온 길 위의 자리로 간다", () => {
    let trail = walk();
    const first = trail.current!;
    trail = step(trail, word(1, "矛盾"), "kanji_word");
    const again = trail.current!;
    const graph = buildGraph({ trail, words: new Map(), seed: null, at: nowhere });
    const point = graph.nodes.find((node) => node.key === "word:1")!;
    expect(graph.nodes.filter((node) => node.key === "word:1")).toHaveLength(1);
    expect(point.trailId).toBe(again);
    expect(point.current).toBe(true);
    // 길은 盾 → 矛盾 → 矛 → 矛盾
    expect(graph.path.map((i) => graph.nodes[i].key)).toEqual(["kanji:盾", "word:1", "kanji:矛", "word:1"]);
    expect(trail.nodes[first].kind).toBe("kanji");
  });

  it("지나온 길이 비면 고른 한자 하나로 시작한다", () => {
    const graph = buildGraph({ trail: createTrail(), words, seed: "矛", at: () => ({ x: 10, y: 20 }) });
    expect(graph.seed).toBe("矛");
    expect(graph.nodes[0]).toMatchObject({ key: "kanji:矛", main: true, current: true, trailId: null, x: 10, y: 20 });
    expect(graph.path).toEqual([0]);
    expect(graph.nodes.filter((node) => node.kind === "word")).toHaveLength(2);
    expect(graph.nodes.find((node) => node.key === "word:3")!.anchor).toBeNull();
  });

  it("단어는 한자마다 몇 개만, 점은 정한 수까지만 단다", () => {
    const many = Array.from({ length: 40 }, (_, i) => cell(100 + i, "語" + i, ["山", "字" + i]));
    const graph = buildGraph({ trail: createTrail(), words: new Map([["山", many]]), seed: "山", at: nowhere });
    expect(graph.nodes.filter((node) => node.kind === "word")).toHaveLength(BRANCH_WORDS);
    expect(graph.nodes.length).toBeLessThanOrEqual(NODE_LIMIT);
  });

  it("단어를 달 한자는 걸어온 길의 것부터 고른다", () => {
    let trail = walk();
    trail = goTo(trail, trail.trees[0].root);
    trail = step(trail, kanji("後"), "kanji_same_on");
    expect(branchKanji(trail, null)).toEqual(["後", "盾", "矛"]);
    expect(branchKanji(createTrail(), "山")).toEqual(["山"]);
  });

  it("힘으로 자리를 잡으면 점이 서로 떨어지고, 누른 자리에서 가까운 점을 찾는다", () => {
    const graph = buildGraph({ trail: walk(), words, seed: null, at: () => ({ x: 0, y: 0 }) });
    for (let i = 0; i < 300; i++) stepGraph(graph);
    const [a, b] = graph.nodes;
    expect(Math.hypot(a.x - b.x, a.y - b.y)).toBeGreaterThan(30);
    expect(hitNode(graph, a.x + 3, a.y, 1)).toBe(a);
    expect(hitNode(graph, a.x + 500, a.y + 500, 1)).toBeNull();
  });
});

describe("구체 화면의 주소", () => {
  it("기본은 구체 화면이고 ?view=grid일 때만 바둑판이다", () => {
    expect(viewOf("")).toBe("sphere");
    expect(viewOf("?fps")).toBe("sphere");
    expect(viewOf("?view=sphere")).toBe("sphere");
    expect(viewOf("?fps&view=sphere")).toBe("sphere");
    expect(viewOf("?view=grid")).toBe("grid");
    expect(viewOf("?gl=0&view=grid")).toBe("grid");
  });

  it("틀을 바꾸면 다른 매개변수는 남기고 view만 바꾼다", () => {
    expect(viewUrl("http://h/?fps", "grid")).toBe("/?fps=&view=grid");
    expect(viewUrl("http://h/?view=grid&gl=0", "sphere")).toBe("/?gl=0");
    expect(viewUrl("http://h/?view=grid", "sphere")).toBe("/");
    // 예전 주소에서 바둑판으로 가도 view가 하나만 남는다
    expect(viewUrl("http://h/?view=sphere", "grid")).toBe("/?view=grid");
  });
});

describe("한자 판의 크기", () => {
  it("한자가 늘어도 줄과 띠가 판 안에 든다", () => {
    for (let count = 1; count <= 6000; count += 7) {
      const { size, cell, cols } = atlasGrid(count, 16384);
      const rows = Math.ceil(count / cols);
      expect(cols * cell).toBeLessThanOrEqual(size);
      expect(rows * cell).toBeLessThanOrEqual(size);
    }
  });
});
