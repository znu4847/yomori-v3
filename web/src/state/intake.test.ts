import { describe, expect, it } from "vitest";
import type { WordCell, WordSource } from "../api/types";
import { isExpressionSource } from "../api/types";
import { canSendExpression, emptyExpression, expressionBody, isJapanese, leftActive, pausedLabel, preselect, progressTitle, skippedNote, stepLabel } from "./intake";
import type { IntakeRow, IntakeStatus } from "./intake";

const row = (id: number, patch: Partial<IntakeRow> = {}): IntakeRow => ({
  id, surface: "見做す", reading: "みなす", step: "뜻 쓰기", step_index: 1, status: "진행 중", word_id: 900 + id, ...patch,
});
const status = (patch: Partial<IntakeStatus> = {}): IntakeStatus => ({
  active: [], failed: [], recent_done: [], paused_until: null, ...patch,
});
const failed = (id: number) => ({
  id, surface: "辻妻", reading: null, step: null, status: "불가" as const, reason: "넣지 않았다", word_id: null, can_retry: false,
});
const cell = (...readings: string[]): WordCell => ({
  surface: "明日", readings: readings.map((reading, id) => ({ id, reading })), glosses: [], kanji: [],
  needs_review: false, processing: false,
});

describe("단어 추가의 셈", () => {
  it("한자, 히라가나, 가타카나, 장음 기호와 々만 받는다", () => {
    for (const text of ["勘案", "とっくに", "ググる", "ラーメン", "益々", "𠮟る", "ヶ"]) expect(isJapanese(text), text).toBe(true);
    for (const text of ["", "kanan", "勘案!", "勘 案", "감안", "勘案・", "１", "ｶﾝ"]) expect(isJapanese(text), text).toBe(false);
  });

  it("흔히 쓰이는 읽기를 먼저 골라 두고, 없으면 첫 읽기를 고른다", () => {
    expect(preselect([
      { reading: "あした", common: true }, { reading: "あす", common: true }, { reading: "みょうにち", common: false },
    ])).toEqual(["あした", "あす"]);
    expect(preselect([{ reading: "はんぺん", common: false }, { reading: "はんぺい", common: false }])).toEqual(["はんぺん"]);
    expect(preselect([])).toEqual([]);
  });

  it("건너뛴 읽기를 안내 한 줄로 적는다", () => {
    expect(skippedNote(undefined)).toBeNull();
    expect(skippedNote([])).toBeNull();
    expect(skippedNote([cell("あす")])).toBe("あす는 이미 있어 넣지 않았다");
    expect(skippedNote([cell("あした", "はん")])).toBe("あした, はん은 이미 있어 넣지 않았다");
  });

  it("진행 자리의 제목", () => {
    expect(progressTitle(undefined)).toBe("진행 중");
    expect(progressTitle(status())).toBe("진행 중");
    expect(progressTitle(status({ active: [row(1), row(2), row(3)] }))).toBe("진행 중 3");
    expect(progressTitle(status({ active: [row(1)], failed: [failed(4), failed(5)] }))).toBe("진행 중 1 · 불가 2");
    expect(progressTitle(status({ failed: [failed(4)] }))).toBe("불가 1");
    expect(progressTitle(status({ active: [row(1), row(2), row(3)], paused_until: "2026-12-01T09:00:00+09:00" }))).toBe("대기 3");
  });

  it("진행 중이던 줄이 빠지면 끝났거나 멈춘 것이다", () => {
    expect(leftActive(undefined, status({ active: [row(1)] }))).toBe(false);
    expect(leftActive(status({ active: [row(1)] }), status({ active: [row(2), row(1)] }))).toBe(false);
    expect(leftActive(status({ active: [row(2), row(1)] }), status({ active: [row(2)] }))).toBe(true);
    expect(leftActive(status({ active: [row(1)] }), status({ failed: [failed(1)] }))).toBe(true);
  });

  it("단계 이름 자리", () => {
    expect(stepLabel(row(1, { step: "카테고리", step_index: 4 }), null)).toEqual({ text: "카테고리", count: "4/6" });
    // 사전에 없어 웹에서 확인하는 동안에는 단계가 비어 있다.
    expect(stepLabel(row(1, { step: null, step_index: 0, reading: null }), null)).toEqual({ text: "웹에서 확인 중", count: null });
    // 큐가 멈췄으면 시각을 paused_until에서 가져온다.
    const nine = new Date(2026, 11, 1, 9, 0).toISOString();
    expect(stepLabel(row(1), nine)).toEqual({ text: "대기 · 9시 이후에 이어서", count: null });
    expect(pausedLabel(new Date(2026, 11, 1, 9, 30).toISOString())).toBe("대기 · 9시 30분 이후에 이어서");
  });
});

describe("표현 등록", () => {
  const draft = {
    surface: " 〜ざるを得ない ", reading: "", glosses: " 하지 않을 수 없다, 해야만 한다 ", pattern: " 동사 ない형 ",
    examples: [
      { sentence: " 雨なので、中止せざるを得ない。", korean: "비가 와서 중지하지 않을 수 없다. " },
      { sentence: "", korean: " " },
      { sentence: "上司の頼みなら、引き受けざるを得ない。", korean: "" },
    ],
    similar: "〜ないわけにはいかない， 〜しかない、, ",
  };

  it("빈 예문 줄은 빼고 비슷한 것은 쉼표로 나눠 보낸다", () => {
    expect(expressionBody(draft, [3])).toEqual({
      surface: "〜ざるを得ない", reading: "", glosses: ["하지 않을 수 없다, 해야만 한다"], pattern: "동사 ない형",
      examples: [
        { sentence: "雨なので、中止せざるを得ない。", korean: "비가 와서 중지하지 않을 수 없다." },
        { sentence: "上司の頼みなら、引き受けざるを得ない。", korean: "" },
      ],
      similar: ["〜ないわけにはいかない", "〜しかない"],
      categories: [3],
    });
    expect(expressionBody({ ...draft, glosses: "  " }, []).glosses).toEqual([]);
  });

  it("표제와 뜻이 있어야 보낼 수 있다", () => {
    expect(canSendExpression(draft)).toBe(true);
    expect(canSendExpression({ ...draft, surface: " " })).toBe(false);
    expect(canSendExpression({ ...draft, glosses: "" })).toBe(false);
    expect(canSendExpression(emptyExpression)).toBe(false);
  });

  it("표현인 출처는 표현 노트와 표현 입력이다", () => {
    expect(["표현 노트", "표현 입력", "화면 입력", "책"].map((source) => isExpressionSource(source as WordSource)))
      .toEqual([true, true, false, false]);
  });
});
