import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { menuActions } from "../registry";
import type { Navigation } from "../state/app";
import type { Question } from "../state/quiz";
import { Play, QuizBar, ReviewPlan } from "./Quiz";

const question = (word_id: number, answer: number): Question => ({
  word_id, surface: "工場", reading: "こうじょう", glosses: ["공장"],
  options: ["こうじょう", "こうしょう", "こじょう", "こしょう"], answer,
});

function open() {
  const openFromPicker = vi.fn();
  const overlays: ReactNode[] = [];
  void menuActions.퀴즈!({
    nav: { openFromPicker } as unknown as Navigation,
    current: null,
    queryClient: new QueryClient(),
    showOverlay: (content) => overlays.push(content),
    showToast: () => undefined,
  });
  return { overlays, openFromPicker };
}

describe("퀴즈", () => {
  it("메뉴의 퀴즈가 시작 화면을 띄운다. 읽기 맞히기와 전체가 골라져 있다", () => {
    const { overlays, openFromPicker } = open();
    expect(overlays).toHaveLength(1);
    const html = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>{overlays[0]}</QueryClientProvider>);
    expect(html).toContain('<h2 id="quiz-title">퀴즈</h2>');
    expect(html).toMatch(/aria-pressed="true"[^>]*><span class="quiz-type-name">읽기 맞히기<span class="quiz-badge">고름<\/span>/);
    expect(html).toMatch(/aria-pressed="false"[^>]*><span class="quiz-type-name">뜻 맞히기<\/span>/);
    expect(html).toMatch(/class="quiz-chip" aria-pressed="true"[^>]*>전체</);
    // 유형은 열둘이다. 정답률과 틀린 문제를 기록하고 시작에서 이력으로 들어간다.
    expect(html.match(/class="quiz-type-name">([^<]+)/g)?.map((name) => name.split(">")[1])).toEqual([
      "읽기 맞히기", "뜻 맞히기", "표기 맞히기", "같은 카테고리", "동의어", "반의어", "비슷한 한자", "빈칸", "밑줄",
      "듣기", "문장 만들기", "붙는 꼴",
    ]);
    // 음성 합성이 없는 곳(시험)에서는 듣기를 고를 수 없고 까닭을 적는다.
    expect(html).toMatch(/disabled=""><span class="quiz-type-name">듣기<\/span>.*?이 브라우저에 일본어 목소리가 없다/);
    expect(html).toContain("문제는 10개다. 정답률과 틀린 문제를 기록한다");
    expect(html).toMatch(/class="text-button"[^>]*>틀린 문제</);
    expect(html).toContain(">닫기</button>");
    expect(openFromPicker).not.toHaveBeenCalled();
  });

  it("오늘의 복습 아래에 앞으로 7일과 새 단어의 수, 하루 상한을 둔다. 끝의 수에서는 더 줄이지 못한다", () => {
    const ahead = [1, 2, 3, 4, 5, 6, 7].map((date) => ({ day: `2026-12-0${date}`, due: date }));
    const html = renderToStaticMarkup(<ReviewPlan pending={false} failed={false} change={() => undefined} info={{
      today: "2026-11-30", due: 3, reviews: 3, new: 0, held: 0, ahead, new_per_day: 0, daily_cap: 50,
    }} />);
    expect(html).toContain("앞으로</span> 내일 1 · 12/2 2 · 12/3 3");
    expect(html).toMatch(/aria-label="새 단어 하루 줄이기" disabled="">−<\/button><span class="quiz-stepper-value">0개<\/span>/);
    expect(html).toMatch(/aria-label="하루 상한 줄이기">−<\/button><span class="quiz-stepper-value">50개<\/span>/);
    expect(html).not.toContain("바꾸지 못했다");
    const busy = renderToStaticMarkup(<ReviewPlan pending failed change={() => undefined} info={{
      today: "2026-11-30", due: 3, reviews: 3, new: 0, held: 0, ahead, new_per_day: 10, daily_cap: 50,
    }} />);
    expect(busy).toContain("quiz-review-plan pending");
    expect(busy.match(/disabled=""/g)).toHaveLength(4);
    expect(busy).toContain("바꾸지 못했다");
  });

  it("윗줄의 막대는 받은 문제의 수만큼이고 푸는 동안은 그만두기다", () => {
    const questions = [question(1, 0), question(2, 0), question(3, 0)];
    const playing = renderToStaticMarkup(<QuizBar title="퀴즈 · 읽기 맞히기" close={() => undefined}
      round={{ type: "reading", scope: null, questions, picks: [0, 2], chosen: [], index: 1, done: false }} />);
    expect(playing.match(/quiz-mark (\w+)/g)).toEqual(["quiz-mark right", "quiz-mark wrong", "quiz-mark rest"]);
    expect(playing).toContain("2 / 3");
    expect(playing).toContain(">그만두기</button>");
    const done = renderToStaticMarkup(<QuizBar title="퀴즈 · 결과" close={() => undefined}
      round={{ type: "reading", scope: null, questions, picks: [0, 2, 0], chosen: [], index: 2, done: true }} />);
    expect(done).not.toContain("quiz-mark");
    expect(done).toContain(">닫기</button>");
  });

  it("문장 만들기는 한국어 뜻과 섞은 조각과 확인을 보이고 보기는 없다", () => {
    const sentence: Question = {
      word_id: 7, surface: "雑巾", reading: "ぞうきん", glosses: ["걸레"], options: ["汚れた床を雑巾で拭いた。"], answer: 0,
      pieces: ["床を", "汚れた", "拭いた。", "雑巾で"],
      sentence: { before: "汚れた床を", form: "雑巾", after: "で拭いた。", reading: "よごれた", korean: "더러워진 바닥을 걸레로 닦았다." },
    };
    const html = renderToStaticMarkup(<Play voice="none" pick={() => undefined} next={() => undefined}
      round={{ type: "arrange", scope: null, questions: [sentence], picks: [], chosen: [], index: 0, done: false }} />);
    expect(html).toContain("조각을 차례대로 눌러 문장을 만든다");
    expect(html).toContain("더러워진 바닥을 걸레로 닦았다.");
    expect(html.match(/class="quiz-piece"[^>]*>([^<]+)/g)?.map((piece) => piece.split(">")[1])).toEqual(sentence.pieces);
    expect(html).toMatch(/class="quiz-go quiz-arrange-check" disabled="">확인/);
    expect(html).not.toContain("quiz-option");
  });

  it("붙는 꼴은 표제와 읽기와 뜻을 보이고, 듣기는 표기를 감추고 다시 듣기를 둔다", () => {
    const pattern: Question = {
      word_id: 9, surface: "〜ざるを得ない", reading: "ざるをえない", glosses: ["하지 않을 수 없다"],
      options: ["명사", "동사 ない형", "동사 사전형", "동사 ます형"], answer: 1,
    };
    const html = renderToStaticMarkup(<Play voice="ready" pick={() => undefined} next={() => undefined}
      round={{ type: "pattern", scope: null, questions: [pattern], picks: [], chosen: [], index: 0, done: false }} />);
    expect(html).toContain("이 표현에 붙는 꼴을 고른다");
    expect(html).toContain('<span lang="ja">ざるをえない</span> · 하지 않을 수 없다');
    expect(html).toContain('<div class="quiz-word-surface" lang="ja">〜ざるを得ない</div>');
    // 보기는 일본어로 적지 않는다.
    expect(html).toContain('<span>동사 ない형</span>');

    const listening = renderToStaticMarkup(<Play voice="ready" pick={() => undefined} next={() => undefined}
      round={{ type: "listening", scope: null, questions: [question(3, 0)], picks: [], chosen: [], index: 0, done: false }} />);
    expect(listening).toContain("들은 단어의 표기를 고른다");
    expect(listening).toContain("다시 듣기");
    expect(listening).not.toContain("quiz-word-surface");
    expect(listening).toMatch(/class="quiz-word-reading hidden"/);
  });
});
