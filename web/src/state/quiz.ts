import { useSyncExternalStore } from "react";

// 퀴즈가 열려 있는 동안만 기억하는 것. 브라우저에 저장하지 않는다.
export const quizTypes = [
  "reading", "meaning", "surface", "category", "synonym", "antonym", "kanji", "blank", "underline",
  "listening", "arrange", "pattern",
] as const;
export type QuizType = typeof quizTypes[number];
// 묶음의 종류. "retry"는 틀린 문제만 다시 푸는 묶음, "review"는 오늘의 복습이다. 둘은 문제마다 유형이 따로 온다.
export const mixedTypes = ["review", "retry"] as const;
export const roundTypes = [...quizTypes, ...mixedTypes] as const;
export type RoundType = typeof roundTypes[number];
export type MixedType = typeof mixedTypes[number];
// 유형이 섞이는 묶음인가. 범위를 걸지 않는다.
export function isMixed(type: RoundType): type is MixedType {
  return (mixedTypes as readonly RoundType[]).includes(type);
}
export const BATCH = 10;
// 맞혔을 때 다음 문제로 넘어가기까지의 시간
export const NEXT_DELAY = 800;

export const typeNames: Record<QuizType, string> = {
  reading: "읽기 맞히기", meaning: "뜻 맞히기", surface: "표기 맞히기",
  category: "같은 카테고리", synonym: "동의어", antonym: "반의어",
  kanji: "비슷한 한자", blank: "빈칸", underline: "밑줄",
  listening: "듣기", arrange: "문장 만들기", pattern: "붙는 꼴",
};
export const roundNames: Record<RoundType, string> = { ...typeNames, retry: "틀린 문제 다시 풀기", review: "오늘의 복습" };

// 빈칸과 밑줄, 문장 만들기의 예문. form은 문장에서 그 단어가 차지한 글자이고 before와 after 사이에 든다.
export type Sentence = { before: string; form: string; after: string; reading: string; korean: string };

export type Question = {
  word_id: number;
  surface: string;
  reading: string;
  glosses: string[];
  options: string[];
  answer: number;
  // 정답인 단어. 같은 카테고리, 동의어, 반의어에만 온다.
  answer_word?: { word_id: number; surface: string; reading: string; glosses: string[] };
  // 함께 든 카테고리의 이름. 같은 카테고리에만 온다.
  note?: string;
  // 한자 하나를 □로 가린 표기. 비슷한 한자에만 온다.
  masked?: string;
  // 빈칸과 밑줄, 문장 만들기에만 온다.
  sentence?: Sentence;
  // 문장 만들기의 섞은 조각. 보기(options)는 맞는 문장 하나다.
  pieces?: string[];
  // 틀린 문제 다시 풀기와 오늘의 복습에서만 온다. 다시 풀기는 그 단어를 마지막에 틀린 유형, 복습은 서버가 고른 유형이다.
  type?: QuizType;
};

// 그 문제의 유형. 틀린 문제 다시 풀기와 오늘의 복습은 문제마다 다르다.
export function typeOf(round: { type: RoundType }, question: Question): QuizType {
  return question.type ?? (isMixed(round.type) ? "reading" : round.type);
}
export type Batch = { questions: Question[]; remaining: number };

// scope는 범위인 카테고리의 id이고 전체이면 null이다.
// remaining은 서버가 알려 준 남은 수이고, 아직 풀지 않은 유형이면 null이다.
export type Memory = {
  scope: number | null;
  asked: Record<RoundType, number[]>;
  remaining: Record<RoundType, number | null>;
};

function forTypes<T>(value: () => T) {
  return Object.fromEntries(roundTypes.map((type) => [type, value()])) as Record<RoundType, T>;
}

export function emptyMemory(scope: number | null = null): Memory {
  return { scope, asked: forTypes<number[]>(() => []), remaining: forTypes<number | null>(() => null) };
}

// 범위가 바뀌면 모든 유형의 목록을 비운다. 같으면 그대로 둔다.
export function forScope(memory: Memory, scope: number | null): Memory {
  return memory.scope === scope ? memory : emptyMemory(scope);
}

// 문제를 받을 때 보낼 목록. 남은 것이 없으면 비워서 처음부터 다시 받는다.
// 오늘의 복습은 보내지 않는다. 푼 단어는 기한이 뒤로 가서 다시 나오지 않고, 풀지 않고 그만둔 단어는 다시 나와야 한다.
export function excludeFor(memory: Memory, type: RoundType): number[] {
  if (type === "review") return [];
  return memory.remaining[type] === 0 ? [] : memory.asked[type];
}

// 받은 묶음은 풀기 전에 넣는다. 빈 묶음은 아무것도 바꾸지 않는다.
export function received(memory: Memory, type: RoundType, batch: Batch): Memory {
  if (batch.questions.length === 0) return memory;
  return {
    ...memory,
    asked: { ...memory.asked, [type]: [...excludeFor(memory, type), ...batch.questions.map((question) => question.word_id)] },
    remaining: { ...memory.remaining, [type]: batch.remaining },
  };
}

// GET /api/quiz/review. due는 지금 낼 수 있는 수(복습 reviews + 새 단어 new)다. held는 하루 상한을 넘어 다음 날로 가는 수다.
export type ReviewInfo = {
  today: string;
  due: number;
  reviews: number;
  new: number;
  held: number;
  ahead: { day: string; due: number }[];
  new_per_day: number;
  daily_cap: number;
};
export type ReviewSetting = Pick<ReviewInfo, "new_per_day" | "daily_cap">;

// 시작에서 고르는 수. 이 밖의 수(관리 화면에서 넣은 것)도 그대로 보이고, 누르면 가까운 수로 간다.
export const newPerDaySteps = [0, 5, 10, 15, 20, 30, 40, 50] as const;
export const dailyCapSteps = [10, 20, 30, 50, 80, 100, 150, 200] as const;

// 다음(1) 또는 앞(-1)의 수. 끝이면 null이다.
export function stepValue(steps: readonly number[], current: number, direction: 1 | -1): number | null {
  const next = direction > 0 ? steps.find((value) => value > current) : [...steps].reverse().find((value) => value < current);
  return next ?? null;
}

// "2026-12-03" → "12/3"
export function shortDay(day: string): string {
  const [, month, date] = day.split("-");
  return Number(month) + "/" + Number(date);
}

// 앞으로 7일. 첫날은 "내일"이다. "내일 5 · 12/3 3 · …"
export function aheadLine(ahead: ReviewInfo["ahead"]): string {
  return ahead.map(({ day, due }, index) => (index === 0 ? "내일" : shortDay(day)) + " " + due).join(" · ");
}

// 오늘의 복습 단추의 오른쪽. 복습과 새 단어의 나눔, 상한을 넘어 다음 날로 가는 것.
export function reviewAbout(info: ReviewInfo): string {
  const parts = ["복습 " + info.reviews, "새 단어 " + info.new];
  if (info.held > 0) parts.push("상한을 넘은 " + info.held + "개는 다음 날로");
  return parts.join(" · ") + " · 오래 지난 것부터, 유형은 섞어서";
}

// 결과의 "이어서 풀기" 버튼 아래에 적는 한 줄.
// 오늘의 복습은 서버가 방금 센 수(due)를 쓴다. 다른 묶음에서 푼 단어도 빠지기 때문이다.
// 받지 못했으면 마지막 묶음과 함께 온 남은 수를 쓴다. 다 풀어도 처음부터 다시 내지 않는다.
export function reviewLeft(memory: Memory, due?: number | null): number | null {
  return due ?? memory.remaining.review;
}

export function nextLine(memory: Memory, type: RoundType, due?: number | null): string {
  const remaining = memory.remaining[type];
  if (type === "review") {
    const left = reviewLeft(memory, due);
    if (left === 0) return "오늘의 복습을 마쳤다";
    return left === null ? "기한이 된 단어" : "남은 복습 " + left + "개";
  }
  if (remaining === 0) return "모두 풀었다 · 처음부터 다시";
  return "새 문제 " + (remaining === null ? BATCH : Math.min(remaining, BATCH)) + "개";
}

export type Mark = "right" | "wrong" | "current" | "rest";

// 윗줄 막대의 칸. picks는 고른 보기의 번호이고 index는 지금 문제다.
export function marks(questions: Question[], picks: number[], index: number): Mark[] {
  return questions.map((question, at) => {
    if (at < picks.length) return picks[at] === question.answer ? "right" : "wrong";
    return at === index ? "current" : "rest";
  });
}

// chosen은 고른 것의 글이다. 문장 만들기는 보기가 아니라 놓은 조각이다.
export function score(questions: Question[], picks: number[], chosen: string[] = []) {
  const wrong = questions.flatMap((question, at) =>
    at < picks.length && picks[at] !== question.answer
      ? [{ question, picked: chosen[at] ?? question.options[picks[at]] }] : []);
  return { right: picks.length - wrong.length, total: questions.length, wrong };
}

// 범위. 전체이면 null이다.
export type Scope = { id: number; name: string } | null;
// 받은 묶음 하나를 푸는 동안. picks는 고른 보기의 번호, chosen은 고른 것의 글, index는 지금 문제,
// done은 결과를 보는 중이다. 문장 만들기에서 틀리면 picks에 -1이 들고 chosen에 놓은 조각이 든다.
export type Round = {
  type: RoundType; scope: Scope; questions: Question[]; picks: number[]; chosen: string[]; index: number; done: boolean;
};
// 문제를 받지 못했거나(error) 낼 단어가 없을 때(error가 null). 누른 버튼 아래에 보여 준다.
export type Trouble = { type: RoundType; error: Error | null };
// 푼 문제 하나. 서버가 푼 수와 맞힌 수를 세고, 틀린 것은 이력에 남긴다.
export type Answer = { word_id: number; type: QuizType; picked: string; right: boolean };
// unsaved는 서버에 남기려다 실패해 아직 들고 있는 답의 수다.
export type QuizState = {
  memory: Memory; round: Round | null; pending: RoundType | null; trouble: Trouble | null; unsaved: number;
};

type Fetch = (type: RoundType, memory: Memory, signal: AbortSignal) => Promise<Batch>;
type Save = (answer: Answer) => Promise<unknown>;

// 퀴즈를 한 번 여는 동안의 일. 닫을 때 close를 부른다.
export function createQuizSession(fetchBatch: Fetch, saveAnswer: Save = () => Promise.resolve()) {
  let state: QuizState = { memory: emptyMemory(), round: null, pending: null, trouble: null, unsaved: 0 };
  let timer: ReturnType<typeof setTimeout> | undefined;
  let request: AbortController | null = null;
  // 아직 남기지 못한 답. 푼 순서대로 하나씩 보낸다. 실패하면 들고 있다가 다음에 다시 보낸다.
  let answers: Answer[] = [];
  let saving = false;
  const listeners = new Set<() => void>();

  function set(next: Partial<QuizState>) {
    state = { ...state, ...next };
    for (const listener of listeners) listener();
  }

  // 고른 뒤에만 넘어간다. 마지막 문제이면 결과로 간다.
  function advance() {
    clearTimeout(timer);
    const { round } = state;
    if (!round || round.done || round.picks.length <= round.index) return;
    set({ round: round.index + 1 < round.questions.length ? { ...round, index: round.index + 1 } : { ...round, done: true } });
  }

  async function saveAnswers() {
    if (saving) return;
    saving = true;
    try {
      while (answers.length > 0) {
        await saveAnswer(answers[0]);
        answers = answers.slice(1);
      }
    } catch {
      // 보내지 못한 것은 answers에 남아 있다.
    }
    saving = false;
    if (state.unsaved !== answers.length) set({ unsaved: answers.length });
  }

  return {
    getSnapshot: () => state,
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => { listeners.delete(listener); };
    },
    // 문제 한 묶음을 받는다. 받는 동안에는 다시 받지 않는다.
    // 앞서 받은 범위와 다르면 모든 유형의 목록을 비우고 받는다. 받지 못하면 기억은 그대로 둔다.
    // scope는 틀린 문제 다시 풀기와 오늘의 복습에서는 그 뒤의 "이어서 풀기"에 쓸 범위다.
    load(type: RoundType, scope: Scope) {
      if (state.pending) return;
      const mine = request = new AbortController();
      // 틀린 문제 다시 풀기와 오늘의 복습은 범위를 걸지 않는다. 다른 유형의 목록을 비우지 않는다.
      const base = isMixed(type) ? state.memory : forScope(state.memory, scope ? scope.id : null);
      set({ pending: type, trouble: null });
      fetchBatch(type, base, mine.signal).then((batch) => {
        if (request !== mine) return;
        if (batch.questions.length === 0) {
          set({ pending: null, trouble: { type, error: null } });
        } else {
          set({
            pending: null, memory: received(base, type, batch),
            round: { type, scope, questions: batch.questions, picks: [], chosen: [], index: 0, done: false },
          });
        }
      }, (error: unknown) => {
        if (request !== mine) return;
        set({ pending: null, trouble: { type, error: error instanceof Error ? error : new Error(String(error)) } });
      });
    },
    // 보기를 고른다. 고른 뒤에는 더 고르지 못한다. 맞혔으면 잠깐 뒤에 저절로 넘어간다.
    // text는 보기가 아닌 답의 글이다. 문장 만들기는 놓은 조각을 이어 보내고, 틀렸으면 option이 -1이다.
    pick(option: number, text?: string) {
      const { round } = state;
      if (!round || round.done || round.picks.length !== round.index) return;
      const question = round.questions[round.index];
      const picked = text ?? question.options[option];
      set({ round: { ...round, picks: [...round.picks, option], chosen: [...round.chosen, picked] } });
      const right = option === question.answer;
      if (right) timer = setTimeout(advance, NEXT_DELAY);
      // 답은 고른 그때 서버에 남긴다. 그만두어도 남는다.
      answers = [...answers, { word_id: question.word_id, type: typeOf(round, question), picked, right }];
      void saveAnswers();
    },
    // 남기지 못한 답을 다시 보낸다.
    saveAnswers,
    // "다음"과 "결과 보기"
    next: advance,
    // "바꾸기". 시작으로 간다. 기억은 그대로 둔다.
    change() {
      if (!state.pending) set({ round: null, trouble: null });
    },
    forgetTrouble() {
      if (state.trouble) set({ trouble: null });
    },
    close() {
      clearTimeout(timer);
      request?.abort();
      request = null;
    },
  };
}

export type QuizSession = ReturnType<typeof createQuizSession>;

export function useQuizSession(session: QuizSession) {
  return useSyncExternalStore(session.subscribe, session.getSnapshot, session.getSnapshot);
}
