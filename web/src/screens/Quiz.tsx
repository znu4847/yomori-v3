import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, fetchApi } from "../api/fetch";
import type { CategoryItem, WordCell as WordData } from "../api/types";
import { CategoryRow } from "../parts/CategoryRow";
import { QueryError } from "../parts/Feedback";
import { WordCell } from "../parts/WordList";
import type { MenuAction } from "../registry";
import {
  BATCH, aheadLine, createQuizSession, dailyCapSteps, excludeFor, isMixed, marks, mixedTypes, newPerDaySteps, nextLine, quizTypes,
  reviewAbout, reviewLeft, roundNames, score, stepValue, typeNames, typeOf, useQuizSession,
} from "../state/quiz";
import type {
  Answer, Batch, Memory, Question, QuizType, ReviewInfo, ReviewSetting, Round, RoundType, Scope, Sentence, Trouble,
} from "../state/quiz";
import { speak, stopSpeech, unlockSpeech, useJapaneseVoice } from "../state/speech";
import type { VoiceState } from "../state/speech";
import { useCoverSphere } from "../sphere/cover";
import "../styles/quiz.css";

const NOTHING = "이 범위에는 낼 단어가 없다";
const NO_RETRY = "다시 낼 수 있는 틀린 문제가 없다";
const NO_VOICE = "이 브라우저에 일본어 목소리가 없다";
const NO_REVIEW = "오늘 복습할 단어가 없다";
const nothingFor: Record<RoundType, string> = {
  ...Object.fromEntries(quizTypes.map((type) => [type, NOTHING])) as Record<QuizType, string>,
  retry: NO_RETRY, review: NO_REVIEW,
};
// 범위의 자리에 적는 것. 유형이 섞이는 묶음은 범위를 걸지 않는다.
const mixedScopes: Record<(typeof mixedTypes)[number], string> = { retry: "틀린 문제", review: "오늘의 복습" };

const typeCards: Record<QuizType, { about: string; surface: string; answer: string; japanese: boolean }> = {
  reading: { about: "단어를 보고 맞는 후리가나를 고른다", surface: "工場", answer: "こうじょう", japanese: true },
  meaning: { about: "단어를 보고 맞는 뜻을 고른다", surface: "勘案", answer: "감안, 고려", japanese: false },
  surface: { about: "읽기와 뜻을 보고 맞는 표기를 고른다", surface: "こうしょう", answer: "交渉", japanese: true },
  category: { about: "단어를 보고 같은 카테고리의 단어를 고른다", surface: "学生", answer: "教師", japanese: true },
  synonym: { about: "단어를 보고 뜻이 비슷한 단어를 고른다", surface: "説明", answer: "解説", japanese: true },
  antonym: { about: "단어를 보고 뜻이 반대인 단어를 고른다", surface: "硬い", answer: "柔らかい", japanese: true },
  kanji: { about: "읽기와 뜻을 보고 가려진 한자를 고른다", surface: "□来", answer: "未", japanese: true },
  blank: { about: "예문의 빈칸에 들어갈 단어를 고른다", surface: "（　）する", answer: "加工", japanese: true },
  underline: { about: "예문의 밑줄 친 단어와 뜻이 가까운 단어를 고른다", surface: "欠点", answer: "短所", japanese: true },
  listening: { about: "읽기를 듣고 맞는 표기를 고른다", surface: "♪きょうし", answer: "教師", japanese: true },
  arrange: { about: "조각을 차례대로 놓아 예문을 만든다", surface: "を · 床", answer: "床を", japanese: true },
  pattern: { about: "표현을 보고 앞에 붙는 꼴을 고른다", surface: "〜まみれ", answer: "명사", japanese: false },
};
const orders: Record<QuizType, string> = {
  reading: "읽기를 고른다", meaning: "뜻을 고른다", surface: "표기를 고른다",
  category: "같은 카테고리의 단어를 고른다", synonym: "뜻이 비슷한 단어를 고른다", antonym: "뜻이 반대인 단어를 고른다",
  kanji: "가려진 한자를 고른다", blank: "빈칸에 들어갈 단어를 고른다", underline: "밑줄 친 단어와 뜻이 가장 가까운 단어를 고른다",
  listening: "들은 단어의 표기를 고른다", arrange: "조각을 차례대로 눌러 문장을 만든다", pattern: "이 표현에 붙는 꼴을 고른다",
};
// 단어장 전체에서 낼 단어가 하나도 없는 유형에 적는 까닭
const emptyReasons: Record<QuizType, string> = {
  reading: "낼 단어가 아직 없다", meaning: "낼 단어가 아직 없다", surface: "낼 단어가 아직 없다",
  category: "카테고리가 붙은 단어가 아직 모자라다",
  synonym: "동의어나 유의어로 이어진 단어가 아직 없다",
  antonym: "반의어로 이어진 단어가 아직 없다",
  kanji: "형태가 비슷한 한자가 있는 단어가 아직 없다",
  blank: "예문이 있는 단어가 아직 없다",
  underline: "예문과 동의어가 함께 있는 단어가 아직 없다",
  listening: "낼 단어가 아직 없다",
  arrange: "조각으로 나눌 수 있는 예문이 아직 없다",
  pattern: "붙는 꼴이 있는 표현이 아직 넷이 안 된다",
};
// 보기가 일본어가 아닌 유형
const korean = new Set<QuizType>(["meaning", "pattern"]);
// 정답의 글을 결과에 따로 적는 유형. 단어 칸만으로는 정답이 보이지 않는다.
const spelled = new Set<QuizType>(["arrange", "pattern"]);
// 정답인 단어(answer_word)가 함께 오는 유형. 틀렸을 때 그 줄이 하나 더 들어간다.
const paired = new Set<QuizType>(["category", "synonym", "antonym", "underline"]);
const missesKey = ["quiz", "misses"];

type MissItem = { word: WordData; count: number; type: QuizType; picked: string; at: string };
type Opened = { word_id: number; surface: string };
type Tally = Record<QuizType, { asked: number; right: number }>;

// without은 이 브라우저가 낼 수 없는 유형이다. 오늘의 복습이 유형을 고를 때 뺀다(일본어 목소리가 없으면 듣기).
function requestBatch(type: RoundType, memory: Memory, signal: AbortSignal, without: QuizType[] = []) {
  return fetchApi<Batch>("/quiz", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      type, category_id: memory.scope, exclude: excludeFor(memory, type), count: BATCH,
      ...(type === "review" && without.length ? { without } : {}),
    }),
    signal,
  });
}

function saveAnswer(answer: Answer) {
  return fetchApi<void>("/quiz/answers", {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(answer),
  }).catch((error: unknown) => {
    // 서버가 받지 않겠다고 한 것(그사이 단어가 지워졌거나 합쳐졌다)은 다시 보내도 같다. 버리고 다음 것을 보낸다.
    if (error instanceof ApiError && error.status >= 400 && error.status < 500) return;
    throw error;
  });
}

// 낼 수 없는 유형과 그 까닭. 단어장 전체에서 낼 단어가 하나도 없거나, 듣기는 이 브라우저에 일본어 목소리가 없을 때다.
// 유형의 수를 받지 못하면 그것으로는 어느 유형도 막지 않는다.
function useAskable(voice: VoiceState) {
  const types = useQuery({
    queryKey: ["quiz", "types"],
    queryFn: ({ signal }) => fetchApi<{ askable: Record<QuizType, number> }>("/quiz/types", { signal }),
    gcTime: 0,
  });
  const askable = types.data?.askable;
  const mute = voice === "none";
  const empty = useCallback((type: QuizType) => askable?.[type] === 0 || (mute && type === "listening"), [askable, mute]);
  const why = useCallback((type: QuizType) => mute && type === "listening" ? NO_VOICE : emptyReasons[type], [mute]);
  return { empty, why };
}

// 유형마다 푼 수와 맞힌 수. 시작과 이력을 열 때마다 새로 받는다.
function useTally() {
  return useQuery({
    queryKey: ["quiz", "tally"],
    queryFn: ({ signal }) => fetchApi<{ types: Tally }>("/quiz/tally", { signal }),
    gcTime: 0,
  }).data?.types;
}

// "정답률 72% · 120문제". 푼 것이 없으면 비운다.
function rate(tally: Tally | undefined, type: QuizType) {
  const counted = tally?.[type];
  if (!counted || counted.asked === 0) return null;
  return `정답률 ${Math.round((counted.right / counted.asked) * 100)}% · ${counted.asked}문제`;
}

const reviewKey = ["quiz", "review"];

// 오늘의 복습. 지금 낼 수 있는 수(기한이 된 단어와 오늘의 새 단어)와 앞으로 7일, 설정이다.
// 시작과 결과를 열 때마다 새로 받는다. 받지 못하면 수를 붙이지 않는다.
function useReviewInfo() {
  return useQuery({
    queryKey: reviewKey,
    queryFn: ({ signal }) => fetchApi<ReviewInfo>("/quiz/review", { signal }),
    gcTime: 0,
  }).data ?? null;
}

function useReview() {
  return useReviewInfo()?.due ?? null;
}

function useMisses() {
  return useQuery({
    queryKey: missesKey,
    queryFn: ({ signal }) => fetchApi<{ items: MissItem[] }>("/quiz/misses", { signal }),
    // 시작과 이력을 열 때마다 새로 받는다.
    gcTime: 0,
  });
}

function TroubleLine({ trouble, retry }: { trouble: Trouble; retry: () => void }) {
  return trouble.error
    ? <QueryError error={trouble.error} retry={retry} />
    : <p className="quiz-nothing" role="status">{nothingFor[trouble.type]}</p>;
}

export function QuizBar({ title, round, close }: { title: string; round: Round | null; close: () => void }) {
  const playing = round && !round.done;
  return <header className="quiz-bar">
    <h2 id="quiz-title">{title}</h2>
    {playing && <div className="quiz-progress">
      <div className="quiz-marks" role="img"
        aria-label={`문제 ${round.questions.length}개 가운데 ${round.index + 1}번째`}>
        {marks(round.questions, round.picks, round.index).map((mark, at) =>
          <span className={"quiz-mark " + mark} key={at} />)}
      </div>
      <span className="quiz-place">{round.index + 1} / {round.questions.length}</span>
    </div>}
    <button type="button" className="quiz-close" onClick={close}>{playing ? "그만두기" : "닫기"}</button>
  </header>;
}

function CategoryChoice({ chosen, choose }: { chosen: Scope; choose: (scope: Scope) => void }) {
  const categories = useCategories();
  if (categories.isError) {
    return <div className="quiz-categories"><QueryError error={categories.error} retry={() => void categories.refetch()} /></div>;
  }
  if (!categories.data) return <div className="quiz-categories" aria-busy="true" />;
  return <div className="quiz-categories quiz-category-list">
    {categories.data.items.map(({ id, name, word_count }) =>
      <CategoryRow key={id} name={name} wordCount={word_count} selected={chosen?.id === id}
        onClick={() => choose({ id, name })} />)}
  </div>;
}

function useCategories() {
  return useQuery({
    queryKey: ["quiz", "categories"],
    queryFn: ({ signal }) => fetchApi<{ items: CategoryItem[] }>("/categories", { signal }),
    // 퀴즈를 열 때마다 새로 받는다.
    gcTime: 0,
  });
}

// 새 단어의 수나 하루 상한을 한 칸씩 바꾸는 것. "새 단어 하루 − 10 +"
function Stepper({ label, value, steps, unit, disabled, change }: {
  label: string;
  value: number;
  steps: readonly number[];
  unit: string;
  disabled: boolean;
  change: (value: number) => void;
}) {
  const down = stepValue(steps, value, -1);
  const up = stepValue(steps, value, 1);
  return <span className="quiz-stepper" role="group" aria-label={label}>
    <span className="quiz-stepper-label">{label}</span>
    <button type="button" className="quiz-step" aria-label={label + " 줄이기"} disabled={disabled || down === null}
      onClick={() => down !== null && change(down)}>−</button>
    <span className="quiz-stepper-value">{value}{unit}</span>
    <button type="button" className="quiz-step" aria-label={label + " 늘리기"} disabled={disabled || up === null}
      onClick={() => up !== null && change(up)}>+</button>
  </span>;
}

// 오늘의 복습 아래의 한 줄. 왼쪽에 앞으로 7일의 기한, 오른쪽에 새 단어의 수와 하루 상한.
export function ReviewPlan({ info, pending, failed, change }: {
  info: ReviewInfo;
  pending: boolean;
  failed: boolean;
  change: (setting: Partial<ReviewSetting>) => void;
}) {
  return <div className={"quiz-review-plan" + (pending ? " pending" : "")}>
    <p className="quiz-ahead"><span className="quiz-ahead-label">앞으로</span> {aheadLine(info.ahead)}</p>
    <div className="quiz-review-setting">
      <Stepper label="새 단어 하루" value={info.new_per_day} steps={newPerDaySteps} unit="개" disabled={pending}
        change={(value) => change({ new_per_day: value })} />
      <Stepper label="하루 상한" value={info.daily_cap} steps={dailyCapSteps} unit="개" disabled={pending}
        change={(value) => change({ daily_cap: value })} />
    </div>
    {failed && <p className="quiz-setting-error" role="status">바꾸지 못했다. 다시 눌러 본다</p>}
  </div>;
}

function useReviewSetting() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (setting: Partial<ReviewSetting>) => fetchApi<ReviewSetting>("/quiz/review/setting", {
      method: "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify(setting),
    }),
    // 수가 바뀌면 오늘 들일 새 단어와 남은 복습의 수가 달라진다. 서버가 다시 센 것을 받는다.
    onSuccess: () => queryClient.invalidateQueries({ queryKey: reviewKey }),
  });
}

// 시작의 "오늘의 복습 N개". 누르면 기한이 된 단어와 오늘의 새 단어로 바로 문제를 받는다.
function ReviewStart({ pending, trouble, review }: { pending: RoundType | null; trouble: Trouble | null; review: () => void }) {
  const info = useReviewInfo();
  const setting = useReviewSetting();
  const due = info?.due ?? null;
  const none = due === 0;
  return <div className="quiz-review">
    <button type="button" className={"quiz-review-button" + (pending === "review" ? " pending" : "") + (none ? "" : " ready")}
      disabled={pending !== null || none} onClick={review}>
      <span className="quiz-review-name">오늘의 복습{due !== null ? ` ${due}개` : ""}</span>
      <span className="quiz-review-about">{none ? NO_REVIEW : info ? reviewAbout(info)
        : "푼 단어를 날을 두고 다시 낸다 · 오래 지난 것부터, 유형은 섞어서"}</span>
    </button>
    {info && <ReviewPlan info={info} pending={setting.isPending || pending !== null} failed={setting.isError}
      change={(value) => setting.mutate(value)} />}
    {trouble?.type === "review" && <TroubleLine trouble={trouble} retry={review} />}
  </div>;
}

function Start({ type, setType, all, setAll, category, setCategory, pending, trouble, start, empty, why, openHistory, review }: {
  type: QuizType;
  setType: (type: QuizType) => void;
  // 낼 수 없는 유형인가와 그 까닭
  empty: (type: QuizType) => boolean;
  why: (type: QuizType) => string;
  openHistory: () => void;
  // 범위가 전체인가. 아니면 카테고리 하나다.
  all: boolean;
  setAll: (all: boolean) => void;
  category: Scope;
  setCategory: (scope: Scope) => void;
  pending: RoundType | null;
  trouble: Trouble | null;
  start: () => void;
  // 오늘의 복습
  review: () => void;
}) {
  const categories = useCategories();
  const misses = useMisses();
  const tally = useTally();
  // 받지 못했을 때는 앞서 받아 둔 빈 목록을 믿지 않는다.
  const none = categories.isSuccess && categories.data.items.length === 0;
  // 목록이 오기 전에 "카테고리 하나"를 눌렀는데 하나도 없으면 전체로 되돌린다.
  useEffect(() => {
    if (none && !all) setAll(true);
  }, [none, all, setAll]);
  // 고른 유형에 낼 단어가 없으면(유형의 수가 늦게 왔을 때) 낼 수 있는 첫 유형으로 옮긴다.
  const usable = quizTypes.find((name) => !empty(name));
  useEffect(() => {
    if (empty(type) && usable && !pending) setType(usable);
  }, [empty, type, usable, pending, setType]);
  return <div className="quiz-start">
    <ReviewStart pending={pending} trouble={trouble} review={review} />
    <h3 className="quiz-label">유형</h3>
    <div className="quiz-types">
      {quizTypes.map((name) => {
        const { about, surface, answer, japanese } = typeCards[name];
        const none = empty(name);
        const counted = rate(tally, name);
        return <button type="button" className="quiz-type" key={name} aria-pressed={type === name} disabled={none}
          onClick={() => setType(name)}>
          <span className="quiz-type-name">{typeNames[name]}{type === name && <span className="quiz-badge">고름</span>}</span>
          <span className="quiz-type-about">{about}</span>
          {counted && <span className="quiz-type-rate">{counted}</span>}
          {none ? <span className="quiz-type-none">{why(name)}</span> : <span className="quiz-type-example">
            <span className={"quiz-example-surface" + (name === "underline" ? " underlined" : "")} lang="ja">{surface}</span>
            <span className="quiz-arrow" aria-hidden="true">→</span>
            <span lang={japanese ? "ja" : undefined}>{answer}</span>
          </span>}
        </button>;
      })}
    </div>
    <h3 className="quiz-label">범위</h3>
    <div className="quiz-scopes">
      <button type="button" className="quiz-chip" aria-pressed={all} onClick={() => setAll(true)}>전체</button>
      <button type="button" className="quiz-chip" aria-pressed={!all} disabled={none}
        onClick={() => setAll(false)}>카테고리 하나</button>
      {all && !none && <span className="quiz-hint">카테고리 하나를 고르면 목록이 나온다</span>}
    </div>
    {!all && <CategoryChoice chosen={category} choose={setCategory} />}
    <button type="button" className={"quiz-go" + (pending && pending !== "review" ? " pending" : "")}
      disabled={pending !== null || (!all && !category)} onClick={start}>시작</button>
    {trouble && !isMixed(trouble.type) && <TroubleLine trouble={trouble} retry={start} />}
    <div className="quiz-foot">
      <p className="quiz-note">문제는 {BATCH}개다. 정답률과 틀린 문제를 기록한다</p>
      <button type="button" className="text-button" disabled={pending !== null} onClick={openHistory}>
        틀린 문제{misses.data ? " " + misses.data.items.length : ""}
      </button>
    </div>
  </div>;
}

// 빈칸과 밑줄의 예문. 빈칸은 고른 뒤에 정답을 채운다. 한국어 뜻은 빈칸에서는 처음부터, 밑줄에서는 고른 뒤에 보인다.
// 고른 뒤에 나오는 줄의 자리는 처음부터 비워 둔다. 고른 뒤에 보기가 움직이지 않는다.
// 빈칸의 폭은 가장 긴 보기에 맞춘다. 채운 뒤에 줄이 바뀌지 않고, 폭으로 정답을 알 수 없다.
function SentenceLines({ type, sentence, answered, longest }: {
  type: "blank" | "underline"; sentence: Sentence; answered: boolean; longest: number;
}) {
  const shown = type === "blank" || answered;
  return <div className="quiz-sentence">
    <p className="quiz-sentence-text" lang="ja">
      {sentence.before}
      {type === "blank"
        ? <span className={"quiz-blank" + (answered ? " filled" : "")} style={{ width: `${Math.max(longest, 2) + 0.4}em` }}>
          {answered ? sentence.form : "\u3000"}
        </span>
        : <span className="quiz-underline">{sentence.form}</span>}
      {sentence.after}
    </p>
    <p className={"quiz-sentence-korean" + (shown ? "" : " hidden")}>{sentence.korean}</p>
    <p className={"quiz-sentence-reading" + (answered ? "" : " hidden")} lang="ja">{sentence.reading}</p>
  </div>;
}

// 듣기. 문제가 보일 때 읽기를 말하고, "다시 듣기"로 또 말한다. 고른 뒤에 읽기와 뜻을 보여 준다.
// 일본어 목소리가 없는 브라우저(다른 기기에서 틀린 듣기를 다시 풀 때)에서는 읽기를 글로 보여 준다.
function Listening({ question, answered, voice }: { question: Question; answered: boolean; voice: VoiceState }) {
  const say = useCallback(() => speak(question.reading), [question.reading]);
  useEffect(() => {
    if (voice === "ready") say();
    return stopSpeech;
  }, [say, voice]);
  return <div className="quiz-word quiz-listen">
    <div className={"quiz-word-reading" + (answered ? "" : " hidden")}>
      <span lang="ja">{question.reading}</span> · {question.glosses.join(", ")}
    </div>
    {voice === "none"
      ? <div className="quiz-listen-none"><span lang="ja">{question.reading}</span><span>{NO_VOICE}</span></div>
      : <button type="button" className="quiz-listen-button" onClick={say}>
        <span className="quiz-listen-icon" aria-hidden="true">▶</span>다시 듣기
      </button>}
  </div>;
}

// 문장 만들기. 섞은 조각을 눌러 위 줄에 차례대로 놓는다. 놓은 조각을 누르면 도로 빠진다.
// 다 놓으면 "확인"이 눌린다. 고른 뒤에는 "확인"의 자리에 맞는 문장과 읽기가 나온다.
// 남은 조각은 놓아도 자리를 비워 둔다. 누를 자리가 움직이지 않는다.
function Arrange({ question, answered, right, pick }: {
  question: Question; answered: boolean; right: boolean; pick: (option: number, text?: string) => void;
}) {
  const pieces = question.pieces ?? [];
  const [placed, setPlaced] = useState<number[]>([]);
  const answer = question.options[question.answer];
  const sentence = question.sentence;
  const check = () => {
    const made = placed.map((at) => pieces[at]);
    if (made.join("") === answer) pick(question.answer, answer);
    else pick(-1, made.join(" / "));
  };
  return <div className="quiz-arrange">
    <p className="quiz-arrange-hint">{sentence?.korean}</p>
    <div className={"quiz-arrange-line" + (answered ? (right ? " right" : " wrong") : "")} aria-label="놓은 조각">
      {placed.length === 0 && <span className="quiz-arrange-empty">조각을 눌러 차례대로 놓는다</span>}
      {placed.map((at) => <button type="button" className="quiz-piece" key={at} lang="ja" disabled={answered}
        onClick={() => setPlaced(placed.filter((other) => other !== at))}>{pieces[at]}</button>)}
    </div>
    <div className="quiz-arrange-pool" aria-label="남은 조각">
      {pieces.map((piece, at) => {
        const used = placed.includes(at);
        return <button type="button" className={"quiz-piece" + (used ? " used" : "")} key={at} lang="ja"
          disabled={answered || used} aria-hidden={used || undefined} onClick={() => setPlaced([...placed, at])}>{piece}</button>;
      })}
    </div>
    <div className="quiz-arrange-foot">
      {answered ? <div className="quiz-arrange-answer">
        <p lang="ja"><span className="quiz-explain-label">정답</span>
          {sentence?.form ? <>{sentence.before}<span className="quiz-underline">{sentence.form}</span>{sentence.after}</> : answer}
        </p>
        <p className="quiz-sentence-reading" lang="ja">{sentence?.reading}</p>
      </div> : <button type="button" className="quiz-go quiz-arrange-check" disabled={placed.length !== pieces.length}
        onClick={check}>확인</button>}
    </div>
  </div>;
}

export function Play({ round, voice, pick, next }: {
  round: Round; voice: VoiceState; pick: (option: number, text?: string) => void; next: () => void;
}) {
  const question = round.questions[round.index];
  const type = typeOf(round, question);
  const picked = round.picks[round.index];
  const answered = picked !== undefined;
  const missed = answered && picked !== question.answer;
  const japanese = !korean.has(type);
  const last = round.index === round.questions.length - 1;
  // 표기 맞히기는 읽기를 크게, 뜻을 그 위에 보여 준다. 읽기 맞히기 말고는 단어 위에 읽기를 올린다.
  const kana = type === "surface";
  // 표현의 표기에는 빈자리(〜)가 있다. 그것을 빼고 읽기와 같으면 읽기를 따로 올리지 않는다.
  const readable = question.reading !== question.surface.replace(/[〜~～]/g, "");
  const pair = question.answer_word;
  const sentence = (type === "blank" || type === "underline") && question.sentence;
  return <div className="quiz-play">
    <p className="quiz-order">{orders[type]}</p>
    {type === "arrange" ? <Arrange key={round.index} question={question} answered={answered} right={answered && !missed}
      pick={pick} />
      : type === "listening" ? <Listening key={round.index} question={question} answered={answered} voice={voice} />
      : sentence ? <SentenceLines type={type as "blank" | "underline"} sentence={sentence} answered={answered}
        longest={Math.max(...question.options.map((option) => option.length))} />
      : type === "kanji" || type === "pattern" ? <div className={"quiz-word " + type}>
        <div className="quiz-word-reading">
          {readable && <><span lang="ja">{question.reading}</span> · </>}{question.glosses.join(", ")}
        </div>
        <div className="quiz-word-surface" lang="ja">{type === "kanji" && !answered ? question.masked : question.surface}</div>
      </div>
      : <div className={"quiz-word" + (kana ? " kana" : "")}>
        {kana && <div className="quiz-word-gloss">{question.glosses.join(", ")}</div>}
        {!kana && type !== "reading" && readable && <div className="quiz-word-reading" lang="ja">{question.reading}</div>}
        <div className="quiz-word-surface" lang="ja">{kana ? question.reading : question.surface}</div>
      </div>}
    {type !== "arrange" && <div className={"quiz-options " + type}>
      {question.options.map((option, at) => {
        const state = !answered ? "" : at === question.answer ? " right" : at === picked ? " wrong" : "";
        return <button type="button" className={"quiz-option" + state} key={at} disabled={answered}
          onClick={() => pick(at)}>
          <span lang={japanese ? "ja" : undefined}>{option}</span>
          {missed && at === question.answer && <span className="quiz-badge">정답</span>}
          {missed && at === picked && <span className="quiz-badge">고른 답</span>}
        </button>;
      })}
    </div>}
    <div className={"quiz-after " + type + (paired.has(type) ? " pair" : "")}>
      {missed && <div className="quiz-explain">
        <div className="quiz-explain-lines">
          <div className="quiz-explain-line">
            <span className="quiz-explain-surface" lang="ja">{question.surface}</span>
            {readable && <span className="quiz-explain-reading" lang="ja">{question.reading}</span>}
            <span className="quiz-explain-gloss">{question.glosses.join(", ")}</span>
          </div>
          {pair && <div className="quiz-explain-line quiz-explain-pair">
            <span className="quiz-explain-label">정답</span>
            <span className="quiz-explain-surface" lang="ja">{pair.surface}</span>
            {pair.reading !== pair.surface && <span className="quiz-explain-reading" lang="ja">{pair.reading}</span>}
            <span className="quiz-explain-gloss">{pair.glosses.join(", ")}</span>
            {question.note && <span className="quiz-explain-note">카테고리 · {question.note}</span>}
          </div>}
        </div>
        <button type="button" className="quiz-next" onClick={next}>{last ? "결과 보기" : "다음"}</button>
      </div>}
    </div>
  </div>;
}

function AgainButton({ type, round, memory, pending, trouble, empty, why, again, due }: {
  type: RoundType; round: Round; memory: Memory; pending: RoundType | null; trouble: Trouble | null;
  empty: (type: QuizType) => boolean; why: (type: QuizType) => string; again: (type: RoundType) => void;
  // 오늘의 복습의 수. 받지 못했으면 null이다.
  due: number | null;
}) {
  const mixed = isMixed(type);
  const line = nextLine(memory, type, due);
  // 오늘의 복습을 다 풀었으면 더 낼 것이 없다.
  const finished = type === "review" && reviewLeft(memory, due) === 0;
  const none = (!mixed && empty(type)) || finished;
  const mine = type === round.type;
  return <div className={"quiz-again-slot" + (mixed ? " mixed" : "")}>
    <button type="button" disabled={pending !== null || none} onClick={() => again(type)}
      className={"quiz-again-button" + (mine && !none ? " primary" : "") + (pending === type ? " pending" : "") + (none ? " none" : "")}>
      <span className="quiz-again-name">{roundNames[type]}</span>
      <span className="quiz-again-line">{!mixed && none ? why(type as QuizType)
        : (mine ? "방금 푼 " + (mixed ? "것" : "유형") + " · " : "") + line}</span>
    </button>
    {trouble?.type === type && <TroubleLine trouble={trouble} retry={() => again(type)} />}
  </div>;
}

function Result({ round, memory, pending, trouble, unsaved, empty, why, openWord, again, change, saveAnswers }: {
  round: Round;
  memory: Memory;
  pending: RoundType | null;
  trouble: Trouble | null;
  // 서버에 남기지 못한 답의 수
  unsaved: number;
  empty: (type: QuizType) => boolean;
  why: (type: QuizType) => string;
  saveAnswers: () => void;
  openWord: (question: Question) => void;
  again: (type: RoundType) => void;
  change: () => void;
}) {
  const { right, total, wrong } = score(round.questions, round.picks, round.chosen);
  const due = useReview();
  // 방금 푼 유형을 앞에 둔다. 오늘의 복습과 틀린 문제 다시 풀기는 유형들 아래에 나란히 놓는 넓은 버튼이다.
  const types = isMixed(round.type) ? [...quizTypes]
    : [round.type, ...quizTypes.filter((type) => type !== round.type)];
  const slot = { round, memory, pending, trouble, empty, why, again, due };
  return <div className="quiz-result">
    <p className="quiz-score">{right} / {total}</p>
    <h3 className="quiz-wrong-title">{wrong.length ? "틀린 문제 " + wrong.length : "모두 맞혔다"}</h3>
    {wrong.length > 0 && <ul className="quiz-wrong-list">
      {wrong.map(({ question, picked }) => {
        const type = typeOf(round, question);
        const answer = question.answer_word?.surface ?? (spelled.has(type) ? question.options[question.answer] : null);
        return <li className="quiz-wrong" key={question.word_id}>
        <WordCell whole onWord={() => openWord(question)} word={{
          surface: question.surface, readings: [{ id: question.word_id, reading: question.reading }],
          glosses: question.glosses, kanji: [], needs_review: false, processing: false,
        }} />
        {/* 문장 만들기와 붙는 꼴은 글이 길어 정답과 고른 답을 두 줄로 놓는다. */}
        <span className={"quiz-picked" + (spelled.has(type) ? " stack" : "")}>
          {answer !== null && <span className="quiz-picked-pair">
            <span className="quiz-picked-label">정답</span>
            <span className="quiz-picked-right" lang={korean.has(type) ? undefined : "ja"}>{answer}</span>
          </span>}
          <span className="quiz-picked-pair">
            <span className="quiz-picked-label">고른 답</span>
            <span className="quiz-picked-answer" lang={korean.has(type) ? undefined : "ja"}>{picked}</span>
          </span>
        </span>
      </li>;
      })}
    </ul>}
    {unsaved > 0 && <div className="quiz-unsaved query-error" role="status">
      <span>답 {unsaved}개를 기록에 남기지 못했다</span>
      <button type="button" className="text-button" onClick={saveAnswers}>다시 시도</button>
    </div>}
    <div className="quiz-again-heading">
      <h3 className="quiz-label">이어서 풀기</h3>
      <span className="quiz-scope">범위: {isMixed(round.type) ? mixedScopes[round.type] : round.scope ? round.scope.name : "전체"}</span>
      <button type="button" className="text-button" disabled={pending !== null} onClick={change}>바꾸기</button>
    </div>
    <div className="quiz-again">
      {types.map((type) => <AgainButton key={type} type={type} {...slot} />)}
      <div className="quiz-again-mixed">
        {mixedTypes.map((type) => <AgainButton key={type} type={type} {...slot} />)}
      </div>
    </div>
  </div>;
}

// 틀린 문제의 이력. 단어마다 한 줄이고 마지막에 틀린 것이 위다.
function History({ openWord, back, retry, pending, retryTrouble }: {
  openWord: (word: Opened) => void;
  back: () => void;
  // 틀린 문제만 다시 풀기
  retry: () => void;
  pending: boolean;
  retryTrouble: Trouble | null;
}) {
  const misses = useMisses();
  const tally = useTally();
  const queryClient = useQueryClient();
  const [removing, setRemoving] = useState<number | null>(null);
  const [trouble, setTrouble] = useState<{ id: number; error: Error } | null>(null);
  const remove = (id: number) => {
    setRemoving(id);
    setTrouble(null);
    fetchApi<void>("/quiz/misses/" + id, { method: "DELETE" }).then(async () => {
      // 지우기 전에 떠난 받기가 늦게 와서 지운 줄을 되살리지 않게 끊는다.
      await queryClient.cancelQueries({ queryKey: missesKey });
      queryClient.setQueryData<{ items: MissItem[] }>(missesKey, (old) =>
        old && { items: old.items.filter(({ word }) => word.readings[0]?.id !== id) });
    }, (error: unknown) => {
      setTrouble({ id, error: error instanceof Error ? error : new Error(String(error)) });
    }).finally(() => setRemoving(null));
  };
  const items = misses.data?.items;
  return <div className="quiz-history">
    <div className="quiz-history-heading">
      <h3 className="quiz-label">틀린 문제{items ? " " + items.length : ""}</h3>
      <button type="button" className="text-button" disabled={pending} onClick={back}>돌아가기</button>
    </div>
    <ul className="quiz-rates" aria-label="유형마다의 정답률">
      {quizTypes.map((type) => <li className="quiz-rate" key={type}>
        <span className="quiz-rate-name">{typeNames[type]}</span>
        <span className="quiz-rate-value">{rate(tally, type) ?? "아직 풀지 않았다"}</span>
      </li>)}
    </ul>
    <button type="button" className={"quiz-go quiz-retry" + (pending ? " pending" : "")}
      disabled={pending || items?.length === 0} onClick={retry}>틀린 문제만 다시 풀기</button>
    {retryTrouble?.type === "retry" && <TroubleLine trouble={retryTrouble} retry={retry} />}
    {misses.isError && <QueryError error={misses.error} retry={() => void misses.refetch()} />}
    {items?.length === 0 && <p className="quiz-nothing" role="status">틀린 문제가 없다</p>}
    {items && items.length > 0 && <ul className="quiz-wrong-list quiz-miss-list">
      {items.map(({ word, count, type, picked }) => {
        const id = word.readings[0].id;
        return <li className="quiz-miss-slot" key={id}>
          <div className="quiz-wrong quiz-miss">
            <WordCell word={{ ...word, kanji: [] }} onKanji={() => undefined}
              onWord={() => openWord({ word_id: id, surface: word.surface })} />
            <span className="quiz-miss-about">
              <span className="quiz-miss-count">{count}번 · {typeNames[type]}</span>
              <span className="quiz-picked">
                <span className="quiz-picked-label">고른 답</span>
                <span className="quiz-picked-answer" lang={korean.has(type) ? undefined : "ja"}>{picked}</span>
              </span>
            </span>
            <button type="button" className="text-button quiz-miss-remove" disabled={removing !== null}
              aria-label={word.surface + " 지우기"} onClick={() => remove(id)}>지우기</button>
          </div>
          {trouble?.id === id && <QueryError error={trouble.error} retry={() => remove(id)} />}
        </li>;
      })}
    </ul>}
  </div>;
}

export function Quiz({ close, openWord }: { close: () => void; openWord: (word: Opened) => void }) {
  // 화면 전체를 덮는다. 구체 화면이면 그동안 구체를 쉬게 한다.
  useCoverSphere();
  const [type, setType] = useState<QuizType>("reading");
  const [all, setAll] = useState(true);
  const [category, setCategory] = useState<Scope>(null);
  // 시작에서 "틀린 문제"로 들어간 이력을 보는 중인가
  const [history, setHistory] = useState(false);
  const voice = useJapaneseVoice();
  // 문제를 받을 때의 목소리. 세션은 한 번만 만들므로 지금 값을 이것으로 읽는다.
  const voiceNow = useRef(voice);
  voiceNow.current = voice;
  const [session] = useState(() => createQuizSession(
    // 목소리가 있다고 알기 전에는 듣기를 뺀다. 목록을 기다리는 동안 누르면 소리 없는 듣기 문제가 섞일 수 있어서다.
    (next, memory, signal) => requestBatch(next, memory, signal, voiceNow.current === "ready" ? [] : ["listening"]),
    saveAnswer,
  ));
  const { memory, round, pending, trouble, unsaved } = useQuizSession(session);
  const { empty, why } = useAskable(voice);

  useEffect(() => () => {
    session.close();
    stopSpeech();
  }, [session]);
  // 문제를 받으러 간다. 누른 그 안에서 소리를 풀어 둔다(사파리). 듣기가 아니어도 다시 풀기에 섞일 수 있다.
  const load = (next: RoundType, scope: Scope) => {
    unlockSpeech();
    session.load(next, scope);
  };

  // 시작에서 고른 것을 바꾼다. 문제를 받는 동안에는 바꾸지 않는다.
  const choose = (change: () => void) => {
    if (pending) return;
    session.forgetTrouble();
    change();
  };
  const playing = round && !round.done ? round : null;
  const title = playing ? "퀴즈 · " + roundNames[playing.type] : round ? "퀴즈 · 결과" : history ? "퀴즈 · 틀린 문제" : "퀴즈";
  return <section className="quiz" role="dialog" aria-modal="true" aria-labelledby="quiz-title">
    <QuizBar title={title} round={round} close={close} />
    <div className="quiz-body">
      {!round && !history && <Start type={type} all={all} category={category} pending={pending} trouble={trouble}
        empty={empty} why={why} openHistory={() => choose(() => setHistory(true))}
        review={() => load("review", all ? null : category)}
        setType={(next) => choose(() => setType(next))}
        setAll={(next) => choose(() => setAll(next))}
        setCategory={(next) => choose(() => setCategory(next))}
        start={() => load(type, all ? null : category)} />}
      {!round && history && <History openWord={openWord} back={() => choose(() => setHistory(false))}
        retry={() => load("retry", all ? null : category)} pending={pending !== null} retryTrouble={trouble} />}
      {playing && <Play round={playing} voice={voice} pick={session.pick} next={session.next} />}
      {round?.done && <Result round={round} memory={memory} pending={pending} trouble={trouble}
        unsaved={unsaved} empty={empty} why={why} saveAnswers={() => void session.saveAnswers()}
        openWord={openWord} again={(next) => load(next, round.scope)}
        change={() => {
          // 틀린 문제 다시 풀기와 오늘의 복습에서는 유형을 그대로 두고 시작으로 간다.
          if (!isMixed(round.type)) setType(round.type);
          setHistory(false);
          session.change();
        }} />}
    </div>
  </section>;
}

// 메뉴의 "퀴즈". 화면 전체로 연다. 틀린 단어를 누르면 닫고 그 단어로 새 나무를 시작한다.
export const openQuiz: MenuAction = ({ nav, showOverlay }) => {
  const close = () => showOverlay(null);
  showOverlay(<Quiz key={Date.now()} close={close} openWord={(word) => {
    nav.openFromPicker("퀴즈", { kind: "word", key: word.word_id, label: word.surface });
    close();
  }} />);
};
