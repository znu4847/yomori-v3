import type { Fix } from "./fixes";

export type KanjiStatus = "등록" | "임시";
export type ReadingType = "음독" | "훈독" | "특" | "모름";

type KanjiRef = { char: string; status: KanjiStatus };
export type KanjiCell = KanjiRef & { has_review: boolean };

export type WordCell = {
  surface: string;
  readings: { id: number; reading: string }[];
  glosses: string[];
  kanji: KanjiRef[];
  needs_review: boolean;
  processing: boolean;
};

export type KanjiList = { items: KanjiCell[] };
export type KanjiGroup = { reading_type: ReadingType; words: WordCell[] };
export type KunReading = { surface: string; reading: string };
export type SameOn = { reading: string; kanji: KanjiCell[] };
export type SamePart = { part: string; role: "소리" | "뜻" | null; kanji: KanjiCell[] };
// 소리가 비슷한 한자. `kanji`는 단어장의 한자, `others`는 사전에만 있는 상용한자의 글자다.
export type SameSound = { phonetic: string; readings: string[]; kanji: KanjiCell[]; others: string[] };

export type KanjiProcessing = { meaning: boolean; readings: boolean };

export type KanjiDetail = KanjiRef & {
  book_id: string | null;
  meaning: string | null;
  needs_review: boolean;
  review_note: string | null;
  fixes: Fix[];
  on: string[];
  kun: KunReading[];
  // 옮겨 적지 않고 채운 음훈의 출처. 상용한자표(사전) 또는 에이전트. 화면에는 보이지 않는다(출처는 워크플로 기록에서 본다)
  readings_filled_by: "사전" | "에이전트" | null;
  // 그 한자의 뜻(kanji_meaning)과 음훈(kanji_readings) 작업이 대기나 진행 중인가. 그때만 그 칸에 "처리 중"을 보인다
  processing: KanjiProcessing;
  word_count: number;
  groups: KanjiGroup[];
  same_on: SameOn[];
  // 부수. 사전에서 찾지 못하면 null이다.
  radical: string | null;
  similar: KanjiCell[];
  same_part: SamePart[];
  same_sound: SameSound[];
};

export type WordGloss = { gloss: string; written_by: "옮겨 적음" | "에이전트" };
export type ComponentKanji = KanjiRef & { meaning: string | null; reading_type: ReadingType };
export type Processing = { step: string | null; step_index: number; status: "진행 중" | "대기" | "불가" };
export type RelatedWord = { word: WordCell; note: string | null };
// 단어의 예문. `form`은 문장에서 그 단어가 차지하는 글자다. 표현 노트의 예문은 읽기가 빈 글이다.
export type WordExample = {
  sentence: string;
  reading: string;
  korean: string;
  form: string;
  written_by: "에이전트" | "나";
  unsure: boolean;
};

export type SimilarItem = { text: string; words: WordCell[] };

export type WordSource = "책" | "어휘 노트" | "메모" | "화면 입력" | "추천" | "표현 노트" | "표현 입력";
// 표현인 단어의 출처. 표현 노트에 적은 것과 화면에서 표현으로 넣은 것이다. 서버(values.EXPRESSION_SOURCES)와 같다.
const expressionSources: readonly WordSource[] = ["표현 노트", "표현 입력"];

export function isExpressionSource(source: WordSource) {
  return expressionSources.includes(source);
}

export type WordDetail = {
  id: number;
  surface: string;
  reading: string;
  pos: string | null;
  source: WordSource;
  source_memo: string | null;
  glosses: WordGloss[];
  needs_review: boolean;
  review_note: string | null;
  fixes: Fix[];
  processing: Processing | null;
  // 표현의 붙는 꼴. 표현이 아니거나 적지 않았으면 null이다.
  pattern: string | null;
  // 표현 노트의 예문이 노트의 순서로 먼저이고, 에이전트의 예문이 뒤다. 없으면 빈 배열이다.
  examples: WordExample[];
  // 표현 노트의 "비슷한 것". 단어장에 있는 것은 그 단어의 칸이 `words`에 든다.
  similar: SimilarItem[];
  kanji: ComponentKanji[];
  other_readings: { id: number; reading: string; glosses: string[] }[];
  same_reading: WordCell[];
  relations: Record<"동의" | "유의" | "반의", RelatedWord[]>;
  // 단어장에 없는 비슷한 말(동의, 유의)과 반대말(반의). 명세 "화면/v3 단어 상세"
  outside: { similar: OutsideWord[]; opposite: OutsideWord[] };
};

// 관련어를 찾은 에이전트나 사전이 낸, 단어장에 없는 말. 사전에 한국어 뜻이 없어 뜻은 없다.
// 종류의 참조는 사전의 참조(xref)다. 비슷한 말이라는 뜻은 아니어서 그대로 보인다
// importing은 "단어장에 넣기"로 시작한 넣기가 대기나 진행 중인 것이고, can_import는 넣기가 받는 표기(한자가 있는 표기)인 것이다
export type OutsideWord = {
  id: number;
  surface: string;
  reading: string;
  kind: "동의" | "유의" | "반의" | "참조";
  source: "에이전트" | "사전";
  importing: boolean;
  can_import: boolean;
};
