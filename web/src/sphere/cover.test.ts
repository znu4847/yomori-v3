import { describe, expect, it } from "vitest";
import { coverSphere, isSphereCovered } from "./cover";

describe("구체를 가리는 화면", () => {
  it("화면 둘(퀴즈 위에 지도)이 겹치면 둘 다 걷혀야 다시 그린다. 걷는 것은 한 번만 친다", () => {
    expect(isSphereCovered()).toBe(false);
    const quiz = coverSphere();
    const map = coverSphere();
    expect(isSphereCovered()).toBe(true);
    quiz();
    quiz();
    expect(isSphereCovered()).toBe(true);
    map();
    expect(isSphereCovered()).toBe(false);
  });
});
