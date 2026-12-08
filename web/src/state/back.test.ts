import { describe, expect, it } from "vitest";
import { reducer } from "./app";
import type { Action, State } from "./app";
import { historySteps } from "./back";
import { createTrail } from "./trail";
import type { Item } from "./trail";

const kanji = (char: string): Item => ({ kind: "kanji", key: char, label: char });
const word = (id: number, surface: string): Item => ({ kind: "word", key: id, label: surface });
const start: State = { trail: createTrail(), picker: "한자", left: "picker", face: "picker" };
const open = (origin: "한자" | "검색" | "주사위", item: Item): Action => ({ type: "open", origin, item, time: "2026-11-29T00:00:00.000Z" });
const run = (...actions: Action[]) => actions.reduce(reducer, start);
const label = (state: State) => (state.trail.current ? state.trail.nodes[state.trail.current].label : null);

describe("좁은 화면에서 보이는 쪽", () => {
  it("고르면 상세가 보이고, 뒤로 가면 위 자리로, 맨 처음 자리에서는 고르는 화면으로 간다", () => {
    const opened = run(open("한자", kanji("明")), { type: "step", item: word(1, "説明"), via: "kanji_word" });
    expect([opened.face, label(opened)]).toEqual(["detail", "説明"]);
    const up = reducer(opened, { type: "up" });
    expect([up.face, label(up)]).toEqual(["detail", "明"]);
    const top = reducer(up, { type: "up" });
    expect([top.face, top.picker, label(top)]).toEqual(["picker", "한자", "明"]);
    expect(top.trail).toBe(up.trail);
  });

  it("맨 처음 자리에서 뒤로 가면 그 나무를 시작한 고르는 화면이 나온다", () => {
    const state = run(open("검색", kanji("明")), { type: "picker", picker: "카테고리", show: true });
    expect([state.face, state.picker]).toEqual(["picker", "카테고리"]);
    const back = run(open("검색", kanji("明")), { type: "picker", picker: "카테고리", show: true }, { type: "goTo", id: "n1" }, { type: "up" });
    expect([back.face, back.picker]).toEqual(["picker", "검색"]);
  });

  it("주사위로 시작한 나무에서는 마지막에 쓰던 고르는 화면으로 돌아간다", () => {
    const state = run({ type: "picker", picker: "카테고리", show: true }, open("주사위", kanji("明")), { type: "up" });
    expect([state.face, state.picker]).toEqual(["picker", "카테고리"]);
  });

  it("고르는 화면에서 지금 자리의 항목을 다시 누르면 새 나무 없이 상세가 보인다", () => {
    const back = run(open("한자", kanji("明")), { type: "up" });
    const again = reducer(back, open("한자", kanji("明")));
    expect(again.face).toBe("detail");
    expect(again.trail).toBe(back.trail);
  });

  it("고르는 화면을 보다가 나무에서 지금 자리를 눌러도 상세가 보인다", () => {
    const state = run(open("한자", kanji("明")), { type: "picker", picker: "검색", show: true }, { type: "goTo", id: "n1" });
    // 자리가 바뀌지 않았으므로 고르는 화면은 넓은 화면에서와 같이 그대로 둔다. 뒤로 가면 나무를 시작한 곳으로 간다.
    expect([state.face, state.picker]).toEqual(["detail", "검색"]);
    expect(reducer(state, { type: "up" }).picker).toBe("한자");
  });

  it("탭으로 고르는 화면을 바꾸면 고르는 화면이 보이고 지나온 길은 그대로다", () => {
    const opened = run(open("한자", kanji("明")));
    const state = reducer(opened, { type: "picker", picker: "검색", show: true });
    expect([state.face, state.picker]).toEqual(["picker", "검색"]);
    expect(state.trail).toBe(opened.trail);
  });

  it("넓은 화면의 메뉴로 고르는 화면을 바꾸면 보이는 쪽은 그대로다", () => {
    const state = run(open("한자", kanji("明")), { type: "picker", picker: "검색" });
    expect([state.face, state.picker]).toEqual(["detail", "검색"]);
  });

  it("비우면 고르는 화면이 보인다", () => {
    expect(run(open("한자", kanji("明")), { type: "clear" }).face).toBe("picker");
  });

  it("브라우저의 뒤로가 맨 아래까지 내려오면 나무를 시작한 고르는 화면이 보인다", () => {
    const state = run(open("검색", kanji("明")), { type: "showPicker" });
    expect([state.face, state.picker]).toEqual(["picker", "검색"]);
    expect(reducer(state, { type: "showPicker" })).toBe(state);
  });

  it("글자만 고칠 때는 보이는 쪽이 바뀌지 않는다", () => {
    const back = run(open("한자", kanji("明")), { type: "up" });
    expect(reducer(back, { type: "updateLabel", id: "n1", label: "明(めい)" }).face).toBe("picker");
  });
});

describe("브라우저의 기록 맞추기", () => {
  it("같으면 아무것도 하지 않는다", () => {
    expect(historySteps(["n1", "n2"], ["n1", "n2"])).toEqual({ back: 0, push: [] });
  });

  it("아래로 내려가면 그 자리를 하나 쌓는다", () => {
    expect(historySteps(["n1"], ["n1", "n2"])).toEqual({ back: 0, push: [["n1", "n2"]] });
  });

  it("고르는 화면에서 깊은 자리로 건너뛰면 길을 처음부터 하나씩 쌓는다", () => {
    expect(historySteps([], ["n1", "n2", "n3"])).toEqual({ back: 0, push: [["n1"], ["n1", "n2"], ["n1", "n2", "n3"]] });
  });

  it("위 자리로 돌아가면 그만큼 내려간다", () => {
    expect(historySteps(["n1", "n2", "n3"], ["n1"])).toEqual({ back: 2, push: [] });
    expect(historySteps(["n1", "n2"], [])).toEqual({ back: 2, push: [] });
  });

  it("다른 가지나 다른 나무로 건너뛰면 갈라진 자리까지 내려간 뒤에 쌓는다", () => {
    expect(historySteps(["n1", "n2", "n3"], ["n1", "n4"])).toEqual({ back: 2, push: [["n1", "n4"]] });
    expect(historySteps(["n1", "n2"], ["n5"])).toEqual({ back: 2, push: [["n5"]] });
  });
});
