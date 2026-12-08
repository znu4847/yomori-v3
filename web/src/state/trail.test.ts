import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { TrailStripPath } from "../frame/TrailPane";
import {
  clearAll, createTrail, flattenTree, goTo, openFromPicker, portraitPath,
  readTrail, removeTree, step, stepFromParent, updateLabel, viaText,
} from "./trail";
import type { Trail, Via } from "./trail";

const startedAt = "2026-11-30T21:04:00+09:00";
const kanji = (char: string) => ({ kind: "kanji", key: char, label: char } as const);
const word = (id: number, label = String(id)) => ({ kind: "word", key: id, label } as const);
const start = (label = "工") => openFromPicker(createTrail(), "한자", kanji(label), startedAt);
const current = (trail: Trail) => trail.nodes[trail.current!];

function branching() {
  const root = openFromPicker(createTrail(), "검색", word(1), startedAt);
  const two = step(root, word(2), "word_similar");
  let trail = step(two, word(3), "word_similar");
  trail = step(trail, word(4), "word_similar");
  return step(goTo(trail, two.current!), word(5), "word_similar");
}

function lines(trail: Trail) {
  return flattenTree(trail, trail.trees[0]).map(({ nodeId, symbols }) =>
    symbols.map((symbol) => (symbol || " ") + " ").join("") + trail.nodes[nodeId].label);
}

describe("지나온 길", () => {
  it("고르는 곳에서 새 나무를 열고 현재 자리를 둔다", () => {
    const trail = start();
    expect(trail.trees[0]).toMatchObject({ origin: "한자", root: trail.current, started_at: startedAt });
    expect(current(trail)).toEqual({ ...kanji("工"), parent: null, via: null, via_text: null, children: [] });
    const next = openFromPicker(trail, "주사위", word(7), startedAt);
    expect(next.trees.map(({ origin }) => origin)).toEqual(["한자", "주사위"]);
    expect(current(next).parent).toBeNull();
  });

  it("아래에 자리를 만들고 같은 종류와 키로 다시 가면 기존 길의 말을 지킨다", () => {
    const root = start();
    const next = step(root, word(77, "工場"), "kanji_word");
    expect(current(next)).toMatchObject({ parent: root.current, via: "kanji_word", via_text: "工을 쓰는 단어" });
    expect(next.nodes[root.current!].children).toEqual([next.current]);
    let again = goTo(next, root.current!);
    again = step(again, word(77, "새 글"), "word_similar", "다른 길");
    expect(again).toEqual(next);
    expect(Object.keys(step(goTo(next, root.current!), { kind: "category", key: 77, label: "공장" }, "word_category").nodes)).toHaveLength(3);
  });

  it("위 자리로 돌아가 가지를 만들고 요약에서 그 가지를 다시 고른다", () => {
    const trail = branching();
    expect(Object.keys(trail.nodes)).toHaveLength(5);
    const sibling = stepFromParent(trail, word(3), "word_similar");
    expect(current(sibling).label).toBe("3");
    expect(current(sibling).children).toHaveLength(1);
    const newSibling = stepFromParent(sibling, word(6), "word_similar");
    expect(current(newSibling).parent).toBe(current(sibling).parent);
    expect(current(newSibling).via_text).toBe("2과 뜻이 비슷한 단어");
  });

  it("딴 나무를 지우면 지금 자리를 두고, 지금 나무를 지우면 첫 화면으로 간다", () => {
    const first = start();
    const both = openFromPicker(first, "한자", kanji("明"), startedAt);
    expect(removeTree(both, first.trees[0].id).current).toBe(both.current);
    const remaining = removeTree(both, both.trees[1].id);
    expect(remaining.current).toBeNull();
    expect(remaining.trees).toEqual(first.trees);
    expect(remaining.nodes).toEqual(first.nodes);
    expect(clearAll()).toEqual(createTrail());
  });

  it("500개가 넘으면 지금 자리가 없는 가장 오래된 나무 전체를 지운다", () => {
    const first = step(start(), word(1), "kanji_word");
    let trail = first;
    for (let index = 0; index < 499; index += 1) {
      trail = openFromPicker(trail, "검색", word(index), startedAt);
    }
    expect(Object.keys(trail.nodes)).toHaveLength(499);
    expect(trail.trees.some(({ id }) => id === first.trees[0].id)).toBe(false);
    expect(current(trail).key).toBe(498);
  });

  it("저장 글을 복원하고 깨진 버전, 현재, 필드, 연결과 순환을 버린다", () => {
    const trail = branching();
    expect(readTrail(JSON.stringify(trail))).toEqual(trail);
    const absent = { ...trail, current: "unknown" };
    const wrongType = { ...trail, nodes: { ...trail.nodes, [trail.current!]: { ...current(trail), key: "5" } } };
    const cycle = { ...trail, nodes: { ...trail.nodes, [trail.current!]: { ...current(trail), children: [trail.trees[0].root] } } };
    const missingVia = { ...trail, nodes: { ...trail.nodes, [trail.current!]: { ...current(trail), via_text: undefined } } };
    for (const bad of [absent, wrongType, cycle, missingVia, { ...trail, version: 2 }]) {
      expect(readTrail(JSON.stringify(bad))).toEqual(createTrail());
    }
    expect(readTrail("{")).toEqual(createTrail());
  });

  it("단어 표기를 바꿔도 만들어 둔 길의 말은 바꾸지 않는다", () => {
    const trail = step(start("明"), word(812, "明日"), "kanji_word");
    const renamed = updateLabel(trail, trail.current!, "明日(あした)");
    expect(current(renamed)).toMatchObject({ label: "明日(あした)", via_text: "明을 쓰는 단어" });
    expect(updateLabel(renamed, renamed.current!, "明日(あした)")).toBe(renamed);
    expect(current(step(renamed, word(813, "明日"), "word_other_reading")).via_text)
      .toBe("明日(あした)의 다른 읽기");
  });

  const texts: [Via, string, string][] = [
    ["kanji_word", "工", "工을 쓰는 단어"],
    ["kanji_same_on", "明", "明과 음독이 같은 한자"],
    ["kanji_similar", "末", "末과 형태가 비슷한 한자"],
    ["kanji_same_part", "青", "青과 구성 요소가 같은 한자"],
    ["kanji_same_sound", "講", "講과 소리가 비슷한 한자"],
    ["kanji_memo", "堅", "堅의 메모"],
    ["word_kanji", "工場", "工場의 한자"],
    ["word_category", "学生", "学生의 카테고리"],
    ["word_other_reading", "明日(あした)", "明日(あした)의 다른 읽기"],
    ["word_same_reading", "公園", "公園과 읽기가 같은 단어"],
    ["word_similar", "説明", "説明과 뜻이 비슷한 단어"],
    ["word_opposite", "説明", "説明과 뜻이 반대인 단어"],
    ["word_memo", "堅い", "堅い의 메모"],
    ["category_word", "학교", "학교의 단어"],
    ["memo_kanji", "かたい", "かたい가 다루는 한자"],
    ["memo_word", "かたい", "かたい가 다루는 단어"],
    ["cell_kanji", "説明", "説明의 한자"],
  ];
  it.each(texts)("%s 길의 말을 만든다", (via, label, expected) => {
    expect(viaText(via, label)).toBe(expected);
  });

  it("工에서 갈라진 뒤 일렬로 이어진 길을 같은 단계에 놓는다", () => {
    const root = start();
    let trail = step(root, word(10, "工場"), "kanji_word");
    trail = step(trail, kanji("場"), "word_kanji");
    trail = step(trail, word(11, "場合"), "kanji_word");
    trail = step(goTo(trail, root.current!), word(12, "工事"), "kanji_word");
    expect(lines(trail)).toEqual(["工", "├ 工場", "│ 場", "│ 場合", "└ 工事"]);
    const rows = flattenTree(trail, trail.trees[0]);
    expect(rows.map(({ onPath, isCurrent }) => [onPath, isCurrent]))
      .toEqual([[true, false], [false, false], [false, false], [false, false], [true, true]]);
  });

  it("중간 자리에서 가지가 갈라질 때만 한 단계 더 들어간다", () => {
    expect(lines(branching())).toEqual(["1", "└ 2", "  ├ 3", "  │ 4", "  └ 5"]);
  });

  it("세로의 길은 현재까지 이어지고 갈라짐 수를 준다", () => {
    const trail = branching();
    const path = portraitPath(trail);
    expect(path.map(({ nodeId, branchCount, isCurrent }) => [trail.nodes[nodeId].label, branchCount, isCurrent]))
      .toEqual([["1", 1, false], ["2", 2, false], ["5", 0, true]]);
    expect(portraitPath(createTrail())).toEqual([]);
  });

  it("세로의 길은 지금 자리에 가지가 둘이면 항목과 길의 말 사이에 가지 수를 보여 준다", () => {
    const branched = branching();
    const trail = goTo(branched, current(branched).parent!);
    const html = renderToStaticMarkup(createElement(TrailStripPath, { trail, open: () => {} }));
    const currentChip = html.split('class="trail-chip current">')[1];
    expect(currentChip?.replace(/<[^>]*>/g, "")).toContain("2가지 2← 1과 뜻이 비슷한 단어 · 지금");
  });
});
