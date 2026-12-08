import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  NEXT_DELAY, aheadLine, createQuizSession, dailyCapSteps, emptyMemory, excludeFor, forScope, isMixed, marks, newPerDaySteps, nextLine,
  received, reviewAbout, roundNames, score, shortDay, stepValue, typeOf,
} from "./quiz";
import type { Answer, Batch, Question, ReviewInfo, RoundType } from "./quiz";

const question = (word_id: number, answer = 0): Question => ({
  word_id, surface: "工場", reading: "こうじょう", glosses: ["공장"],
  options: ["こうじょう", "こうしょう", "こじょう", "こしょう"], answer,
});
const batch = (ids: number[], remaining: number): Batch => ({ questions: ids.map((id) => question(id)), remaining });

describe("오늘의 복습", () => {
  it("유형이 섞이는 묶음이다", () => {
    expect(isMixed("review") && isMixed("retry")).toBe(true);
    expect(isMixed("reading")).toBe(false);
    expect(roundNames.review).toBe("오늘의 복습");
    expect(typeOf({ type: "review" }, { ...question(1), type: "kanji" })).toBe("kanji");
  });

  it("버튼 아래의 한 줄은 서버가 방금 센 남은 복습의 수다. 다 풀면 처음부터 다시 내지 않는다", () => {
    const memory = emptyMemory();
    expect(nextLine(memory, "review", 23)).toBe("남은 복습 23개");
    expect(nextLine(memory, "review", 0)).toBe("오늘의 복습을 마쳤다");
    expect(nextLine(memory, "review", null)).toBe("기한이 된 단어");
    // 다른 묶음에서 푼 단어도 빠지므로 서버의 수가 먼저다. 받지 못했을 때만 묶음과 함께 온 남은 수를 쓴다.
    const played = received(memory, "review", batch([1, 2], 7));
    expect(nextLine(played, "review", 3)).toBe("남은 복습 3개");
    expect(nextLine(played, "review", null)).toBe("남은 복습 7개");
    expect(nextLine(received(memory, "review", batch([1, 2], 0)), "review", 2)).toBe("남은 복습 2개");
    expect(excludeFor(played, "review")).toEqual([]);
  });
});

describe("오늘의 복습의 나눔과 설정", () => {
  const info: ReviewInfo = {
    today: "2026-11-30", due: 15, reviews: 5, new: 10, held: 0, new_per_day: 10, daily_cap: 50,
    ahead: ["12-01", "12-02", "12-03", "12-04", "12-05", "12-06", "12-07"].map((day, index) => ({ day: "2026-" + day, due: index * 2 })),
  };

  it("앞으로 7일은 내일부터다. 첫날은 내일이고 나머지는 달/날이다", () => {
    expect(shortDay("2026-12-03")).toBe("12/3");
    expect(shortDay("2027-01-10")).toBe("1/10");
    expect(aheadLine(info.ahead)).toBe("내일 0 · 12/2 2 · 12/3 4 · 12/4 6 · 12/5 8 · 12/6 10 · 12/7 12");
  });

  it("단추의 설명은 복습과 새 단어의 수다. 상한을 넘은 것이 있으면 다음 날로 간다고 적는다", () => {
    expect(reviewAbout(info)).toBe("복습 5 · 새 단어 10 · 오래 지난 것부터, 유형은 섞어서");
    expect(reviewAbout({ ...info, reviews: 50, held: 30 })).toBe("복습 50 · 새 단어 10 · 상한을 넘은 30개는 다음 날로 · 오래 지난 것부터, 유형은 섞어서");
  });

  it("수는 정해 둔 칸으로 한 칸씩 간다. 칸에 없는 수에서는 가까운 칸으로 간다. 끝에서는 더 가지 않는다", () => {
    expect(stepValue(newPerDaySteps, 10, 1)).toBe(15);
    expect(stepValue(newPerDaySteps, 10, -1)).toBe(5);
    expect(stepValue(newPerDaySteps, 0, -1)).toBeNull();
    expect(stepValue(newPerDaySteps, 50, 1)).toBeNull();
    expect(stepValue(newPerDaySteps, 12, 1)).toBe(15);
    expect(stepValue(newPerDaySteps, 12, -1)).toBe(10);
    expect(stepValue(dailyCapSteps, 50, 1)).toBe(80);
    expect(stepValue(dailyCapSteps, 500, -1)).toBe(200);
    expect(stepValue(dailyCapSteps, 10, -1)).toBeNull();
  });
});

describe("이미 낸 문제를 다시 내지 않는 규칙", () => {
  it("받은 묶음은 풀기 전에 그 유형의 목록에 넣는다", () => {
    let memory = emptyMemory();
    expect(excludeFor(memory, "reading")).toEqual([]);
    memory = received(memory, "reading", batch([1, 2, 3], 14));
    expect(excludeFor(memory, "reading")).toEqual([1, 2, 3]);
    memory = received(memory, "reading", batch([4, 5], 12));
    expect(excludeFor(memory, "reading")).toEqual([1, 2, 3, 4, 5]);
    expect(memory.remaining).toEqual({ ...emptyMemory().remaining, reading: 12 });
  });

  it("유형별로 따진다", () => {
    const memory = received(emptyMemory(), "reading", batch([1, 2], 0));
    expect(excludeFor(memory, "meaning")).toEqual([]);
    expect(received(memory, "meaning", batch([1, 9], 5)).asked).toEqual({ ...emptyMemory().asked, reading: [1, 2], meaning: [1, 9] });
  });

  it("남은 수가 0이면 목록을 비워 보내고, 받은 뒤에는 새 묶음만 남는다", () => {
    let memory = received(emptyMemory(), "reading", batch([1, 2, 3], 0));
    expect(excludeFor(memory, "reading")).toEqual([]);
    memory = received(memory, "reading", batch([2, 3], 1));
    expect(memory.asked.reading).toEqual([2, 3]);
    expect(memory.remaining.reading).toBe(1);
  });

  it("빈 묶음과 받지 못한 것은 아무것도 바꾸지 않는다", () => {
    const memory = received(emptyMemory(3), "reading", batch([1], 4));
    expect(received(memory, "reading", batch([], 0))).toBe(memory);
    expect(received(memory, "meaning", batch([], 0))).toBe(memory);
  });

  it("범위를 바꾸면 두 유형을 모두 비우고, 같은 범위면 그대로 둔다", () => {
    let memory = received(emptyMemory(), "reading", batch([1], 4));
    memory = received(memory, "meaning", batch([2], 7));
    expect(forScope(memory, null)).toBe(memory);
    expect(forScope(memory, 3)).toEqual(emptyMemory(3));
    const inCategory = received(forScope(memory, 3), "reading", batch([5], 0));
    expect(forScope(inCategory, 3)).toBe(inCategory);
    expect(forScope(inCategory, 4)).toEqual(emptyMemory(4));
    expect(forScope(inCategory, null)).toEqual(emptyMemory());
  });
});

describe("이어서 풀기의 한 줄", () => {
  it.each([
    [null, "새 문제 10개"], [412, "새 문제 10개"], [10, "새 문제 10개"],
    [9, "새 문제 9개"], [4, "새 문제 4개"], [1, "새 문제 1개"], [0, "모두 풀었다 · 처음부터 다시"],
  ])("남은 수 %s → %s", (remaining, line) => {
    const memory = { ...emptyMemory(), remaining: { ...emptyMemory().remaining, reading: remaining } };
    expect(nextLine(memory, "reading")).toBe(line);
    expect(nextLine(memory, "meaning")).toBe("새 문제 10개");
  });
});

describe("채점", () => {
  const questions = [question(1, 0), question(2, 1), question(3, 2), question(4, 3)];

  it("막대의 칸은 맞음, 틀림, 지금, 남음이다", () => {
    expect(marks(questions, [], 0)).toEqual(["current", "rest", "rest", "rest"]);
    expect(marks(questions, [0, 3], 2)).toEqual(["right", "wrong", "current", "rest"]);
    // 고른 뒤에는 지금 칸이 맞음이나 틀림의 색으로 바뀐다.
    expect(marks(questions, [0, 3, 2], 2)).toEqual(["right", "wrong", "right", "rest"]);
    expect(marks(questions, [0, 3, 0], 2)).toEqual(["right", "wrong", "wrong", "rest"]);
  });

  it("틀린 문제는 푼 순서대로이고 고른 보기를 함께 준다", () => {
    const result = score(questions, [0, 3, 2, 1]);
    expect(result.right).toBe(2);
    expect(result.total).toBe(4);
    expect(result.wrong.map(({ question, picked }) => [question.word_id, picked])).toEqual([[2, "こしょう"], [4, "こうしょう"]]);
    expect(score(questions, [0, 1, 2, 3]).wrong).toEqual([]);
  });
});

describe("퀴즈를 여는 동안", () => {
  type Call = {
    type: RoundType;
    scope: number | null;
    exclude: number[];
    signal: AbortSignal;
    answer: (batch: Batch) => Promise<void>;
    fail: (error: Error) => Promise<void>;
  };

  function setup() {
    const calls: Call[] = [];
    const session = createQuizSession((type, memory, signal) => new Promise((resolve, reject) => {
      // 답을 받은 쪽의 then이 돌 때까지 기다린다.
      const settle = <T,>(finish: (value: T) => void) => async (value: T) => {
        finish(value);
        await Promise.resolve();
        await Promise.resolve();
      };
      calls.push({ type, scope: memory.scope, exclude: excludeFor(memory, type), signal, answer: settle(resolve), fail: settle(reject) });
    }));
    return { calls, session, state: session.getSnapshot };
  }
  const school = { id: 3, name: "학교" };

  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.useRealTimers(); });

  it("받는 동안에는 다시 받지 않고, 받으면 첫 문제부터 푼다", async () => {
    const { calls, session, state } = setup();
    session.load("reading", null);
    session.load("reading", null);
    session.load("meaning", null);
    expect(calls).toHaveLength(1);
    expect(state()).toMatchObject({ pending: "reading", round: null, trouble: null });
    await calls[0].answer(batch([1, 2, 3], 14));
    expect(state().pending).toBeNull();
    expect(state().round).toMatchObject({ type: "reading", scope: null, picks: [], index: 0, done: false });
    expect(state().round!.questions.map((item) => item.word_id)).toEqual([1, 2, 3]);
    expect(state().memory.asked.reading).toEqual([1, 2, 3]);
  });

  it("맞히면 0.8초 뒤에 저절로 넘어가고, 고른 뒤에는 더 고르지 못한다", async () => {
    const { calls, session, state } = setup();
    session.load("reading", null);
    await calls[0].answer(batch([1, 2], 0));
    session.pick(0);
    session.pick(2);
    expect(state().round).toMatchObject({ picks: [0], index: 0 });
    vi.advanceTimersByTime(NEXT_DELAY - 1);
    expect(state().round).toMatchObject({ index: 0, done: false });
    vi.advanceTimersByTime(1);
    expect(state().round).toMatchObject({ picks: [0], index: 1, done: false });
    // 마지막 문제를 맞히면 저절로 결과로 간다.
    session.pick(0);
    vi.advanceTimersByTime(NEXT_DELAY);
    expect(state().round).toMatchObject({ picks: [0, 0], index: 1, done: true });
    session.pick(1);
    session.next();
    expect(state().round).toMatchObject({ picks: [0, 0], index: 1, done: true });
  });

  it("틀리면 다음을 눌러야 넘어간다. 고르기 전의 다음과 거듭 누른 다음은 넘어가지 않는다", async () => {
    const { calls, session, state } = setup();
    session.load("reading", null);
    await calls[0].answer(batch([1, 2, 3], 0));
    session.next();
    expect(state().round).toMatchObject({ picks: [], index: 0 });
    session.pick(3);
    vi.advanceTimersByTime(NEXT_DELAY * 10);
    expect(state().round).toMatchObject({ picks: [3], index: 0, done: false });
    session.next();
    session.next();
    expect(state().round).toMatchObject({ picks: [3], index: 1, done: false });
    // 맞힌 뒤 기다리는 동안 다음을 눌러도 한 번만 넘어간다.
    session.pick(0);
    session.next();
    vi.advanceTimersByTime(NEXT_DELAY);
    expect(state().round).toMatchObject({ picks: [3, 0], index: 2, done: false });
    session.pick(1);
    session.next();
    expect(state().round).toMatchObject({ picks: [3, 0, 1], index: 2, done: true });
    expect(score(state().round!.questions, state().round!.picks)).toMatchObject({ right: 1, total: 3 });
  });

  it("이어서 풀 때 그 유형의 목록을 보내고, 바꾸기 뒤에도 범위가 같으면 비우지 않는다", async () => {
    const { calls, session, state } = setup();
    session.load("reading", null);
    await calls[0].answer(batch([1, 2], 30));
    session.load("meaning", null);
    await calls[1].answer(batch([2, 7], 30));
    session.change();
    expect(state().round).toBeNull();
    session.load("reading", null);
    await calls[2].answer(batch([3], 29));
    expect(calls.map(({ type, scope, exclude }) => [type, scope, exclude])).toEqual([
      ["reading", null, []], ["meaning", null, []], ["reading", null, [1, 2]],
    ]);
    expect(state().memory.asked).toEqual({ ...emptyMemory().asked, reading: [1, 2, 3], meaning: [2, 7] });
  });

  it("범위를 바꿔 받으면 두 유형의 목록을 비운다", async () => {
    const { calls, session, state } = setup();
    session.load("reading", null);
    await calls[0].answer(batch([1, 2], 30));
    session.load("meaning", null);
    await calls[1].answer(batch([5], 30));
    session.change();
    session.load("meaning", school);
    expect(calls[2]).toMatchObject({ type: "meaning", scope: 3, exclude: [] });
    await calls[2].answer(batch([8, 9], 0));
    expect(state().round).toMatchObject({ scope: school });
    expect(state().memory).toEqual({
      scope: 3, asked: { ...emptyMemory().asked, meaning: [8, 9] }, remaining: { ...emptyMemory().remaining, meaning: 0 },
    });
    // 남은 것이 없으면 비워서 보낸다.
    session.load("meaning", school);
    expect(calls[3]).toMatchObject({ scope: 3, exclude: [] });
  });

  it("틀린 문제 다시 풀기는 범위를 걸지 않고 다른 유형의 목록을 그대로 둔다", async () => {
    const { calls, session, state } = setup();
    session.load("reading", school);
    await calls[0].answer(batch([1, 2], 30));
    session.change();
    session.load("retry", school);
    expect(calls[1]).toMatchObject({ type: "retry", exclude: [] });
    await calls[1].answer(batch([7], 0));
    expect(state().memory).toMatchObject({ scope: 3, asked: { reading: [1, 2], retry: [7] } });
    expect(state().round).toMatchObject({ type: "retry", scope: school });
    // 그 뒤에 같은 범위로 이어서 풀면 앞의 목록을 보낸다.
    session.load("reading", school);
    expect(calls[2]).toMatchObject({ type: "reading", scope: 3, exclude: [1, 2] });
  });

  it("오늘의 복습도 범위를 걸지 않고 다른 유형의 목록을 그대로 둔다", async () => {
    const { calls, session, state } = setup();
    session.load("reading", school);
    await calls[0].answer(batch([1, 2], 30));
    session.change();
    session.load("review", school);
    expect(calls[1]).toMatchObject({ type: "review", exclude: [] });
    await calls[1].answer(batch([5, 6], 4));
    expect(state().memory).toMatchObject({ scope: 3, asked: { reading: [1, 2], review: [5, 6] }, remaining: { review: 4 } });
    expect(state().round).toMatchObject({ type: "review", scope: school });
    session.change();
    session.load("review", null);
    // 이미 낸 목록은 보내지 않는다. 푼 단어는 서버에서 기한이 뒤로 가고, 그만둔 단어는 다시 나와야 한다.
    expect(calls[2]).toMatchObject({ type: "review", exclude: [] });
    await calls[2].answer(batch([], 0));
    // 낼 것이 없으면 머문다. 범위의 목록은 그대로다.
    expect(state().trouble).toEqual({ type: "review", error: null });
    expect(state().memory).toMatchObject({ scope: 3, asked: { reading: [1, 2] } });
  });

  it("받지 못하면 머물고 낸 문제의 목록을 바꾸지 않는다", async () => {
    const { calls, session, state } = setup();
    session.load("reading", null);
    await calls[0].answer(batch([1, 2], 30));
    const round = state().round;
    const memory = state().memory;
    session.load("meaning", null);
    await calls[1].fail(new Error("끊김"));
    expect(state()).toMatchObject({ pending: null, round, memory, trouble: { type: "meaning", error: new Error("끊김") } });
    // 범위를 바꿔 받다가 실패하거나 낼 단어가 없어도 앞의 범위의 목록이 남는다.
    session.change();
    session.load("reading", school);
    expect(state().trouble).toBeNull();
    await calls[2].answer(batch([], 0));
    expect(state()).toMatchObject({ pending: null, round: null, memory, trouble: { type: "reading", error: null } });
    session.forgetTrouble();
    expect(state().trouble).toBeNull();
    session.load("reading", null);
    expect(calls[3]).toMatchObject({ scope: null, exclude: [1, 2] });
  });

  it("닫으면 받던 것을 끊고 늦게 온 답과 타이머를 버린다", async () => {
    const { calls, session, state } = setup();
    session.load("reading", null);
    await calls[0].answer(batch([1, 2], 0));
    session.pick(0);
    session.close();
    vi.advanceTimersByTime(NEXT_DELAY * 2);
    expect(state().round).toMatchObject({ index: 0 });

    const late = setup();
    late.session.load("reading", null);
    late.session.close();
    expect(late.calls[0].signal.aborted).toBe(true);
    await late.calls[0].answer(batch([1], 0));
    expect(late.state().round).toBeNull();
  });

  describe("답의 기록", () => {
    function withSaves() {
      const saves: { miss: Answer; done: () => Promise<void>; fail: () => Promise<void> }[] = [];
      const settle = (finish: () => void) => async () => {
        finish();
        for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
      };
      const session = createQuizSession(
        () => Promise.resolve(batch([1, 2, 3], 0)),
        (miss) => new Promise<void>((resolve, reject) => {
          saves.push({ miss, done: settle(resolve), fail: settle(() => reject(new Error("끊김"))) });
        }),
      );
      return { saves, session, state: session.getSnapshot };
    }

    it("답은 맞든 틀리든 고른 그때 유형과 고른 보기와 함께 보낸다", async () => {
      const { saves, session, state } = withSaves();
      session.load("synonym", null);
      await Promise.resolve();
      session.pick(0);
      expect(saves.map(({ miss }) => miss)).toEqual([{ word_id: 1, type: "synonym", picked: "こうじょう", right: true }]);
      await saves[0].done();
      vi.advanceTimersByTime(NEXT_DELAY);
      session.pick(2);
      expect(saves.map(({ miss }) => miss)[1]).toEqual({ word_id: 2, type: "synonym", picked: "こじょう", right: false });
      await saves[1].done();
      expect(state().unsaved).toBe(0);
      // 그만두어도 이미 보낸 것은 남는다.
      session.close();
      expect(saves).toHaveLength(2);
    });

    it("틀린 문제 다시 풀기는 문제마다 온 유형으로 남긴다", async () => {
      const saves: Answer[] = [];
      const retry = batch([1, 2], 0);
      retry.questions[0].type = "meaning";
      retry.questions[1].type = "blank";
      const session = createQuizSession(() => Promise.resolve(retry), (answer) => {
        saves.push(answer);
        return Promise.resolve();
      });
      session.load("retry", null);
      await Promise.resolve();
      expect(session.getSnapshot().round?.type).toBe("retry");
      expect(session.getSnapshot().memory.asked.retry).toEqual([1, 2]);
      expect(session.getSnapshot().memory.asked.meaning).toEqual([]);
      session.pick(1);
      await Promise.resolve();
      session.next();
      session.pick(0);
      await Promise.resolve();
      expect(saves.map(({ type, right }) => [type, right])).toEqual([["meaning", false], ["blank", true]]);
    });

    it("문장 만들기는 놓은 조각의 글을 남기고 결과의 고른 답에 쓴다", async () => {
      const saves: Answer[] = [];
      const sentence: Question = {
        word_id: 7, surface: "雑巾", reading: "ぞうきん", glosses: ["걸레"],
        options: ["汚れた床を雑巾で拭いた。"], answer: 0, pieces: ["床を", "汚れた", "拭いた。", "雑巾で"],
      };
      const session = createQuizSession(
        () => Promise.resolve({ questions: [sentence, { ...sentence, word_id: 8 }], remaining: 0 }),
        (answer) => {
          saves.push(answer);
          return Promise.resolve();
        },
      );
      session.load("arrange", null);
      await Promise.resolve();
      session.pick(-1, "床を / 汚れた / 雑巾で / 拭いた。");
      await Promise.resolve();
      expect(saves).toEqual([{ word_id: 7, type: "arrange", picked: "床を / 汚れた / 雑巾で / 拭いた。", right: false }]);
      session.next();
      session.pick(0, "汚れた床を雑巾で拭いた。");
      await Promise.resolve();
      expect(saves[1]).toEqual({ word_id: 8, type: "arrange", picked: "汚れた床を雑巾で拭いた。", right: true });
      const round = session.getSnapshot().round!;
      expect(marks(round.questions, round.picks, 1)).toEqual(["wrong", "right"]);
      expect(score(round.questions, round.picks, round.chosen)).toMatchObject({
        right: 1, total: 2, wrong: [{ question: sentence, picked: "床を / 汚れた / 雑巾で / 拭いた。" }],
      });
    });

    it("남기지 못한 답은 들고 있다가 다음에 틀린 순서대로 다시 보낸다", async () => {
      const { saves, session, state } = withSaves();
      session.load("reading", null);
      await Promise.resolve();
      session.pick(1);
      await saves[0].fail();
      expect(state().unsaved).toBe(1);
      session.next();
      session.pick(3);
      // 앞의 것부터 다시 보낸다. 보내는 동안에는 겹쳐 보내지 않는다.
      expect(saves.map(({ miss }) => [miss.word_id, miss.picked])).toEqual([[1, "こうしょう"], [1, "こうしょう"]]);
      void session.saveAnswers();
      expect(saves).toHaveLength(2);
      await saves[1].done();
      expect(saves.map(({ miss }) => miss.word_id)).toEqual([1, 1, 2]);
      await saves[2].fail();
      expect(state().unsaved).toBe(1);
      // 결과의 "다시 시도"
      void session.saveAnswers();
      await saves[3].done();
      expect(saves[3].miss).toEqual({ word_id: 2, type: "reading", picked: "こしょう", right: false });
      expect(state().unsaved).toBe(0);
    });
  });
});
