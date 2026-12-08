import { describe, expect, it } from "vitest";
import { parseMemoBody, splitExample, supplementKeys } from "./memoBody";

const body = [
  "# かたい", "종류: 같은 훈, 다른 한자", "다루는 것: 堅い, 硬い、難い", "",
  "## 한눈에 보기",
  "| 표기 | 핵심 | 주로 쓰는 대상 | 반대말 |", "| --- | --- | --- | --- |",
  "| 堅い | 튼튼하다 | 수비 \\| 직업 | 脆い |", "| 難い | 어렵다 | | 易い |", "",
  "## 하나씩", "### 堅い", "믿을 수 있는 단단함.", "- 堅い守り / かたいまもり / 탄탄한 수비", "  - 덧붙임", "",
  "## 구분하는 법", "1. 믿음직하면 堅い", "* 돌이면 硬い", "",
  "## 보충한 것", "- 難い: 원본에 없어서 더함",
].join("\n");

describe("parseMemoBody", () => {
  it("첫 세 줄을 머리로 떼고 제목, 표, 목록을 가린다", () => {
    const parsed = parseMemoBody(body);
    expect(parsed.kind).toBe("같은 훈, 다른 한자");
    expect(parsed.covers).toEqual(["堅い", "硬い", "難い"]);
    expect(parsed.sections.map(({ title }) => title)).toEqual(["한눈에 보기", "하나씩", "구분하는 법", "보충한 것"]);
    expect(parsed.sections[0].blocks).toEqual([{
      type: "table",
      head: ["표기", "핵심", "주로 쓰는 대상", "반대말"],
      rows: [["堅い", "튼튼하다", "수비 | 직업", "脆い"], ["難い", "어렵다", "", "易い"]],
    }]);
    expect(parsed.sections[1].blocks).toEqual([
      { type: "heading", text: "堅い" },
      { type: "paragraph", text: "믿을 수 있는 단단함." },
      { type: "list", items: [{ text: "堅い守り / かたいまもり / 탄탄한 수비", depth: 0 }, { text: "덧붙임", depth: 1 }] },
    ]);
    expect(parsed.sections[2].blocks).toEqual([
      { type: "list", items: [{ text: "믿음직하면 堅い", depth: 0 }, { text: "돌이면 硬い", depth: 0 }] },
    ]);
  });

  it("머리가 없거나 제목 앞에 글이 있어도 읽는다", () => {
    const parsed = parseMemoBody("# 寿司\n종류: 설명\n다루는 것: 寿司\n\n첫머리의 글\n### 작은 제목\n- 줄");
    expect(parsed.sections).toEqual([{ title: null, blocks: [
      { type: "paragraph", text: "첫머리의 글" },
      { type: "heading", text: "작은 제목" },
      { type: "list", items: [{ text: "줄", depth: 0 }] },
    ] }]);
    // 손으로 고친 정리본처럼 쌍점 앞을 띄었거나 전각 쌍점을 써도 머리로 읽는다.
    expect(parseMemoBody("# 이름\n종류 : 설명\n다루는 것：寿、司\n글")).toMatchObject({ kind: "설명", covers: ["寿", "司"] });
    expect(parseMemoBody("# 이름\n종류: 설명\n다루는 것: 寿\n\n| a | b |\n| - | - |\n| 1 | 2 |\n2024. 해의 이야기").sections[0].blocks).toEqual([
      { type: "table", head: ["a", "b"], rows: [["1", "2"]] },
      { type: "paragraph", text: "2024. 해의 이야기" },
    ]);
    expect(parseMemoBody("그냥 글\n종류: 본문에 나온 줄")).toEqual({
      kind: null, covers: [],
      sections: [{ title: null, blocks: [
        { type: "paragraph", text: "그냥 글" }, { type: "paragraph", text: "종류: 본문에 나온 줄" },
      ] }],
    });
  });
});

describe("splitExample", () => {
  it("예문과 뜻만 남기고 읽기는 뺀다", () => {
    expect(splitExample("堅い守り / かたいまもり / 탄탄한 수비")).toEqual({ example: "堅い守り", gloss: "탄탄한 수비" });
    expect(splitExample("朝9時に店が開く。 / あさ くじに みせが あく。 / 오전 9시에 가게가 문을 열다"))
      .toEqual({ example: "朝9時に店が開く。", gloss: "오전 9시에 가게가 문을 열다" });
    expect(splitExample("예문이 아닌 줄")).toBeNull();
  });

  it("읽기가 없는 줄은 하나씩에서만 예문이다", () => {
    expect(splitExample("堅い守り / 탄탄한 수비")).toBeNull();
    expect(splitExample("堅い守り / 탄탄한 수비", true)).toEqual({ example: "堅い守り", gloss: "탄탄한 수비" });
  });

  it("나란히 적은 말들은 예문이 아니다. 가운데 토막을 버리지 않는다", () => {
    expect(splitExample("上げる / 挙げる / 揚げる 는 모두 あげる")).toBeNull();
    expect(splitExample("上げる / 挙げる / 揚げる / 올리다", true)).toBeNull();
    expect(splitExample("반대말: 柔らかい / 軟らかい", true)).toBeNull();
    expect(splitExample("믿음직하면 堅い / 딱딱하면 硬い", true)).toBeNull();
    expect(splitExample("石 / 돌 / 금속")).toBeNull();
  });
});

describe("supplementKeys", () => {
  it("쌍점 앞의 표기를 모은다", () => {
    expect([...supplementKeys(["難い: 원본에 없어서 더함", "구분하는 법：더함", "쌍점이 없는 줄"])]).toEqual(["難い", "구분하는 법"]);
  });
});
